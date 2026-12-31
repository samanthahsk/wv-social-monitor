# 世界宣明會社媒輿情監測儀表板（微信微文 × 微博推文）

零伺服器、自動定時運作：透過 **GitHub Actions** 定時抓取微信公眾號微文及微博推文 → 自動去重與風險／情緒分類 → 更新 `docs/data/posts.json` → **GitHub Pages** 即時呈現互動 Dashboard。

## 監測關鍵詞（5 組全覆蓋）
- `世界宣明會`（繁體全稱）
- `宣明會`（繁體簡稱）
- `世界宣明会`（簡體全稱）
- `宣明会`（簡體簡稱）
- `World Vision`（英文全稱）

> 系統會自動以精簡 3 組核心詞（`宣明会`、`宣明會`、`World Vision`）查詢 API 以節省 40% 呼叫成本，並於本地精準標記每篇命中的所有變體詞。

---

## 主要功能
- **雙引擎可插拔架構（Apify 免費額度 ＋ TikHub 隨時擴充）**：
  - **Apify**（預設推薦起步）：每月自動贈送 **US$5 免費額度（免綁信用卡）**，同時驅動微信公眾號搜尋（`memo23/wechat-official-account-scraper`，支援 `monitorMode` 跳過舊文不重複計費）與免登入微博搜尋（`themineworks/weibo-scraper`）。
  - **TikHub**（可選升級／並用）：只需加入 `TIKHUB_API_KEY`，自動啟用微信「搜一搜」V2（`/api/v1/wechat_search/v2/fetch_search`）與微博 Web V2 高級搜尋，兩大引擎數據會自動合併去重。
- **4 級情緒與風險自動標記**：
  - 🚨 **高風險預警**：自動高亮標記投訴、騙局、造假、貪污、取消助養、退捐、亂扣費、維權、舉報、scam 等高風險字眼。
  - ⚠️ **需關注爭議**：標記爭議、質疑、行政費、透明度、善款去向、街頭籌款、客服投訴等需公關留意的討論。
  - ✨ **正面／公益動態**：標記感謝、支持、義工、饑饉三十、Global 6K、救災援助、企業合作等正面內容。
  - **中性資訊**：一般機構提及與行業資訊。
- **互動分析與篩選**：微信 vs 微博每日聲量堆疊趨勢圖、風險／議題／關鍵詞交叉篩選、即時全文搜尋、★ 本地收藏標記。
- **團隊協作匯出**：一鍵匯出 Excel UTF-8 CSV、一鍵產生按風險排序的輿情日報摘要（直接貼入 Outlook / Teams）。
- **零密碼即時預警**：每當偵測到新增「高風險預警」或「需關注爭議」貼文，自動透過內建 `GITHUB_TOKEN` 開啟 GitHub Issue 並 `@mention` 你，即時收到電郵通知；另提供 `docs/data/alerts.xml` 供 Outlook RSS 訂閱。
- **支援 SharePoint 內嵌**：支援 `?embed=1` 精簡模式。

---

## 2 分鐘啟用真實數據（Apify 免費額度起步）

### 步驟 1：取得免費 Apify API Token（免信用卡）
1. 前往 [apify.com](https://apify.com/) 免費註冊帳號（Free Plan 每月自動送 US$5 額度）。
2. 登入後前往左側 **Settings → API & Integrations**，複製你的 **Personal API token**。

### 步驟 2：貼入 GitHub Secrets
1. 打開本 Repo → **Settings → Secrets and variables → Actions**。
2. 按 **New repository secret**：
   - Name：`APIFY_API_TOKEN`
   - Secret：貼上剛複製的 Apify Token → 按 **Add secret**。
3. *（可選：日後升級或補強微信搜一搜）* 前往 [tikhub.io](https://tikhub.io/) 取得 API Key 後，於同處新增 Secret `TIKHUB_API_KEY` 即可自動並用或替代。

### 步驟 3：立即手動試跑一次
1. 到本 Repo → **Actions → Scheduled Social Monitor → Run workflow**。
2. 約 1–2 分鐘完成後，Dashboard 會自動移除「示例預覽模式」並顯示最新真實微信微文與微博推文！

---

## 預設排程與成本估算
- 排程設定於 `.github/workflows/monitor.yml`：每日執行 4 次（**香港時間 08:20、14:20、20:20、02:20**）。
- 由於微信 Actor 已開啟 `monitorMode: true`（已抓過的文章不重複收費）且關閉了較貴的單篇閱讀數查詢（`include_stats: false`），配合每日 4 次掃描，一般品牌提及量可輕鬆控制於 Apify 每月免費 US$5 額度內。
- 如想調整頻率、開啟微信閱讀數、加減關鍵詞或增刪風險詞庫，直接於 GitHub 網頁編輯 `scripts/config.json` 即可。

## 嵌入 SharePoint（`?embed=1`）
```html
<iframe src="https://samanthahsk.github.io/wv-social-monitor/?embed=1" width="100%" height="1200" style="border:0;" loading="lazy"></iframe>
```
