/* sw.js — Service worker do PWA (baixar/instalar o app no aparelho).
   Junto do static/manifest.json, faz o navegador reconhecer o Poker
   da Família como aplicativo instalável.

   Cache SÓ de asset público (/static/ e /manifest.json): HTML
   (logado ou não), /api/ e qualquer resposta com conta/saldo/CPF
   NUNCA entram no cache — sempre rede, direto do servidor. Na
   ativação, qualquer entrada antiga fora dessa lista (HTML/API que
   versões anteriores guardaram) é apagada do aparelho. */
const CACHE = "poker-v104-adversarios-mesmo-saldo-admin-entrar";
const CASCA = ["/manifest.json",
  "/static/css/base.css?v=20261230-baralhos-3colunas",
  "/static/js/comum.js?v=20261230-painel-fechado",
  "/static/icons/icon-192.png", "/static/icons/icon-512.png",
  "/static/icons/icon-maskable-192.png",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png",
  "/static/icons/pix-192.png"];

function ehAssetPublico(url) {
  return url.origin === self.location.origin
    && (url.pathname === "/manifest.json"
        || url.pathname.startsWith("/static/"));
}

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
    Promise.all(chaves.filter((k) => k !== CACHE)
      .map((k) => caches.delete(k))))
    /* Expurgo: apaga do cache atual tudo que não é asset público
       (HTML autenticado/API guardados por versão antiga do SW). */
    .then(() => caches.open(CACHE))
    .then((c) => c.keys().then((pedidos) => Promise.all(
      pedidos.filter((p) => !ehAssetPublico(new URL(p.url)))
        .map((p) => c.delete(p)))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  /* HTML, /api/, POST e outro site: sem interceptar, sem cachear.
     Só asset público da própria origem passa por aqui. */
  if (e.request.method !== "GET" || !ehAssetPublico(url)) return;
  /* Rede primeiro SEM cache HTTP (no-store): JS/CSS novos chegam na
     hora após o deploy, sem o aparelho segurar a versão velha.
     O cache do SW é só reserva offline do asset público. */
  e.respondWith(
    fetch(e.request, { cache: "no-store" }).then((resp) => {
      const tipo = resp.headers.get("content-type") || "";
      if (resp.ok && !tipo.includes("text/html")) {
        const copia = resp.clone();
        caches.open(CACHE).then((c) => c.put(e.request, copia));
      }
      return resp;
    }).catch(() => caches.match(e.request, { ignoreSearch: true }))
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
  /* Destino só dentro do próprio site: caminho começando com uma
     barra só (nada de //outro-site nem URL externa do payload). */
  const bruto = (e.notification.data && e.notification.data.url) || "/carteira";
  const destino = (typeof bruto === "string" && bruto.startsWith("/")
    && !bruto.startsWith("//")) ? bruto : "/carteira";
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
