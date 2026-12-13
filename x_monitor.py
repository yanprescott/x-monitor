#!/usr/bin/env python3
"""
X (Twitter) → Discord 实时转发监控 v2.1
========================================
使用时间戳判定：仅推送脚本启动后发布的新推文。
认证：Cookie（推荐）或访客令牌。
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import signal
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Optional

import httpx

# ── 路径 ──────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
STATE_PATH = BASE_DIR / "state.json"
LOG_PATH = BASE_DIR / "monitor.log"

# ── 日志 ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("x-monitor")

# ── 优雅退出 ──────────────────────────────────────────────────────────────
_running = True


def _shutdown(signum: int, frame: Any) -> None:
    global _running
    log.info("收到信号 %s，正在退出...", signum)
    _running = False


signal.signal(signal.SIGINT, _shutdown)
signal.signal(signal.SIGTERM, _shutdown)


def _sleep(seconds: float) -> bool:
    """可被 SIGTERM 立刻打断的 sleep（按 0.5s 切片检查退出标志）。"""
    deadline = time.monotonic() + max(0.0, seconds)
    while _running:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return True
        time.sleep(min(0.5, remaining))
    return False

# ── 配置 ──────────────────────────────────────────────────────────────────


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        log.fatal("配置文件不存在: %s", CONFIG_PATH)
        sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    if not cfg.get("usernames"):
        log.fatal("config.json 缺少 usernames")
        sys.exit(1)
    return cfg


def load_env() -> dict[str, str]:
    """从 .env 文件加载敏感配置，优先级高于 config.json。
    也支持直接通过环境变量设置（systemd EnvironmentFile）。"""
    env_path = BASE_DIR / ".env"
    env: dict[str, str] = {}
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, _, val = line.partition("=")
                    env[key.strip()] = val.strip()
    # 环境变量覆盖 .env 文件（systemd 方式）
    for k in ("DISCORD_WEBHOOK", "DISCORD_USER_ID", "X_AUTH_COOKIE"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def get_sensitive(cfg: dict[str, Any], env: dict[str, str], key: str, env_key: str) -> str:
    """优先从 env 读取，fallback 到 config.json（向后兼容旧配置）。"""
    if env.get(env_key):
        return env[env_key]
    val = cfg.get(key, "")
    return val if val else ""


# ── 状态文件（仅用于避免重复推送）─────────────────────────────────────────


def load_state() -> dict[str, Any]:
    if STATE_PATH.exists():
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    return {}


def save_state(state: dict[str, Any]) -> None:
    with open(STATE_PATH, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)


# ── 时间解析 ──────────────────────────────────────────────────────────────


def parse_tweet_time(created_at: str) -> Optional[datetime]:
    """解析 X 推文的 created_at 为 UTC datetime。"""
    if not created_at:
        return None
    try:
        return parsedate_to_datetime(created_at)
    except Exception:
        return None


# ── X API 常量 ────────────────────────────────────────────────────────────

_PUBLIC_BEARER = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

_QUERIES = {
    "UserByScreenName": "NimuplG1OB7Fd2btCLdBOw",
    "UserTweets": "QWF3SzpHmykQHsQMixG0cg",
}

_FEATURES = {
    "rweb_tipjar_consumption_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "premium_content_api_read_enabled": False,
    "communities_web_enable_tweet_community_results_fetch": True,
    "c9s_tweet_anatomy_moderator_badge_enabled": True,
    "responsive_web_grok_analyze_button_fetch_trends_enabled": False,
    "responsive_web_grok_analyze_post_followups_enabled": True,
    "responsive_web_jetfuel_frame": False,
    "responsive_web_grok_share_attachment_enabled": True,
    "articles_preview_enabled": True,
    "responsive_web_edit_tweet_api_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "view_counts_everywhere_api_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "responsive_web_twitter_article_tweet_consumption_enabled": True,
    "tweet_awards_web_tipping_enabled": False,
    "responsive_web_grok_analysis_button_from_backend": True,
    "creator_subscriptions_quote_tweet_preview_enabled": False,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "rweb_video_timestamps_enabled": True,
    "longform_notetweets_rich_text_read_enabled": True,
    "longform_notetweets_inline_media_enabled": True,
    "responsive_web_grok_image_annotation_enabled": False,
    "responsive_web_grok_analyze_pdf_uploads_enabled": True,
    "responsive_web_enhance_cards_enabled": False,
}


# ── 限速追踪 ──────────────────────────────────────────────────────────────


class RateLimitTracker:
    def __init__(self, max_requests: int = 180, window_seconds: int = 900) -> None:
        self.max_requests = max_requests
        self.window = window_seconds
        self._timestamps: list[float] = []

    def wait_if_needed(self) -> None:
        now = time.monotonic()
        cutoff = now - self.window
        self._timestamps = [t for t in self._timestamps if t > cutoff]
        if len(self._timestamps) >= self.max_requests:
            oldest = self._timestamps[0]
            wait = oldest + self.window - now + 1.5
            if wait > 0:
                log.info("⏳ 主动限速 (已 %d/%d 次)，等待 %.1fs...",
                         len(self._timestamps), self.max_requests, wait)
                _sleep(wait)
                return self.wait_if_needed()
        self._timestamps.append(time.monotonic())


class XRateLimitError(Exception):
    """X API 限速异常 — 调用方应跳过该用户，等待冷却。"""
    def __init__(self, wait_seconds: float, user_name: str = ""):
        super().__init__(f"X 429 rate limit, wait {wait_seconds:.0f}s")
        self.wait_seconds = wait_seconds
        self.user_name = user_name


class XAuthError(Exception):
    """X 认证失效（401/403）— 不退出进程，按 wait_seconds 退避后重试。

    历史上这里直接 sys.exit(1)，配合 Restart=always 会变成每 10 秒
    重启并重发请求的风暴，反而延长封禁。
    """
    def __init__(self, wait_seconds: float = 900):
        super().__init__(f"X auth failed, backoff {wait_seconds:.0f}s")
        self.wait_seconds = wait_seconds


# ── X 客户端 ─────────────────────────────────────────────────────────────


class XClient:
    def __init__(self, auth_cookie: str = "") -> None:
        self._use_cookie = bool(auth_cookie)
        self.rate_limiter = RateLimitTracker(
            max_requests=800 if self._use_cookie else 180,
            window_seconds=900,
        )
        self.client = httpx.Client(
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                ),
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip, deflate, br",
                "Referer": "https://x.com/",
                "Origin": "https://x.com",
                "Sec-Fetch-Dest": "empty",
                "Sec-Fetch-Mode": "cors",
                "Sec-Fetch-Site": "same-site",
            },
            timeout=httpx.Timeout(20.0),
            follow_redirects=True,
        )
        self.guest_token: str = ""
        self._auth_cookie = auth_cookie
        # 最近一次 get_tweets() 的统计，供主循环判定时间线是否可见
        self.last_stats: dict[str, int] = {"entries": 0, "tweets": 0}

        if self._use_cookie:
            self._setup_cookie()
        else:
            self._activate_guest()

    def _setup_cookie(self) -> None:
        log.info("🔐 使用 Cookie 认证...")
        self.client.headers["Cookie"] = self._auth_cookie
        m = re.search(r"ct0=([0-9a-f]+)", self._auth_cookie)
        if m:
            self.client.headers["X-Csrf-Token"] = m.group(1)
        log.info("✅ Cookie 认证已配置")

    def _activate_guest(self) -> None:
        log.info("正在激活 X 访客令牌...")
        try:
            resp = self.client.post(
                "https://api.x.com/1.1/guest/activate.json",
                headers={"Authorization": f"Bearer {_PUBLIC_BEARER}"},
            )
            resp.raise_for_status()
            self.guest_token = resp.json()["guest_token"]
            log.info("✅ 访客令牌已激活: %s...", self.guest_token[:16])
        except Exception as e:
            log.error("❌ 访客令牌激活失败: %s", e)
            raise XAuthError(300) from e

    def _auth_headers(self) -> dict[str, str]:
        if self._use_cookie:
            return {"Authorization": f"Bearer {_PUBLIC_BEARER}"}
        return {
            "Authorization": f"Bearer {_PUBLIC_BEARER}",
            "X-Guest-Token": self.guest_token,
        }

    def _graphql(self, query_name: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.rate_limiter.wait_if_needed()
        query_id = _QUERIES[query_name]
        url = f"https://x.com/i/api/graphql/{query_id}/{query_name}"
        params: dict[str, Any] = {"variables": json.dumps(variables, separators=(",", ":"))}
        if query_name != "UserByScreenName":
            params["features"] = json.dumps(_FEATURES, separators=(",", ":"))
        resp = self.client.get(url, headers=self._auth_headers(), params=params)

        if resp.status_code in (401, 403):
            if self._use_cookie:
                # 不退出：交给主循环退避重试，避免 systemd 10s 重启风暴
                raise XAuthError(1800)
            log.warning("⚠️  访客令牌失效 (HTTP %d)，重新激活...", resp.status_code)
            self._activate_guest()
            resp = self.client.get(url, headers=self._auth_headers(), params=params)
            if resp.status_code in (401, 403):
                raise XAuthError(300)

        if resp.status_code == 429:
            wait = int(resp.headers.get("x-rate-limit-reset", 900))
            wait = max(30, wait - int(time.time())) + random.randint(0, 10)
            log.warning("⚠️  X 限速 (429)，跳过并等待 %d 秒...", wait)
            raise XRateLimitError(wait)

        resp.raise_for_status()
        return resp.json()

    def resolve_usernames(self, usernames: list[str]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for name in usernames:
            clean = name.lower().strip("@ ")
            try:
                data = self._graphql("UserByScreenName",
                    {"screen_name": clean, "withSafetyModeUserFields": True})
                ur = data.get("data", {}).get("user", {}).get("result", {})
                if not ur:
                    log.warning("⚠️  未找到账号 @%s", clean)
                    continue
                legacy = ur.get("legacy", {})
                result[clean] = {
                    "id": ur["rest_id"],
                    "name": legacy.get("name", clean),
                    "username": legacy.get("screen_name", clean),
                    "avatar": legacy.get("profile_image_url_https", "").replace("_normal.", "_200x200."),
                }
                log.info("  解析 @%s → id=%s", clean, result[clean]["id"])
            except XAuthError:
                raise
            except Exception as e:
                log.error("❌ 解析 @%s 失败: %s", clean, e)
            _sleep(0.5)
        return result

    def get_tweets(self, user_id: str, count: int = 10) -> list[dict[str, Any]]:
        data = self._graphql("UserTweets", {
            "userId": user_id, "count": count,
            "includePromotedContent": False,
            "withQuickPromoteEligibilityTweetFields": False,
            "withVoice": False, "withV2Timeline": True,
        })
        ud = data.get("data", {}).get("user", {}).get("result", {})
        if not ud:
            return []
        instructions = ud.get("timeline_v2", {}).get("timeline", {}).get("instructions", [])
        entries: list[dict[str, Any]] = []
        for instr in instructions:
            if instr.get("type") == "TimelineAddEntries":
                entries = instr.get("entries", [])
                break

        tweets: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in entries:
            c = entry.get("content", {})
            if c.get("entryType") != "TimelineTimelineItem":
                continue
            ic = c.get("itemContent", {})
            if ic.get("itemType") != "TimelineTweet":
                continue
            tr = ic.get("tweet_results", {}).get("result", {})
            if not tr:
                continue
            # 兼容两种结构：{"tweet": {"result": {...}}} 与 {"tweet": {...}}
            # （TweetWithVisibilityResults 里 tweet 节点可能没有 result 这一层）
            depth = 0
            while isinstance(tr, dict) and "tweet" in tr and "rest_id" not in tr and depth < 3:
                inner = tr.get("tweet") or {}
                tr = inner.get("result", inner) if isinstance(inner, dict) else {}
                depth += 1
            if not isinstance(tr, dict) or not tr.get("rest_id"):
                continue

            rid = tr.get("rest_id", "")
            if not rid or rid in seen:
                continue
            legacy = tr.get("legacy", {})
            core = tr.get("core", {})

            text = legacy.get("full_text", "")
            nt = tr.get("note_tweet", {})
            if nt:
                ntr = nt.get("note_tweet_results", {}).get("result", {}).get("text", "")
                if ntr:
                    text = ntr
            if not text:
                has_media = bool(legacy.get("entities", {}).get("media"))
                if not has_media:
                    continue
                text = "（图片/视频推文）"

            img = None
            for m in legacy.get("entities", {}).get("media", []):
                if m.get("type") == "photo":
                    img = m.get("media_url_https", "")
                    if img:
                        img += "?name=large"
                    break

            avatar = ""
            ul = core.get("user_results", {}).get("result", {}).get("legacy", {})
            if ul:
                avatar = ul.get("profile_image_url_https", "").replace("_normal.", "_200x200.")

            seen.add(rid)
            tweets.append({
                "id": rid, "text": text,
                "created_at": legacy.get("created_at", ""),
                "image_url": img, "avatar": avatar,
                "lang": legacy.get("lang", ""),
            })

        tweets.sort(key=lambda t: int(t["id"]), reverse=True)
        self.last_stats = {"entries": len(entries), "tweets": len(tweets)}
        if not entries:
            log.warning("🚨 时间线条目为 0（X 未返回任何 timeline entries）")
        return tweets


# ── Discord ──────────────────────────────────────────────────────────────


class DiscordNotifier:
    def __init__(self, webhook_url: str, mention_user_id: str = "") -> None:
        self.webhook_url = webhook_url
        self.mention_user_id = mention_user_id
        self.client = httpx.Client(headers={"User-Agent": "X-Monitor/2.1"}, timeout=httpx.Timeout(15.0))

    def send(self, tweet_data: dict[str, Any], user_info: dict[str, Any]) -> bool:
        tid = tweet_data["id"]
        text = tweet_data["text"]
        username = user_info["username"]
        author = user_info.get("name", username)
        avatar = tweet_data.get("avatar") or user_info.get("avatar", "")
        img = tweet_data.get("image_url")

        embed: dict[str, Any] = {
            "title": f"@{username} 发推了",
            "url": f"https://x.com/{username}/status/{tid}",
            "description": text[:4096],
            "color": 0x1DA1F2,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": f"🐦 {author}  ·  X Monitor"},
        }
        if img:
            embed["image"] = {"url": img}

        try:
            content = f"<@{self.mention_user_id}>" if self.mention_user_id else None
            resp = self.client.post(self.webhook_url, json={"content": content, "embeds": [embed]})
            if resp.status_code in (200, 204):
                preview = text[:60].replace("\n", " ")
                log.info("✅ 已推送 @%s: %s", username, preview)
                return True
            elif resp.status_code == 429:
                retry = resp.json().get("retry_after", 3)
                log.warning("⚠️  Discord 限速，等待 %.1fs", retry)
                _sleep(retry)
                resp = self.client.post(self.webhook_url, json={"content": content, "embeds": [embed]})
                if resp.status_code in (200, 204):
                    log.info("✅ 重试成功 @%s", username)
                    return True
            log.error("❌ Discord HTTP %d: %s", resp.status_code, resp.text[:200])
            return False
        except httpx.RequestError as e:
            log.error("❌ Discord 网络错误: %s", e)
            return False

    def send_alert(self, text: str) -> bool:
        """给运维用的系统告警（监控本身失效时用），一次只发一条。"""
        try:
            resp = self.client.post(
                self.webhook_url,
                json={"content": f"🚨 **X Monitor 告警**\n{text}"},
            )
            if resp.status_code in (200, 204):
                log.warning("🚨 已发送告警: %s", text[:100])
                return True
            log.error("❌ 告警发送失败 HTTP %d: %s", resp.status_code, resp.text[:120])
            return False
        except httpx.RequestError as e:
            log.error("❌ 告警网络错误: %s", e)
            return False


# ── 主循环 ──────────────────────────────────────────────────────────────


def main() -> None:
    cfg = load_config()
    env = load_env()
    auth_cookie = get_sensitive(cfg, env, "x_auth_cookie", "X_AUTH_COOKIE")
    webhook_url = get_sensitive(cfg, env, "discord_webhook", "DISCORD_WEBHOOK")
    mention_id = get_sensitive(cfg, env, "discord_user_id", "DISCORD_USER_ID")
    start_time = datetime.now(timezone.utc)

    if not webhook_url:
        log.fatal("缺少 discord_webhook（请在 .env 中设置 DISCORD_WEBHOOK）")
        sys.exit(1)

    log.info("══════════════════════════════════════")
    log.info("  X → Discord Monitor v2.1")
    log.info("  认证: %s", "Cookie 登录态" if auth_cookie else "访客令牌")
    log.info("  启动: %s", start_time.strftime("%Y-%m-%d %H:%M:%S UTC"))
    log.info("  仅推送此时间之后的推文")
    log.info("══════════════════════════════════════")

    # ── 解析 per-user 轮询间隔 ──────────────────────────────────────────
    poll_intervals_cfg: dict[str, int] = cfg.get("poll_intervals", {})
    default_interval = poll_intervals_cfg.get(
        "_default", cfg.get("poll_interval_seconds", 30)
    )
    # 记录每个用户的实际轮询间隔（秒）
    user_intervals: dict[str, int] = {}
    usernames = [n.lower().strip("@ ") for n in cfg["usernames"]]
    notifier = DiscordNotifier(webhook_url, mention_id)

    log.info("初始化 X 客户端...")
    x = XClient(auth_cookie=auth_cookie)

    # 认证失败不退出进程（Restart=always 会每 10s 拉起重发请求），改为指数退避重试
    backoff = 900
    users: dict[str, dict[str, Any]] = {}
    while _running:
        try:
            users = x.resolve_usernames(usernames)
        except XAuthError as e:
            users = {}
            backoff = max(900.0, e.wait_seconds)
        if users:
            break
        log.error("❌ 账号解析失败（认证或网络），%d 秒后重试", backoff)
        _sleep(backoff)
        backoff = min(3600, backoff * 2)
    if not users:
        log.info("Monitor 已退出。")
        return

    # state.json 仅用于记录已推送的推文 ID，防止重复
    state = load_state()
    for name, info in users.items():
        state.setdefault(name, {})
        state[name]["user_id"] = info["id"]
        state[name].setdefault("last_tweet_id", None)
        interval = poll_intervals_cfg.get(name, default_interval)
        user_intervals[name] = interval
        log.info("  @%s — 轮询间隔 %ds", name, interval)
    save_state(state)

    # 每个用户的下次轮询时间戳（monotonic），0 = 立即执行
    next_poll: dict[str, float] = {name: 0.0 for name in users}
    # 时间线可见性监控：连续拉不到推文时告警一次，恢复后自动解除
    empty_streak: dict[str, int] = {name: 0 for name in users}
    alerted: dict[str, bool] = {name: False for name in users}

    log.info("开始监听...")

    cycle = 0
    while _running:
        now = time.monotonic()

        # 找出本轮应轮询的用户
        due = [name for name in users if now >= next_poll.get(name, 0)]
        if not due:
            # 没有用户到期，睡到最近一个到期时间
            next_wake = min(next_poll.values()) if next_poll else now + 60
            _sleep(max(0.5, next_wake - time.monotonic()))
            continue

        cycle += 1
        cycle_start = time.monotonic()
        new_total = 0

        for name in due:
            if not _running:
                break
            info = users[name]
            interval = user_intervals[name]
            try:
                tweets = x.get_tweets(info["id"], count=10)
            except XRateLimitError as e:
                log.warning("⏸️  @%s 被限速，跳过本轮，%ds 后重试", name, e.wait_seconds)
                next_poll[name] = time.monotonic() + e.wait_seconds
                continue
            except XAuthError as e:
                # 认证失效：全局暂停，退避后整体重试，不要逐用户硬刷
                log.error("❌ X 认证失效，全部账号退避 %d 秒", e.wait_seconds)
                paused_until = time.monotonic() + e.wait_seconds
                for n in users:
                    next_poll[n] = paused_until
                break
            except Exception as e:
                log.error("❌ @%s 拉取失败: %s", name, e)
                next_poll[name] = time.monotonic() + interval
                continue

            # 时间线可见性监控：连续 0 条 → Discord 告警一次；恢复后解除
            if not tweets:
                empty_streak[name] += 1
                log.warning(
                    "🚨 @%s 时间线返回 0 条（entries=%d），连续 %d 次",
                    name, x.last_stats.get("entries", 0), empty_streak[name],
                )
                if empty_streak[name] >= 3 and not alerted[name]:
                    notifier.send_alert(
                        f"@{name} 连续 {empty_streak[name]} 次拉不到任何推文"
                        f"（entries={x.last_stats.get('entries', 0)}）。"
                        "该账号可能对当前认证方式不可见，或时间线解析已失效。"
                    )
                    alerted[name] = True
            else:
                if alerted[name]:
                    log.info("✅ @%s 时间线恢复正常", name)
                    alerted[name] = False
                empty_streak[name] = 0
                newest = max(
                    (parse_tweet_time(t.get("created_at", "")) for t in tweets
                     if parse_tweet_time(t.get("created_at", ""))),
                    default=None,
                )
                if newest and (datetime.now(timezone.utc) - newest).days >= 3:
                    log.warning("⚠️ @%s 时间线陈旧：最新推文 %s", name, newest.isoformat())

            last_pushed = state[name].get("last_tweet_id")

            for tweet in tweets:
                tid = tweet["id"]

                # 跳过已推送的（ID 降序，<= last_pushed 都推送过）
                if last_pushed and int(tid) <= int(last_pushed):
                    break

                # ★ 时间戳判定：只推启动时间之后的
                t = parse_tweet_time(tweet.get("created_at", ""))
                if t is None or t <= start_time:
                    continue  # 跳过旧的/置顶推文，继续检查后面的

                preview = tweet["text"][:60].replace("\n", " ")
                log.info("🆕 @%s: %s (发布于 %s)", name, preview, tweet.get("created_at"))

                if notifier.send(tweet, info):
                    new_total += 1
                else:
                    log.warning("  ⚠️  Discord 推送失败 @%s", name)

                state[name]["last_tweet_id"] = tid
                last_pushed = tid
                save_state(state)

            next_poll[name] = time.monotonic() + interval

        elapsed = time.monotonic() - cycle_start
        log.info("第 %d 轮 · 检查 %d 用户 · 耗时 %.1fs · 新推文 %d 条",
                 cycle, len(due), elapsed, new_total)

    log.info("Monitor 已退出。")


if __name__ == "__main__":
    main()
