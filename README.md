# World Vision China 香港及海外傳媒監察儀表板

**100% 全免費、零伺服器、零 API Key、零密碼**：透過 **GitHub Actions 每 2 小時自動抓取香港與海外傳媒公開 RSS → 解碼原文直連網址 → 風險與重點省市自動分類 → GitHub Pages 即時呈現互動 Dashboard**。

## 監察範圍（只收錄香港及海外傳媒）
- **香港傳媒（6 組來源）**：Google News HK 繁體與英文綜合、SCMP 南華早報、明報、香港01、RTHK、Now 新聞、星島頭條、東網 on.cc、AM730、經濟日報 HKET、信報 HKEJ、HKFP、The Standard 等。
- **海外傳媒（6 組來源）**：Google News US／UK／SG 英文全球、BBC、Reuters、AP News、The Guardian、CNN、Al Jazeera、NYT、FT、Nikkei Asia、CNA、海外華文／台灣傳媒（BBC 中文、中央社、DW 等）及聯合國 ReliefWeb。
- **嚴格過濾**：每篇報導必須同時提及 **World Vision／世界宣明會／宣明會／世界展望會** 及 **中國內地／省市**，並自動排除內地官媒與世界宣明會官方網站，確保純淨第三方法定傳媒覆蓋。

## 主要功能
- **4 級風險與情緒自動標記**：自動標示 🚨 **高風險預警**、⚠️ **需關注爭議**、✨ **正面／公益報導** 及 **中性資訊**，並高亮顯示觸發字眼。
- **6 大重點項目省市置頂篩選**：自動辨識並標記 **江西、廣東、雲南、貴州、陝西、天津** 相關報導。
- **原文直連網址與摘要補全**：以純 Python 標準庫自動還原 Google News 轉址連結為媒體原文 URL，並讀取 `<meta description>` 補全摘要與省市識別。
- **互動趨勢圖與交叉篩選**：過去 12 個月香港 vs 海外傳媒堆疊趨勢圖、風險／議題／傳媒分佈、即時搜尋、★ 本地收藏標記。
- **一鍵匯出 CSV & 日報摘要**：UTF-8 BOM Excel CSV 與 Outlook／Teams 簡報格式一鍵複製。
- **零密碼即時通知**：偵測到新增高風險／需關注報導時，自動以內建 `GITHUB_TOKEN` 開啟 GitHub Issue `@mention` 你收 Email；另提供 `docs/data/alerts.xml` 供 Outlook RSS 訂閱。
- **SharePoint 精簡內嵌（`?embed=1`）**：
  ```html
  <iframe src="https://samanthahsk.github.io/wv-social-monitor/?embed=1" width="100%" height="1200" style="border:0;" loading="lazy"></iframe>
  ```

## 自訂設定（唔使改程式）
直接喺 GitHub 網頁編輯 `scripts/config.json` 即可增減傳媒來源、調整風險觸發詞、議題分類或重點省市。
