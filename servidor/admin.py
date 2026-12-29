# -*- coding: utf-8 -*-
"""
admin.py — Painel administrador do Poker (/admin).

O administrador (quem organiza o jogo) entra com uma senha própria,
separada da conta de jogador, e controla fichas, saldo da carteira,
guardado e estado das contas da família.

Segurança:
- A senha do administrador é FIXA, definida por quem organiza o
  jogo. Ela NUNCA fica em texto puro: no servidor fica só o hash
  PBKDF2 com salt. Não há criação de senha no primeiro acesso nem
  troca de senha pelo painel.
- Sessão do admin é separada (cookie poker_admin_sessao), guarda só
  o hash do token e dura 12 horas.
- Senha errada repetida bloqueia novas tentativas por 10 minutos
  (5 erros), para ninguém ficar chutando a senha.
- Toda alteração de saldo/conta gera registro na coleção
  auditoria_admin, com data e hora no modelo brasileiro. Nenhuma
  ficha é criada ou retirada sem registro.

Continua sendo jogo de família sem dinheiro real: ajustar saldo aqui
mexe só nos números internos do jogo. Sem Pix, cartão, depósito,
saque para banco nem prêmio.
"""
import secrets
import threading
import time

from flask import Blueprint, jsonify, make_response, request

from . import banco, carteira, contas, jogo

admin_api = Blueprint("admin_api", __name__)

SESSAO_ADMIN_HORAS = 12
MAX_ERROS = 5                 # erros de senha antes de bloquear
BLOQUEIO_SEGUNDOS = 600       # 10 minutos de bloqueio
_LOCK = threading.RLock()
_ERROS = {}                   # ip -> {"vezes": n, "bloqueado_ate": epoch}


def _erro(mensagem, status):
    return jsonify({"error": mensagem}), status


def _agora_br(epoch=None):
    return time.strftime("%d/%m/%Y às %H:%M:%S",
                         time.localtime(epoch or time.time()))


def _fmt(numero):
    return f"{int(numero):,}".replace(",", ".")


# ------------------------------------------------------------------ senha
# Hash PBKDF2 da senha fixa do administrador. A senha em si não fica
# escrita em nenhum arquivo: só este salt + hash, conferidos com a
# mesma função usada nas senhas dos jogadores.
_SENHA_ADMIN_SALT = "5ebe3a759c2cf2e2866d7714fd0933a3"
_SENHA_ADMIN_HASH = (
    "2422359a453f7976b42a536358bab7f650ea94e5f6943a85bfca973210aaafc5")


def senha_configurada():
    """A senha fixa sempre existe: /admin nunca pede para criar uma."""
    return True


def _confere_senha_admin(senha):
    return contas.senha_confere(senha or "", _SENHA_ADMIN_SALT,
                                _SENHA_ADMIN_HASH)


# ------------------------------------------------------------------ sessão
def _token_admin():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("poker_admin_sessao", "")


def admin_logado():
    token = _token_admin()
    if not token:
        return False
    sessao = banco.get_banco().buscar_sessao_admin(contas.hash_token(token))
    return bool(sessao and sessao.get("expira", 0) > time.time())


def _iniciar_sessao_admin():
    token = secrets.token_urlsafe(32)
    banco.get_banco().criar_sessao_admin(contas.hash_token(token), {
        "expira": time.time() + SESSAO_ADMIN_HORAS * 3600,
        "criada_em": int(time.time()),
    })
    return token


def _resposta_admin(token=None, dados=None, status=200):
    resp = make_response(jsonify(dados or {"ok": True}), status)
    if token:
        resp.set_cookie("poker_admin_sessao", token,
                        max_age=SESSAO_ADMIN_HORAS * 3600, httponly=True,
                        samesite="Lax", secure=request.is_secure, path="/")
    return resp


def _exigir_admin():
    return admin_logado()


# ------------------------------------------------------- bloqueio por erro
def _ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "?") \
        .split(",")[0].strip()


def _segundos_bloqueado():
    registro = _ERROS.get(_ip(), {})
    restante = int(registro.get("bloqueado_ate", 0) - time.time())
    return max(0, restante)


def _registrar_erro():
    with _LOCK:
        registro = _ERROS.setdefault(_ip(), {"vezes": 0, "bloqueado_ate": 0})
        registro["vezes"] += 1
        if registro["vezes"] >= MAX_ERROS:
            registro["bloqueado_ate"] = time.time() + BLOQUEIO_SEGUNDOS
            registro["vezes"] = 0


def _limpar_erros():
    with _LOCK:
        _ERROS.pop(_ip(), None)


# ------------------------------------------------------------------ auditoria
def auditar(acao, conta_alvo, descricao, antes=None, depois=None,
            motivo=""):
    """Registra a alteração na coleção auditoria_admin."""
    agora = int(time.time())
    banco.get_banco().registrar_auditoria({
        "acao": acao,
        "usuario": conta_alvo.get("usuario", "") if conta_alvo else "",
        "nome": conta_alvo.get("nome", "") if conta_alvo else "",
        "descricao": descricao[:300],
        "antes": antes, "depois": depois,
        "motivo": str(motivo or "")[:160],
        "quando": agora, "quando_br": _agora_br(agora),
    })


# ------------------------------------------------------------------ jogadores
def _mesa_do_jogador(usuario):
    for room in jogo.ROOMS.values():
        for p in room["players"]:
            if not p["is_bot"] and p.get("usuario") == usuario:
                return room, p
    return None, None


def jogador_admin(conta):
    """Foto completa do jogador para o painel (só o admin vê)."""
    perfil = conta.get("perfil", {})
    cart = carteira.garantir_carteira(conta)
    room, player = _mesa_do_jogador(conta["usuario"])
    guardado = max(0, int(perfil.get("guardado", 0) or 0))
    fichas = max(0, int(perfil.get("saldo", 0) or 0))
    if player:  # total ao vivo, igual ao que o jogador vê no topo
        fichas = (guardado + player["chips"]
                  + player.get("total_bet", 0)
                  + player.get("recompra_pendente", 0))
    ultima = int(conta.get("ultima_atividade", 0) or 0)
    criada = int(conta.get("criada_em", 0) or 0)
    return {
        "usuario": conta["usuario"],
        "nome": conta.get("nome", ""),
        "avatar": perfil.get("avatar", ""),
        "foto": perfil.get("foto", ""),
        "carteira_centavos": cart["saldo_carteira_centavos"],
        "carteira_formatada": carteira.fmt_brl(
            cart["saldo_carteira_centavos"]),
        "fichas": fichas,
        "guardado": guardado,
        "total_fichas": fichas,
        "bloqueada": bool(conta.get("bloqueada")),
        "bloqueio_motivo": str(conta.get("bloqueio_motivo") or ""),
        "bloqueio_em_br": str(conta.get("bloqueio_em_br") or ""),
        "criada_em": criada,
        "criada_em_br": _agora_br(criada) if criada else "",
        "ultima_atividade": ultima,
        "ultima_atividade_br": _agora_br(ultima) if ultima else "—",
        "sala": room["code"] if room else "",
        "fase": room["street"] if room else "",
        "pilha_na_mesa": player["chips"] if player else 0,
    }


def _listar_jogadores():
    jogadores = [jogador_admin(c)
                 for c in banco.get_banco().listar_contas()]
    jogadores.sort(key=lambda j: (j["nome"].lower(), j["usuario"]))
    return jogadores


# ------------------------------------------------------------------ rotas
@admin_api.route("/api/admin/estado")
def api_admin_estado():
    """O painel chama isto ao abrir: já entrou? tentativas bloqueadas?"""
    return jsonify({
        "ok": True,
        "senha_configurada": True,
        "senha_fixa": True,
        "logado": admin_logado(),
        "bloqueado_segundos": _segundos_bloqueado(),
    })


@admin_api.route("/api/admin/entrar", methods=["POST"])
def api_admin_entrar():
    restante = _segundos_bloqueado()
    if restante:
        return _erro(f"Muitas tentativas erradas. Aguarde "
                     f"{restante // 60 + 1} minuto(s) e tente de novo.",
                     429)
    dados = request.get_json(force=True, silent=True) or {}
    if not _confere_senha_admin(dados.get("senha")):
        _registrar_erro()
        return _erro("Senha do administrador não confere.", 401)
    _limpar_erros()
    return _resposta_admin(_iniciar_sessao_admin(),
                           {"ok": True, "mensagem": "Bem-vindo ao "
                            "painel administrador."})


@admin_api.route("/api/admin/sair", methods=["POST"])
def api_admin_sair():
    token = _token_admin()
    if token:
        banco.get_banco().apagar_sessao_admin(contas.hash_token(token))
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("poker_admin_sessao", path="/")
    return resp


@admin_api.route("/api/admin/jogadores")
def api_admin_jogadores():
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    with jogo.LOCK:
        jogadores = _listar_jogadores()
    return jsonify({
        "ok": True, "jogadores": jogadores,
        "totais": {
            "jogadores": len(jogadores),
            "carteira_centavos": sum(j["carteira_centavos"]
                                     for j in jogadores),
            "fichas": sum(j["fichas"] for j in jogadores),
            "guardado": sum(j["guardado"] for j in jogadores),
            "bloqueados": sum(1 for j in jogadores if j["bloqueada"]),
        },
        "auditoria": banco.get_banco().listar_auditoria(50),
    })


def _inteiro_positivo(valor):
    if isinstance(valor, bool):
        return None
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


@admin_api.route("/api/admin/ajustar", methods=["POST"])
def api_admin_ajustar():
    """Adiciona/retira saldo ou saldo fora da mesa, com auditoria.

    Corpo: {usuario, campo: saldo|guardado, operacao, valor, motivo}
    Valor em centavos de saldo em R$. Saldo nunca fica negativo.
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    campo = dados.get("campo")
    operacao = dados.get("operacao")
    motivo = str(dados.get("motivo") or "")[:160]
    if campo in ("carteira", "fichas"):
        campo = "saldo"
    if campo not in ("saldo", "guardado"):
        return _erro("Escolha o que ajustar: saldo ou saldo fora "
                     "da mesa.", 400)
    if operacao not in ("adicionar", "retirar", "zerar"):
        return _erro("Escolha adicionar, retirar ou zerar.", 400)
    if operacao == "zerar" and campo != "guardado":
        return _erro("Zerar é só para o saldo fora da mesa. Para o "
                     "saldo, use retirar com o valor.", 400)
    valor = _inteiro_positivo(dados.get("valor")) \
        if operacao != "zerar" else 0
    if operacao != "zerar" and valor is None:
        return _erro("Digite um valor válido, maior que zero.", 400)

    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        perfil = conta["perfil"]
        room, player = _mesa_do_jogador(usuario)
        entre_maos = (not room) or room["street"] in ("aguardando",
                                                       "showdown")
        cart = carteira.garantir_carteira(conta)

        if campo == "saldo" and not player:
            delta = valor if operacao == "adicionar" else -valor
            descricao = (f"Administrador "
                         f"{'adicionou' if delta > 0 else 'retirou'} "
                         f"{carteira.fmt_brl(abs(delta))} "
                         f"{'no' if delta > 0 else 'do'} saldo.")
            cart, antes, depois, erro_ajuste = \
                carteira.ajustar_saldo_carteira(
                    conta, delta,
                    descricao + (f" Motivo: {motivo}" if motivo else ""))
            if erro_ajuste:
                return _erro(erro_ajuste, 409)
        elif campo == "guardado":
            antes = max(0, int(perfil.get("guardado", 0) or 0))
            if operacao == "zerar":
                delta = -antes
            else:
                delta = valor if operacao == "adicionar" else -valor
            depois = antes + delta
            if depois < 0:
                return _erro(
                    f"O saldo fora da mesa de {conta['nome']} é "
                    f"{carteira.fmt_brl(antes)}; não dá para retirar "
                    f"{carteira.fmt_brl(valor)}.", 409)
            perfil["guardado"] = depois
            perfil["saldo"] = max(0, int(perfil.get("saldo", 0) or 0)
                                  + delta)
            db.salvar_conta(conta)
            descricao = (f"Administrador zerou o saldo fora da mesa "
                         f"({carteira.fmt_brl(antes)} saíram da conta)."
                         if operacao == "zerar" else
                         f"Administrador "
                         f"{'guardou mais' if delta > 0 else 'retirou de fora da mesa'} "
                         f"{carteira.fmt_brl(abs(delta))} de saldo.")
            carteira.sincronizar(conta, {
                "tipo": "ajuste_admin",
                "descricao": descricao + (f" Motivo: {motivo}"
                                          if motivo else ""),
                "valor_carteira_centavos": 0, "fichas": delta})
        else:  # saldo (na mesa: pilha/recompra)
            guardado = max(0, int(perfil.get("guardado", 0) or 0))
            if player:
                antes = (guardado + player["chips"]
                         + player.get("total_bet", 0)
                         + player.get("recompra_pendente", 0))
            else:
                antes = max(0, int(perfil.get("saldo", 0) or 0))
            delta = valor if operacao == "adicionar" else -valor
            depois = antes + delta
            if depois < 0:
                return _erro(
                    f"{conta['nome']} tem {carteira.fmt_brl(antes)} "
                    f"de saldo; não dá para retirar "
                    f"{carteira.fmt_brl(valor)} sem ficar negativo.", 409)
            if player and delta > 0:
                if entre_maos:
                    player["chips"] += delta
                else:
                    player["recompra_pendente"] = \
                        player.get("recompra_pendente", 0) + delta
            elif player and delta < 0:
                falta = -delta
                # Nunca tira saldo do pote nem da pilha em mão
                # andamento: sai da recompra pendente e do guardado;
                # entre mãos, também pode sair da pilha.
                fontes = ["recompra_pendente"]
                if entre_maos:
                    fontes.append("chips")
                for fonte in fontes:
                    tirar = min(falta, int(player.get(fonte, 0) or 0))
                    player[fonte] = int(player.get(fonte, 0) or 0) - tirar
                    falta -= tirar
                if falta:
                    tirar = min(falta, guardado)
                    guardado -= tirar
                    falta -= tirar
                if falta:
                    return _erro(
                        "No meio da mão só dá para retirar da recompra "
                        "pendente e do guardado, sem quebrar a mão. "
                        "Aguarde a mão terminar para retirar o resto.",
                        409)
                perfil["guardado"] = guardado
            perfil["saldo"] = depois
            db.salvar_conta(conta)
            descricao = (f"Administrador "
                         f"{'adicionou' if delta > 0 else 'retirou'} "
                         f"{carteira.fmt_brl(abs(delta))} de saldo "
                         f"{'para' if delta > 0 else 'de'} "
                         f"{conta['nome']}.")
            carteira.sincronizar(conta, {
                "tipo": "ajuste_admin",
                "descricao": descricao + (f" Motivo: {motivo}"
                                          if motivo else ""),
                "valor_carteira_centavos": 0, "fichas": delta})

        auditar(f"ajustar_{campo}", conta, descricao, antes, depois,
                motivo)
        jogador = jogador_admin(db.buscar_conta(usuario))
    return jsonify({"ok": True, "mensagem": descricao + " "
                    "O jogador já vê o saldo novo na carteira.",
                    "jogador": jogador,
                    "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/bloquear", methods=["POST"])
def api_admin_bloquear():
    """Bloqueia (motivo obrigatório) ou desbloqueia, com auditoria."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    bloquear = bool(dados.get("bloquear"))
    motivo = str(dados.get("motivo") or "").strip()[:300]
    if bloquear and not motivo:
        return _erro("Escreva o motivo real do bloqueio. Ele aparece "
                     "na página de bloqueio do jogador.", 400)
    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        antes = bool(conta.get("bloqueada"))
        conta["bloqueada"] = bloquear
        if bloquear:
            agora = int(time.time())
            conta["bloqueio_motivo"] = motivo
            conta["bloqueio_em"] = agora
            conta["bloqueio_em_br"] = _agora_br(agora)
            # A sessão NÃO é apagada: é ela que leva o jogador já
            # logado para a página de bloqueio com o motivo. Sem
            # acesso a lobby, mesa, carteira ou jogo (conta_atual
            # barra conta bloqueada em todas as rotas).
        else:
            conta["bloqueio_motivo"] = ""
            conta.pop("bloqueio_em", None)
            conta.pop("bloqueio_em_br", None)
        db.salvar_conta(conta)
        descricao = (f"Conta de {conta['nome']} "
                     f"{'bloqueada' if bloquear else 'desbloqueada'} "
                     "pelo administrador.")
        auditar("bloquear_conta" if bloquear else "desbloquear_conta",
                conta, descricao, antes, bloquear, motivo)
        jogador = jogador_admin(db.buscar_conta(usuario))
    return jsonify({"ok": True, "mensagem": descricao,
                    "jogador": jogador,
                    "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/redefinir-senha", methods=["POST"])
def api_admin_redefinir_senha():
    """Gera senha temporária do jogador, mostrada uma única vez."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    motivo = str(dados.get("motivo") or "")[:160]
    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        temporaria = secrets.token_urlsafe(9)
        salt, digest = contas.hash_senha(temporaria)
        conta["salt"], conta["senha_hash"] = salt, digest
        db.salvar_conta(conta)
        db.apagar_sessoes_usuario(usuario)
        # A senha temporária NÃO entra na auditoria.
        auditar("redefinir_senha", conta,
                f"Senha de {conta['nome']} redefinida pelo "
                "administrador (temporária mostrada uma vez).",
                None, None, motivo)
    return jsonify({
        "ok": True,
        "senha_temporaria": temporaria,
        "mensagem": f"Senha temporária de {conta['nome']} criada. "
                    "Anote e passe para a pessoa: ela só aparece "
                    "agora, uma única vez.",
        "auditoria": banco.get_banco().listar_auditoria(50)})
