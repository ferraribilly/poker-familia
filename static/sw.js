/* sw.js — Service worker do PWA (baixar/instalar o app no aparelho).
   Junto do static/manifest.json, faz o navegador reconhecer o Poker
   da Família como aplicativo instalável. Guarda só a "casca" pública
   (abertura, login, registro, CSS, JS e ícones); o jogo em tempo real
   (/api/) sempre vem da rede, nunca do cache. */
const CACHE = "poker-v23-loading-simples";
const CASCA = ["/", "/login", "/registro", "/manifest.json",
  "/static/css/base.css?v=20261228-loading-simples",
  "/static/js/comum.js?v=20261228-compra-botoes",
  "/static/icons/icon-192.png", "/static/icons/icon-512.png",
  "/static/icons/icon-maskable-192.png",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(CASCA))
    .then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((chaves) =>
    Promise.all(chaves.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.pathname.startsWith("/api/") || e.request.method !== "GET") return;
  e.respondWith(
    fetch(e.request).then((resp) => {
      const copia = resp.clone();
      caches.open(CACHE).then((c) => c.put(e.request, copia));
      return resp;
    }).catch(() => caches.match(e.request).then((r) => r || caches.match("/")))
  );
});
