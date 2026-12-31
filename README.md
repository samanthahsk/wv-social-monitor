# World Vision China 內地工作監察儀表板（港媒／海外傳媒 × 全球分會動態）

**100% 全免費、零伺服器、零 API Key、零密碼**：透過 **GitHub Actions 每 2 小時自動抓取 → 嚴格過濾「中國內地工作」並清除舊聞與無關雜訊 → GitHub Pages 雙分頁互動儀表板即時呈現**。

## 雙分頁監察架構
1. **📰 香港及海外傳媒（Media Monitor）**：
   - 監察香港傳媒（信報 HKEJ 官網全文直連、香港經濟日報 HKET、SCMP、明報、香港01、星島、RTHK、Now、東網、大公文匯等）及海外傳媒（US／UK／亞太英文媒體、海外華文、聯合國 ReliefWeb）對 **World Vision China（世界宣明會中國內地工作）** 的第三方報導。
   - 自動排除內地官媒、2024 年前重收錄舊聞、非中國地區新聞（如東非／加沙／蒙古／尼泊爾等）及純娛樂雜訊。
2. **🌐 World Vision 各國分會（IG / LinkedIn / FB / 官網）**：
   - 追蹤 **World Vision Singapore、World Vision Hong Kong、World Vision International / East Asia、World Vision Malaysia、Canada、Australia、UK、US** 等其他分會於 **Instagram、LinkedIn、Facebook 及官方網站** 發布關於中國內地工作之公開動態（已排除 World Vision China 自身帳號）。

## 主要功能
- **內地 7 大重點省市追蹤**：自動辨識並置頂篩選宣明會中國重點項目省市——**陝西、天津、吉林、江西、雲南、貴州、廣東**。
- **4 級風險與情緒標記**：自動標示 🚨 **高風險預警**、⚠️ **需關注爭議**、✨ **正面／公益動態** 及 **中性資訊**。
- **過去 12 個月趨勢圖與交叉篩選**：點擊月份長條、議題、傳媒或分會即可即時篩選。
- **一鍵匯出 CSV & 日報摘要**：UTF-8 BOM Excel CSV 與 Outlook／Teams 簡報格式一鍵複製。
- **零密碼即時通知**：偵測到新增高風險／關注報導時，自動開啟 GitHub Issue `@mention` 寄出電郵；另提供 `docs/data/alerts.xml` 供 Outlook RSS 訂閱。
- **SharePoint 精簡內嵌（`?embed=1`）**：
  ```html
  <iframe src="https://samanthahsk.github.io/wv-social-monitor/?embed=1" width="100%" height="1200" style="border:0;" loading="lazy"></iframe>
  ```

## 自訂設定（唔使改程式）
- 編輯 `scripts/config.json` 即可加減傳媒來源、World Vision 分會帳號、重點省市或風險詞庫。
- 如遇付費牆或報章印刷版報導（例如部分經濟日報 `news.hket.com`／慧科剪報），可加入 `scripts/manual_clippings.json`，每次自動掃描都會保留並合併顯示。
