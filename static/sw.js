/* sw.js — Service worker do PWA (baixar/instalar o app no aparelho).
   Junto do static/manifest.json, faz o navegador reconhecer o Poker
   da Família como aplicativo instalável. Guarda só a "casca" pública
   (abertura, login, registro, CSS, JS e ícones); o jogo em tempo real
   (/api/) sempre vem da rede, nunca do cache. */
const CACHE = "poker-v98-baralho-webisso-local";
const CASCA = ["/", "/login", "/registro", "/manifest.json",
  "/static/css/base.css?v=20261230-baralho-webisso-local",
  "/static/js/comum.js?v=20261230-painel-fechado",
  "/static/icons/icon-192.png", "/static/icons/icon-512.png",
  "/static/icons/icon-maskable-192.png",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png",
  "/static/icons/pix-192.png"];

self.addEventListener("install", (e) => {
  /* Assume na hora: precache é só reserva offline e um item
     falhando não pode travar a atualização do app instalado. */
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then((c) =>
    Promise.allSettled(CASCA.map((u) => c.add(u)))));
});
self.addEventListener("message", (e) => {
  if (e.data && e.data.type === "SKIP_WAITING") self.skipWaiting();
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((chaves) =>
    Promise.all(chaves.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (url.pathname.startsWith("/api/") || e.request.method !== "GET") return;
  /* Rede primeiro SEM cache HTTP (no-store): HTML/JS/CSS novos
     chegam na hora após o deploy, sem o aparelho segurar a
     versão velha. O cache do SW é só reserva offline. */
  e.respondWith(
    fetch(e.request, { cache: "no-store" }).then((resp) => {
      if (resp.ok) {
        const copia = resp.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copia));
      }
      return resp;
    }).catch(() => caches.match(e.request).then((r) => r || caches.match("/")))
  );
});

/* Notificação push do saque: só valor + ID, ícone do Pix e,
   ao tocar, abre a Carteira. */
self.addEventListener("push", (e) => {
  let dados = {};
  try { dados = e.data ? e.data.json() : {}; } catch { dados = {}; }
  const titulo = dados.titulo || "Poker";
  const opcoes = {
    body: dados.texto || "",
    icon: dados.icon || "/static/icons/pix-192.png",
    badge: "/static/icons/pix-192.png",
    tag: dados.tag || "poker",
    renotify: true,
    vibrate: [120, 60, 120],
    data: { url: dados.url || "/carteira", audio_url: dados.audio_url || "" },
  };
  if (dados.image) opcoes.image = dados.image;
  e.waitUntil(self.registration.showNotification(titulo, opcoes));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const destino = (e.notification.data && e.notification.data.url) || "/carteira";
  e.waitUntil(clients.matchAll({ type: "window", includeUncontrolled: true })
    .then((janelas) => {
      for (const janela of janelas) {
        if ("focus" in janela) {
          if ("navigate" in janela) janela.navigate(destino).catch(() => {});
          return janela.focus();
        }
      }
      return clients.openWindow(destino);
    }));
});
