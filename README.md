# ✈️ 台灣機票管家 24/7（Flight Concierge）

專為台灣出發旅客設計的 **0 成本 24/7 機票監控、分析、推播與網頁看板系統**，完整涵蓋：
- **五大機票策略**：台北出發來回/開口（歐洲・亞洲）、外站機票（Ex-Hub RT / Open-Jaw / BR・CI・JX 4段中停台北）、相反便宜機票（亞洲雙趟嵌套計算機 & 歐洲出發低價白名單 EUR→TPE）、亞洲便宜機票、24/7 BUG / 商務艙 / 豪經艙雷達。
- **接受陸籍航空並強制標示**：所有陸籍航空（國航 CA、東航 MU、南航 CZ、海航 HU、川航 3U、廈航 MF、吉祥 HO、深航 ZH 等）與中國大陸轉機點（PVG/PEK/PKX/CAN/TFU 等）皆保留比價，並以 **`🇨🇳 陸籍航空` / `🇨🇳 中國轉機`** 醒目標註且提醒台胞證規定；同時**精準排除台灣中華航空（CI / China Airlines）誤判**。
- **艙等全監控**：經濟艙（Economy）、豪華經濟艙（Premium Economy）、商務艙（Business）、頭等艙（BUG 雷達）。
- **出發時間範圍**：自 **2027-03-01 起全範圍**，雙視窗涵蓋 **0–6 個月（Window A：`google_travel_explore` + 精準查詢）** 與 **6–11 個月（Window B：輪巡精準查詢 + 航司官網 airTRFX）**。
- **三管齊下通知與介面**：Discord Webhook 即時推播 + UTF-8 HTML Email 日報 + 24/7 互動網頁看板（GitHub Pages 靜態 SPA + 本地 Streamlit 進階看板）。

---

## ❓ Discord Webhook 到底有沒有 API 限制？

**簡短回答：不是完全無限制，但「免費且無月配額上限」，遠比 LINE 寬鬆非常多！**

| 項目 | Discord Webhook | LINE Messaging API（免費方案） |
|---|---|---|
| 費用 | **完全免費 ($0)** | 免費方案限額，超額付費 |
| 每月總推播上限 | **無月上限** | 僅 **200 則/月**（LINE Notify 已停服） |
| 速率限制 (Rate Limit) | 單一 Webhook 約 **5 次 / 2 秒**、約 **30 次 / 分鐘**（動態回傳於 `X-RateLimit-*` 標頭）；全域 50 次/秒 | 有速率限制 |
| 單則訊息內容上限 | 最多 **10 張 Embed 卡片**、單則所有 Embed 合計 **6,000 字元** | 每則最多 5 個氣泡 |

本系統在 `flight_concierge/notifier_discord.py` 已完整內建：
1. 自動分批打包（每批 ≤ 10 張 Embed 且總字元 ≤ 5,600 安全緩衝）。
2. 主動讀取 `X-RateLimit-Remaining` / `X-RateLimit-Reset-After` 節流。
3. 遇到 HTTP `429 Too Many Requests` 自動依 `retry_after` 退避重試，不漏送任何 BUG 票通知。

---

## 🚀 快速開始（本地執行）

### 1. 設定環境變數
複製 `.env.example` 並將需要的金鑰加入根目錄 `.env`（系統會自動讀取既有 `.env` 內的 `SERPAPI_KEY`，不會覆蓋或修改 `RomeWatch/`）：

```env
SERPAPI_KEY=你的SerpAPI金鑰
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/你的ID/你的TOKEN
DISCORD_BUG_WEBHOOK_URL=（選填：商務艙/BUG 專用頻道 Webhook）
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465
SMTP_USER=你的Gmail@gmail.com
SMTP_PASSWORD=你的16碼Google應用程式密碼
EMAIL_TO=收件人@gmail.com
MIN_DEPART_DATE=2027-03-01
```

### 2. 常用 CLI 指令

```powershell
# 唯讀匯入既存 RomeWatch/history.csv 作為歷史基準（不改動 RomeWatch 任何檔案）
python -m flight_concierge import-romewatch

# 檢視資料庫與 SerpAPI 本月剩餘配額
python -m flight_concierge status

# 預覽今日雙視窗搜尋計畫（0 配額消耗）
python -m flight_concierge plan

# 執行 24/7 BUG / 商務艙 / 豪經艙雷達（0 SerpAPI 配額）
python -m flight_concierge bug-radar

# 執行每日全範圍掃描（SerpAPI 配額控管 + airTRFX + 外站/相反計算 + Discord + Email + 匯出網頁看板）
python -m flight_concierge daily

# 僅重新匯出靜態網頁看板（不呼叫 API）
python -m flight_concierge export-dashboard
```

### 3. 開啟網頁看板（兩種方式）
- **方式 A（免伺服器，直接開）**：直接用瀏覽器雙擊開啟 `docs/index.html`！
- **方式 B（本地進階互動 Streamlit）**：
  ```powershell
  streamlit run flight_concierge/dashboard_app.py
  ```

---

## ☁️ 24/7 免費雲端部署（GitHub Actions + GitHub Pages）

1. 將本專案推送到你的 GitHub Repository（建議設為 Private 或 Public 皆可；GitHub Pages 免費版需 Public Repo，或使用 GitHub Pro）。
2. 前往 GitHub Repo → **Settings → Secrets and variables → Actions → New repository secret**，新增：
   - `SERPAPI_KEY`（250 次/月免費額度，系統自動控管每日 ≤ 8 次）
   - `DISCORD_WEBHOOK_URL`（必填，接收每日日報與 BUG 通知）
   - `DISCORD_BUG_WEBHOOK_URL`（選填，商務艙/BUG 專用獨立頻道）
   - `SMTP_USER`、`SMTP_PASSWORD`（Gmail 16 碼應用程式密碼）、`EMAIL_TO`
   - `DASHBOARD_PUBLIC_URL`（你的 GitHub Pages 網址，例如 `https://<你的帳號>.github.io/<repo名稱>/`）
3. 前往 **Settings → Pages**：
   - **推薦（免額外 PAT）**：將 **Source** 設為 **`GitHub Actions`**。每 5 分鐘 BUG 雷達、每日掃描與手動更新 `docs/` 後，工作流會直接使用內建 `GITHUB_TOKEN` 透過 `actions/deploy-pages` 自動發佈最新網頁看板。
   - **替代方案（Deploy from a branch `/docs`）**：因 GitHub 安全機制預設不會為 `GITHUB_TOKEN` 推送觸發 Branch Pages 建置，若選擇 Branch `main` + Folder `/docs`，請另新增具 `Contents: Read & Write` 權限的 Secret `GH_PAT`。
4. 確認 **Actions** 頁籤啟用以下兩個排程：
   - `24/7 BUG & Business/PE Radar (Every 5m)`：每 5 分鐘巡檢 FlyerTalk 372 & 740 / Secret Flying / Travel-Dealz / PTT（**0 SerpAPI 配額**）。
   - `Daily Full-Horizon Fare Scan & Dashboard Deploy`：每日台灣時間 09:07 執行雙視窗全範圍掃描、發送 Discord 與 HTML Email 日報、更新網頁看板。

### 自架 VPS / NAS（Docker 24/7）
```bash
docker compose up -d --build
# 網頁看板將於 http://<你的主機IP>:8501 提供服務
```

---

## 🧪 執行自動化測試

```powershell
pytest -v tests
```


## V2 操作與風險控制

詳見 [V2_OPERATIONS.md](V2_OPERATIONS.md)。每小時另有零 SerpAPI 航司掃描；所有價格仍須核對可訂性。
