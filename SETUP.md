# 每天自動通知 YouTube 頻道新片

排程跑在 **GitHub Actions** 上，不是跑在某台電腦或某個對話視窗裡，
所以只要這個 repo 還在，每天就會自己執行。

預設行為：每天台北時間早上 09:07 檢查指定頻道有沒有出新片，
**有新片才通知，沒有就安靜跳過**。

---

## 一、選一個通知管道，只要設一組就好

腳本會自動偵測你填了哪些 secret，填幾組就送幾組。由簡到繁：

### Discord（最快，約 30 秒）

1. 在你的 Discord 伺服器，對想收通知的頻道按「編輯頻道」→「整合」→「建立 Webhook」
2. 按「複製 Webhook 網址」
3. 把它存成 secret `DISCORD_WEBHOOK_URL`

沒有伺服器的話，Discord 左側「＋」可以免費開一個私人伺服器，再邀家人朋友進來。

### Telegram

1. 在 Telegram 找 `@BotFather`，送 `/newbot`，照著取名，拿到 token
2. 把這個 bot 加進你的群組，在群組裡隨便講一句話
3. 瀏覽器開 `https://api.telegram.org/bot<你的token>/getUpdates`，
   找到 `"chat":{"id":-100xxxxxxx}`，那個負數就是群組 ID
4. 存成 secret `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID`

### Slack

在 Slack App 設定裡建立 Incoming Webhook，把網址存成 `SLACK_WEBHOOK_URL`。

### Email

存這幾個 secret：`SMTP_HOST`、`SMTP_USER`、`SMTP_PASS`、`EMAIL_TO`
（`SMTP_PORT` 選填，預設 587）。

用 Gmail 寄的話：`SMTP_HOST=smtp.gmail.com`，`SMTP_USER` 是你的 Gmail 地址，
`SMTP_PASS` **不是**你的登入密碼，而是要先開啟兩步驟驗證後，
到 Google 帳戶 →「應用程式密碼」產生的那組 16 碼。

### LINE

LINE Notify 已於 2025/3/31 停止服務，要推到群組只能自己申請 Messaging API bot，
是這幾個管道裡最麻煩的一個：

1. https://developers.line.biz/console/ 建立 Provider → 建 **Messaging API** channel
2. 在 Messaging API 頁籤按 Issue 產生 **Channel access token (long-lived)**，
   並關掉 Auto-reply / Greeting messages
3. 掃該頁 QR code 把 bot 加進你的群組
4. 群組 ID 只會出現在 webhook 事件裡：把 Webhook URL 暫時設成一個
   https://webhook.site/ 產生的網址並開啟 Use webhook，在群組講一句話，
   webhook.site 上收到的 JSON 裡 `source.groupId`（C 開頭）就是群組 ID
5. 存成 secret `LINE_CHANNEL_ACCESS_TOKEN` 與 `LINE_TARGET_ID`

---

## 二、把 secret 填進 GitHub

repo →**Settings** → **Secrets and variables** → **Actions** → **New repository secret**

只填你選的那個管道需要的欄位，其他不用管。

## 三、跑跑看

repo → **Actions** → 左邊點「每日 YouTube 新片通知」→ **Run workflow**。

第一次先把 **dry run** 勾起來：只會在 log 印出訊息長什麼樣，不會真的送出。
確認沒問題後再取消勾選跑一次真的通知。

首次真的執行時只會推「最新一支」，不會把整個頻道的舊片一次洗版給你。

## 四、要換頻道或換模式

repo → Settings → Secrets and variables → Actions → **Variables** 頁籤：

| Variable | 說明 |
|---|---|
| `YT_VIDEO_URL` | 該頻道任一支影片的網址，程式會自己推導出頻道。預設是 `https://youtu.be/_dhpQVYcQrc` |
| `YT_CHANNEL_ID` | 直接指定頻道 ID（UC 開頭）。填了就不看 `YT_VIDEO_URL` |
| `MODE` | `latest`（預設）/ `search` / `fixed` |
| `YT_SEARCH_QUERY` | `search` 模式的關鍵字（另需 secret `YT_API_KEY`） |
| `FIXED_URL` | `fixed` 模式每天固定推的網址 |
| `MESSAGE_PREFIX` | 訊息開頭文字，預設「📺 今日 YouTube 新片」 |
| `MAX_ITEMS` | 單次最多推幾則，預設 3 |

三種模式：

- **`latest`（預設）** — 讀頻道 RSS，只有出新片才通知。不需要 API key、沒有配額限制。
- **`search`** — 用關鍵字找最近 26 小時內的新影片。需要 YouTube Data API key
  （Google Cloud Console 啟用 YouTube Data API v3 即可，免費額度遠遠夠用）。
- **`fixed`** — 每天固定推同一個連結。

## 五、改時間

`.github/workflows/daily-youtube-notify.yml` 裡的 `cron: "7 1 * * *"` 是 **UTC**。

**台北時間 − 8 小時 = UTC**。例如想改成台北時間晚上 8 點 → `0 12 * * *`。

GitHub 的排程在尖峰時段可能延遲幾分鐘到十幾分鐘，屬正常現象。

## 六、去重機制

已通知過的影片 ID 記在 `state/last_sent.json`，workflow 跑完會自動 commit 回來，
所以同一支片不會重複通知。想重推就把該檔案裡對應的 ID 刪掉。

## 七、本機測試

```bash
# 看訊息長怎樣，不會真的送出
MODE=fixed FIXED_URL="https://youtu.be/_dhpQVYcQrc" \
  python3 scripts/youtube_notify.py --dry-run

# 跑離線邏輯測試
python3 tests/test_youtube_notify.py
```
