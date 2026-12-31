# -*- coding: utf-8 -*-
"""
bitly.py — Encurta o link de compartilhar (admin/jogo) pelo Bitly.

Token, nesta ordem (ambiente manda, salvo no admin completa):
  variável BITLY (Render)
  ou token salvo pelo admin (Configuração), CIFRADO no banco
  (Mongo), igual Mercado Pago/Cloudinary.
O valor nunca aparece em tela, resposta, log ou Git — só
Configurada/Faltando e a fonte. Sem token, com erro da API ou
link fora do padrão, devolve o link normal (fallback):
compartilhar nunca quebra por causa do encurtador.

Só encurta link do PRÓPRIO host (o host da requisição atual ou, fora
de requisição, o de RENDER_EXTERNAL_URL/POKER_URL_PUBLICA): o token
do Bitly não vira encurtador público de link de terceiros. Link de
outro host, com usuário/senha embutidos ou sem host próprio conhecido
volta sem encurtar.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from flask import has_request_context, request

from . import mercadopago

API_BITLY = "https://api-ssl.bitly.com/v4/shorten"
TXT_MAX_BYTES = 64 * 1024
_LOCK = threading.Lock()
_CACHE = {}  # link longo -> link curto (só sucessos)


class ErroBitly(Exception):
    pass


def _salvo():
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
    except Exception:
        return "", {}
    return (mercadopago._decifrar(doc.get("bitly_cifrado")) or "").strip(), doc


def _token():
    return (os.environ.get("BITLY") or "").strip() or _salvo()[0]


def configurado():
    return bool(_token())


def status_configuracao():
    salvo, doc = _salvo()
    no_env = bool((os.environ.get("BITLY") or "").strip())
    ligado = no_env or bool(salvo)
    return {
        "ativo": ligado,
        "modo_rotulo": ("Link curto ligado (Bitly)" if ligado
                        else "Sem Bitly (link normal)"),
        "variaveis": [{
            "nome": "BITLY", "configurada": ligado,
            "fonte": ("ambiente" if no_env else
                      "salva no banco" if salvo else "")}],
        "salvas_no_banco": bool(salvo),
        "salvas_em_br": str(doc.get("bitly_salvas_em_br", ""))[:40],
    }


_TOKEN_RE = r"([A-Za-z0-9][A-Za-z0-9._\-]{7,199})"


def extrair_token(texto):
    texto = str(texto or "")
    if len(texto.encode()) > TXT_MAX_BYTES:
        raise ErroBitly("Texto grande demais (máximo 64 KB).")
    # BITLY=..., "access_token": "...", token: ... ou token sozinho.
    achado = re.search(
        r"(?:BITLY|access[_\s-]*token|token)[\"']?\s*[:=]\s*[\"']?"
        + _TOKEN_RE, texto, re.IGNORECASE)
    if not achado:
        limpo = texto.strip().strip("\"'")
        if re.fullmatch(_TOKEN_RE, limpo):
            return limpo
        raise ErroBitly(
            "Não achei o token do Bitly no texto. Cole BITLY=seu-token "
            "ou só o token.")
    return achado.group(1).strip(".,;")


def salvar_token(texto, origem="texto colado"):
    token = extrair_token(texto)
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    agora = int(time.time())
    doc.update({
        "bitly_cifrado": mercadopago._cifrar(token),
        "bitly_origem": str(origem)[:40],
        "bitly_salvas_em": agora,
        "bitly_salvas_em_br": time.strftime(
            "%d/%m/%Y às %H:%M:%S", time.localtime(agora)),
    })
    db.salvar_configuracao(doc)
    with _LOCK:
        _CACHE.clear()
    return status_configuracao()


def apagar_token_salvo():
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    for chave in list(doc):
        if chave.startswith("bitly_"):
            doc.pop(chave)
    if doc:
        db.salvar_configuracao(doc)
    else:
        db.apagar_configuracao()
    with _LOCK:
        _CACHE.clear()
    return status_configuracao()


def _host_normalizado(netloc, scheme=""):
    host = str(netloc or "").strip().lower().rstrip(".")
    for porta, esquema in ((":443", "https"), (":80", "http")):
        if host.endswith(porta) and scheme == esquema:
            return host[:-len(porta)]
    return host


def _host_proprio():
    """Host deste site: o da requisição ou o público configurado."""
    if has_request_context():
        return _host_normalizado(request.host, request.scheme)
    for variavel in ("RENDER_EXTERNAL_URL", "POKER_URL_PUBLICA"):
        bruto = (os.environ.get(variavel) or "").strip()
        if bruto:
            partes = urlparse(bruto)
            if partes.netloc:
                return _host_normalizado(partes.netloc, partes.scheme)
    return ""


def _link_do_proprio_host(link):
    if any(c in link for c in " \t\r\n\\"):
        return False
    try:
        partes = urlparse(link)
        _ = partes.port            # porta inválida levanta ValueError
    except ValueError:
        return False
    if partes.scheme not in ("http", "https") or not partes.hostname:
        return False
    if partes.username or partes.password:
        return False               # https://dono@outro-host/... não passa
    proprio = _host_proprio()
    return bool(proprio) and _host_normalizado(
        partes.netloc, partes.scheme) == proprio


def encurtar(link_longo):
    """Devolve (link, encurtado). Fallback: (link_longo, False).

    Só link do próprio host é encurtado (ver docstring do módulo);
    qualquer outro volta como veio, sem chamar a API do Bitly.
    """
    link_longo = str(link_longo or "").strip()
    if not _link_do_proprio_host(link_longo):
        return link_longo, False
    token = _token()
    if not token:
        return link_longo, False
    with _LOCK:
        curto = _CACHE.get(link_longo)
    if curto:
        return curto, True
    req = urllib.request.Request(
        API_BITLY,
        data=json.dumps({"long_url": link_longo}).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            dados = json.loads(resp.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, ValueError):
        return link_longo, False
    curto = str(dados.get("link") or "").strip()
    if not curto.startswith(("http://", "https://")):
        return link_longo, False
    with _LOCK:
        _CACHE[link_longo] = curto
    return curto, True
