# 貓戰活動追蹤

網站：https://xing-922.github.io/battlecats-tracker/
開發者主頁：https://xing-922.github.io/

《貓咪大戰爭》台版／日版追蹤，**只抓官方網站抓得到的**：
PONOS 官網新關卡頁（解析出關卡內容與出現敵人）、新敵人 icon、
官方圖鑑新能力、官網新角禮包圖，加上 App Store 官方版本號。

新增貓咪、三階、四階、本能、超本能、數值調整、活動排程、敵人名稱
官方網站抓不到，一律不抓、不推導。敵人只顯示編號（官方沒有名稱）。

版本紀錄依地區分 JA／TW、依遊戲版本分區（從 v16.0 開始記），
每個版本有四區：新關卡（關卡裡有敵人）、新敵人、新能力、禮包圖。

- `index.html`：網站本體（Master UI），讀同目錄的 `data.json` 顯示
- `data.json`：抓回來的官方資料，由排程自動更新，不要手改
- `scripts/fetch.py`：探 PONOS 官網關卡頁／敵人 icon／圖鑑能力 icon／
  新角禮包頁、解析關卡內容、抓 App Store 版本號，
  新發現歸到當時版本累積保存
- `.github/workflows/update.yml`：GitHub Actions 每 5 分鐘自動跑 fetch 並 commit

敵人圖路徑：檔名編號補零三位（`enemy_icon_004.png`，沒補零官網回 403），
顯示用日版目錄優先（最齊；台版新敵人圖常還沒上，如 793 之後台版目錄
沒有、日版有），台版路徑放在 `altUrl` 備援。

禮包圖是官網新角禮包頁的圖（`intro_chara` 新角禮包圖）。

非官方網站，與 PONOS 無關。
