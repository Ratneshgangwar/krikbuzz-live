const cacheName='krikbuzz-shell-v3';
const shell=['/','/assets/style.css','/assets/app.js','/assets/manifest.json','/assets/icon.svg'];
self.addEventListener('install',e=>e.waitUntil(caches.open(cacheName).then(c=>c.addAll(shell))));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith('krikbuzz-shell-')&&k!==cacheName).map(k=>caches.delete(k))))));
self.addEventListener('fetch',e=>{
  const url=new URL(e.request.url);
  if(e.request.method==='GET'&&url.origin===location.origin&&shell.includes(url.pathname))
    e.respondWith(fetch(e.request).catch(()=>caches.match(url.pathname)));
});
self.addEventListener('push',e=>{
  const value=e.data?.json()||{};
  e.waitUntil(self.registration.showNotification('Wicket · Krikbuzz Live',{body:value.text||'A wicket has fallen.',tag:'wicket-'+value.seq,icon:'/assets/icon.svg'}));
});
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.openWindow('/'));});
