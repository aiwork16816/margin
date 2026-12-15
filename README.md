# 期貨保證金查詢

查詢臺灣期貨交易所公告的最新保證金：臺股期貨、小台、微台、個股期貨、ETF 期貨、商品、匯率、利率期貨。

- 支援關鍵字搜尋（名稱、股票代號、契約代號，台／臺通用）、分類篩選、保證金區間篩選、口數換算、排序
- 手機可「加到主畫面」當 APP 使用，離線時顯示上次的資料
- 交易日自動更新（GitHub Actions，台灣時間 08:00、15:00、18:00、21:00）

## 資料來源

- 保證金：[期交所 OpenAPI](https://openapi.taifex.com.tw/)
- 個股期貨估算金額用的收盤價：證交所、櫃買中心 OpenAPI

個股期貨的金額為估算值：`標的收盤價 × 契約股數（一般 2,000 股、小型 100 股）× 保證金比例`，實際以期貨商計算為準。

## 檔案

| 檔案 | 用途 |
|---|---|
| `update_margin.py` | 抓資料，產生網頁 |
| `template.html` | 網頁樣板（電腦版、手機版共用） |
| `docs/` | 手機版網站（GitHub Pages 從這裡發布） |
| `server.py`、`啟動保證金查詢.bat` | 電腦本機版：雙擊 bat 開啟，網頁上的按鈕可直接抓最新資料 |
| `.github/workflows/update.yml` | 自動更新排程 |

## 第一次設定 GitHub Pages

1. 把整個專案上傳到 GitHub（專案設為 Public）
2. 專案頁面 → **Settings** → **Pages** → Source 選 **Deploy from a branch**，Branch 選 `main`、資料夾選 `/docs`，按 Save
3. 專案頁面 → **Actions** → 左邊選「更新保證金資料」→ **Run workflow**，確認可以成功抓到資料
4. 約 1～2 分鐘後，網址 `https://<你的帳號>.github.io/<專案名稱>/` 就能開

## 手機安裝成 APP

- **Android（Chrome）**：開啟網址 → 右上角 ⋮ → **加到主畫面** / **安裝應用程式**
- **iPhone（Safari）**：開啟網址 → 分享按鈕 → **加入主畫面**
