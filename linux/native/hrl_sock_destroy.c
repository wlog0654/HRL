#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <linux/inet_diag.h>
#include <linux/netlink.h>
#include <linux/sock_diag.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

/*
 * hrl-sock-destroy: Minimal, privilege-isolated IPv4 TCP socket destroyer for HRL Linux.
 *
 * Uses Linux Netlink NETLINK_SOCK_DIAG (SOCK_DESTROY) to send RST / destroy a single
 * ESTABLISHED IPv4 TCP connection, equivalent to Windows SetTcpEntry(MIB_TCP_STATE_DELETE_TCB).
 *
 * Safety invariants (defense-in-depth when granted cap_net_admin=ep):
 *   1. Never modifies firewall rules, routing, or game memory/files.
 *   2. Verifies target PID belongs to the caller's real UID.
 *   3. Verifies target PID's /proc/<pid>/comm is "Hearthstone.exe" (except in --self-test).
 *   4. Verifies the exact IPv4 4-tuple is TCP_ESTABLISHED and its inode is owned by target PID.
 */

static int parse_ipv4(const char *str, struct in_addr *out) {
    return inet_pton(AF_INET, str, out) == 1 ? 0 : -1;
}

static int parse_u16(const char *str, uint16_t *out) {
    char *end = NULL;
    errno = 0;
    unsigned long v = strtoul(str, &end, 10);
    if (errno != 0 || end == str || *end != '\0' || v == 0 || v > 65535) {
        return -1;
    }
    *out = (uint16_t)v;
    return 0;
}

static int parse_pid(const char *str, pid_t *out) {
    char *end = NULL;
    errno = 0;
    long v = strtol(str, &end, 10);
    if (errno != 0 || end == str || *end != '\0' || v <= 0) {
        return -1;
    }
    *out = (pid_t)v;
    return 0;
}

static int verify_pid_owner_and_comm(pid_t pid, int require_hearthstone) {
    char proc_dir[64];
    snprintf(proc_dir, sizeof(proc_dir), "/proc/%ld", (long)pid);

    struct stat st;
    if (stat(proc_dir, &st) != 0) {
        fprintf(stderr, "hrl-sock-destroy: target PID %ld not found: %s\n", (long)pid, strerror(errno));
        return -1;
    }
    if (st.st_uid != getuid()) {
        fprintf(stderr, "hrl-sock-destroy: target PID %ld is not owned by caller UID %u\n",
                (long)pid, (unsigned)getuid());
        return -1;
    }
    if (!require_hearthstone) {
        return 0;
    }

    char comm_path[80];
    snprintf(comm_path, sizeof(comm_path), "/proc/%ld/comm", (long)pid);
    FILE *f = fopen(comm_path, "r");
    if (!f) {
        fprintf(stderr, "hrl-sock-destroy: cannot read %s: %s\n", comm_path, strerror(errno));
        return -1;
    }
    char comm[64] = {0};
    if (!fgets(comm, sizeof(comm), f)) {
        fclose(f);
        fprintf(stderr, "hrl-sock-destroy: empty comm for PID %ld\n", (long)pid);
        return -1;
    }
    fclose(f);
    size_t len = strlen(comm);
    while (len > 0 && (comm[len - 1] == '\n' || comm[len - 1] == '\r')) {
        comm[--len] = '\0';
    }
    if (strcmp(comm, "Hearthstone.exe") != 0) {
        fprintf(stderr, "hrl-sock-destroy: refusing non-Hearthstone target comm='%s' (PID %ld)\n",
                comm, (long)pid);
        return -1;
    }
    return 0;
}

static int pid_owns_socket_inode(pid_t pid, unsigned long target_inode) {
    char fd_dir[80];
    snprintf(fd_dir, sizeof(fd_dir), "/proc/%ld/fd", (long)pid);
    DIR *dir = opendir(fd_dir);
    if (!dir) {
        fprintf(stderr, "hrl-sock-destroy: cannot open %s: %s\n", fd_dir, strerror(errno));
        return -1;
    }
    char expected[64];
    snprintf(expected, sizeof(expected), "socket:[%lu]", target_inode);

    struct dirent *ent;
    int found = 0;
    while ((ent = readdir(dir)) != NULL) {
        if (!isdigit((unsigned char)ent->d_name[0])) {
            continue;
        }
        char link_path[384];
        char target[128];
        int n = snprintf(link_path, sizeof(link_path), "%s/%s", fd_dir, ent->d_name);
        if (n < 0 || (size_t)n >= sizeof(link_path)) {
            continue;
        }
        ssize_t r = readlink(link_path, target, sizeof(target) - 1);
        if (r > 0) {
            target[r] = '\0';
            if (strcmp(target, expected) == 0) {
                found = 1;
                break;
            }
        }
    }
    closedir(dir);
    return found ? 0 : -1;
}

/*
 * Verify the exact 4-tuple exists in /proc/net/tcp in ESTABLISHED state (0x01)
 * and return its inode. Note: /proc/net/tcp prints IPv4 addresses as a 32-bit
 * hex integer in host byte order representing network-byte-order bytes (i.e. raw uint32_t s_addr).
 */
static int find_established_inode(struct in_addr src_ip, uint16_t src_port,
                                  struct in_addr dst_ip, uint16_t dst_port,
                                  unsigned long *out_inode) {
    FILE *f = fopen("/proc/net/tcp", "r");
    if (!f) {
        fprintf(stderr, "hrl-sock-destroy: cannot open /proc/net/tcp: %s\n", strerror(errno));
        return -1;
    }
    char line[512];
    int first = 1;
    int found = 0;
    while (fgets(line, sizeof(line), f)) {
        if (first) {
            first = 0;
            continue;
        }
        unsigned int laddr = 0, lport = 0, raddr = 0, rport = 0, state = 0;
        unsigned long inode = 0;
        /* Format: sl local_address rem_address st tx_queue:rx_queue tr:tm->when retrnsmt uid timeout inode */
        int matched = sscanf(line,
                             " %*d: %x:%x %x:%x %x %*x:%*x %*x:%*x %*x %*u %*d %lu",
                             &laddr, &lport, &raddr, &rport, &state, &inode);
        if (matched == 6 && state == 1) {
            if ((uint32_t)laddr == src_ip.s_addr &&
                (uint16_t)lport == src_port &&
                (uint32_t)raddr == dst_ip.s_addr &&
                (uint16_t)rport == dst_port) {
                *out_inode = inode;
                found = 1;
                break;
            }
        }
    }
    fclose(f);
    return found ? 0 : -1;
}

static int netlink_destroy_tcp4(struct in_addr src_ip, uint16_t src_port,
                                struct in_addr dst_ip, uint16_t dst_port) {
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_SOCK_DIAG);
    if (fd < 0) {
        fprintf(stderr, "hrl-sock-destroy: socket(NETLINK_SOCK_DIAG) failed: %s\n", strerror(errno));
        return -1;
    }

    struct {
        struct nlmsghdr nlh;
        struct inet_diag_req_v2 req;
    } msg;
    memset(&msg, 0, sizeof(msg));

    msg.nlh.nlmsg_len = sizeof(msg);
    msg.nlh.nlmsg_type = SOCK_DESTROY;
    msg.nlh.nlmsg_flags = NLM_F_REQUEST | NLM_F_ACK;
    msg.nlh.nlmsg_seq = 1;

    msg.req.sdiag_family = AF_INET;
    msg.req.sdiag_protocol = IPPROTO_TCP;
    msg.req.idiag_states = (1U << TCP_ESTABLISHED);
    msg.req.id.idiag_sport = htons(src_port);
    msg.req.id.idiag_dport = htons(dst_port);
    msg.req.id.idiag_src[0] = src_ip.s_addr;
    msg.req.id.idiag_dst[0] = dst_ip.s_addr;
    msg.req.id.idiag_if = 0;
    msg.req.id.idiag_cookie[0] = INET_DIAG_NOCOOKIE;
    msg.req.id.idiag_cookie[1] = INET_DIAG_NOCOOKIE;

    struct sockaddr_nl nladdr;
    memset(&nladdr, 0, sizeof(nladdr));
    nladdr.nl_family = AF_NETLINK;

    if (sendto(fd, &msg, sizeof(msg), 0, (struct sockaddr *)&nladdr, sizeof(nladdr)) < 0) {
        fprintf(stderr, "hrl-sock-destroy: sendto(SOCK_DESTROY) failed: %s\n", strerror(errno));
        close(fd);
        return -1;
    }

    char buf[4096];
    ssize_t n = recv(fd, buf, sizeof(buf), 0);
    if (n < 0) {
        fprintf(stderr, "hrl-sock-destroy: recv(ACK) failed: %s\n", strerror(errno));
        close(fd);
        return -1;
    }
    close(fd);

    if ((size_t)n < sizeof(struct nlmsghdr)) {
        fprintf(stderr, "hrl-sock-destroy: truncated netlink response\n");
        return -1;
    }
    struct nlmsghdr *rh = (struct nlmsghdr *)buf;
    if (rh->nlmsg_type == NLMSG_ERROR) {
        struct nlmsgerr *err = (struct nlmsgerr *)NLMSG_DATA(rh);
        if (err->error == 0) {
            return 0; /* Success ACK */
        }
        int code = -err->error;
        if (code == EPERM || code == EACCES) {
            fprintf(stderr, "hrl-sock-destroy: permission denied (CAP_NET_ADMIN required; run: sudo setcap cap_net_admin=ep <binary>)\n");
            return 2;
        }
        fprintf(stderr, "hrl-sock-destroy: kernel SOCK_DESTROY failed: %s (%d)\n", strerror(code), code);
        return -1;
    }
    return 0;
}

static int run_self_test(void) {
    int srv = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    int cli = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (srv < 0 || cli < 0) {
        fprintf(stderr, "self-test: socket failed: %s\n", strerror(errno));
        if (srv >= 0) close(srv);
        if (cli >= 0) close(cli);
        return 1;
    }

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;

    if (bind(srv, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(srv, 1) != 0) {
        fprintf(stderr, "self-test: bind/listen failed: %s\n", strerror(errno));
        close(srv);
        close(cli);
        return 1;
    }
    socklen_t alen = sizeof(addr);
    if (getsockname(srv, (struct sockaddr *)&addr, &alen) != 0) {
        close(srv);
        close(cli);
        return 1;
    }
    if (connect(cli, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        fprintf(stderr, "self-test: connect failed: %s\n", strerror(errno));
        close(srv);
        close(cli);
        return 1;
    }
    int acc = accept(srv, NULL, NULL);
    if (acc < 0) {
        close(srv);
        close(cli);
        return 1;
    }

    struct sockaddr_in laddr, raddr;
    socklen_t llen = sizeof(laddr), rlen = sizeof(raddr);
    getsockname(cli, (struct sockaddr *)&laddr, &llen);
    getpeername(cli, (struct sockaddr *)&raddr, &rlen);

    uint16_t sport = ntohs(laddr.sin_port);
    uint16_t dport = ntohs(raddr.sin_port);

    unsigned long inode = 0;
    if (find_established_inode(laddr.sin_addr, sport, raddr.sin_addr, dport, &inode) != 0) {
        fprintf(stderr, "self-test: failed to find loopback socket in /proc/net/tcp\n");
        close(acc); close(cli); close(srv);
        return 1;
    }
    if (pid_owns_socket_inode(getpid(), inode) != 0) {
        fprintf(stderr, "self-test: failed to verify self ownership of inode %lu\n", inode);
        close(acc); close(cli); close(srv);
        return 1;
    }

    int rc = netlink_destroy_tcp4(laddr.sin_addr, sport, raddr.sin_addr, dport);
    if (rc != 0) {
        close(acc); close(cli); close(srv);
        return rc == 2 ? 2 : 1;
    }

    /* Confirm socket is no longer ESTABLISHED */
    unsigned long after_inode = 0;
    if (find_established_inode(laddr.sin_addr, sport, raddr.sin_addr, dport, &after_inode) == 0) {
        fprintf(stderr, "self-test: socket still ESTABLISHED after SOCK_DESTROY\n");
        close(acc); close(cli); close(srv);
        return 1;
    }

    printf("self-test: OK (destroyed loopback 127.0.0.1:%u -> 127.0.0.1:%u, inode=%lu)\n",
           sport, dport, inode);
    close(acc);
    close(cli);
    close(srv);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--self-test") == 0) {
        return run_self_test();
    }
    if (argc != 6) {
        fprintf(stderr, "Usage:\n  %s <pid> <local_ip> <local_port> <remote_ip> <remote_port>\n  %s --self-test\n",
                argv[0], argv[0]);
        return 1;
    }

    pid_t pid = 0;
    struct in_addr src_ip, dst_ip;
    uint16_t src_port = 0, dst_port = 0;

    if (parse_pid(argv[1], &pid) != 0 ||
        parse_ipv4(argv[2], &src_ip) != 0 ||
        parse_u16(argv[3], &src_port) != 0 ||
        parse_ipv4(argv[4], &dst_ip) != 0 ||
        parse_u16(argv[5], &dst_port) != 0) {
        fprintf(stderr, "hrl-sock-destroy: invalid arguments\n");
        return 1;
    }

    if (verify_pid_owner_and_comm(pid, 1) != 0) {
        return 1;
    }

    unsigned long inode = 0;
    if (find_established_inode(src_ip, src_port, dst_ip, dst_port, &inode) != 0) {
        fprintf(stderr, "hrl-sock-destroy: connection %s:%u -> %s:%u not ESTABLISHED\n",
                argv[2], src_port, argv[4], dst_port);
        return 3;
    }

    if (pid_owns_socket_inode(pid, inode) != 0) {
        fprintf(stderr, "hrl-sock-destroy: connection inode %lu is not owned by PID %ld\n",
                inode, (long)pid);
        return 3;
    }

    int rc = netlink_destroy_tcp4(src_ip, src_port, dst_ip, dst_port);
    if (rc != 0) {
        return rc == 2 ? 2 : 1;
    }
    return 0;
}
