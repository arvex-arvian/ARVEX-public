/* Keeps a copy of the iPhone app's own files, so the app still opens when ARVEX is closed on the PC
 * and can offer "Start ARVEX" (arvex/starter.py, issue #807). The network always comes first: a copy
 * is used only when the PC doesn't answer. Nothing else (the API, voice, audio) is ever stored. */
"use strict";

const CACHE = "arvex-phone-shell-v13";
const STOPPED_HEADER = "X-Arvex-Stopped";  // the starter's "ARVEX is stopped" page at / (#1579): shown, never kept
const SHELL = [
  "/", "/manifest.webmanifest", "/static/phone.css", "/static/phone.js", "/static/dashboard.js", "/static/events.js",
  "/static/starting.js", "/static/quick.js", "/static/preview.js", "/static/approve.js", "/static/icon-180.png", "/static/icon-512.png",
  "/static/icon-192.png", "/static/icon-maskable-192.png", "/static/icon-maskable-512.png",
  "/static/phone-quick.css", "/static/phone-preview.css", "/static/quick-lines.js", "/static/quick-views.js",
  "/static/preview-lines.js", "/static/preview-view.js", "/static/preview-media.js",
  "/static/phone-core.js", "/static/phone-pair.js", "/static/phone-link.js", "/static/phone-messages.js",
  "/static/phone-panels.js", "/static/phone-actions.js", "/static/phone-clip.js", "/static/phone-mic.js", "/static/phone-sound.js",
  "/static/phone-alerts.js", "/static/phone-sand.js", "/static/phone-handsfree.js",
  "/face/face-tokens.js", "/face/face-shape.js", "/face/face-lines.js", "/face/face-land.js", "/face/face-pace.js",
  "/face/face-motion.js", "/face/face-figure.js", "/face/face-contours.js", "/face/face-glow.js", "/face/face-spray.js",
  "/face/face-land-draw.js", "/face/face.js", "/face/head.js", "/face/face-lifelike-draw.js", "/face/face-lifelike.js", "/face/face-hologram.js",
  "/face/face-jarvis-draw.js", "/face/face-jarvis.js", "/face/stream.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE)
    .then((cache) => Promise.all(SHELL.map((path) => cache.add(path).catch(() => {}))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || !SHELL.includes(url.pathname)) return;
  event.respondWith(fresh(event.request, url.pathname));
});

/* Web Push (#112). The PC sends only a generic line ("ARVEX has an update"); the real text stays on the PC.
 * iOS needs every push to show a notification. Tapping it opens the app's home, never a URL from the push. */
self.addEventListener("push", (event) => {
  let body = "ARVEX has an update";
  try {
    const data = event.data ? event.data.json() : {};
    if (data && typeof data.body === "string") body = data.body.slice(0, 120);
  } catch { /* keep the generic line */ }
  event.waitUntil(self.registration.showNotification("ARVEX", { body, tag: "arvex" }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const open = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const here = open.find((client) => new URL(client.url).origin === self.location.origin);
    if (here && "focus" in here) return here.focus();
    return self.clients.openWindow("/");
  })());
});

async function fresh(request, path) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(request);
    if (response.headers.get(STOPPED_HEADER)) return response;  // its Start button beats the cached shell
    if (response.ok) {
      cache.put(path, response.clone()).catch(() => {});
      return response;
    }
    return (await cache.match(path)) || response;  // e.g. Tailscale's 502 while ARVEX is closed
  } catch {
    return (await cache.match(path)) || Response.error();
  }
}
