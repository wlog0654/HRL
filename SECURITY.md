# Security Policy / 安全说明

## English

HRL runs with Administrator privileges so Windows allows closing a target TCP entry via `SetTcpEntry`. Only run builds you trust, or build directly from source via `.\build.ps1`. Release binaries are currently unsigned.

For issues involving privilege escalation, closing another process's connection, or sensitive data exposure, please use GitHub Private Vulnerability Reporting for this repository (when enabled). If unavailable, open a minimal public issue without exploit details to request a private contact channel. Use normal public issues for general compatibility bugs.

Never post account credentials, full personal game logs, BattleTags/account IDs, or exploit code publicly.

---

## 简体中文

程序以管理员权限关闭目标 TCP 连接。请只使用你信任的构建，或从源码运行 `.\build.ps1` 自行构建。当前发布文件不带代码签名。

涉及提权、错误关闭其他进程连接或敏感信息泄露的问题，请使用仓库的 GitHub 私密漏洞报告功能（启用后可用）。如果入口不可用，可先提交不含复现细节的 Issue 请求维护者提供私密联系方式。普通兼容性问题请使用公开 Issue。

请勿公开账号凭据、完整私人日志、战网 ID 或利用代码。
