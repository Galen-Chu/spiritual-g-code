/**
 * Spiritual G-Code service worker (Phase 10).
 *
 * Strategy:
 * - Nav shell (/) and static assets: stale-while-revalidate
 * - API calls: network-only (scoring/AI content is never cached)
 *
 * Version bump = cache name change; old caches delete on activate.
 */
const VERSION = "v1";
const SHELL_CACHE = `sgc-shell-${VERSION}`;
const SHELL = [
  "/",
  "/static/js/components/solar-system/solar-system-renderer.js",
  "/static/js/components/solar-system/solar-system-manager.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys.filter((k) => k !== SHELL_CACHE).map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // API: network only

  // Static assets + nav: cache-first with background refresh
  event.respondWith(
    caches.open(SHELL_CACHE).then(async (cache) => {
      const cached = await cache.match(event.request);
      const network = fetch(event.request)
        .then((response) => {
          if (response.ok) cache.put(event.request, response.clone());
          return response;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});
