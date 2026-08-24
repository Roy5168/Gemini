#!/usr/bin/env python3
"""每天抓 YouTube 頻道新片，推播到你設定的任一管道。

只用 Python 標準函式庫，不需要 pip install。

【要送到哪裡】不用選，腳本會自動偵測你填了哪些環境變數，填幾個就送幾個：

  Discord   DISCORD_WEBHOOK_URL                        （最好設，30 秒搞定）
  Telegram  TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
  Slack     SLACK_WEBHOOK_URL
  Email     SMTP_HOST, SMTP_USER, SMTP_PASS, EMAIL_TO（選填 SMTP_PORT，預設 587）
  LINE      LINE_CHANNEL_ACCESS_TOKEN + LINE_TARGET_ID

【要抓什麼】環境變數 MODE：
  latest  預設。抓指定頻道的最新影片，只有真的有新片才推。
  search  用關鍵字搜尋最近 26 小時內的新影片（需要 YT_API_KEY）。
  fixed   每天固定推 FIXED_URL 這個連結。

其他設定見 SETUP.md。
"""

import json
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.message import EmailMessage

UA = "Mozilla/5.0 (compatible; daily-youtube-notify/1.0)"
STATE_FILE = os.environ.get("STATE_FILE", "state/last_sent.json")
MAX_ITEMS = int(os.environ.get("MAX_ITEMS", "3"))
MESSAGE_PREFIX = os.environ.get("MESSAGE_PREFIX", "📺 今日 YouTube 新片")


def log(msg):
    print(msg, flush=True)


def env(name):
    return os.environ.get(name, "").strip()


def http(url, data=None, headers=None, method=None, retries=3):
    """發一個 HTTP request，失敗時指數退避重試。回傳 bytes。"""
    headers = dict(headers or {})
    headers.setdefault("User-Agent", UA)
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:500]
            last = RuntimeError(f"HTTP {e.code} {url}: {body}")
            if 400 <= e.code < 500 and e.code != 429:
                raise last  # 設定錯誤，重試也沒用
        except Exception as e:
            last = e
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    raise last


# --------------------------------------------------------------------------
# 各種推播管道
# --------------------------------------------------------------------------

def send_discord(text):
    http(
        env("DISCORD_WEBHOOK_URL"),
        data=json.dumps({"content": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def send_telegram(text):
    token = env("TELEGRAM_BOT_TOKEN")
    body = urllib.parse.urlencode(
        {"chat_id": env("TELEGRAM_CHAT_ID"), "text": text}
    ).encode("utf-8")
    http(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )


def send_slack(text):
    http(
        env("SLACK_WEBHOOK_URL"),
        data=json.dumps({"text": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )


def send_line(text):
    http(
        "https://api.line.me/v2/bot/message/push",
        data=json.dumps(
            {"to": env("LINE_TARGET_ID"), "messages": [{"type": "text", "text": text}]}
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {env('LINE_CHANNEL_ACCESS_TOKEN')}",
        },
        method="POST",
    )


def send_email(text):
    msg = EmailMessage()
    msg["Subject"] = text.splitlines()[0]
    msg["From"] = env("SMTP_USER")
    msg["To"] = env("EMAIL_TO")
    msg.set_content(text)
    port = int(env("SMTP_PORT") or "587")
    host = env("SMTP_HOST")
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30) as s:
            s.login(env("SMTP_USER"), env("SMTP_PASS"))
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls()
            s.login(env("SMTP_USER"), env("SMTP_PASS"))
            s.send_message(msg)


# 每個管道：(顯示名稱, 需要哪些環境變數都有值, 送出函式)
CHANNELS = [
    ("Discord", ["DISCORD_WEBHOOK_URL"], send_discord),
    ("Telegram", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"], send_telegram),
    ("Slack", ["SLACK_WEBHOOK_URL"], send_slack),
    ("Email", ["SMTP_HOST", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"], send_email),
    ("LINE", ["LINE_CHANNEL_ACCESS_TOKEN", "LINE_TARGET_ID"], send_line),
]


def active_channels():
    return [(name, fn) for name, keys, fn in CHANNELS if all(env(k) for k in keys)]


def broadcast(text, channels, dry_run):
    if dry_run:
        log("--- DRY RUN，不會真的送出 ---")
        log(text)
        log("---")
        return
    for name, fn in channels:
        fn(text)
        log(f"已送出到 {name}：{text.splitlines()[-1]}")


# --------------------------------------------------------------------------
# 抓 YouTube
# --------------------------------------------------------------------------

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE) or ".", exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def video_id_from_url(url):
    m = re.search(r"(?:youtu\.be/|[?&]v=|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def resolve_channel_id(video_url):
    """從一支影片網址推導出頻道 ID，不需要 API key。"""
    vid = video_id_from_url(video_url)
    if not vid:
        raise SystemExit(f"無法從網址解析出影片 ID：{video_url}")
    html = http(f"https://www.youtube.com/watch?v={vid}").decode("utf-8", "replace")
    m = re.search(r'"channelId":"(UC[A-Za-z0-9_-]{22})"', html)
    if not m:
        raise SystemExit("抓得到影片頁但找不到 channelId，請直接設定 YT_CHANNEL_ID。")
    return m.group(1)


def fetch_latest_from_rss(channel_id):
    """讀頻道 RSS 拿最新影片。不需要 API key，也沒有配額限制。"""
    url = "https://www.youtube.com/feeds/videos.xml?" + urllib.parse.urlencode(
        {"channel_id": channel_id}
    )
    root = ET.fromstring(http(url))
    ns = {
        "a": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    items = []
    for entry in root.findall("a:entry", ns):
        vid = entry.findtext("yt:videoId", default="", namespaces=ns)
        if not vid:
            continue
        items.append(
            {
                "id": vid,
                "title": (entry.findtext("a:title", default="", namespaces=ns) or "").strip(),
                "channel": (entry.findtext("a:author/a:name", default="", namespaces=ns) or "").strip(),
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return items


def fetch_search(query, api_key):
    """用 YouTube Data API v3 搜尋最近 26 小時內的新影片。"""
    published_after = time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 26 * 3600)
    )
    url = "https://www.googleapis.com/youtube/v3/search?" + urllib.parse.urlencode(
        {
            "key": api_key,
            "q": query,
            "part": "snippet",
            "type": "video",
            "order": "date",
            "maxResults": str(max(MAX_ITEMS, 5)),
            "publishedAfter": published_after,
        }
    )
    items = []
    for it in json.loads(http(url)).get("items", []):
        vid = it.get("id", {}).get("videoId")
        if not vid:
            continue
        sn = it.get("snippet", {})
        items.append(
            {
                "id": vid,
                "title": sn.get("title", "").strip(),
                "channel": sn.get("channelTitle", "").strip(),
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return items


def format_message(item):
    lines = [MESSAGE_PREFIX]
    if item.get("title"):
        lines.append(item["title"])
    if item.get("channel"):
        lines.append(f"頻道：{item['channel']}")
    lines.append(item["url"])
    return "\n".join(lines)


def main():
    dry_run = "--dry-run" in sys.argv
    mode = (env("MODE") or "latest").lower()

    channels = active_channels()
    if not channels and not dry_run:
        raise SystemExit(
            "沒有設定任何推播管道。請至少填一組金鑰（最簡單：DISCORD_WEBHOOK_URL），"
            "詳見 SETUP.md。想先看訊息長怎樣可以加 --dry-run。"
        )
    log(f"啟用的管道：{', '.join(n for n, _ in channels) or '（無，dry run）'}")

    state = load_state()
    sent_ids = state.get("sent_ids", [])

    if mode == "fixed":
        fixed_url = env("FIXED_URL")
        if not fixed_url:
            raise SystemExit("fixed 模式需要設定 FIXED_URL。")
        broadcast(f"{MESSAGE_PREFIX}\n{fixed_url}", channels, dry_run)
        state["last_run_mode"] = mode
        save_state(state)
        return

    if mode == "search":
        api_key, query = env("YT_API_KEY"), env("YT_SEARCH_QUERY")
        if not api_key or not query:
            raise SystemExit("search 模式需要 YT_API_KEY 與 YT_SEARCH_QUERY。")
        items = fetch_search(query, api_key)
    elif mode == "latest":
        channel_id = env("YT_CHANNEL_ID") or state.get("channel_id", "")
        if not channel_id:
            video_url = env("YT_VIDEO_URL")
            if not video_url:
                raise SystemExit("latest 模式需要 YT_CHANNEL_ID 或 YT_VIDEO_URL。")
            channel_id = resolve_channel_id(video_url)
            log(f"由影片網址推導出頻道 ID：{channel_id}")
        state["channel_id"] = channel_id
        items = fetch_latest_from_rss(channel_id)
    else:
        raise SystemExit(f"未知的 MODE：{mode}（可用：latest / search / fixed）")

    if items and not sent_ids:
        # 首次執行：feed 裡整批舊片都算「沒推過」。只推最新一支免得洗版，
        # 其餘直接記成已看過，否則隔天會被當成新片補推。
        fresh = items[:1]
        sent_ids.extend(i["id"] for i in items[1:])
        log("首次執行，只推最新一支，其餘舊片標記為已看過。")
    else:
        fresh = [i for i in items if i["id"] not in sent_ids][:MAX_ITEMS]

    if not fresh:
        log("沒有新影片，今天不推播。")
        state["last_run_mode"] = mode
        save_state(state)
        return

    # 由舊到新送，讓收到的順序符合時間軸
    for item in reversed(fresh):
        broadcast(format_message(item), channels, dry_run)
        sent_ids.append(item["id"])

    if not dry_run:
        state["sent_ids"] = sent_ids[-200:]
        state["last_video_id"] = sent_ids[-1]
        state["last_sent_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        state["last_run_mode"] = mode
        save_state(state)


if __name__ == "__main__":
    main()
