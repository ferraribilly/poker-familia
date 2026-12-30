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
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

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
