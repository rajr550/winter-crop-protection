const key='farmsaathi-shell-v4'
const files=['/','/index.html','/style.css','/app.js','/manifest.webmanifest','/192.png','/512.png','/farm.webp','/farm.bundle.js']
self.addEventListener('install',event=>event.waitUntil(caches.open(key).then(cache=>cache.addAll(files)).then(()=>self.skipWaiting())))
self.addEventListener('activate',event=>event.waitUntil((async()=>{
 for(const old of await caches.keys())if(old.startsWith('farmsaathi-shell-')&&old!==key)await caches.delete(old)
 await self.clients.claim()
})()))
self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url)
 if(url.origin!==location.origin||!files.includes(url.pathname)||event.request.method!=='GET')return
 event.respondWith((async()=>{
  const cache=await caches.open(key)
  try{
   const res=await fetch(event.request)
   if(res.ok)await cache.put(url.pathname,res.clone())
   return res
  }catch{return cache.match(url.pathname)}
 })())
})
self.addEventListener('notificationclick',event=>{
 event.notification.close()
 event.waitUntil((async()=>{
  const tabs=await self.clients.matchAll({type:'window',includeUncontrolled:true})
  if(tabs.length)return tabs[0].focus()
  return self.clients.openWindow('/')
 })())
})
