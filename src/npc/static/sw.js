// Lets the panel open, and say so, when npc is not running. Always the newest
// version from npc first; /api/ is never stored, because it carries secrets.
const CACHE = "npc-panel";
const SHELL = ["/", "/panel.css", "/panel.js", "/panel.webmanifest", "/icon.svg"];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)));
});

self.addEventListener("fetch", event => {
  const { pathname } = new URL(event.request.url);
  if (event.request.method !== "GET" || !SHELL.includes(pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const response = await fetch(event.request);
      if (response.ok) await cache.put(pathname, response.clone());
      return response;
    } catch {
      return cache.match(pathname);
    }
  })());
});
