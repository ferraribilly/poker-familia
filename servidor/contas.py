# -*- coding: utf-8 -*-
"""
contas.py — Registro, login, sessão, perfil e foto de perfil.

Regras de segurança (simples, mas de verdade):
- Senha NUNCA fica em texto puro: só hash PBKDF2-SHA256 com salt único.
- O token de login que vai no cookie também só é guardado como hash
  (SHA-256) no banco; se o banco vazar, ninguém entra com ele.
- Sem login não entra: as rotas chamam conta_atual() e barram quem
  não tem sessão válida. Não existe mais visitante.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time

from flask import request

from . import banco, carteira
from .configuracao import SESSION_DAYS, START_CHIPS, avatar_valido

FOTO_MAX_BYTES = 1_500_000   # foto de perfil: no máximo ~1,5 MB de upload
FOTO_LADO = 256              # foto é reduzida para 256x256 antes de guardar
# Bomba de imagem: arquivo pequeno que descomprime gigante. Limite
# conferido no cabeçalho, ANTES de decodificar/converter qualquer
# pixel. Foto de celular comum (12–24 MP) passa folgada.
FOTO_MAX_PIXELS = 25_000_000
FOTO_MAX_LADO = 10_000
FOTO_FORMATOS = ("JPEG", "PNG", "WEBP")
# Foto guardada (data URI): só jpeg/png/webp em base64 de verdade,
# nunca svg/html (XSS) nem data URI de outro tipo.
FOTO_DATA_URI_MAX = 400_000
FOTO_GUARDADA_MAX_PIXELS = 4_000_000
# Restauração local sem assinatura do servidor: o snapshot mora no
# aparelho e pode ser forjado (saldo inventado). Sem como confiar,
# o saldo restaurado é limitado a este teto razoável p/ demonstração
# (100x o inicial); snapshot assinado pelo servidor restaura inteiro.
RESTAURACAO_TETO_CENTAVOS = 100_000  # R$ 1.000,00


# ------------------------------------------------------------------ senha
def hash_senha(senha, salt=None):
    """Gera (salt, hash) da senha com PBKDF2. Salt novo a cada conta."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", senha.encode(),
                                 bytes.fromhex(salt), 200_000)
    return salt, digest.hex()


def senha_confere(senha, salt, esperado):
    """Compara a senha digitada com o hash guardado, em tempo constante."""
    if not salt or not esperado:
        return False
    _, digest = hash_senha(senha, salt)
    return hmac.compare_digest(digest, esperado)


def hash_token(token):
    """Hash do token de sessão (é isto que fica guardado no banco)."""
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ perfil
def _foto_valida(foto):
    """Foto guardada só se for data:image/jpeg|png|webp;base64 real.

    Confere formato, base64 estrito, assinatura do arquivo (magic
    bytes batendo com o tipo declarado) e dimensões pelo cabeçalho.
    SVG/HTML disfarçado, base64 quebrado ou bomba de pixels viram
    foto vazia — nunca entram no perfil nem voltam p/ tela.
    """
    if not isinstance(foto, str) or not foto \
            or len(foto) > FOTO_DATA_URI_MAX:
        return ""
    casamento = re.fullmatch(
        r"data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/]+={0,2})",
        foto)
    if not casamento:
        return ""
    tipo, b64 = casamento.groups()
    try:
        bruto = base64.b64decode(b64, validate=True)
    except (ValueError, base64.binascii.Error):
        return ""
    if not bruto or len(bruto) > FOTO_MAX_BYTES:
        return ""
    if tipo == "jpeg" and not bruto.startswith(b"\xff\xd8\xff"):
        return ""
    if tipo == "png" and not bruto.startswith(b"\x89PNG\r\n\x1a\n"):
        return ""
    if tipo == "webp" and not (bruto.startswith(b"RIFF")
                               and bruto[8:12] == b"WEBP"):
        return ""
    try:
        from PIL import Image
        with Image.open(io.BytesIO(bruto)) as imagem:
            if imagem.format != tipo.upper():
                return ""
            largura, altura = imagem.size
            if largura <= 0 or altura <= 0 \
                    or largura > FOTO_MAX_LADO or altura > FOTO_MAX_LADO \
                    or largura * altura > FOTO_GUARDADA_MAX_PIXELS:
                return ""
    except Exception:
        return ""
    return foto


def perfil_limpo(dados=None, base=None):
    """Monta o perfil só com campos conhecidos e valores sãos.

    Perfil = saldo TOTAL em centavos de R$ (começa R$ 10,00:
    entra comprando com a carteira simulada), XP, estatísticas, avatar
    pronto escolhido, foto (data URI pequena ou vazio), dia do último
    bônus, o saldo ainda fora da pilha (guardado, modelo antigo)
    e o histórico de saques Pix simulados. Saque Pix baixa o saldo
    total de verdade: sacou, saiu.
    """
    dados = dados if isinstance(dados, dict) else {}
    base = base if isinstance(base, dict) else {}

    def inteiro(chave, padrao, teto=100_000_000):
        try:
            return max(0, min(teto, int(dados.get(chave, base.get(chave, padrao)))))
        except (TypeError, ValueError):
            return padrao

    stats_in = dados.get("stats") if isinstance(dados.get("stats"), dict) else {}
    stats_base = base.get("stats") if isinstance(base.get("stats"), dict) else {}
    stats = {}
    for chave in ("maos", "vitorias", "maiorPremio", "compras"):
        try:
            stats[chave] = max(0, min(100_000_000,
                                      int(stats_in.get(chave, stats_base.get(chave, 0)))))
        except (TypeError, ValueError):
            stats[chave] = 0

    # Histórico de saques simulados: só registros no formato conhecido.
    saques_in = dados.get("saques", base.get("saques", []))
    saques = []
    if isinstance(saques_in, list):
        for item in saques_in[-50:]:
            if not isinstance(item, dict):
                continue
            try:
                saques.append({
                    "id": str(item.get("id", ""))[:20],
                    "tipo": (item.get("tipo") if item.get("tipo") in
                             ("saque", "volta", "saque_pix") else "saque"),
                    "valor": max(0, min(100_000_000, int(item.get("valor", 0)))),
                    "sala": str(item.get("sala", ""))[:12],
                    "mesa_depois": max(0, int(item.get("mesa_depois", 0))),
                    "guardado_depois": max(0, int(item.get("guardado_depois", 0))),
                    "saldo_depois": max(0, int(item.get("saldo_depois", 0))),
                    "chave_pix_mascarada": str(
                        item.get("chave_pix_mascarada", ""))[:80],
                    "quando": max(0, int(item.get("quando", 0))),
                })
            except (TypeError, ValueError):
                continue
    # Só foto jpeg/png/webp em base64 de verdade (sem svg/html).
    foto = _foto_valida(dados.get("foto", base.get("foto", "")))
    return {
        "saldo": inteiro("saldo", START_CHIPS),
        "xp": inteiro("xp", 0),
        "stats": stats,
        "avatar": avatar_valido(dados.get("avatar", base.get("avatar"))),
        "foto": foto,
        "bonus_dia": str(dados.get("bonus_dia", base.get("bonus_dia", "")))[:40],
        "codigo_afiliado": "".join(c for c in str(dados.get("codigo_afiliado", base.get("codigo_afiliado", ""))).upper() if c.isalnum())[:12],
        "guardado": inteiro("guardado", 0),
        "saques": saques,
    }


def conta_publica(conta):
    """O que pode ir para o navegador (nunca salt nem hash da senha).

    Inclui a carteira simulada (coleção carteira_poker) para o topo
    mostrar o saldo único em R$.
    """
    perfil = dict(conta["perfil"])
    # Registro antigo/forjado com foto svg/html não volta p/ tela.
    perfil["foto"] = _foto_valida(perfil.get("foto", ""))
    return {
        "usuario": conta["usuario"],
        "nome": conta["nome"],
        "perfil": perfil,
        "carteira": carteira.carteira_publica(conta),
        "criada_em": conta.get("criada_em"),
    }


# ------------------------------------------------------------------ foto
def processar_foto(arquivo):
    """Valida e reduz a foto enviada. Devolve (data_uri, erro).

    Aceita JPG/PNG/WebP pequeno, corta no centro em quadrado e reduz
    para 256x256 em JPEG, para guardar leve no MongoDB/demonstração.
    """
    if arquivo is None or not getattr(arquivo, "filename", ""):
        return "", None  # sem foto: usa o avatar pronto, tudo bem
    bruto = arquivo.read(FOTO_MAX_BYTES + 1)
    if len(bruto) > FOTO_MAX_BYTES:
        return None, "Foto muito grande (máximo 1,5 MB). Escolha uma menor."
    try:
        from PIL import Image
        # Bomba de imagem: formato e dimensões saem do cabeçalho,
        # antes de decodificar/converter qualquer pixel. Arquivo de
        # 1,5 MB que descomprime p/ centenas de MP é barrado aqui.
        Image.MAX_IMAGE_PIXELS = FOTO_MAX_PIXELS
        with Image.open(io.BytesIO(bruto)) as cabecalho:
            if cabecalho.format not in FOTO_FORMATOS:
                return None, ("Esse arquivo não parece uma foto "
                              "(use JPG, PNG ou WebP).")
            largura, altura = cabecalho.size
            if largura <= 0 or altura <= 0 \
                    or largura > FOTO_MAX_LADO \
                    or altura > FOTO_MAX_LADO \
                    or largura * altura > FOTO_MAX_PIXELS:
                return None, ("Foto com dimensões grandes demais. "
                              "Escolha uma menor.")
            if getattr(cabecalho, "n_frames", 1) > 1:
                cabecalho.seek(0)  # animada: só o primeiro quadro
            cabecalho.verify()  # confirma que é imagem de verdade
        imagem = Image.open(io.BytesIO(bruto))
        imagem.seek(0)
        imagem = imagem.convert("RGB")
    except Exception as exc:
        if exc.__class__.__name__ == "DecompressionBombError":
            return None, ("Foto com dimensões grandes demais. "
                          "Escolha uma menor.")
        return None, "Esse arquivo não parece uma foto (use JPG ou PNG)."
    # corta o centro em quadrado e reduz
    lado = min(imagem.size)
    x = (imagem.width - lado) // 2
    y = (imagem.height - lado) // 2
    imagem = imagem.crop((x, y, x + lado, y + lado)).resize((FOTO_LADO, FOTO_LADO))
    saida = io.BytesIO()
    imagem.save(saida, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(saida.getvalue()).decode(), None


# ------------------------------------------------------------------ sessão
def iniciar_sessao(usuario):
    """Cria o token de login e guarda só o hash dele no banco."""
    token = secrets.token_urlsafe(32)
    banco.get_banco().criar_sessao(hash_token(token), {
        "usuario": usuario,
        "expira": time.time() + SESSION_DAYS * 86400,
    })
    return token


def token_da_requisicao():
    """Pega o token do cookie (normal) ou do cabeçalho Authorization."""
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("poker_sessao", "")


def conta_da_sessao():
    """Conta dona da sessão, mesmo bloqueada (p/ a página de bloqueio).

    Não dá acesso a nada sozinha: quem libera lobby, mesa, carteira
    e jogo é conta_atual(), que barra conta bloqueada.
    """
    token = token_da_requisicao()
    if not token:
        return None
    sessao = banco.get_banco().buscar_sessao(hash_token(token))
    if not sessao or sessao.get("expira", 0) <= time.time():
        return None
    return banco.get_banco().buscar_conta(sessao.get("usuario"))


def conta_bloqueada_atual():
    """Conta bloqueada da sessão atual, ou None (página de bloqueio)."""
    conta = conta_da_sessao()
    return conta if conta and conta.get("bloqueada") else None


def conta_atual():
    """Conta de quem está logado nesta requisição, ou None se deslogado."""
    conta = conta_da_sessao()
    if not conta or conta.get("bloqueada"):
        return None  # conta bloqueada pelo administrador não entra
    # Última atividade p/ o painel admin, gravando no máximo 1x/min.
    agora = int(time.time())
    if agora - int(conta.get("ultima_atividade", 0) or 0) >= 60:
        conta["ultima_atividade"] = agora
        banco.get_banco().salvar_conta(conta)
    return conta


def encerrar_sessao():
    token = token_da_requisicao()
    if token:
        banco.get_banco().apagar_sessao(hash_token(token))


# ------------------------------------------------------------------ ações
def registrar(nome, usuario, senha, avatar=None, foto=""):
    """Cria a conta. Devolve (conta, token, erro, status_http)."""
    nome = (nome or "").strip()[:40]
    usuario = (usuario or "").strip().lower()
    senha = senha or ""
    if len(nome) < 2:
        return None, None, "Escreva seu nome de jogador (mínimo 2 letras).", 400
    if not re.fullmatch(r"[a-z0-9._@-]{3,60}", usuario):
        return None, None, "Use um e-mail ou usuário válido, sem espaços.", 400
    if len(senha) < 6:
        return None, None, "A senha precisa ter pelo menos 6 caracteres.", 400
    db = banco.get_banco()
    if db.buscar_conta(usuario):
        return None, None, "Esse e-mail/usuário já tem conta. Toque em Entrar.", 409
    salt, digest = hash_senha(senha)
    conta = {
        "usuario": usuario, "nome": nome,
        "salt": salt, "senha_hash": digest,
        "perfil": perfil_limpo({"avatar": avatar, "foto": foto}),
        "criada_em": int(time.time()),
        "ultima_atividade": int(time.time()),
        "bloqueada": False,
        "bloqueio_motivo": "",
    }
    # Criação atômica insert-only: registro em corrida com o mesmo
    # e-mail cria uma conta só; quem perde recebe 409 sem sessão e
    # sem sobrescrever a conta (nem a senha) de quem ganhou.
    if not db.criar_conta(conta):
        return None, None, "Esse e-mail/usuário já tem conta. Toque em Entrar.", 409
    # Carteira nasce junto com o cadastro: R$ 10,00 fictícios de
    # de saldo para jogar.
    carteira.garantir_carteira(conta, registrar_cadastro=True)
    return conta, iniciar_sessao(usuario), None, 201


# -------------------------------------------------- storage do navegador
# Sem MONGO_URI o disco do servidor é temporário (Render apaga no
# reinício): a conta inteira (perfil/saldo + carteira) fica guardada
# no localStorage do aparelho do jogador e volta ao entrar com a
# senha. Com Mongo configurado, o Mongo manda e nada disto é usado.
def modo_local():
    """True quando não há Mongo: vale o storage do navegador."""
    return banco.get_banco().modo != "mongodb"


def _chave_assinatura_snapshot():
    """Segredo do servidor p/ assinar snapshot, se houver no ambiente.

    Sem segredo não há como confiar no snapshot do aparelho (ele
    pode ser forjado): a restauração cai no teto de saldo. A chave
    nunca vai no snapshot, só a assinatura HMAC.
    """
    for nome in ("POKER_CHAVE_CONFIG", "POKER_SENHA_ADMIN"):
        valor = os.environ.get(nome, "").strip()
        if valor:
            return valor.encode()
    return b""


def _canonico(valor):
    """Forma estável p/ assinar, igual depois da ida/volta no JSON
    do navegador (10.0 volta como 10, ordem de chaves não importa)."""
    if isinstance(valor, dict):
        return {str(k): _canonico(v) for k, v in sorted(
            valor.items(), key=lambda item: str(item[0]))}
    if isinstance(valor, (list, tuple)):
        return [_canonico(v) for v in valor]
    if isinstance(valor, bool) or valor is None \
            or isinstance(valor, (str, int)):
        return valor
    if isinstance(valor, float):
        return int(valor) if valor.is_integer() else round(valor, 6)
    return str(valor)


def _assinar_snapshot(snapshot):
    chave = _chave_assinatura_snapshot()
    if not chave:
        return ""
    corpo = {k: v for k, v in snapshot.items() if k != "assinatura"}
    mensagem = json.dumps(_canonico(corpo), ensure_ascii=False,
                          sort_keys=True,
                          separators=(",", ":")).encode()
    return hmac.new(chave, mensagem, hashlib.sha256).hexdigest()


def _snapshot_assinado(snapshot):
    """True só se a assinatura confere com o segredo do servidor."""
    chave = _chave_assinatura_snapshot()
    assinatura = str(snapshot.get("assinatura") or "")
    if not chave or not re.fullmatch(r"[0-9a-f]{64}", assinatura):
        return False
    return hmac.compare_digest(assinatura, _assinar_snapshot(snapshot))


def snapshot_local(conta):
    """Foto da conta p/ guardar no aparelho (só no modo local).

    Vai só para o navegador do dono, já logado. A senha nunca vai:
    só salt + hash, e restaurar exige digitar a senha certa. Com
    segredo no ambiente, vai assinada (HMAC): restaurar snapshot
    assinado devolve o saldo inteiro; sem assinatura válida, o
    saldo restaurado é limitado (snapshot pode ser forjado).
    """
    if not modo_local() or not conta:
        return None
    db = banco.get_banco()
    snapshot = {
        "versao": 1,
        "salvo_em": int(time.time()),
        "conta": {
            "usuario": conta["usuario"], "nome": conta["nome"],
            "salt": conta.get("salt", ""),
            "senha_hash": conta.get("senha_hash", ""),
            "perfil": conta.get("perfil", {}),
            "criada_em": conta.get("criada_em"),
            "bloqueada": bool(conta.get("bloqueada")),
            "bloqueio_motivo": str(conta.get("bloqueio_motivo") or "")[:200],
            # Marcas de idempotência: bônus/compra já creditados não
            # creditam de novo depois de restaurar.
            "_operacoes": conta.get("_operacoes", []),
        },
        "carteira": db.buscar_carteira(conta["usuario"]) or {},
    }
    assinatura = _assinar_snapshot(snapshot)
    if assinatura:
        snapshot["assinatura"] = assinatura
    return snapshot


def _operacoes_limpos(bruto):
    operacoes = []
    if isinstance(bruto, list):
        for item in bruto[-50:]:
            if isinstance(item, dict) and item.get("chave"):
                operacoes.append({
                    "chave": str(item["chave"])[:80],
                    "quando": max(0, int(item.get("quando", 0) or 0))
                    if str(item.get("quando", "")).isdigit() else 0,
                })
    return operacoes


def restaurar_local(snapshot, senha):
    """Restaura a conta guardada no aparelho. (conta, token, erro, status)

    Só no modo local e só com a senha certa conferindo com o hash
    guardado. Se a conta já existe no servidor, ela manda: nada é
    sobrescrito (snapshot velho não volta saldo nem desfaz bloqueio).

    Confiança no saldo: snapshot assinado pelo servidor (HMAC com
    segredo do ambiente) restaura inteiro. Sem assinatura válida o
    snapshot pode ter sido forjado no aparelho — saldo/guardado são
    limitados ao teto de demonstração, histórico é limpo pelos
    campos conhecidos com valores limitados, pedidos MP pendentes
    não voltam e código de afiliado de outra conta é descartado.
    Foto só jpeg/png/webp em base64 de verdade (perfil_limpo).
    Criação atômica: restauração/registro em corrida não duplica
    conta nem sessão do perdedor.
    """
    if not modo_local():
        return None, None, "Banco configurado: a conta vem do servidor.", 409
    bruto = snapshot if isinstance(snapshot, dict) else {}
    dados = bruto.get("conta") if isinstance(bruto.get("conta"), dict) else {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    nome = str(dados.get("nome") or "").strip()[:40]
    salt = str(dados.get("salt") or "")
    digest = str(dados.get("senha_hash") or "")
    if (len(nome) < 2
            or not re.fullmatch(r"[a-z0-9._@-]{3,60}", usuario)
            or not re.fullmatch(r"[0-9a-f]{32}", salt)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or not senha_confere(senha or "", salt, digest)):
        return None, None, ("E-mail/usuário ou senha não conferem. "
                            "Confira e tente de novo."), 401
    db = banco.get_banco()
    if db.buscar_conta(usuario):
        # Servidor já tem a conta: entra nela, sem sobrescrever nada.
        return entrar(usuario, senha)
    assinado = _snapshot_assinado(bruto)
    perfil = perfil_limpo(dados.get("perfil"))
    if not assinado:
        # Sem assinatura não dá p/ confiar: teto razoável, guardado
        # nunca acima do saldo, estatísticas/xp limitados.
        perfil["saldo"] = min(perfil["saldo"], RESTAURACAO_TETO_CENTAVOS)
        perfil["guardado"] = min(perfil["guardado"], perfil["saldo"])
        perfil["xp"] = min(perfil["xp"], 1_000_000)
        for chave_stat in perfil["stats"]:
            perfil["stats"][chave_stat] = min(
                perfil["stats"][chave_stat], 1_000_000)
        perfil["stats"]["maiorPremio"] = min(
            perfil["stats"]["maiorPremio"], RESTAURACAO_TETO_CENTAVOS)
        for saque in perfil["saques"]:
            saque["valor"] = min(saque["valor"],
                                 RESTAURACAO_TETO_CENTAVOS)
            saque["saldo_depois"] = min(saque["saldo_depois"],
                                        RESTAURACAO_TETO_CENTAVOS)
            saque["guardado_depois"] = min(saque["guardado_depois"],
                                           RESTAURACAO_TETO_CENTAVOS)
            saque["mesa_depois"] = min(saque["mesa_depois"],
                                       RESTAURACAO_TETO_CENTAVOS)
    # Código de afiliado que já é de outra conta não volta: bônus
    # de indicado não pode ser desviado por snapshot forjado/velho.
    codigo = perfil.get("codigo_afiliado", "")
    if codigo and any(
            (outra.get("perfil", {}) or {}).get("codigo_afiliado") == codigo
            for outra in db.listar_contas()):
        perfil["codigo_afiliado"] = ""
    try:
        criada_em = int(dados.get("criada_em") or 0)
    except (TypeError, ValueError):
        criada_em = 0
    if criada_em <= 0 or criada_em > int(time.time()) + 86400:
        criada_em = int(time.time())
    conta = {
        "usuario": usuario, "nome": nome,
        "salt": salt, "senha_hash": digest,
        "perfil": perfil,
        "criada_em": criada_em,
        "ultima_atividade": int(time.time()),
        "bloqueada": bool(dados.get("bloqueada")),
        "bloqueio_motivo": str(dados.get("bloqueio_motivo") or "")[:200],
        "_operacoes": _operacoes_limpos(dados.get("_operacoes")),
    }
    if not db.criar_conta(conta):
        # Outra requisição criou/registrou no meio: entra na conta
        # do servidor (senha conferida lá), sem sobrescrever nada.
        return entrar(usuario, senha)
    carteira_bruta = bruto.get("carteira") \
        if isinstance(bruto.get("carteira"), dict) else {}
    carteira_limpa = carteira._normalizar(carteira_bruta, conta)
    if not assinado:
        # Histórico coerente com o teto e sem pedido MP pendente
        # forjado p/ creditar depois.
        carteira_limpa["pagamentos_mp"] = []
        for item in carteira_limpa["historico"]:
            item["valor_carteira_centavos"] = max(
                -RESTAURACAO_TETO_CENTAVOS,
                min(RESTAURACAO_TETO_CENTAVOS,
                    item["valor_carteira_centavos"]))
            item["fichas"] = max(
                -RESTAURACAO_TETO_CENTAVOS,
                min(RESTAURACAO_TETO_CENTAVOS, item["fichas"]))
            item["saldo_carteira_centavos_depois"] = min(
                item["saldo_carteira_centavos_depois"],
                RESTAURACAO_TETO_CENTAVOS)
            item["saldo_fichas_depois"] = min(
                item["saldo_fichas_depois"], RESTAURACAO_TETO_CENTAVOS)
            item["guardado_depois"] = min(
                item["guardado_depois"], RESTAURACAO_TETO_CENTAVOS)
    carteira._espelhar(carteira_limpa, conta)
    # Insert-only: se a carteira nasceu em outra requisição, a dela
    # fica; esta restauração não sobrescreve histórico de ninguém.
    db.criar_carteira(carteira_limpa)
    if conta["bloqueada"]:
        motivo = conta["bloqueio_motivo"].strip()
        return conta, iniciar_sessao(usuario), (
            "Sua conta foi bloqueada pelo administrador."
            + (f" Motivo: {motivo}" if motivo else "")), 403
    return conta, iniciar_sessao(usuario), None, 200

def entrar(usuario, senha):
    """Confere usuário/senha. Devolve (conta, token, erro, status_http)."""
    usuario = (usuario or "").strip().lower()
    conta = banco.get_banco().buscar_conta(usuario)
    if not conta or not senha_confere(senha or "", conta.get("salt"),
                                      conta.get("senha_hash")):
        return None, None, "E-mail/usuário ou senha não conferem. Confira e tente de novo.", 401
    if conta.get("bloqueada"):
        # Senha certa, conta bloqueada: cria a sessão só para a
        # página de bloqueio saber quem é e mostrar o motivo real.
        # conta_atual() continua barrando lobby, mesa, carteira e jogo.
        motivo = str(conta.get("bloqueio_motivo") or "").strip()
        return conta, iniciar_sessao(usuario), (
            "Sua conta foi bloqueada pelo administrador."
            + (f" Motivo: {motivo}" if motivo else "")), 403
    conta["ultima_atividade"] = int(time.time())
    banco.get_banco().salvar_conta(conta)
    return conta, iniciar_sessao(usuario), None, 200
