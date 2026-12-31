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
import re
import secrets
import time

from flask import request

from . import banco, carteira
from .configuracao import SESSION_DAYS, START_CHIPS, avatar_valido

FOTO_MAX_BYTES = 1_500_000   # foto de perfil: no máximo ~1,5 MB de upload
FOTO_LADO = 256              # foto é reduzida para 256x256 antes de guardar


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
    foto = str(dados.get("foto", base.get("foto", "")) or "")
    # Só aceita foto no formato que nós mesmos geramos (imagem embutida).
    if not foto.startswith("data:image/") or len(foto) > 400_000:
        foto = ""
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
    return {
        "usuario": conta["usuario"],
        "nome": conta["nome"],
        "perfil": conta["perfil"],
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
        imagem = Image.open(io.BytesIO(bruto))
        imagem.verify()                      # confirma que é imagem de verdade
        imagem = Image.open(io.BytesIO(bruto)).convert("RGB")
    except Exception:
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
    db.salvar_conta(conta)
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


def snapshot_local(conta):
    """Foto da conta p/ guardar no aparelho (só no modo local).

    Vai só para o navegador do dono, já logado. A senha nunca vai:
    só salt + hash, e restaurar exige digitar a senha certa.
    """
    if not modo_local() or not conta:
        return None
    db = banco.get_banco()
    return {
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
        },
        "carteira": db.buscar_carteira(conta["usuario"]) or {},
    }


def restaurar_local(snapshot, senha):
    """Restaura a conta guardada no aparelho. (conta, token, erro, status)

    Só no modo local e só com a senha certa conferindo com o hash
    guardado. Se a conta já existe no servidor, ela manda: nada é
    sobrescrito (snapshot velho não volta saldo nem desfaz bloqueio).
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
    existente = db.buscar_conta(usuario)
    if existente:
        # Servidor já tem a conta: entra nela, sem sobrescrever nada.
        return entrar(usuario, senha)
    conta = {
        "usuario": usuario, "nome": nome,
        "salt": salt, "senha_hash": digest,
        "perfil": perfil_limpo(dados.get("perfil")),
        "criada_em": dados.get("criada_em") or int(time.time()),
        "ultima_atividade": int(time.time()),
        "bloqueada": bool(dados.get("bloqueada")),
        "bloqueio_motivo": str(dados.get("bloqueio_motivo") or "")[:200],
    }
    db.salvar_conta(conta)
    carteira_bruta = bruto.get("carteira") \
        if isinstance(bruto.get("carteira"), dict) else {}
    # Carteira limpa pelos mesmos campos de sempre; saldo espelha o perfil.
    db.salvar_carteira(carteira._normalizar(carteira_bruta, conta))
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
