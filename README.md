# World Vision China 傳媒監察儀表板（香港及海外傳媒）

**100% 全免費、零伺服器、零 API Key、零密碼**：透過 **GitHub Actions 每 2 小時自動抓取 → 嚴格過濾「中國內地工作」並清除舊聞與無關雜訊 → GitHub Pages 互動儀表板即時呈現**。

## 監察範圍
- **香港傳媒**：信報 HKEJ（官網全文直連）、香港經濟日報 HKET、SCMP 南華早報、明報、香港01、星島頭條、大公文匯、RTHK、Now、東網等。
- **海外傳媒**：國際英文媒體（US／UK／亞太）、海外華文傳媒、聯合國 ReliefWeb 人道資訊平台。
- **嚴格過濾**：自動排除內地官媒、宣明會自身網站、2024 年前重收錄舊聞、非中國地區新聞（如東非／加沙／蒙古／尼泊爾等）及純娛樂雜訊。

## 主要功能
- **內地 7 大重點省市追蹤**：自動辨識並置頂篩選宣明會中國重點項目省市——**陝西、天津、吉林、江西、雲南、貴州、廣東**。
- **4 級風險與情緒標記**：自動標示 🚨 **高風險預警**、⚠️ **需關注爭議**、✨ **正面／公益動態** 及 **中性資訊**。
- **過去 12 個月趨勢圖與交叉篩選**：點擊月份長條、議題或傳媒機構即可即時篩選。
- **一鍵匯出 CSV & 日報摘要**：UTF-8 BOM Excel CSV 與 Outlook／Teams 簡報格式一鍵複製。
- **零密碼即時通知**：偵測到新增高風險／關注報導時，自動開啟 GitHub Issue `@mention` 寄出電郵；另提供 `docs/data/alerts.xml` 供 Outlook RSS 訂閱。
- **SharePoint 精簡內嵌（`?embed=1`）**：
  ```html
  <iframe src="https://samanthahsk.github.io/wv-social-monitor/?embed=1" width="100%" height="1200" style="border:0;" loading="lazy"></iframe>
  ```

## 自訂設定（唔使改程式）
- 編輯 `scripts/config.json` 即可加減傳媒來源、重點省市或風險詞庫。
- 如遇付費牆或報章印刷版報導（例如部分經濟日報 `news.hket.com`／慧科剪報），可加入 `scripts/manual_clippings.json`，每次自動掃描都會保留並合併顯示。
