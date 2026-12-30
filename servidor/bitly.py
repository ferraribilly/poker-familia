# -*- coding: utf-8 -*-
"""
bitly.py — Encurta o link de compartilhar (admin/jogo) pelo Bitly.

O token vem só da variável de ambiente BITLY (Render). O valor
nunca aparece em tela, resposta, log ou Git. Sem BITLY, com erro
da API ou link fora do padrão, devolve o link normal (fallback):
compartilhar nunca quebra por causa do encurtador.
"""
import json
import os
import threading
import urllib.error
import urllib.request

API_BITLY = "https://api-ssl.bitly.com/v4/shorten"
_LOCK = threading.Lock()
_CACHE = {}  # link longo -> link curto (só sucessos)


def _token():
    return (os.environ.get("BITLY") or "").strip()


def configurado():
    return bool(_token())


def encurtar(link_longo):
    """Devolve (link, encurtado). Fallback: (link_longo, False)."""
    link_longo = str(link_longo or "").strip()
    if not link_longo.startswith(("http://", "https://")):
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
