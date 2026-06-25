# X-Monitor：X/Twitter → Discord 实时监控桥

零成本 X（Twitter）账号监控守护进程，将指定账号的新推文实时转发到 Discord 频道。

## 技术栈

| 技术 | 说明 |
|------|------|
| Python 3 | 运行环境 |
| httpx >= 0.27 | 现代 HTTP 客户端（同步模式） |
| systemd | 生产环境进程管理 |
| Ubuntu 22.04 | 目标部署平台 |

**零框架依赖**：纯 Python 脚本，无 Flask/FastAPI/Django。不暴露任何 HTTP 端口。

## 项目结构

```
x_monitor.py          ← 全部应用逻辑（499 行，单文件）
config.json           ← 运行时配置（webhook URL、用户名列表、密钥）
config.example.json   ← 配置模板
requirements.txt      ← 仅 httpx 一个依赖
setup.sh              ← 服务器端安装脚本（在 VPS 上运行）
deploy.sh             ← 从 Mac 一键部署到 VPS（SSH + rsync）
x-monitor.service     ← systemd unit 文件
README.md             ← 完整中文文档
monitor.log           ← 运行时日志
state.json            ← 运行时状态（每用户 last_tweet_id）
```

## 架构：单进程轮询守护进程

```
X/Twitter GraphQL API
    │  HTTP GET（guest token 或 cookie 认证）
    v
x_monitor.py (systemd 服务)
    │  每 N 秒轮询一次
    │  解析推文 → 过滤旧推文 → 去重
    │  状态持久化到 state.json
    v
Discord Webhook (HTTP POST)
    │  Embed 格式：推文文本 + 作者 + 头像 + 图片
```

**关键架构决策：**
- 无数据库 — 状态用 `state.json`（记录每人最后推送的 tweet ID）
- 启动时间戳过滤 — 防止重启后重推历史推文
- 两种认证模式 — guest token（免费，~180 req/15min）或 cookie（高限额 ~800 req/15min）

## 关键函数速查

| 行号范围 | 组件 | 功能 |
|----------|------|------|
| 26-40 | 全局配置 | 路径、日志双输出（文件+stdout） |
| 57-70 | `load_config()` | 读 config.json，校验必填字段 |
| 75-85 | `load_state()` / `save_state()` | state.json 读写 |
| 150-169 | `RateLimitTracker` | 客户端滑动窗口限流器 |
| 175-359 | `XClient` | 核心：认证、用户解析、推文拉取 |
| 364-409 | `DiscordNotifier` | Discord Embed 发送 |
| 415-498 | `main()` | 主轮询循环 |

## X API 内部接口

| 端点 | Query ID | 用途 |
|------|----------|------|
| POST `api.x.com/1.1/guest/activate.json` | — | 激活 guest token |
| GET `x.com/i/api/graphql/{id}/UserByScreenName` | `NimuplG1OB7Fd2btCLdBOw` | 用户名 → 用户 ID |
| GET `x.com/i/api/graphql/{id}/UserTweets` | `QWF3SzpHmykQHsQMixG0cg` | 拉取用户时间线 |

查询 ID 可能随时间变化，README 中记录了更新方法。

## 配置 (`config.json`)

| 字段 | 必填 | 说明 |
|------|------|------|
| `discord_webhook` | 是 | Discord webhook 完整 URL |
| `usernames` | 是 | 监控的 X 用户名列表（不带 @） |
| `poll_interval_seconds` | 是 | 轮询间隔（当前 120s） |
| `discord_user_id` | 否 | 新推文时 @mention 的 Discord 用户 |
| `x_auth_cookie` | 否 | 完整 cookie 字符串（提升速率限制） |

## 重试与容错

- **X 429**：读取 `x-rate-limit-reset` 头，含抖动等待
- **X 401/403（guest token）**：自动重新激活 guest token
- **X 401/403（cookie）**：致命退出（cookie 过期）
- **Discord 429**：读取 `retry_after`，等待后重试一次
- **systemd**：`Restart=always` + `RestartSec=10` 保证崩溃自动恢复

## 常用命令

```bash
# 本地运行
python x_monitor.py

# 生产环境（在 VPS 上）
systemctl status x-monitor
journalctl -u x-monitor -f
tail -f monitor.log
systemctl restart x-monitor

# 部署
./deploy.sh      # 从 Mac 推送到 VPS（43.155.187.49）
```

## 安全

- systemd 加固：`NoNewPrivileges=yes`、`ProtectSystem=strict`、`ProtectHome=read-only`
- 写入权限仅限于应用目录
- 密钥在 `config.json` 中（gitignore 排除）

## 已知注意事项

- 查询 ID 是硬编码常量 — X 更新 API 后会失效，需按 README 步骤更新
- `state.json` 的 `last_tweet_id` 按 ID 去重，但 X 的 ID 是雪花算法（时间相关）
- 进程启动时间戳用于过滤历史推文，比单纯依赖 last_tweet_id 更安全
