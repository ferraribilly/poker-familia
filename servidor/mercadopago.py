# -*- coding: utf-8 -*-
"""
mercadopago.py — Mercado Pago em MODO TESTE na compra de saldo.

Checkout transparente (Pix e cartão de teste) pela API de
pagamentos. Credenciais de TESTE, nesta ordem:
  1. ambiente (Render): MP_ACCESS_TOKEN_TESTE / MP_PUBLIC_KEY_TESTE
  2. salvas pelo admin na Configuração (colar o retorno do MP ou
     enviar o .txt): ficam CIFRADAS na coleção configuracao_poker
     do Mongo (chave derivada de segredo do ambiente, nunca do
     código) e nunca voltam para a tela — só "Configurada".
Sem token + public key, o Poker mantém a compra simulada e avisa.

O webhook NÃO mora aqui: notification_url aponta para o servidor
que o William já tem. Aqui o saldo só cai depois de CONSULTAR o
pagamento na API e ver status "approved" com valor/referência
batendo — nunca pela palavra do navegador nem pelo webhook.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request

API = "https://api.mercadopago.com"
NOTIFICATION_URL = (
    "https://wfsvp.onrender.com/checkout_trasparente/notificacoes")
TXT_MAX_BYTES = 64 * 1024  # txt de credenciais é pequeno; acima, recusa
# Split de venda (marketplace): conta extra é a vendedora (token
# OAuth dela); application_fee de 50% vai pra conta principal
# (dona da aplicação), conforme doc oficial do checkout
# transparente em marketplace.
SPLIT_PERCENTUAL = 50


class ErroMercadoPago(Exception):
    """Erro da API do MP com mensagem pronta p/ mostrar na tela."""


# ------------------------------------------- credenciais salvas (Mongo)
def _chave_cifra():
    """Chave p/ cifrar as credenciais salvas, derivada de segredo do
    ambiente (POKER_CHAVE_CONFIG, senão MONGO_URI, senão a senha do
    admin). Nunca fica no código nem no banco."""
    segredo = (os.environ.get("POKER_CHAVE_CONFIG", "")
               or os.environ.get("MONGO_URI", "")
               or os.environ.get("POKER_SENHA_ADMIN", ""))
    if not segredo:
        return None
    return hashlib.sha256(
        ("poker-config-mp:" + segredo).encode()).digest()


def _cifrar(texto):
    chave = _chave_cifra()
    if chave is None:
        raise ErroMercadoPago(
            "Sem segredo no ambiente para cifrar as credenciais. "
            "Defina POKER_SENHA_ADMIN (ou MONGO_URI) no Render.")
    nonce = secrets.token_bytes(16)
    dados = texto.encode()
    fluxo = b""
    contador = 0
    while len(fluxo) < len(dados):
        fluxo += hmac.new(chave, nonce + contador.to_bytes(4, "big"),
                          hashlib.sha256).digest()
        contador += 1
    cifrado = bytes(a ^ b for a, b in zip(dados, fluxo))
    etiqueta = hmac.new(chave, b"tag" + nonce + cifrado,
                        hashlib.sha256).digest()
    return base64.b64encode(nonce + etiqueta + cifrado).decode()


def _decifrar(pacote):
    chave = _chave_cifra()
    if chave is None or not pacote:
        return ""
    try:
        bruto = base64.b64decode(str(pacote).encode())
        nonce, etiqueta, cifrado = bruto[:16], bruto[16:48], bruto[48:]
        esperada = hmac.new(chave, b"tag" + nonce + cifrado,
                            hashlib.sha256).digest()
        if not hmac.compare_digest(etiqueta, esperada):
            return ""  # adulterado ou segredo do ambiente trocou
        fluxo = b""
        contador = 0
        while len(fluxo) < len(cifrado):
            fluxo += hmac.new(
                chave, nonce + contador.to_bytes(4, "big"),
                hashlib.sha256).digest()
            contador += 1
        return bytes(a ^ b for a, b in zip(cifrado, fluxo)).decode()
    except Exception:
        return ""


def _salvas():
    """Credenciais salvas pelo admin, já decifradas (só servidor)."""
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
    except Exception:
        return "", "", {}
    return (_decifrar(doc.get("access_token_cifrado")),
            _decifrar(doc.get("public_key_cifrada")), doc)


def access_token():
    return (os.environ.get("MP_ACCESS_TOKEN_TESTE", "").strip()
            or _salvas()[0])


def public_key():
    chave = (os.environ.get("MP_PUBLIC_KEY_TESTE", "").strip()
             or _salvas()[1])
    if chave:
        return chave
    extras = _contas_extras()
    return extras[0]["public_key"] if extras else ""


def metodos():
    """Pix/cartão ligados pelo admin (salvo no Mongo).

    Sem nada salvo, os dois ligados. Pelo menos um sempre ligado:
    documento inválido/com os dois desligados volta pros dois."""
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
        salvos = doc.get("mp_metodos")
    except Exception:
        salvos = None
    if not isinstance(salvos, dict):
        return {"pix": True, "cartao": True}
    pix = salvos.get("pix") is not False
    cartao = salvos.get("cartao") is not False
    if not pix and not cartao:
        return {"pix": True, "cartao": True}
    return {"pix": pix, "cartao": cartao}


def salvar_metodos(pix, cartao):
    """Liga/desliga Pix e cartão no checkout; pelo menos um ligado.

    Salva em configuracao_poker.mp_metodos (Mongo), preservando
    credenciais e o resto da configuração."""
    pix, cartao = bool(pix), bool(cartao)
    if not pix and not cartao:
        raise ErroMercadoPago(
            "Pelo menos um método precisa ficar ligado: "
            "Pix ou cartão.")
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    doc["mp_metodos"] = {"pix": pix, "cartao": cartao}
    db.salvar_configuracao(doc)
    return metodos()


def ativo():
    """MP teste liga com a conta principal (token + public key do
    ambiente ou salvas) ou com pelo menos uma conta extra."""
    principal = bool(
        (os.environ.get("MP_ACCESS_TOKEN_TESTE", "").strip()
         or _salvas()[0])
        and (os.environ.get("MP_PUBLIC_KEY_TESTE", "").strip()
             or _salvas()[1]))
    return principal or bool(_contas_extras())


def status_configuracao():
    """Foto da configuração p/ o admin: só sim/não e fonte, nunca valores."""
    token_env = bool(os.environ.get("MP_ACCESS_TOKEN_TESTE", "").strip())
    chave_env = bool(os.environ.get("MP_PUBLIC_KEY_TESTE", "").strip())
    token_salvo, chave_salva, doc = _salvas()
    token = token_env or bool(token_salvo)
    chave = chave_env or bool(chave_salva)
    ligado = ativo()
    return {
        "modo": "teste" if ligado else "simulacao",
        "modo_rotulo": ("Mercado Pago em modo teste" if ligado
                        else "Simulação (sem Mercado Pago)"),
        "ativo": ligado,
        "variaveis": [
            {"nome": "MP_ACCESS_TOKEN_TESTE", "configurada": token,
             "fonte": ("ambiente" if token_env else
                       "salva no banco" if token_salvo else "")},
            {"nome": "MP_PUBLIC_KEY_TESTE", "configurada": chave,
             "fonte": ("ambiente" if chave_env else
                       "salva no banco" if chave_salva else "")},
        ],
        "salvas_no_banco": bool(token_salvo or chave_salva),
        "salvas_em_br": str(doc.get("salvas_em_br", ""))[:40],
        "webhook_url": NOTIFICATION_URL,
        "metodos": metodos(),
        "contas": contas_publicas(incluir_public_key=False),
        "split_percentual": SPLIT_PERCENTUAL,
    }


# ------------------------------------------- ler o retorno/txt do MP
_ROTULOS_TOKEN = (
    r"MP_ACCESS_TOKEN_TESTE|access[_\s-]*token|acess[_\s-]*token|"
    r"token\s+de\s+acesso")
_ROTULOS_CHAVE = (
    r"MP_PUBLIC_KEY_TESTE|public[_\s-]*key|chave\s+p[uú]blica")
_VALOR = r"([A-Za-z0-9][A-Za-z0-9._\-]{7,199})"


def _buscar_rotulo(texto, rotulos):
    padrao = re.compile(
        r"(?:%s)[\"']?\s*[:=]\s*[\"']?%s" % (rotulos, _VALOR),
        re.IGNORECASE)
    achado = padrao.search(texto)
    return achado.group(1).strip(".,;") if achado else ""


def extrair_credenciais(texto):
    """Acha access_token e public_key num texto colado ou txt do MP.

    Aceita retorno JSON ({"access_token": "...", "public_key": ...}),
    linhas NOME=valor / NOME: valor e os nomes em português. Sem
    rótulo, só aceita se houver exatamente um token TEST-/APP_USR-
    para cada papel pelo formato conhecido do MP.
    """
    texto = str(texto or "")
    if len(texto.encode()) > TXT_MAX_BYTES:
        raise ErroMercadoPago(
            "Texto grande demais (máximo 64 KB). Cole só o retorno "
            "com as credenciais do Mercado Pago.")
    token = _buscar_rotulo(texto, _ROTULOS_TOKEN)
    chave = _buscar_rotulo(texto, _ROTULOS_CHAVE)
    if not token or not chave:
        # Formatos conhecidos: access token TEST-...-... / APP_USR-...
        # com vários trechos; public key TEST-/APP_USR- curta (uuid).
        candidatos = re.findall(
            r"\b(?:TEST|APP_USR)-[A-Za-z0-9][A-Za-z0-9._\-]{7,199}",
            texto)
        for cand in candidatos:
            if not token and cand.count("-") >= 3 and len(cand) > 40:
                token = cand
            elif not chave and cand != token:
                chave = cand
    faltando = []
    if not token:
        faltando.append("access_token")
    if not chave:
        faltando.append("public_key")
    if faltando:
        raise ErroMercadoPago(
            "Não achei " + " e ".join(faltando) + " no texto. Cole o "
            "retorno completo do Mercado Pago (com access_token e "
            "public_key) ou envie o .txt das credenciais.")
    if token == chave:
        raise ErroMercadoPago(
            "Access token e public key vieram iguais; confira o "
            "retorno do Mercado Pago e tente de novo.")
    return token, chave


def salvar_credenciais(texto, origem="texto colado"):
    """Extrai, cifra e salva no banco (Mongo). Nunca devolve valores."""
    token, chave = extrair_credenciais(texto)
    from . import banco
    agora = int(time.time())
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    doc.update({
        "access_token_cifrado": _cifrar(token),
        "public_key_cifrada": _cifrar(chave),
        "origem": str(origem)[:40],
        "salvas_em": agora,
        "salvas_em_br": time.strftime(
            "%d/%m/%Y às %H:%M:%S", time.localtime(agora)),
    })
    db.salvar_configuracao(doc)
    return status_configuracao()


def apagar_credenciais_salvas():
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    for chave in ("access_token_cifrado", "public_key_cifrada",
                  "origem", "salvas_em", "salvas_em_br"):
        doc.pop(chave, None)
    if doc:
        db.salvar_configuracao(doc)
    else:
        db.apagar_configuracao()
    return status_configuracao()


# --------------------------------- contas extras (split de 50%)
def _contas_extras(doc=None):
    """Contas MP extras salvas pelo admin, decifradas (só servidor).

    Cada upload vira Conta 1, Conta 2... (número nunca reaproveita).
    Ficam cifradas em configuracao_poker.mp_contas (Mongo)."""
    if doc is None:
        try:
            from . import banco
            doc = banco.get_banco().buscar_configuracao() or {}
        except Exception:
            return []
    contas = []
    for item in doc.get("mp_contas") or []:
        if not isinstance(item, dict):
            continue
        token = _decifrar(item.get("access_token_cifrado"))
        chave = _decifrar(item.get("public_key_cifrada"))
        if not token or not chave:
            continue
        contas.append({
            "id": str(item.get("id") or "")[:40],
            "numero": int(item.get("numero") or 0),
            "nome": str(item.get("nome") or "")[:40],
            "access_token": token, "public_key": chave,
            "principal": False,
            "salvas_em_br": str(item.get("salvas_em_br") or "")[:40],
        })
    contas.sort(key=lambda c: c["numero"])
    return [c for c in contas if c["id"]]


def contas_publicas(incluir_public_key=True):
    """Contas pra escolher no checkout/admin: id + nome, sem valores
    de credencial. Public key vai junto (é pública, o Brick usa)."""
    contas = []
    if (os.environ.get("MP_ACCESS_TOKEN_TESTE", "").strip()
            or _salvas()[0]) and (
            os.environ.get("MP_PUBLIC_KEY_TESTE", "").strip()
            or _salvas()[1]):
        contas.append({"id": "principal", "numero": 0,
                       "nome": "Conta principal", "principal": True,
                       "public_key": public_key()
                       if incluir_public_key else "",
                       "salvas_em_br": ""})
    for conta in _contas_extras():
        contas.append({"id": conta["id"], "numero": conta["numero"],
                       "nome": conta["nome"] or
                       f"Conta {conta['numero']}",
                       "principal": False,
                       "public_key": conta["public_key"]
                       if incluir_public_key else "",
                       "salvas_em_br": conta["salvas_em_br"]})
    return contas


def conta_por_id(conta_id):
    """Conta escolhida no checkout, com token (só servidor) ou None."""
    conta_id = str(conta_id or "").strip()
    if conta_id in ("", "principal"):
        if access_token() and public_key():
            return {"id": "principal", "nome": "Conta principal",
                    "access_token": access_token(),
                    "public_key": public_key(), "principal": True}
        if conta_id == "principal":
            return None
        extras = _contas_extras()
        return extras[0] if extras else None
    for conta in _contas_extras():
        if conta["id"] == conta_id:
            conta["nome"] = conta["nome"] or f"Conta {conta['numero']}"
            return conta
    return None


def application_fee(preco_centavos):
    """Split de 50%: application_fee (checkout transparente) que
    vai pra conta principal; o resto fica na conta escolhida."""
    return round(int(preco_centavos) * SPLIT_PERCENTUAL / 100) / 100


def adicionar_conta(texto, origem="upload de txt", nome=""):
    """Upload/colar credenciais de mais uma conta MP (Conta 1, 2...).

    Salva cifrado no Mongo; nunca devolve valores. Conta repetida
    (mesmo token da principal ou de outra extra) é recusada."""
    token, chave = extrair_credenciais(texto)
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    if token == access_token() or any(
            token == c["access_token"] for c in _contas_extras(doc)):
        raise ErroMercadoPago(
            "Essa conta já está cadastrada. Envie o .txt de outra "
            "conta Mercado Pago.")
    salvas = [c for c in doc.get("mp_contas") or []
              if isinstance(c, dict)]
    numero = max([int(c.get("numero") or 0) for c in salvas],
                 default=0) + 1
    agora = int(time.time())
    nome = " ".join(str(nome or "").split())[:40] or f"Conta {numero}"
    salvas.append({
        "id": "conta-" + secrets.token_hex(6), "numero": numero,
        "nome": nome,
        "access_token_cifrado": _cifrar(token),
        "public_key_cifrada": _cifrar(chave),
        "origem": str(origem)[:40], "salvas_em": agora,
        "salvas_em_br": time.strftime(
            "%d/%m/%Y às %H:%M:%S", time.localtime(agora)),
    })
    doc["mp_contas"] = salvas
    db.salvar_configuracao(doc)
    return status_configuracao()


def apagar_conta(conta_id):
    """Apaga uma conta extra pelo id (principal não apaga aqui)."""
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    antes = [c for c in doc.get("mp_contas") or []
             if isinstance(c, dict)]
    depois = [c for c in antes
              if str(c.get("id") or "") != str(conta_id or "")]
    if len(depois) == len(antes):
        raise ErroMercadoPago("Conta não encontrada.")
    if depois:
        doc["mp_contas"] = depois
    else:
        doc.pop("mp_contas", None)
    db.salvar_configuracao(doc)
    return status_configuracao()


def _chamar(metodo, caminho, corpo=None, idempotencia="",
            device_id="", token=""):
    """Chama a API do MP; devolve o JSON ou levanta ErroMercadoPago.

    device_id (security.js) vai no header X-meli-session-id, que é
    onde o antifraude do MP lê o deviceId no checkout transparente.
    """
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(
        API + caminho, data=dados, method=metodo,
        headers={
            "Authorization": "Bearer " + (token or access_token()),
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
                codigo = str(causas[0].get("code") or "")
                if codigo:
                    detalhe = f"{detalhe} (código {codigo})"
        except Exception:
            pass
        raise ErroMercadoPago(
            f"Mercado Pago recusou a operação (HTTP {exc.code})"
            + (f": {detalhe}" if detalhe else ".")
            + " Confira os dados/cartão de teste e tente de novo.")
    except Exception:
        raise ErroMercadoPago(
            "Não consegui falar com o Mercado Pago agora. "
            "Nenhum saldo foi creditado; tente de novo.")


def criar_pagamento(corpo, idempotencia="", device_id="", token=""):
    """POST /v1/payments (Pix ou cartão tokenizado pelo Brick).

    Conta extra: token dela (vendedora) + application_fee de 50%
    no corpo = split pra conta principal."""
    return _chamar("POST", "/v1/payments", corpo,
                   idempotencia=idempotencia, device_id=device_id,
                   token=token)


def _emv_campos(payload):
    """Lê os campos TLV do copia e cola Pix (BR Code/EMV)."""
    campos, i, texto = {}, 0, str(payload or "")
    while i + 4 <= len(texto):
        campo, tam = texto[i:i + 2], texto[i + 2:i + 4]
        if not tam.isdigit():
            break
        fim = i + 4 + int(tam)
        if fim > len(texto):
            break
        campos[campo] = texto[i + 4:fim]
        i = fim
    return campos


def recebedor_do_qr(qr_code):
    """Nome (59) e cidade (60) do recebedor dentro do próprio Pix:
    é o nome que o banco mostra pra quem vai pagar."""
    campos = _emv_campos(qr_code)
    return {"nome": str(campos.get("59") or "").strip()[:60],
            "cidade": str(campos.get("60") or "").strip()[:40]}


_RECEBEDOR_CACHE = {}


def recebedor_conta(token=""):
    """Dono da conta Mercado Pago (GET /users/me), com cache.

    Só nome/empresa e apelido da conta — nunca documento. Se a API
    não responder, devolve vazio e o Pix segue sem travar.
    """
    token = token or access_token()
    if not token:
        return {}
    chave = hashlib.sha256(token.encode()).hexdigest()
    if chave in _RECEBEDOR_CACHE:
        return _RECEBEDOR_CACHE[chave]
    dados = {}
    try:
        conta = _chamar("GET", "/users/me", token=token)
        nome = " ".join(str(conta.get(c) or "").strip()
                        for c in ("first_name", "last_name")).strip()
        empresa = conta.get("company") or {}
        dados = {
            "nome": (str(empresa.get("corporate_name") or "").strip()
                     or nome)[:60],
            "conta": str(conta.get("nickname") or "").strip()[:40],
        }
    except Exception:
        dados = {}
    _RECEBEDOR_CACHE[chave] = dados
    return dados


def dados_recebedor(qr_code, token=""):
    """Recebedor pra mostrar acima do QR: nome do Pix primeiro,
    dono da conta como reserva."""
    do_qr = recebedor_do_qr(qr_code)
    da_conta = recebedor_conta(token) if not do_qr["nome"] else {}
    return {"nome": do_qr["nome"] or da_conta.get("nome", ""),
            "cidade": do_qr["cidade"],
            "conta": da_conta.get("conta", "")}


def estornar_pagamento(pagamento_id, token=""):
    """POST /v1/payments/<id>/refunds: estorno total na conta que
    recebeu (token dela). Idempotência fixa por pagamento: repetir
    a chamada não estorna duas vezes."""
    pid = "".join(c for c in str(pagamento_id or "") if c.isdigit())
    if not pid:
        raise ErroMercadoPago("Pagamento não encontrado.")
    return _chamar("POST", f"/v1/payments/{pid}/refunds", {},
                   idempotencia=f"estorno-{pid}", token=token)


def consultar_pagamento(pagamento_id, token=""):
    """GET /v1/payments/<id>: a verdade sobre o status."""
    pid = "".join(c for c in str(pagamento_id or "") if c.isdigit())
    if not pid:
        raise ErroMercadoPago("Pagamento não encontrado.")
    return _chamar("GET", f"/v1/payments/{pid}", token=token)
