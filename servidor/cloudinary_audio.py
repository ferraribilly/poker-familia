# -*- coding: utf-8 -*-
"""cloudinary_audio.py — Áudio das mensagens da mesa via Cloudinary.

Opcional de verdade: sem Cloudinary configurado, o chat continua
só texto e o botão de áudio avisa discretamente. Configuração,
nesta ordem (ambiente manda, salvo no admin completa):
  CLOUDINARY_CLOUD_NAME + CLOUDINARY_API_KEY +
     CLOUDINARY_API_SECRET (upload assinado no servidor; caminho
     principal, SEM preset)
  ou, opcional, CLOUDINARY_CLOUD_NAME +
     CLOUDINARY_UPLOAD_PRESET (nome de preset unsigned)
Credenciais salvas pelo admin ficam CIFRADAS no banco e nunca
voltam pra tela — só Configurada/Faltando.
"""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid

from . import mercadopago

CAMPOS = ("cloud_name", "upload_preset", "api_key", "api_secret")
ENV = {"cloud_name": "CLOUDINARY_CLOUD_NAME",
       "upload_preset": "CLOUDINARY_UPLOAD_PRESET",
       "api_key": "CLOUDINARY_API_KEY",
       "api_secret": "CLOUDINARY_API_SECRET"}
TXT_MAX_BYTES = 64 * 1024
AUDIO_MAX_BYTES = 5 * 1024 * 1024


class ErroCloudinary(Exception):
    pass


def _salvas():
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
    except Exception:
        return {}, {}
    bruto = mercadopago._decifrar(doc.get("cloudinary_cifrado"))
    try:
        dados = json.loads(bruto) if bruto else {}
    except Exception:
        dados = {}
    return {c: str(dados.get(c) or "") for c in CAMPOS}, doc


def configuracao():
    salvas, _ = _salvas()
    return {c: (os.environ.get(ENV[c], "").strip() or salvas.get(c, ""))
            for c in CAMPOS}


def caminho():
    """Como o upload vai sair: assinado manda quando há key+secret.

    Assim, mesmo se CLOUDINARY_UPLOAD_PRESET estiver preenchido
    (por engano com API key/secret), o áudio usa o caminho certo.
    Preset é só alternativa opcional quando não há key+secret.
    """
    cfg = configuracao()
    if not cfg["cloud_name"]:
        return ""
    if cfg["api_key"] and cfg["api_secret"]:
        return "assinado"
    if cfg["upload_preset"]:
        return "preset"
    return ""


def ativo():
    return bool(caminho())


def status_configuracao():
    salvas, doc = _salvas()
    cfg = configuracao()
    variaveis = []
    for campo in CAMPOS:
        no_env = bool(os.environ.get(ENV[campo], "").strip())
        variaveis.append({
            "nome": ENV[campo], "configurada": bool(cfg[campo]),
            "opcional": campo == "upload_preset",
            "fonte": ("ambiente" if no_env else
                      "salva no banco" if salvas.get(campo) else "")})
    ligado = ativo()
    return {
        "ativo": ligado,
        "modo_rotulo": ("Áudio ligado (Cloudinary)" if ligado
                        else "Sem áudio (Cloudinary não configurado)"),
        "caminho": caminho(),
        "caminho_rotulo": (
            "Upload assinado com API Key + API Secret (sem preset)"
            if caminho() == "assinado" else
            "Upload pelo preset unsigned (opcional)"
            if caminho() == "preset" else
            "Falta CLOUDINARY_CLOUD_NAME + API Key + API Secret "
            "(preset é opcional)"),
        "variaveis": variaveis,
        "salvas_no_banco": any(salvas.values()),
        "salvas_em_br": str(doc.get("cloudinary_salvas_em_br", ""))[:40],
    }


_ROTULOS = {
    "cloud_name": r"CLOUDINARY_CLOUD_NAME|cloud[_\s-]*name",
    "upload_preset": r"CLOUDINARY_UPLOAD_PRESET|upload[_\s-]*preset",
    "api_key": r"CLOUDINARY_API_KEY|api[_\s-]*key",
    "api_secret": r"CLOUDINARY_API_SECRET|api[_\s-]*secret",
}
_VALOR = r"([A-Za-z0-9][A-Za-z0-9._\-]{1,199})"


def extrair_credenciais(texto):
    texto = str(texto or "")
    if len(texto.encode()) > TXT_MAX_BYTES:
        raise ErroCloudinary("Texto grande demais (máximo 64 KB).")
    dados = {}
    for campo, rotulos in _ROTULOS.items():
        achado = re.search(
            r"(?:%s)[\"']?\s*[:=]\s*[\"']?%s" % (rotulos, _VALOR),
            texto, re.IGNORECASE)
        dados[campo] = achado.group(1).strip(".,;") if achado else ""
    if not dados["cloud_name"]:
        raise ErroCloudinary(
            "Não achei cloud_name no texto. Cole cloud_name + "
            "api_key + api_secret do Cloudinary (preset é opcional).")
    if not dados["upload_preset"] and not (
            dados["api_key"] and dados["api_secret"]):
        raise ErroCloudinary(
            "Falta api_key + api_secret do Cloudinary "
            "(upload_preset unsigned é só alternativa opcional).")
    return dados


def salvar_credenciais(texto, origem="texto colado"):
    dados = extrair_credenciais(texto)
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    agora = int(time.time())
    doc.update({
        "cloudinary_cifrado": mercadopago._cifrar(json.dumps(dados)),
        "cloudinary_origem": str(origem)[:40],
        "cloudinary_salvas_em": agora,
        "cloudinary_salvas_em_br": time.strftime(
            "%d/%m/%Y às %H:%M:%S", time.localtime(agora)),
    })
    db.salvar_configuracao(doc)
    return status_configuracao()


def apagar_credenciais_salvas():
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    for chave in list(doc):
        if chave.startswith("cloudinary_"):
            doc.pop(chave)
    if doc:
        db.salvar_configuracao(doc)
    else:
        db.apagar_configuracao()
    return status_configuracao()


def upload_audio(dados, nome_arquivo="audio.webm", mime="audio/webm"):
    """Sobe o áudio (resource_type video no Cloudinary) e devolve a URL."""
    cfg = configuracao()
    if not ativo():
        raise ErroCloudinary(
            "Áudio indisponível: Cloudinary não configurado.")
    if not dados or len(dados) > AUDIO_MAX_BYTES:
        raise ErroCloudinary("Áudio vazio ou grande demais (máx. 5 MB).")
    campos = {"folder": "poker-audios"}
    if caminho() == "preset":
        campos["upload_preset"] = cfg["upload_preset"]
    else:
        timestamp = str(int(time.time()))
        campos["timestamp"] = timestamp
        assinatura_base = "&".join(
            f"{k}={campos[k]}" for k in sorted(campos))
        campos["signature"] = hashlib.sha1(
            (assinatura_base + cfg["api_secret"]).encode()).hexdigest()
        campos["api_key"] = cfg["api_key"]
    fronteira = "----poker" + uuid.uuid4().hex
    corpo = b""
    for nome, valor in campos.items():
        corpo += (f"--{fronteira}\r\nContent-Disposition: form-data; "
                  f'name="{nome}"\r\n\r\n{valor}\r\n').encode()
    nome_seguro = re.sub(r"[^A-Za-z0-9._-]", "_",
                         str(nome_arquivo or "audio.webm"))[:80]
    corpo += (f"--{fronteira}\r\nContent-Disposition: form-data; "
              f'name="file"; filename="{nome_seguro}"\r\n'
              f"Content-Type: {mime or 'audio/webm'}\r\n\r\n").encode()
    corpo += dados + f"\r\n--{fronteira}--\r\n".encode()
    url = ("https://api.cloudinary.com/v1_1/"
           f"{cfg['cloud_name']}/video/upload")
    req = urllib.request.Request(url, data=corpo, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={fronteira}"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            retorno = json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detalhe = ""
        try:
            bruto = json.loads(exc.read().decode() or "{}")
            detalhe = str((bruto.get("error") or {}).get("message") or "")
        except Exception:
            pass
        raise ErroCloudinary(
            "Cloudinary recusou o áudio"
            + (f": {detalhe}" if detalhe else "."))
    except Exception:
        raise ErroCloudinary(
            "Não consegui enviar o áudio pro Cloudinary agora.")
    segura = str(retorno.get("secure_url") or "")
    if not segura.startswith("https://res.cloudinary.com/"):
        raise ErroCloudinary("Cloudinary não devolveu o áudio.")
    return segura
