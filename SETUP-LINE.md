# 每天自動把 YouTube 影片推到 LINE 群組

排程跑在 GitHub Actions 上（不是跑在某台電腦或某個對話 session），
所以只要 repo 還在，每天就會自己執行。

## 一、建立 LINE Bot 並取得兩把鑰匙

LINE Notify 已於 2025/3/31 停止服務，現在要推播到群組只能用 **Messaging API**。

1. 到 https://developers.line.biz/console/ 用 LINE 帳號登入。
2. 建立一個 Provider，再建立一個 **Messaging API** channel。
3. 在 channel 的 **Messaging API** 頁籤：
   - 按 Issue 產生 **Channel access token (long-lived)** → 這是 `LINE_CHANNEL_ACCESS_TOKEN`
   - 關掉 Auto-reply messages / Greeting messages（不然機器人會亂回話）
4. 用手機掃該頁的 QR code 把這個 Bot **加進你的 LINE 群組**。

## 二、取得群組 ID（`LINE_TARGET_ID`）

群組 ID 只會出現在 webhook 事件裡，拿法二選一：

**做法 A — 最快**：在 LINE Developers Console 把 Webhook URL 設成一個
https://webhook.site/ 產生的網址並開啟 Use webhook，然後在群組裡隨便講一句話。
webhook.site 上會收到 JSON，裡面 `source.groupId` 的 `C` 開頭字串就是群組 ID。

**做法 B**：自己架一個能收 webhook 的服務把 `groupId` 印出來。

拿到之後記得把 webhook 關掉或改回去。

## 三、設定 GitHub Secrets 與 Variables

repo → Settings → Secrets and variables → Actions

**Secrets（機密，不會外洩到 log）**
| 名稱 | 值 |
|---|---|
| `LINE_CHANNEL_ACCESS_TOKEN` | 第一步拿到的 token |
| `LINE_TARGET_ID` | 第二步拿到的群組 ID（C 開頭） |
| `YT_API_KEY` | 只有 `search` 模式需要 |

**Variables（一般設定）**
| 名稱 | 說明 |
|---|---|
| `MODE` | `latest`（預設）/ `search` / `fixed` |
| `YT_CHANNEL_ID` | `latest` 模式的頻道 ID，UC 開頭 |
| `YT_VIDEO_URL` | 沒填 `YT_CHANNEL_ID` 時，用這支影片的網址自動推導頻道 |
| `YT_SEARCH_QUERY` | `search` 模式的關鍵字 |
| `FIXED_URL` | `fixed` 模式每天要推的固定網址 |
| `MESSAGE_PREFIX` | 訊息開頭文字，預設「📺 今日 YouTube 更新」 |

最省事的設法：只設 `YT_VIDEO_URL = https://youtu.be/_dhpQVYcQrc`，
其他留空，程式會自己找出頻道並改抓該頻道的最新片。

## 四、三種模式

- **`latest`（預設，推薦）**：讀該頻道的 RSS，**只有出頻道有新片才推**，
  沒新片就安靜跳過。不吃 YouTube API 配額、不需要 API key。
- **`search`**：用關鍵字找最近 26 小時內的新影片。需要 YouTube Data API key
  （Google Cloud Console 開啟 YouTube Data API v3 即可，免費額度足夠每天跑）。
- **`fixed`**：每天把同一個連結貼進群組。

## 五、測試

repo → Actions → 「每日 YouTube 推播到 LINE」→ Run workflow，
把 **dry run** 勾起來先跑一次：只會在 log 印出訊息內容、不會真的送到群組。
確認內容沒問題再取消勾選跑一次真的推播。

本機測試：

```bash
MODE=fixed FIXED_URL="https://youtu.be/_dhpQVYcQrc" \
  python3 scripts/youtube_to_line.py --dry-run
```

## 六、排程時間

預設每天台北時間早上 **09:07**（workflow 裡的 `cron: "7 1 * * *"` 是 UTC）。
要改時間就改那一行，記得 **台北時間 − 8 小時 = UTC**。

GitHub 排程在尖峰時段可能延遲幾分鐘到十幾分鐘，屬正常現象。

## 七、去重機制

已推播過的影片 ID 記在 `state/last_sent.json`，workflow 跑完會自動 commit 回來，
所以同一支影片不會被重複推播。要重推就把該檔案裡的 ID 清掉。
