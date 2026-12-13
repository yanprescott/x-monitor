# X (Twitter) → Discord 实时转发监控

零成本方案：直接调用 X 内部 GraphQL API（登录 Cookie 或访客令牌）+ Discord Webhook，不暴露任何 HTTP 端口，不需要付费 API。

> 2026-12 更新：X 已对未登录访问做了大幅限制——访客令牌对部分账号返回 **0 条**，对其余账号可能返回**陈旧时间线**（实测拿到一年前的推文）。因此现在**推荐使用 Cookie 认证**，脚本也新增了"监控静默失效"告警。

---

## 工作原理

```
                    ┌─────────────────┐
 X GraphQL API  ←── │   x_monitor.py  │ ──→ Discord Webhook
 (UserTweets)       │  (systemd 常驻) │      (频道 Embed)
                    └─────────────────┘
                       │            │
                  state.json    monitor.log
```

1. 用 Cookie（推荐）或访客令牌调用 `UserByScreenName` 解析用户名 → 用户 ID
2. 按各自的间隔轮询 `UserTweets`，解析推文（文本 / 作者 / 头像 / 首图）
3. **启动时间戳过滤**：只推送本次启动之后发布的推文，重启不会补推历史
4. `state.json` 记录每个账号的 `last_tweet_id` 做二次去重
5. 发现新推文 → 格式化为 Discord Embed → POST 到 Webhook

---

## 认证方式

| 方式 | 配置 | 优点 | 缺点 |
|------|------|------|------|
| **Cookie（推荐）** | `.env` 里 `X_AUTH_COOKIE` | 能看到全部账号的真实时间线，频率上限高 | 等于一个账号的登录态，退出登录/改密码即失效 |
| 访客令牌 | 不配置 Cookie，自动获取 | 无需账号 | 受限严重：部分账号 0 条，其余可能只给陈旧数据 |

### 如何获取 Cookie（auth_token + ct0）

1. 浏览器登录 x.com（建议用小号，不要用主力号）
2. F12 → **Application（应用）** → Storage → **Cookies** → `https://x.com`
3. 找到 `auth_token`（HttpOnly，**不能用** `document.cookie` 读取）和 `ct0`，复制两者的值
   - 也可以在 Network 里随便点一个请求，复制请求头里的整条 `Cookie`
4. 写进服务器 `/home/ubuntu/x-monitor/.env`（**单行、不要加引号**）：

```bash
X_AUTH_COOKIE=auth_token=xxxx; ct0=yyyy; twid=u%3D1234567890
```

5. `chmod 600 .env` 后重启，日志应出现：

```
🔐 使用 Cookie 认证...
✅ Cookie 认证已配置
```

**注意**

- 这条 Cookie 就是一个账号的完整登录态，泄露 = 账号被盗，务必只放在服务器上、权限 600
- 用机房 IP 长期自动轮询有可能被 X 判为自动化（账号被要求验证 / 会话被作废），建议用**专用小号**
- 账号被锁、内容违规、浏览器退出登录、改密码，都会让 Cookie 立即失效
- 失效后脚本**不会**崩溃重启刷请求，而是退避 30 分钟后重试（见下文"告警"）

---

## 依赖 & 成本

| 组件 | 说明 | 费用 |
|------|------|------|
| X GraphQL API | 内部接口，Cookie 或访客令牌访问 | 免费 |
| Discord Webhook | Discord 频道内置功能 | 免费 |
| Linux VPS | 腾讯云 Ubuntu 22.04 | VPS 自身费用 |

> 访客令牌约 180 次/15 分钟（按 IP），Cookie 上限更高；脚本内置主动限速，429 时只暂停当前账号。

---

## 目录结构

```
/home/ubuntu/x-monitor/
├── x_monitor.py        # 主程序（单文件）
├── config.json         # 非敏感配置（账号列表、轮询间隔）
├── .env                # 敏感配置（Webhook、Cookie），权限 600
├── config.example.json # config.json 模板
├── .env.example        # .env 模板
├── requirements.txt    # 仅 httpx
├── x-monitor.service   # systemd 单元
├── logrotate.conf      # 日志轮转配置
├── setup.sh            # 服务器端安装脚本
├── deploy.sh           # 从 Mac 一键部署
├── monitor.log         # 运行日志（自动生成，已轮转）
├── state.json          # 已推送推文 ID（自动生成）
└── venv/               # Python 虚拟环境
```

---

## 配置

配置拆成两份：**非敏感**放 `config.json`，**敏感**放 `.env`（环境变量优先级更高）。

### config.json

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `usernames` | string[] | ✅ | 要监听的 X 账号名（不带 @） |
| `poll_intervals` | object | ❌ | 每账号轮询间隔（秒）；`_default` 为默认值，缺省 300 |
| `_disabled_usernames` | string[] | ❌ | 临时停用的账号，仅作记录，不参与运行 |
| `_comment` | string | ❌ | 备注 |

```json
{
  "usernames": ["cz_binance", "dingalingts", "yol03857467", "ft1hoj"],
  "poll_intervals": { "_default": 300, "cz_binance": 60 },
  "_disabled_usernames": ["ShamsCharania"],
  "_comment": "敏感信息放 .env"
}
```

### .env

| 变量 | 必填 | 说明 |
|------|------|------|
| `DISCORD_WEBHOOK` | ✅ | Discord Webhook 完整 URL |
| `DISCORD_USER_ID` | ❌ | 推送时 @mention 的 Discord 用户 ID |
| `X_AUTH_COOKIE` | ❌ | `auth_token=...; ct0=...`，不填则走访客令牌 |

`.env` 会被 `deploy.sh` 从本地同步到服务器，所以**本地也要维护一份**；权限保持 600。

### 获取 Discord Webhook URL

1. Discord → 目标频道 → 频道设置 ⚙️ → 整合 → Webhooks → 新 Webhook
2. 复制 URL（`https://discord.com/api/webhooks/<id>/<token>`）

### 轮询间隔建议

| 账号数量 | 建议间隔 | 说明 |
|----------|----------|------|
| 1~3 | 60s | 延迟低 |
| 4~7 | 120~300s | 平衡延迟和频率 |
| 8+ | ≥300s | 避免频繁 429 |

单个账号可以单独设更快（例如 `"cz_binance": 60`），脚本按账号调度，不会互相阻塞。

---

## 部署

### 方式 A：从本地一键部署（推荐）

`deploy.sh` 顶部改好 `SSH_KEY` / `SSH_HOST`，然后：

```bash
./deploy.sh
```

脚本会：上传代码与配置 → 重建 venv → 安装 systemd 单元与 logrotate → 重启服务。
国内直连境外 VPS 不稳时，`PROXY="127.0.0.1:7897"` 会走本地 SOCKS5 代理；不需要就把 `PROXY` 置空。

### 方式 B：服务器上安装

```bash
cd /home/ubuntu/x-monitor
bash setup.sh
```

或手动：

```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
sudo cp x-monitor.service /etc/systemd/system/
sudo install -m 644 logrotate.conf /etc/logrotate.d/x-monitor
sudo systemctl daemon-reload
sudo systemctl enable --now x-monitor
```

### 日志

- `journalctl -u x-monitor`：stdout/stderr（systemd）
- `monitor.log`：脚本自己写一份（**只写一份**，历史上 stdout 也追加到同文件导致行行重复、撑到 1.5GB）
- logrotate：每天或超过 100MB 轮转，保留 3 份压缩，`copytruncate` 不需要重启进程
- 服务停止超时 15s，SIGTERM 后 0.5s 内退出

---

## 告警与容错

| 场景 | 行为 |
|------|------|
| 某账号连续 **3 轮** 拉回 0 条 | 向 Discord 发一条 `🚨 X Monitor 告警`（每轮事件只发一次），恢复后写日志并解除 |
| 时间线最新推文超过 **3 天** | 日志 `⚠️ 时间线陈旧`，用于发现"给了旧数据"的假正常 |
| 401/403（Cookie 失效） | 不退出进程，全局退避 1800s 后重试（避免 systemd 每 10s 重启重发） |
| 401/403（访客令牌） | 重新激活令牌，仍失败则退避 300s |
| 429 | 读 `x-rate-limit-reset`，只暂停当前账号，其他账号照常 |
| Discord 429 | 读 `retry_after` 等待后重试一次 |
| 启动时账号解析失败 | 900s → 1800s → 3600s 指数退避，不退出 |
| 进程崩溃 | systemd `Restart=always` 10s 后重拉 |

> 告警只在**持续失效**时发一次，不会刷屏；恢复后再次失效会重新告警。

---

## 常用命令

```bash
systemctl status x-monitor            # 服务状态
journalctl -u x-monitor -f            # 实时日志（systemd）
tail -f monitor.log                   # 实时日志（文件）
grep -E "🆕|🚨" monitor.log           # 推送 / 告警记录
systemctl restart x-monitor           # 重启（立即生效新配置）
systemctl stop x-monitor              # 停止
journalctl -u x-monitor --since today # 今日日志
sudo logrotate -d /etc/logrotate.d/x-monitor  # 校验轮转配置（dry-run）
./venv/bin/python x_monitor.py        # 前台调试
```

---

## 添加 / 删除监听账号

编辑 `config.json` 的 `usernames`，然后 `systemctl restart x-monitor`。

- **临时停用**：把账号从 `usernames` 移到 `_disabled_usernames`（保留记录，便于以后恢复）
- **清理某账号状态**：从 `state.json` 删掉对应 key，重启后从当前最新推文开始
- 新增账号首次运行不会补推历史（启动时间戳过滤）

---

## 更新 GraphQL Query ID

X 改前端会导致 query ID 过期（表现：404 / 解析 0 条）。

1. 打开 x.com，F12 → Network，搜一个用户名触发 `UserByScreenName`
2. 筛选 `graphql`，复制 URL 里的 ID；同理点进主页拿 `UserTweets` 的 ID
3. 改 `x_monitor.py` 顶部的 `_QUERIES` 常量后重启

当前 ID（2026-12）：

| Endpoint | Query ID |
|----------|----------|
| UserByScreenName | `NimuplG1OB7Fd2btCLdBOw` |
| UserTweets | `QWF3SzpHmykQHsQMixG0cg` |

---

## 故障排查

### 服务起不来

```bash
journalctl -u x-monitor --no-pager -n 30
```

| 现象 | 原因 | 解决 |
|------|------|------|
| `FileNotFoundError: config.json` | 配置缺失 | 复制 `config.example.json` 并填好 |
| `ModuleNotFoundError: httpx` | venv 没装依赖 | `./venv/bin/pip install -r requirements.txt` |
| `HTTP 404` | Query ID 过期 | 更新 `_QUERIES` |
| `❌ 账号解析失败（认证或网络）` | Cookie 失效 / 网络不通 | 重新导出 Cookie，或检查能否访问 x.com |

### 监控"看起来在跑"但没推送

这是最危险的静默失效，按顺序查：

```bash
grep -E "时间线返回 0 条|时间线陈旧|🚨" monitor.log | tail
```

- 有 `🚨 时间线返回 0 条`：该账号对当前认证方式不可见 → 换 Cookie / 换账号
- 有 `⚠️ 时间线陈旧`：拿到的是旧数据（访客令牌常见）→ 换 Cookie
- 什么都没有但确实有新推文：多半是 query ID 或解析结构变了（X 会改 GraphQL 响应嵌套，例如 `TweetWithVisibilityResults`）

### 401/403

- Cookie 模式：Cookie 失效，重新导出（注意 `auth_token` 是 HttpOnly，退出登录即作废）
- 访客令牌：脚本会重新激活；持续失败检查服务器能否访问 `api.x.com`

### 429

脚本会按 `x-rate-limit-reset` 只暂停当前账号。频繁 429 就调大该账号的 `poll_intervals`。

### Discord 推送失败

- Webhook URL 是否有效、频道是否被删
- 服务器能否访问 `discord.com`
- 日志里 `❌ Discord 发送失败 HTTP ...` 会带状态码和响应片段

---

## 维护清单

| 频率 | 操作 |
|------|------|
| 每周 | `systemctl status x-monitor`，确认 `NRestarts=0` |
| 每月 | `grep -E "ERROR|🚨" monitor.log` 查异常与告警 |
| Cookie 失效时 | 重新导出 `auth_token` + `ct0`，更新 `.env` 并重启 |
| X 改版后 | 更新 `_QUERIES` 中的 Query ID |
| 加账号 | 改 `config.json` → 重启 |
