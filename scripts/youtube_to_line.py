#!/usr/bin/env python3
"""每日抓 YouTube 影片並推送到 LINE 群組。

只用標準函式庫，不需要 pip install。

模式（環境變數 MODE）：
  latest  預設。抓指定頻道的最新影片，只有出現新影片才推播。
  search  用關鍵字搜尋最近 24 小時內的新影片（需要 YT_API_KEY）。
  fixed   每天固定推同一支影片連結。

必要環境變數：
  LINE_CHANNEL_ACCESS_TOKEN   LINE Messaging API 的 channel access token
  LINE_TARGET_ID              要推播的對象 ID（群組 ID / 使用者 ID）

依模式而定：
  YT_CHANNEL_ID   頻道 ID（UC 開頭）。latest 模式用。
  YT_VIDEO_URL    任一支該頻道影片的網址；沒給 YT_CHANNEL_ID 時用它推導頻道 ID。
  YT_SEARCH_QUERY search 模式的關鍵字
  YT_API_KEY      search 模式必要
  FIXED_URL       fixed 模式要推的網址

選用：
  STATE_FILE      狀態檔路徑，預設 state/last_sent.json
  MAX_ITEMS       單次最多推幾則，預設 3
  MESSAGE_PREFIX  訊息開頭文字，預設「📺 今日 YouTube 更新」
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (compatible; daily-youtube-line/1.0)"
STATE_FILE = os.environ.get("STATE_FILE", "state/last_sent.json")
MAX_ITEMS = int(os.environ.get("MAX_ITEMS", "3"))
MESSAGE_PREFIX = os.environ.get("MESSAGE_PREFIX", "📺 今日 YouTube 更新")
LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


def log(msg):
    print(msg, flush=True)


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
            # 4xx 除了 429 之外重試也沒用
            if 400 <= e.code < 500 and e.code != 429:
                raise last
        except Exception as e:  # 連線層級錯誤
            last = e
        if attempt < retries - 1:
            time.sleep(2 ** attempt)
    raise last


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
    """讀頻道 RSS，回傳最新影片清單（新到舊）。不需要 API key、沒有配額限制。"""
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
                "published": entry.findtext("a:published", default="", namespaces=ns),
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return items


def fetch_search(query, api_key, published_after):
    """用 YouTube Data API v3 搜尋關鍵字，回傳影片清單（新到舊）。"""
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
    data = json.loads(http(url))
    items = []
    for it in data.get("items", []):
        vid = it.get("id", {}).get("videoId")
        if not vid:
            continue
        sn = it.get("snippet", {})
        items.append(
            {
                "id": vid,
                "title": sn.get("title", "").strip(),
                "channel": sn.get("channelTitle", "").strip(),
                "published": sn.get("publishedAt", ""),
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


def push_to_line(text, token, target, dry_run):
    if dry_run:
        log("--- DRY RUN，不會真的送出 ---")
        log(text)
        return
    body = json.dumps(
        {"to": target, "messages": [{"type": "text", "text": text}]}
    ).encode("utf-8")
    http(
        LINE_PUSH_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    log(f"已推送到 LINE：{text.splitlines()[-1]}")


def main():
    dry_run = "--dry-run" in sys.argv
    mode = os.environ.get("MODE", "latest").strip().lower()
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
    target = os.environ.get("LINE_TARGET_ID", "").strip()

    if not dry_run and (not token or not target):
        raise SystemExit(
            "缺少 LINE_CHANNEL_ACCESS_TOKEN 或 LINE_TARGET_ID。"
            "先用 --dry-run 測試，或到 GitHub repo 設定 Secrets。"
        )

    state = load_state()
    sent_ids = state.get("sent_ids", [])

    if mode == "fixed":
        fixed_url = os.environ.get("FIXED_URL", "").strip()
        if not fixed_url:
            raise SystemExit("fixed 模式需要設定 FIXED_URL。")
        push_to_line(
            f"{MESSAGE_PREFIX}\n{fixed_url}", token, target, dry_run
        )
        state["last_run_mode"] = mode
        save_state(state)
        return

    if mode == "search":
        api_key = os.environ.get("YT_API_KEY", "").strip()
        query = os.environ.get("YT_SEARCH_QUERY", "").strip()
        if not api_key or not query:
            raise SystemExit("search 模式需要 YT_API_KEY 與 YT_SEARCH_QUERY。")
        published_after = time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 26 * 3600)
        )
        items = fetch_search(query, api_key, published_after)
    elif mode == "latest":
        channel_id = os.environ.get("YT_CHANNEL_ID", "").strip() or state.get("channel_id", "")
        if not channel_id:
            video_url = os.environ.get("YT_VIDEO_URL", "").strip()
            if not video_url:
                raise SystemExit("latest 模式需要 YT_CHANNEL_ID 或 YT_VIDEO_URL。")
            channel_id = resolve_channel_id(video_url)
            log(f"由影片網址推導出頻道 ID：{channel_id}")
        state["channel_id"] = channel_id
        items = fetch_latest_from_rss(channel_id)
    else:
        raise SystemExit(f"未知的 MODE：{mode}（可用：latest / search / fixed）")

    fresh = [i for i in items if i["id"] not in sent_ids][:MAX_ITEMS]
    if not fresh:
        log("沒有新影片，今天不推播。")
        state["last_run_mode"] = mode
        save_state(state)
        return

    # 由舊到新推，讓群組裡的順序符合時間軸
    for item in reversed(fresh):
        push_to_line(format_message(item), token, target, dry_run)
        sent_ids.append(item["id"])

    if not dry_run:
        state["sent_ids"] = sent_ids[-200:]
        state["last_video_id"] = sent_ids[-1]
        state["last_sent_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        state["last_run_mode"] = mode
        save_state(state)


if __name__ == "__main__":
    main()
