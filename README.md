# 貓戰活動追蹤

《貓咪大戰爭》台版／日版活動追蹤網站（GitHub Pages）。

- `index.html`：網站本體，讀同目錄的 `data.json` 顯示
- `data.json`：抓回來的資料，由排程自動更新，不要手改
- `scripts/fetch.py`：抓 PONOS 官網新頁面編號＋轉蛋／活動排程
- `.github/workflows/update.yml`：GitHub Actions 每 5 分鐘自動跑 fetch 並 commit

因為 PONOS 與排程站都沒開放跨站抓取（CORS），瀏覽器不能直接抓，
所以用 Actions 先抓成 `data.json`，網頁再讀它。

非官方網站，與 PONOS 無關。
