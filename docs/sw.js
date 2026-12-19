// 離線支援：有網路時一律抓最新，沒網路時用上次存下來的版本
const CACHE = "margin-v1";
const CORE = ["./", "index.html", "data.json", "manifest.webmanifest",
              "icons/icon-192.png", "icons/icon-512.png", "icons/apple-touch-icon.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== location.origin) return;
  // data.json?t=... 統一存成 data.json
  const url = new URL(req.url);
  const key = url.pathname.endsWith("/data.json") ? new Request(url.origin + url.pathname) : req;
  // 開啟網頁時一定向伺服器確認，不用瀏覽器暫存的舊版（GitHub Pages 允許暫存 10 分鐘）
  const load = req.mode === "navigate" ? fetch(req.url, { cache: "no-cache" }) : fetch(req);
  e.respondWith(
    load.then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(key, copy)); }
      return res;
    }).catch(() => caches.match(key, { ignoreSearch: true }).then(r => r || caches.match("index.html")))
  );
});
