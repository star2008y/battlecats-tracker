const CACHE='battlecats-tracker-v3';
self.addEventListener('install',e=>{self.skipWaiting()});
self.addEventListener('activate',e=>e.waitUntil((async()=>{
  const keys=await caches.keys();
  await Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)));
  await clients.claim();
})()));
self.addEventListener('fetch',e=>{
  if(e.request.method!=='GET')return;
  const url=new URL(e.request.url);
  const sameOrigin=url.origin===self.location.origin;
  // 網路優先：index / data.json / 導覽一律繞過 HTTP 快取向伺服器確認，
  // 失敗（離線）才用快取，確保改版後重開就看到新版。
  e.respondWith((async()=>{
    try{
      const res=await fetch(e.request,{cache:sameOrigin?'no-cache':'default'});
      if(sameOrigin&&res.ok){
        const cache=await caches.open(CACHE);
        cache.put(e.request,res.clone());
      }
      return res;
    }catch(err){
      const hit=await caches.match(e.request,{ignoreSearch:true});
      if(hit)return hit;
      if(e.request.mode==='navigate'){
        const index=await caches.match('index.html',{ignoreSearch:true})||await caches.match('./',{ignoreSearch:true});
        if(index)return index;
      }
      throw err;
    }
  })());
});
