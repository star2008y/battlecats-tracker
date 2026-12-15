# 貓戰活動追蹤

《貓咪大戰爭》台版／日版更新紀錄網站（GitHub Pages）。

像 JDB Log 那樣分類：ALL／JA／TW 地區切換，依遊戲版本分區
（從 v16.0 開始記），每個版本看新關卡（關卡裡有敵人）、新敵人、新能力。
資料全部自己抓，不從 JDB 抓。

- `index.html`：網站本體（Master UI），讀同目錄的 `data.json` 顯示
- `data.json`：抓回來的資料，由排程自動更新，不要手改
- `scripts/fetch.py`：探 PONOS 官網新關卡頁／敵人 icon／能力 icon、
  解析關卡內容、抓 App Store 版本號，新發現歸到當時版本累積保存
- `.github/workflows/update.yml`：GitHub Actions 每 5 分鐘自動跑 fetch 並 commit

因為 PONOS 沒開放跨站抓取（CORS），瀏覽器不能直接抓，
所以用 Actions 先抓成 `data.json`，網頁再讀它。

非官方網站，與 PONOS 無關。
