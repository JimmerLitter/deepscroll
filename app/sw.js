// Service worker. The app shell is cache-first and re-cached on every deploy (the build id below changes);
// data/*.json is network-first, falling back to the last copy so the feed still opens offline.
const CACHE = "deepscroll-__BUILD__";
const DATA = "deepscroll-data";
const SHELL = [
  "./", "index.html", "styles.css", "app.js", "util.js", "rank.js", "store.js", "manifest.webmanifest",
  "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL.map((u) => new Request(u, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith("deepscroll-") && k !== CACHE && k !== DATA).map((k) => caches.delete(k)),
      ))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  event.respondWith(url.pathname.includes("/data/") ? networkFirst(req) : cacheFirst(req));
});

async function networkFirst(req) {
  const cache = await caches.open(DATA);
  try {
    const res = await fetch(req);
    if (res.ok) {
      await cache.put(req.url, res.clone());
      return res;
    }
    return (await fromCache(cache, req)) || res;
  } catch (err) {
    const hit = await fromCache(cache, req);
    if (hit) return hit;
    throw err;
  }
}

// Mark fallback copies so the page can say it is offline.
async function fromCache(cache, req) {
  const hit = await cache.match(req.url, { ignoreSearch: true });
  if (!hit) return null;
  const headers = new Headers(hit.headers);
  headers.set("x-deepscroll-cache", "1");
  return new Response(await hit.blob(), { status: hit.status, statusText: hit.statusText, headers });
}

async function cacheFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = (await cache.match(req, { ignoreSearch: true }))
    || (req.mode === "navigate" ? await cache.match("index.html") : undefined);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok && res.type === "basic") cache.put(req, res.clone());
  return res;
}
