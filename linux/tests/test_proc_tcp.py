import os
import socket
import unittest

from hrl_linux.connection_selector import TCP_ESTABLISHED
from hrl_linux.proc_tcp import enumerate_tcp_connections_for_pid, parse_proc_net_tcp


class ProcTcpTests(unittest.TestCase):
    def test_parse_proc_net_tcp_little_endian_ipv4(self):
        # 127.0.0.1 -> 0100007F, 198.51.100.10 -> 0A6433C6, port 3724 -> 0E8C, state 01 (ESTABLISHED), inode 123456
        sample = (
            "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
            "   0: 0100007F:C350 0A6433C6:0E8C 01 00000000:00000000 00:00000000 00000000  1000        0 123456 1 0\n"
        )
        rows = parse_proc_net_tcp(sample, {123456: 9999})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].pid, 9999)
        self.assertEqual(rows[0].local_ip, "127.0.0.1")
        self.assertEqual(rows[0].local_port, 50000)
        self.assertEqual(rows[0].remote_ip, "198.51.100.10")
        self.assertEqual(rows[0].remote_port, 3724)
        self.assertEqual(rows[0].state, TCP_ESTABLISHED)

    def test_live_self_owned_loopback_socket_enumeration(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        acc = None
        try:
            srv.bind(("127.0.0.1", 0))
            srv.listen(1)
            port = srv.getsockname()[1]
            cli.connect(("127.0.0.1", port))
            acc, _ = srv.accept()
            cli_port = cli.getsockname()[1]

            rows = enumerate_tcp_connections_for_pid(os.getpid())
            matched = [
                r
                for r in rows
                if r.local_ip == "127.0.0.1"
                and r.local_port == cli_port
                and r.remote_ip == "127.0.0.1"
                and r.remote_port == port
                and r.state == TCP_ESTABLISHED
            ]
            self.assertEqual(len(matched), 1)
        finally:
            if acc is not None:
                acc.close()
            cli.close()
            srv.close()


if __name__ == "__main__":
    unittest.main()
