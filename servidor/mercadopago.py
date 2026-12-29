# -*- coding: utf-8 -*-
"""
mercadopago.py — Mercado Pago em MODO TESTE na compra de saldo.

Checkout transparente (Pix e cartão de teste) pela API de
pagamentos. Credenciais SÓ do ambiente (Render), nunca do código:
  MP_ACCESS_TOKEN_TESTE  access token de TESTE (servidor)
  MP_PUBLIC_KEY_TESTE    public key de TESTE (vai p/ o navegador)
Sem as duas, o Poker mantém a compra simulada atual e avisa na tela.

O webhook NÃO mora aqui: notification_url aponta para o servidor
que o William já tem. Aqui o saldo só cai depois de CONSULTAR o
pagamento na API e ver status "approved" com valor/referência
batendo — nunca pela palavra do navegador nem pelo webhook.
"""
import json
import os
import urllib.error
import urllib.request

API = "https://api.mercadopago.com"
NOTIFICATION_URL = (
    "https://wfsvp.onrender.com/checkout_trasparente/notificacoes")


class ErroMercadoPago(Exception):
    """Erro da API do MP com mensagem pronta p/ mostrar na tela."""


def access_token():
    return os.environ.get("MP_ACCESS_TOKEN_TESTE", "").strip()


def public_key():
    return os.environ.get("MP_PUBLIC_KEY_TESTE", "").strip()


def ativo():
    """MP teste só liga com token E public key no ambiente."""
    return bool(access_token() and public_key())


def status_configuracao():
    """Foto da configuração p/ o admin: só sim/não, nunca valores."""
    token = bool(access_token())
    chave = bool(public_key())
    ligado = token and chave
    return {
        "modo": "teste" if ligado else "simulacao",
        "modo_rotulo": ("Mercado Pago em modo teste" if ligado
                        else "Simulação (sem Mercado Pago)"),
        "ativo": ligado,
        "variaveis": [
            {"nome": "MP_ACCESS_TOKEN_TESTE", "configurada": token},
            {"nome": "MP_PUBLIC_KEY_TESTE", "configurada": chave},
        ],
        "webhook_url": NOTIFICATION_URL,
    }


def _chamar(metodo, caminho, corpo=None, idempotencia="",
            device_id=""):
    """Chama a API do MP; devolve o JSON ou levanta ErroMercadoPago.

    device_id (security.js) vai no header X-meli-session-id, que é
    onde o antifraude do MP lê o deviceId no checkout transparente.
    """
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(
        API + caminho, data=dados, method=metodo,
        headers={
            "Authorization": "Bearer " + access_token(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
    if idempotencia:
        req.add_header("X-Idempotency-Key", idempotencia[:64])
    device = "".join(c for c in str(device_id or "")
                     if c.isalnum() or c in "-_")[:128]
    if device:
        req.add_header("X-meli-session-id", device)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detalhe = ""
        try:
            bruto = json.loads(exc.read().decode() or "{}")
            detalhe = str(bruto.get("message") or "")
            causas = bruto.get("cause") or []
            if causas and isinstance(causas[0], dict):
                detalhe = str(causas[0].get("description")
                              or detalhe)
        except Exception:
            pass
        raise ErroMercadoPago(
            "Mercado Pago recusou o pagamento de teste"
            + (f": {detalhe}" if detalhe else ".")
            + " Confira os dados/cartão de teste e tente de novo.")
    except Exception:
        raise ErroMercadoPago(
            "Não consegui falar com o Mercado Pago agora. "
            "Nenhum saldo foi creditado; tente de novo.")


def criar_pagamento(corpo, idempotencia="", device_id=""):
    """POST /v1/payments (Pix ou cartão tokenizado pelo Brick)."""
    return _chamar("POST", "/v1/payments", corpo,
                   idempotencia=idempotencia, device_id=device_id)


def consultar_pagamento(pagamento_id):
    """GET /v1/payments/<id>: a verdade sobre o status."""
    pid = "".join(c for c in str(pagamento_id or "") if c.isdigit())
    if not pid:
        raise ErroMercadoPago("Pagamento não encontrado.")
    return _chamar("GET", f"/v1/payments/{pid}")
