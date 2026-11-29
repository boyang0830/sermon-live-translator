/**
 * Minimal network-first Service Worker for PWA installability on Android Chrome & iOS Safari.
 * Intentionally avoids stale caching of live JS/WebSocket/API assets.
 */
self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  // Pure pass-through network fetch so live audio/subtitle updates are always fresh
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  event.respondWith(fetch(event.request));
});
