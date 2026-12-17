// 自毀版 service worker：舊快取卡死，清全部快取、解除註冊、強制重載。
// 之後不再攔截請求，頁面直接抓網路最新版。manifest 保留，仍可安裝。
self.addEventListener('install', () => { self.skipWaiting(); });
self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => !/^(personal-page|friday-bot|swordxstaff-tool)-/.test(k)).map((k) => caches.delete(k)));
    await self.registration.unregister();
    const list = await clients.matchAll({ type: 'window' });
    for (const client of list) {
      try { await client.navigate(client.url); } catch (err) {}
    }
  })());
});
// 不註冊 fetch handler：所有請求直接走網路。
