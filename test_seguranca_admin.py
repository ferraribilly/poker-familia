# -*- coding: utf-8 -*-
"""
test_seguranca_admin.py — Segurança: IP real/rate limit, CSRF,
headers, cookie do admin, service worker e Bitly.

Cobre servidor/admin.py, servidor/__init__.py,
servidor/rotas_paginas.py, servidor/bitly.py e static/sw.js.
Rode:  python test_seguranca_admin.py   (sem Mongo, sem rede)
"""
import json
import os
import pathlib
import tempfile
import urllib.request

# Ambiente isolado: banco temporário, sem Mongo/Render/proxy herdados.
os.environ.pop("MONGO_URI", None)
os.environ.pop("RENDER", None)
os.environ.pop("RENDER_EXTERNAL_URL", None)
os.environ.pop("POKER_PROXY_HOPS", None)
os.environ.pop("POKER_COOKIE_SECURE", None)
os.environ.pop("BITLY", None)
os.environ["POKER_SENHA_ADMIN"] = "senha-teste-seguranca"
os.environ["POKER_DATA_FILE"] = os.path.join(
    tempfile.mkdtemp(), "contas.json")

import servidor as pacote
from servidor import admin as admin_mod
from servidor import bitly as bitly_mod
from servidor import criar_app

SENHA_ADMIN = "senha-teste-seguranca"
ok = 0


def check(nome, condicao):
    global ok
    assert condicao, f"FALHOU: {nome}"
    ok += 1
    print(f"OK {ok:02d} - {nome}")


def limpar_limites():
    admin_mod._ERROS.clear()
    pacote._FALHAS_LOGIN.clear()


app = criar_app()
cli = app.test_client()
limpar_limites()

# ------------------------------------------------------------ headers/cache
resp = cli.get("/login")
csp = resp.headers.get("Content-Security-Policy", "")
check("headers: CSP compatível MP/Cloudinary e fechada no resto",
      "https://*.mercadopago.com" in csp
      and "https://res.cloudinary.com" in csp
      and "object-src 'none'" in csp
      and "frame-ancestors 'none'" in csp
      and "base-uri 'self'" in csp)
check("headers: nosniff, anti-frame, referrer e permissions (Live)",
      resp.headers.get("X-Content-Type-Options") == "nosniff"
      and resp.headers.get("X-Frame-Options") == "DENY"
      and resp.headers.get("Referrer-Policy") == "same-origin"
      and "camera=(self)" in resp.headers.get("Permissions-Policy", "")
      and "microphone=(self)" in resp.headers.get("Permissions-Policy", "")
      and "geolocation=()" in resp.headers.get("Permissions-Policy", ""))
check("cache: HTML e /api/ privados, sem guardar",
      "private" in resp.headers.get("Cache-Control", "")
      and "no-store" in resp.headers.get("Cache-Control", "")
      and "no-store" in cli.get("/api/saude").headers.get(
          "Cache-Control", ""))
check("cache: página do admin privada, sem guardar",
      "private" in cli.get("/admin").headers.get("Cache-Control", "")
      and "no-store" in cli.get("/admin").headers.get(
          "Cache-Control", ""))
check("headers: HSTS não vai em http local",
      "Strict-Transport-Security" not in resp.headers)

# ------------------------------------------------------------------ CSRF
jogador = app.test_client()
resp = jogador.post("/api/conta/registrar", json={
    "nome": "Seguranca Teste", "usuario": "seguranca@teste.local",
    "senha": "segredo123"})
check("registro do jogador de teste", resp.status_code in (200, 201))

check("CSRF: Origin de outro site recusado no POST mutável",
      cli.post("/api/conta/entrar",
               json={"usuario": "seguranca@teste.local",
                     "senha": "segredo123"},
               headers={"Origin": "https://site-malvado.example"}
               ).status_code == 403)
check("CSRF: Referer de outro site recusado",
      cli.post("/api/conta/entrar",
               json={"usuario": "seguranca@teste.local",
                     "senha": "segredo123"},
               headers={"Referer": "https://site-malvado.example/x"}
               ).status_code == 403)
check("CSRF: Sec-Fetch-Site cross-site recusado",
      cli.post("/api/loja/comprar", json={},
               headers={"Sec-Fetch-Site": "cross-site"}
               ).status_code == 403)
check("CSRF: Origin do próprio site passa (401 é a senha errada)",
      cli.post("/api/conta/entrar",
               json={"usuario": "seguranca@teste.local",
                     "senha": "errada"},
               headers={"Origin": "http://localhost"}
               ).status_code == 401)
check("CSRF: API sem Origin/Referer continua funcionando",
      cli.post("/api/conta/entrar",
               json={"usuario": "seguranca@teste.local",
                     "senha": "errada"}).status_code == 401)
check("CSRF: webhook/notificações fora da checagem (404, não 403)",
      cli.post("/api/mercadopago/notificacoes", json={},
               headers={"Origin": "https://api.mercadopago.com"}
               ).status_code == 404)

# ------------------------------------------------- rate limit login jogador
limpar_limites()
codigos = [cli.post("/api/conta/entrar", json={
    "usuario": "seguranca@teste.local", "senha": "errada"}).status_code
    for _ in range(10)]
check("login jogador: 10 senhas erradas respondem 401",
      codigos == [401] * 10)
resp = cli.post("/api/conta/entrar", json={
    "usuario": "seguranca@teste.local", "senha": "segredo123"})
check("login jogador: depois das falhas, 429 com Retry-After",
      resp.status_code == 429 and resp.headers.get("Retry-After"))
check("login jogador: polling não é limitado",
      all(cli.get("/api/saude").status_code == 200 for _ in range(15)))
check("login jogador: outro IP entra normalmente",
      cli.post("/api/conta/entrar", json={
          "usuario": "seguranca@teste.local", "senha": "segredo123"},
          environ_base={"REMOTE_ADDR": "203.0.113.9"}).status_code == 200)
limpar_limites()

# ------------------------------------------- admin: XFF forjado não escapa
limpar_limites()
adm = app.test_client()
for i in range(5):
    adm.post("/api/admin/entrar", json={"senha": "chute"},
             headers={"X-Forwarded-For": f"10.9.9.{i}"})
check("admin sem proxy confiável: XFF forjado não muda o IP do limite",
      adm.post("/api/admin/entrar", json={"senha": SENHA_ADMIN},
               headers={"X-Forwarded-For": "10.9.9.99"}
               ).status_code == 429)
limpar_limites()
resp = adm.post("/api/admin/entrar", json={"senha": SENHA_ADMIN})
cookie = "; ".join(resp.headers.getlist("Set-Cookie"))
check("admin: cookie HttpOnly + SameSite=Lax (http local sem Secure)",
      resp.status_code == 200 and "poker_admin_sessao=" in cookie
      and "HttpOnly" in cookie and "SameSite=Lax" in cookie
      and "Secure" not in cookie)

# Estorno: senha de confirmação errada conta no mesmo limite do admin.
limpar_limites()
for _ in range(5):
    adm.post("/api/admin/estornar", json={
        "usuario": "seguranca@teste.local", "pagamento_id": "123",
        "senha": "chute"})
check("estorno: 5 senhas erradas bloqueiam a confirmação (429)",
      adm.post("/api/admin/estornar", json={
          "usuario": "seguranca@teste.local", "pagamento_id": "123",
          "senha": SENHA_ADMIN}).status_code == 429)
limpar_limites()
adm.post("/api/admin/sair", json={})

# --------------------------------- atrás do proxy do Render (1 salto)
os.environ["POKER_PROXY_HOPS"] = "1"
try:
    app_proxy = criar_app()
    adm_proxy = app_proxy.test_client()
    limpar_limites()
    for i in range(5):
        # Primeiro IP forjado muda; o último (acrescentado pelo
        # proxy confiável) é o mesmo: o limite tem que pegar.
        adm_proxy.post("/api/admin/entrar", json={"senha": "chute"},
                       headers={"X-Forwarded-For":
                                f"10.8.8.{i}, 203.0.113.7"})
    check("admin no Render: forjar o começo do XFF não escapa do limite",
          adm_proxy.post("/api/admin/entrar",
                         json={"senha": SENHA_ADMIN},
                         headers={"X-Forwarded-For":
                                  "10.8.8.99, 203.0.113.7"}
                         ).status_code == 429)
    check("admin no Render: outro IP real (último do XFF) entra",
          adm_proxy.post("/api/admin/entrar",
                         json={"senha": SENHA_ADMIN},
                         headers={"X-Forwarded-For":
                                  "10.8.8.99, 198.51.100.9"}
                         ).status_code == 200)
    limpar_limites()
    resp = adm_proxy.post(
        "/api/admin/entrar", json={"senha": SENHA_ADMIN},
        headers={"X-Forwarded-For": "203.0.113.7",
                 "X-Forwarded-Proto": "https"})
    cookie = "; ".join(resp.headers.getlist("Set-Cookie"))
    check("admin atrás do proxy HTTPS: cookie Secure + HSTS",
          resp.status_code == 200 and "Secure" in cookie
          and "HttpOnly" in cookie
          and "max-age=" in resp.headers.get(
              "Strict-Transport-Security", "")
          and "upgrade-insecure-requests" in resp.headers.get(
              "Content-Security-Policy", ""))
finally:
    os.environ.pop("POKER_PROXY_HOPS", None)
    limpar_limites()

# ------------------------------------------------------------------- Bitly
os.environ["BITLY"] = "token-teste-seguranca"
chamadas = []


class _RespostaBitly:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(
            {"link": "https://bit.ly/abc123"}).encode("utf-8")


def _urlopen_falso(req, timeout=None):
    chamadas.append(req.full_url)
    return _RespostaBitly()


_urlopen_original = urllib.request.urlopen
urllib.request.urlopen = _urlopen_falso
try:
    bitly_mod._CACHE.clear()
    with app.test_request_context(
            "/", base_url="https://poker.example.com"):
        curto, encurtado = bitly_mod.encurtar(
            "https://poker.example.com/carteira?afiliado=ABC#comprar")
        check("bitly: link do próprio host encurta",
              encurtado and curto == "https://bit.ly/abc123"
              and len(chamadas) == 1)
        for estrangeiro in (
                "https://outro-site.example/pagina",
                "https://poker.example.com@outro-site.example/",
                "https://sub.poker.example.com/carteira",
                "javascript:alert(1)"):
            link, encurtado = bitly_mod.encurtar(estrangeiro)
            assert not encurtado and link == estrangeiro, estrangeiro
        check("bitly: link de outro host não chama a API",
              len(chamadas) == 1)
    # Fora de requisição: vale o host público configurado.
    os.environ["RENDER_EXTERNAL_URL"] = "https://poker.example.com"
    bitly_mod._CACHE.clear()
    _curto, encurtado = bitly_mod.encurtar(
        "https://poker.example.com/mesa/ABC123")
    _link, encurtado_fora = bitly_mod.encurtar(
        "https://outro-site.example/")
    check("bitly fora de requisição: só o host público configurado",
          encurtado and not encurtado_fora and len(chamadas) == 2)
finally:
    urllib.request.urlopen = _urlopen_original
    os.environ.pop("BITLY", None)
    os.environ.pop("RENDER_EXTERNAL_URL", None)
    bitly_mod._CACHE.clear()

# ---------------------------------------------------------- service worker
sw = pathlib.Path("static/sw.js").read_text(encoding="utf-8")
casca = sw.split("const CASCA = [", 1)[1].split("];", 1)[0]
check("SW: precache só asset público, sem HTML/API",
      '"/"' not in casca and "/login" not in casca
      and "/registro" not in casca and "/carteira" not in casca
      and "/admin" not in casca and "/api/" not in casca
      and "/manifest.json" in casca and "/static/" in casca)
check("SW: fetch só intercepta asset público e nunca guarda HTML",
      "ehAssetPublico" in sw and 'url.pathname.startsWith("/static/")' in sw
      and '!tipo.includes("text/html")' in sw
      and 'caches.match("/")' not in sw)
check("SW: ativação expurga cache antigo fora da lista pública",
      "Expurgo" in sw and "!ehAssetPublico(new URL(p.url))" in sw)
resp = cli.get("/sw.js")
check("SW: servido sem cache HTTP e com headers de segurança",
      resp.status_code == 200
      and "no-store" in resp.headers.get("Cache-Control", "")
      and resp.headers.get("X-Content-Type-Options") == "nosniff")

print(f"\n{ok} verificações de segurança OK")
