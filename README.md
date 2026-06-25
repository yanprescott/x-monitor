# X (Twitter) → Discord 实时转发监控

零成本方案，使用 X 内部 GraphQL API + 访客令牌，无需付费 API。

---

## 工作原理

```
┌───────────┐     GraphQL API      ┌──────────────┐    Webhook     ┌───────────┐
│  X/Twitter │ ←── 访客令牌轮询 ── │  x-monitor.py │ ────────────→ │  Discord   │
│   (用户推文) │                     │  (Ubuntu VPS)  │                │  (频道)    │
└───────────┘                      └──────────────┘               └───────────┘
```

1. 通过 X 公开接口激活**访客令牌（guest token）**，完全免费
2. 用访客令牌调用 X 内部 GraphQL API 拉取指定用户的最新推文
3. 轮询对比，发现新推文 → 格式化为 Discord Embed → 推送到 Webhook 频道

---

## 依赖 & 成本

| 组件 | 说明 | 费用 |
|------|------|------|
| X 访客令牌 | 无需注册开发者，公开即可获取 | 免费 |
| Discord Webhook | Discord 内置功能 | 免费 |
| Linux VPS | 腾讯云 Ubuntu 22.04 | VPS 自身费用 |

> ⚠️ 访客 API 频率限制约 200 次/15分钟（每 IP），脚本内置主动限速 + 429 自动等待机制。

---

## 目录结构

```
/home/ubuntu/x-monitor/
├── x_monitor.py        # 主程序
├── config.json         # 配置文件（需自行创建）
├── config.example.json # 配置文件模板
├── requirements.txt    # Python 依赖
├── x-monitor.service   # systemd 服务配置
├── monitor.log         # 运行日志（自动生成）
├── state.json          # 推送状态记录（自动生成，用于重启不重复推送）
└── venv/               # Python 虚拟环境
```

---

## 配置文件 config.json

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `discord_webhook` | string | ✅ | Discord 频道 Webhook URL |
| `usernames` | string[] | ✅ | 要监听的 X 账号名列表（不需要 @ 前缀） |
| `poll_interval_seconds` | int | ✅ | 轮询间隔（秒），建议 45-120 |
| `_comment` | string | ❌ | 备注说明，不影响运行 |

### 配置示例

```json
{
  "discord_webhook": "https://discord.com/api/webhooks/XXXXX/YYYYY",
  "usernames": [
    "cz_binance",
    "ShamsCharania",
    "saylor"
  ],
  "poll_interval_seconds": 60,
  "_comment": "零成本方案 — 使用 X 内部 GraphQL API + 访客令牌，无需付费。"
}
```

### 获取 Discord Webhook URL

1. 打开 Discord → 进入目标频道
2. 点击频道设置 ⚙️ → 整合 → Webhooks → 新 Webhook
3. 复制 Webhook URL（格式：`https://discord.com/api/webhooks/<id>/<token>`）

### 轮询间隔建议

| 账号数量 | 建议间隔 | 说明 |
|----------|----------|------|
| 1~3 | 45~60s | 延迟低，不易触发限速 |
| 4~7 | 60~90s | 平衡延迟和频率 |
| 8~10 | 90~120s | 避免频繁 429 限速 |

> ⚠️ 超过 10 个账号不推荐，每个账号每次轮询消耗 1 次 API 请求（预热 1 次 + 每轮 1 次）。

---

## 部署步骤

### 前提

- 腾讯云 Ubuntu 22.04 服务器
- 安全组放通 22 端口（SSH）
- Python 3.8+

### 1. 上传文件

通过腾讯云控制台"文件管理"上传以下 4 个文件到 `/home/ubuntu/x-monitor/`：

```
x_monitor.py
config.json
requirements.txt
x-monitor.service
```

### 2. 一键安装 & 启动

```bash
cd /home/ubuntu/x-monitor && bash setup.sh
```

脚本自动完成：安装 Python 依赖 → 创建虚拟环境 → 配置 systemd → 启动服务。

### 3. 手动安装（备用）

```bash
cd /home/ubuntu/x-monitor
python3 -m venv venv
./venv/bin/pip install --upgrade pip -q
./venv/bin/pip install -r requirements.txt -q
sudo cp x-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now x-monitor
sudo systemctl status x-monitor --no-pager
```

---

## 常用命令

```bash
# 查看服务状态
systemctl status x-monitor

# 实时日志（systemctl）
journalctl -u x-monitor -f

# 实时日志（文件）
tail -f /home/ubuntu/x-monitor/monitor.log

# 查看推送记录
grep "已推送" /home/ubuntu/x-monitor/monitor.log

# 重启服务
systemctl restart x-monitor

# 停止服务
systemctl stop x-monitor

# 禁用开机自启
systemctl disable x-monitor

# 手动前台运行（调试用）
cd /home/ubuntu/x-monitor && ./venv/bin/python x_monitor.py
```

---

## 添加/删除监听账号

### 添加账号

编辑 `config.json` 的 `usernames` 列表：

```bash
nano /home/ubuntu/x-monitor/config.json
```

添加后重启：

```bash
sudo systemctl restart x-monitor
```

### 删除账号

同上，从 `usernames` 数组中移除即可。重启后该账号不再监听。

### 手动清理某个账号的状态

```bash
# 编辑 state.json，删除对应账号的 key
nano /home/ubuntu/x-monitor/state.json
```

重启后该账号从当前最新推文开始监听，不会刷历史。

---

## 更新 GraphQL Query ID

X 不定期更新前端 JavaScript，导致 GraphQL query ID 过期（表现：API 返回 404）。

### 查找最新 ID

1. 打开浏览器 → [x.com](https://x.com)
2. F12 打开 DevTools → Network 标签
3. 在 X 上搜索一个用户名（触发 API 调用）
4. 筛选 `graphql` → 找到 `UserByScreenName` 请求 → 复制 URL 中的 ID
5. 同理，点击用户主页找到 `UserTweets` 请求

### 更新脚本

编辑 `x_monitor.py` 第 126-131 行：

```python
_QUERIES = {
    "UserByScreenName": "<新的ID>",
    "UserTweets": "<新的ID>",
}
```

**当前 ID（2026-06-03）：**

| Endpoint | Query ID |
|----------|----------|
| UserByScreenName | `NimuplG1OB7Fd2btCLdBOw` |
| UserTweets | `QWF3SzpHmykQHsQMixG0cg` |

---

## 故障排查

### 服务启动失败

```bash
# 查看具体报错
journalctl -u x-monitor --no-pager -n 30
```

常见原因：

| 问题 | 现象 | 解决 |
|------|------|------|
| 文件权限 | root 创建的文件 ubuntu 无法写入 | `sudo chown -R ubuntu:ubuntu /home/ubuntu/x-monitor` |
| config.json 缺失 | FileNotFoundError | 创建 config.json |
| 依赖未安装 | ModuleNotFoundError: httpx | `./venv/bin/pip install -r requirements.txt` |
| Query ID 过期 | HTTP 404 | 更新 `_QUERIES` 中的 ID |
| 网络不通 | ConnectionError | 检查服务器能否访问 api.x.com |

### API 限速（429 Too Many Requests）

脚本会自动等待。如果频繁触发，调大 `poll_interval_seconds`。

### 令牌失效（401/403）

脚本自动重新激活令牌。如持续失败，检查服务器能否访问 `api.x.com`。

### Discord 推送失败

- 检查 Webhook URL 是否有效
- 检查 Discord 频道是否删除
- 检查服务器能否访问 `discord.com`

---

## 重启后自动运行

systemd 已配置 `enabled`（开机自启）和 `Restart=always`（进程崩溃自动重拉）。无需手动干预。

---

## 维护清单

| 频率 | 操作 |
|------|------|
| 每周 | `systemctl status x-monitor` 确认运行 |
| 每月 | `grep "ERROR" /home/ubuntu/x-monitor/monitor.log` 检查异常 |
| X 改版后 | 更新 GraphQL Query ID（见上文） |
| 添加新账号 | 编辑 config.json → 重启服务 |
