# -*- coding: utf-8 -*-
"""
servidor/__init__.py — Monta o aplicativo Flask juntando as peças.

criar_app() é chamado pelo app.py da raiz. As telas ficam em telas/
(uma por função) e os arquivos do navegador em static/ (css/js/img).

Segurança transversal (vale para todas as rotas, sem mexer nelas):

- IP real atrás do proxy do Render: o Render termina o HTTPS e
  acrescenta o IP de quem chamou no fim do X-Forwarded-For. Por isso
  confiamos em exatamente 1 salto de proxy (ProxyFix x_for=1): o IP
  usado é o ÚLTIMO da lista, o que o Render acrescentou — qualquer
  X-Forwarded-For forjado pelo visitante fica no começo da lista e é
  ignorado. Isso só liga quando o ambiente é o Render (variável
  RENDER/RENDER_EXTERNAL_URL) ou quando POKER_PROXY_HOPS é definido
  (0 desliga; outro número só se houver outro proxy confiável na
  frente, ex.: Cloudflare + Render = 2). Rodando direto/local, nenhum
  cabeçalho X-Forwarded-* é confiável e vale o remote_addr da conexão.
  x_host/x_port/x_prefix ficam desligados de propósito: Host continua
  sendo o que o navegador mandou.
- Rate limit do login do jogador: falhas (401) em POST
  /api/conta/entrar e /api/conta/restaurar-local contam por IP+rota;
  10 falhas em 10 minutos bloqueiam novas tentativas daquela rota
  daquele IP (429 + Retry-After). Polling e o resto da API não entram
  no limite. O admin tem o limite próprio dele (admin.py: 5 erros de
  senha, inclusive no estorno, bloqueiam por 10 minutos pelo mesmo
  IP real).
- CSRF: POST/PUT/PATCH/DELETE com Origin ou Referer de outro host, ou
  Sec-Fetch-Site: cross-site, são recusados (403). Requisição sem
  Origin/Referer (API legítima fora do navegador, testes) passa — o
  navegador sempre manda Origin em POST de fetch/formulário, e o
  cookie SameSite=Lax é a segunda camada. Rota de webhook/notificações
  fica fora desta checagem (quem chama é o servidor do provedor, sem
  Origin); hoje não existe webhook neste app (o notification_url do
  Mercado Pago aponta para outro servidor) e, se um dia existir aqui,
  ele precisa validar a assinatura do provedor por conta própria.
- Headers de segurança em toda resposta: CSP compatível com o SDK/
  security.js do Mercado Pago, áudio/foto do Cloudinary e Live
  (câmera/microfone só da própria origem), nosniff, anti-frame,
  Referrer-Policy, Permissions-Policy e HSTS quando a conexão é
  HTTPS. HTML e /api/ vão com Cache-Control private/no-store: página
  logada e JSON com CPF/saldo não ficam em cache de navegador/proxy.
"""
import ipaddress
import os
import threading
import time
from urllib.parse import urlparse

from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Login do jogador: rota -> (falhas permitidas, janela em segundos).
LIMITES_LOGIN = {
    "/api/conta/entrar": (10, 600),
    "/api/conta/restaurar-local": (10, 600),
}
_FALHAS_LOGIN = {}          # (ip, rota) -> [epoch das falhas]
_LOCK_LOGIN = threading.Lock()

_METODOS_MUTAVEIS = ("POST", "PUT", "PATCH", "DELETE")


# ------------------------------------------------------------------ proxy/IP
def _hops_proxy_confiaveis():
    """Quantos saltos de proxy confiar (ver docstring do módulo)."""
    bruto = os.environ.get("POKER_PROXY_HOPS")
    if bruto is not None:
        try:
            return max(0, min(3, int(bruto)))
        except ValueError:
            return 0        # configuração errada: não confiar em nada
    if os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL"):
        return 1            # Render: 1 proxy, IP real é o último do XFF
    return 0


def ip_real():
    """IP de quem chamou, já resolvido pelo ProxyFix (quando ligado).

    Nunca lê X-Forwarded-For na mão: sem proxy confiável configurado,
    esse cabeçalho é forjável por qualquer visitante.
    """
    bruto = (request.remote_addr or "").strip()
    try:
        return str(ipaddress.ip_address(bruto))
    except ValueError:
        return bruto[:64] or "?"


# ------------------------------------------------------------------ CSRF
def _host_normalizado(netloc, scheme=""):
    """Host em minúsculas, sem porta padrão (443/https, 80/http)."""
    host = str(netloc or "").strip().lower().rstrip(".")
    for porta, esquema in ((":443", "https"), (":80", "http")):
        if host.endswith(porta) and scheme == esquema:
            return host[:-len(porta)]
    return host


def _host_da_url(url):
    try:
        partes = urlparse(str(url or ""))
    except ValueError:
        return ""
    if partes.scheme not in ("http", "https") or not partes.netloc:
        return ""
    return _host_normalizado(partes.netloc, partes.scheme)


def _eh_webhook(caminho):
    """Webhook/notificações: chamada servidor-a-servidor, sem Origin.

    Não existe rota assim neste app hoje; a isenção é só para não
    quebrar um webhook futuro (que deve validar assinatura própria).
    """
    return (caminho == "/webhook" or caminho.endswith("/webhook")
            or caminho.endswith("/notificacoes"))


def _csrf_bloqueia():
    """True se a requisição mutável veio de outro site (CSRF)."""
    if request.method not in _METODOS_MUTAVEIS:
        return False
    if _eh_webhook(request.path):
        return False
    if request.headers.get("Sec-Fetch-Site", "").strip().lower() \
            == "cross-site":
        return True
    host = _host_normalizado(request.host, request.scheme)
    origem = request.headers.get("Origin", "").strip()
    if origem:
        # Origin "null" (sandbox/file) ou de outro host: recusa.
        return any(_host_da_url(valor) != host
                   for valor in origem.split(","))
    referer = request.headers.get("Referer", "").strip()
    if referer:
        return _host_da_url(referer) != host
    # Sem Origin/Referer: API legítima fora do navegador. O navegador
    # sempre manda Origin em POST; SameSite=Lax cobre o resto.
    return False


# ------------------------------------------------------- rate limit do login
def _falhas_recentes(chave, janela, agora):
    falhas = [t for t in _FALHAS_LOGIN.get(chave, [])
              if agora - t < janela]
    if falhas:
        _FALHAS_LOGIN[chave] = falhas
    else:
        _FALHAS_LOGIN.pop(chave, None)
    return falhas


def _segundos_bloqueio_login():
    limite = LIMITES_LOGIN.get(request.path)
    if not limite or request.method != "POST":
        return 0
    maximo, janela = limite
    agora = time.time()
    with _LOCK_LOGIN:
        falhas = _falhas_recentes((ip_real(), request.path), janela, agora)
        if len(falhas) < maximo:
            return 0
        return max(1, int(janela - (agora - falhas[0])) + 1)


def _registrar_falha_login():
    limite = LIMITES_LOGIN.get(request.path)
    if not limite or request.method != "POST":
        return
    _maximo, janela = limite
    agora = time.time()
    with _LOCK_LOGIN:
        if len(_FALHAS_LOGIN) > 10000:   # não deixar o mapa crescer sem fim
            for chave in list(_FALHAS_LOGIN):
                _falhas_recentes(chave, janela, agora)
        chave = (ip_real(), request.path)
        _falhas_recentes(chave, janela, agora)
        _FALHAS_LOGIN.setdefault(chave, []).append(agora)


# ------------------------------------------------------------------ headers
def _csp():
    """CSP compatível com Mercado Pago, Cloudinary e Live.

    'unsafe-inline' em script/style é exigência das telas atuais
    (script inline no base/carteira e style= nas telas); o resto é
    fechado: só a própria origem + domínios do Mercado Pago
    (sdk/security.js/iframe do cartão) e do Cloudinary (áudio/foto).
    Live é WebRTC aparelho a aparelho: sinalização é fetch na própria
    origem e câmera/microfone são liberados no Permissions-Policy.
    """
    mp = "https://*.mercadopago.com https://*.mercadopago.com.br"
    cloud = "https://res.cloudinary.com https://api.cloudinary.com"
    diretivas = [
        "default-src 'self'",
        f"script-src 'self' 'unsafe-inline' {mp}",
        f"style-src 'self' 'unsafe-inline' {mp}",
        "img-src 'self' data: blob: https://res.cloudinary.com " + mp,
        "media-src 'self' data: blob: https://res.cloudinary.com",
        "font-src 'self' data:",
        f"connect-src 'self' {mp} https://*.mercadolibre.com {cloud}",
        f"frame-src {mp}",
        f"child-src 'self' blob: {mp}",
        "worker-src 'self' blob:",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        f"form-action 'self' {mp}",
        "frame-ancestors 'none'",
    ]
    if request.is_secure:
        diretivas.append("upgrade-insecure-requests")
    return "; ".join(diretivas)


def criar_app():
    app = Flask(
        __name__,
        template_folder=os.path.join(RAIZ, "telas"),
        static_folder=os.path.join(RAIZ, "static"),
        static_url_path="/static",
    )
    # Limite de upload (foto de perfil pequena); acima disso, erro 413.
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

    hops = _hops_proxy_confiaveis()
    if hops:
        # Só IP e protocolo do proxy confiável; Host continua o do
        # navegador (x_host=0) para CSRF/URL pública não serem forjáveis.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops,
                                x_host=0, x_port=0, x_prefix=0)

    from . import banco, salas_salvas
    from .admin import admin_api
    from .rotas_api import api
    from .rotas_paginas import paginas
    app.register_blueprint(paginas)
    app.register_blueprint(api)
    app.register_blueprint(admin_api)
    # Salas/mesas salvas no banco voltam na subida e são salvas a
    # cada mudança: deploy/reinício não apaga mais as salas.
    salas_salvas.registrar(app)

    @app.errorhandler(Exception)
    def erro_inesperado(exc):
        # API nunca devolve HTML de erro (era o "Algo deu errado.
        # Tente de novo." genérico na tela, sem dizer nada, ao
        # voltar pra mesa e ao criar outra — 31/12/2026). Erro
        # HTTP conhecido mantém o código; o resto vira 500 JSON
        # com mensagem clara e o detalhe vai pro log do servidor.
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, banco.ErroBancoIndisponivel):
            return banco_indisponivel(exc)
        if isinstance(exc, HTTPException):
            if request.path.startswith("/api/"):
                return jsonify({
                    "error": exc.description or "Pedido não aceito."}), \
                    exc.code or 500
            return exc
        import traceback
        traceback.print_exc()
        if request.path.startswith("/api/"):
            return jsonify({
                "error": "O servidor tropeçou nesta chamada. "
                         "Tente de novo — sua mesa e seu saldo "
                         "continuam guardados."}), 500
        return ("<!doctype html><html lang=\"pt-BR\">"
                "<meta charset=\"utf-8\"><title>Poker</title>"
                "<body style=\"font-family:system-ui;background:#07111f;"
                "color:#fff;padding:24px\"><h1>Poker</h1>"
                "<p>O servidor tropeçou. Recarregue a página — "
                "sua mesa e seu saldo continuam guardados.</p>"
                "</body></html>"), 500

    @app.errorhandler(banco.ErroBancoIndisponivel)
    def banco_indisponivel(exc):
        # Produção sem Mongo (ou Mongo fora): erro claro na tela,
        # nunca jogo em JSON efêmero que o deploy apaga.
        if request.path.startswith("/api/"):
            return jsonify({"error": str(exc)}), 503
        return (
            "<!doctype html><html lang=\"pt-BR\"><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,"
            "initial-scale=1\"><title>Poker — banco indisponível</title>"
            "<body style=\"font-family:system-ui;background:#07111f;"
            "color:#fff;padding:24px\"><h1>Poker</h1>"
            f"<p>{exc}</p></body></html>"), 503

    @app.before_request
    def protecao_csrf_e_login():
        if _csrf_bloqueia():
            return jsonify({
                "error": "Origem da requisição não confere. "
                         "Recarregue a página e tente de novo."}), 403
        restante = _segundos_bloqueio_login()
        if restante:
            resp = jsonify({
                "error": "Muitas tentativas de entrar com senha errada. "
                         f"Aguarde {restante // 60 + 1} minuto(s) e "
                         "tente de novo."})
            resp.status_code = 429
            resp.headers["Retry-After"] = str(restante)
            return resp
        return None

    @app.after_request
    def headers_seguranca_e_cache(resp):
        # Falha de login do jogador conta para o rate limit por IP+rota.
        if resp.status_code == 401:
            _registrar_falha_login()

        resp.headers["Content-Security-Policy"] = _csp()
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = (
            "camera=(self), microphone=(self), geolocation=(), "
            "payment=(self \"https://www.mercadopago.com\" "
            "\"https://sdk.mercadopago.com\"), "
            "autoplay=(self), fullscreen=(self), "
            "clipboard-write=(self), display-capture=(), "
            "usb=(), serial=(), bluetooth=()")
        if request.is_secure:
            resp.headers["Strict-Transport-Security"] = \
                "max-age=31536000; includeSubDomains"
        if resp.status_code == 429 \
                and "Retry-After" not in resp.headers:
            resp.headers["Retry-After"] = "60"

        # HTML/JS/CSS sempre revalidam: deploy novo aparece no
        # aparelho sem ficar preso no cache (correção 29/12/2026).
        # /api/ (saldo, CPF, histórico) e HTML logado nunca vão para
        # cache compartilhado: private + no-store.
        tipo = resp.content_type or ""
        if request.path.startswith("/api/") \
                or "text/html" in tipo:
            resp.headers["Cache-Control"] = \
                "private, no-store, no-cache, must-revalidate"
            resp.vary.add("Cookie")
        elif any(t in tipo for t in ("javascript", "text/css")):
            resp.headers["Cache-Control"] = \
                "no-store, no-cache, must-revalidate"
        return resp

    return app
