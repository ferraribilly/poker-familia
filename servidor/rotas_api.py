# -*- coding: utf-8 -*-
"""
rotas_api.py — As rotas /api/... que as telas chamam por trás (JSON).

Tudo aqui exige login, menos registrar/entrar e /api/saude.
Jogo com SALDO em reais brasileiros, um saldo só: todo mundo
começa com R$ 10,00, aposta/pote/pilha são esse saldo em R$ e a
compra é uma só — comprar saldo direto (dados + pagamento
simulado), sem ficha e sem conversão. Saque é retirar saldo via
chave Pix cadastrada (confirmação simulada): sacou, saiu, o saldo
total diminui de verdade. Não é mover saldo da mesa pra Carteira.
"""
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, urlunparse
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, make_response, request

from . import (admin, banco, bitly, carteira, cloudinary_audio,
               configuracao, contas, jogo, mercadopago)
from .configuracao import (BONUS_DIA_PERCENTUAL, BOT_NAMES, COMPRA_MAXIMA_CENTAVOS,
                           COMPRA_MINIMA_CENTAVOS, FICHA_POR_ID,
                           FICHAS_LOJA, MAX_PLAYERS, SESSION_DAYS,
                           avatar_valido)

api = Blueprint("api", __name__)


def _erro(mensagem, status):
    return jsonify({"error": mensagem}), status


@api.before_request
def _barrar_conta_bloqueada():
    """Conta bloqueada não usa API nenhuma: vai p/ a página de bloqueio.

    Entrar/registrar/sair e saúde ficam de fora (entrar é o caminho
    que mostra o motivo; sair precisa funcionar na página de bloqueio).
    """
    if request.path in ("/api/conta/entrar", "/api/conta/registrar",
                        "/api/conta/restaurar-local",
                        "/api/conta/sair", "/api/saude"):
        return None
    if request.path.startswith(("/api/estado", "/api/entrar",
                                 "/api/acao", "/api/iniciar",
                                 "/api/chat", "/api/live",
                                 "/api/conta/saldo")) \
            and admin.jogador_admin_na_mesa()[1]:
        return None  # jogador próprio do admin, não a conta do aparelho
    bloqueada = contas.conta_bloqueada_atual()
    if bloqueada:
        motivo = str(bloqueada.get("bloqueio_motivo") or "").strip()
        return jsonify({
            "error": "Sua conta foi bloqueada pelo administrador."
                     + (f" Motivo: {motivo}" if motivo else ""),
            "bloqueada": True, "redirect": "/bloqueio",
            "motivo": motivo}), 403
    return None


def _exigir_login():
    """Devolve a conta logada ou None (quem chama responde 401)."""
    return contas.conta_atual()


def _conta_da_mesa(code=None):
    """Quem está jogando nesta mesa: jogador do admin ou conta.

    Admin sentado com jogador próprio (painel) manda nesta mesa,
    mesmo se o mesmo aparelho também tem uma conta de jogador
    logada — entrar pelo painel nunca vira aquela conta.
    """
    room = jogo.get_room(code) if code else None
    _sala, player = admin.jogador_admin_na_mesa(room)
    if player:
        return admin.conta_jogador_admin(player)
    return contas.conta_atual()


def _jogador_da_conta(room, player_id, conta):
    """Lugar na mesa só se for da conta logada (player.usuario).

    player_id/host_id alheio (vazado no estado/chat/Live) não vê
    cartas, não age, não conversa e não manda na mesa dos outros.
    """
    if not conta:
        return None
    return jogo.jogador_da_conta(room, player_id, conta["usuario"])


def _host_da_conta(room, player_id, conta):
    """Anfitrião só se o lugar de host for da conta logada."""
    player = _jogador_da_conta(room, player_id, conta)
    if not player or player["id"] != room["host_id"]:
        return None
    return player


def _cookie_seguro():
    return bool(request.is_secure or os.environ.get("RENDER")
                or os.environ.get("RENDER_EXTERNAL_URL")
                or os.environ.get("POKER_COOKIE_SECURE") == "1")


@api.errorhandler(banco.ConflitoVersao)
def _conflito_versao(_exc):
    return _erro("Saldo mudou ao mesmo tempo. Confira e tente de novo.", 409)


@api.errorhandler(banco.ErroBancoIndisponivel)
def _banco_fora(_exc):
    return _erro("Banco indisponível no momento. Tente de novo já já.", 503)


def _resposta_login(conta, token, status=200):
    """Resposta de registrar/entrar já deixando o cookie de sessão."""
    # Sem Mongo, manda junto a foto da conta p/ o navegador guardar
    # no storage do aparelho e restaurar depois de reinício.
    resp = make_response(jsonify({
        "ok": True,
        "conta": contas.conta_publica(conta),
        "modo_local": contas.modo_local(),
        "backup_local": contas.snapshot_local(conta)}), status)
    resp.set_cookie("poker_sessao", token, max_age=SESSION_DAYS * 86400,
                    httponly=True, samesite="Lax",
                    secure=_cookie_seguro(), path="/")
    return resp


def _persistir_fim_da_mao(room):
    """Quando a mão termina, salva saldo/estatísticas nas contas (1 vez)."""
    if room["street"] != "showdown" or room.get("persistido_hand") == room["hand_no"]:
        return
    db = banco.get_banco()
    # Rake 5% da casa (mesa só de jogadores): entra no total da
    # casa no admin, uma vez por mão. Marca própria: se falhar
    # aqui, a próxima consulta tenta de novo sem duplicar saldo.
    rake = int(room.get("rake_mao", 0) or 0)
    if rake > 0 and room.get("rake_persistido_hand") != room["hand_no"]:
        try:
            db.registrar_rake_casa(rake, {
                "quando": time.time(), "mesa": room.get("code", ""),
                "mao": room["hand_no"], "rake_centavos": rake,
                "pote_bruto_centavos": int(room.get("pote_bruto_mao", 0) or 0),
                "vencedores": [w.get("name", "")
                               for w in room.get("winners", [])
                               if isinstance(w, dict)],
            })
            room["rake_persistido_hand"] = room["hand_no"]
        except Exception as exc:
            # Total da casa falhar NÃO trava a mesa: voltar pra
            # mesa e criar outra têm que funcionar; a próxima
            # consulta tenta registrar o rake de novo.
            print("[Poker] Rake da casa não registrou (tenta de novo):",
                  exc)
    room["persistido_hand"] = room["hand_no"]
    for p in room["players"]:
        if p.get("is_bot") or not p.get("usuario") \
                or not p.get("participou"):
            continue
        conta = db.buscar_conta(p["usuario"])
        if not conta:
            continue
        perfil = conta["perfil"]
        perfil.setdefault("stats", {})
        for _chave in ("maos", "vitorias", "maiorPremio"):
            perfil["stats"].setdefault(_chave, 0)
        perfil.setdefault("xp", 0)
        p.setdefault("won", 0)
        p.setdefault("chips", 0)
        # recompra comprada no meio da mão já está no saldo da conta e
        # só entra na pilha na próxima mão: não pode sumir aqui
        # saldo é o TOTAL: guardado fora da pilha + pilha
        # na mesa + recompra pendente. Sacar não cria nem some moeda.
        perfil["saldo"] = (int(perfil.get("guardado", 0)) + p["chips"]
                           + p.get("recompra_pendente", 0))
        perfil["stats"]["maos"] += 1
        perfil["xp"] += 30 if p["won"] > 0 else 10
        if p["won"] > 0:
            perfil["stats"]["vitorias"] += 1
            perfil["stats"]["maiorPremio"] = max(
                perfil["stats"]["maiorPremio"], p["won"])
        db.salvar_conta(conta)
        carteira.sincronizar(conta)   # saldo_fichas/guardado na carteira_poker



def _juntar_saldo_na_mesa(conta, player):
    """Saldo fora da pilha (guardado antigo/bônus) entra na mesa.

    Um saldo só, nada fica preso fora: entre mãos, o guardado soma
    na pilha e zera. No meio da mão não mexe (regra do poker).
    """
    if not conta or not player or player.get("is_bot"):
        return
    perfil = conta["perfil"]
    guardado = max(0, int(perfil.get("guardado", 0)))
    if guardado <= 0:
        return
    player["chips"] += guardado
    perfil["guardado"] = 0
    perfil["saldo"] = (player["chips"]
                       + player.get("recompra_pendente", 0))
    banco.get_banco().salvar_conta(conta)
    carteira.sincronizar(conta)


def _minhas_fichas(room, player):
    """Foto ao vivo do saldo de quem está olhando a mesa.

    Um saldo só. Total = saldo fora da pilha + pilha na mesa
    + tudo que já foi apostado nesta mão (está no pote) + recompra
    pendente. Disponível = fora da pilha + pilha + recompra (SEM o
    apostado, que já saiu da mão e está no pote). É o disponível
    que o saldo do topo mostra: apostou R$ 2,00 de R$ 10,00, o topo
    desce pra R$ 8,00 na hora; ganhou a mão, sobe com o prêmio;
    perdeu, fica no valor menor. Mostrar o total no topo era o bug
    do print: R$ 10,00 congelado a mão inteira.
    """
    if not player or player["is_bot"] or not player.get("usuario"):
        return None
    conta = banco.get_banco().buscar_conta(player["usuario"])
    guardado = int(conta["perfil"].get("guardado", 0)) if conta else 0
    carteira_atual = carteira.garantir_carteira(conta) if conta else {}
    pilha = player["chips"]
    apostado = player.get("total_bet", 0)
    pendente = player.get("recompra_pendente", 0)
    saldo_carteira = carteira_atual.get("saldo_carteira_centavos", 0)
    if player.get("admin_jogador"):
        # Sem conta/carteira: o saldo dele é a pilha na mesa.
        saldo_carteira = guardado + pilha + apostado + pendente
    preco_minimo = min(f["preco_centavos"] for f in FICHAS_LOJA)
    # Bloqueio sem saldo na mesa: só quando não há saldo na
    # mesa/recompra para a próxima mão e a pessoa não está
    # disputando a mão atual (all-in com saldo no pote não é
    # "sem saldo"). Saldo fora da pilha junta na mesa entre mãos.
    disputando = bool(player.get("cards")) and not player.get("folded")
    sem_fichas = pilha + pendente <= 0 and not disputando
    bloqueado = sem_fichas and (
        room["street"] in ("aguardando", "showdown")
        or player.get("sitting_out"))
    return {
        "pilha": pilha,
        "aposta_rodada": player.get("bet", 0),
        "apostado_na_mao": apostado,
        "guardado_na_conta": guardado,
        "recompra_pendente": pendente,
        "total": guardado + pilha + apostado + pendente,
        "disponivel": guardado + pilha + pendente,
        "saldo_carteira_centavos": saldo_carteira,
        "saldo_carteira_formatado": carteira.fmt_brl(saldo_carteira),
        "sem_fichas": sem_fichas,
        "bloqueado_sem_fichas": bloqueado,
        "preco_minimo_centavos": preco_minimo,
        "preco_minimo_formatado": carteira.fmt_brl(preco_minimo),
        "carteira_suficiente_para_comprar": True,  # compra de saldo sempre disponível
        "resultado_mao": player.get("resultado_mao", 0),
        "investido_mao": player.get("investido_mao", 0),
        "ganhou_mao": player.get("won", 0),
    }


def _limpar_inativas():
    """Encerra mesa parada entre mãos salvando o saldo antes."""
    for room in jogo.limpar_mesas_inativas():
        _persistir_fim_da_mao(room)


def _estado(room, player_id, usuario=None):
    """Estado da mesa p/ o dono do lugar + persistência no fim da mão.

    usuario é a conta logada: player_id de outro jogador não revela
    as cartas dele nem o saldo dele (vira espectador sem cartas).
    Também manda minhas_fichas/saldo_topo ao vivo para a tela mexer
    o saldo do topo e o painel de saldo na hora de cada aposta,
    ganho, perda, compra, bônus e saque.
    """
    estado = jogo.public_state(room, player_id, viewer_usuario=usuario)
    _persistir_fim_da_mao(room)
    player = jogo.jogador_da_conta(room, player_id, usuario)
    if player and room["street"] in ("aguardando", "showdown"):
        conta = banco.get_banco().buscar_conta(player.get("usuario"))
        _juntar_saldo_na_mesa(conta, player)
        estado = jogo.public_state(room, player_id,
                                   viewer_usuario=usuario)
    # Baralho da MESA manda (escolha única do convite, pra todos);
    # admin é só o padrão de mesa nova / mesa antiga sem escolha.
    estado["baralho"] = (room.get("baralho")
                         if room.get("baralho") in configuracao.BARALHOS
                         else configuracao.baralho())
    fichas = _minhas_fichas(room, player)
    if fichas:
        estado["minhas_fichas"] = fichas
        estado["saldo_topo"] = fichas["disponivel"]
        estado["saldo_carteira_centavos"] = fichas["saldo_carteira_centavos"]
    return estado


# ------------------------------------------------------------------ conta
@api.route("/api/conta/registrar", methods=["POST"])
def api_registrar():
    """Registro com nome, usuário, senha, avatar pronto e foto opcional.

    Aceita formulário com foto (multipart) ou JSON simples (sem foto).
    """
    if request.files or request.form:
        dados = request.form
        foto, erro_foto = contas.processar_foto(request.files.get("foto"))
        if erro_foto:
            return _erro(erro_foto, 400)
    else:
        dados = request.get_json(force=True, silent=True) or {}
        foto = ""
    conta, token, erro, status = contas.registrar(
        dados.get("nome"), dados.get("usuario"), dados.get("senha"),
        avatar=dados.get("avatar"), foto=foto)
    if erro:
        return _erro(erro, status)
    return _resposta_login(conta, token, status)


@api.route("/api/conta/entrar", methods=["POST"])
def api_entrar():
    dados = request.get_json(force=True, silent=True) or {}
    conta, token, erro, status = contas.entrar(dados.get("usuario"),
                                               dados.get("senha"))
    if erro and status == 403 and conta and token:
        # Bloqueada: cookie só p/ a página de bloqueio mostrar o motivo.
        resp = make_response(jsonify({
            "error": erro, "bloqueada": True, "redirect": "/bloqueio",
            "motivo": str(conta.get("bloqueio_motivo") or "")}), 403)
        resp.set_cookie("poker_sessao", token,
                        max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="Lax", secure=_cookie_seguro(), path="/")
        return resp
    if erro:
        return _erro(erro, status)
    return _resposta_login(conta, token, status)


@api.route("/api/conta/eu")
def api_eu():
    conta = _exigir_login()
    if not conta:
        return _erro("Sessão não encontrada. Entre de novo.", 401)
    publica = contas.conta_publica(conta)
    mesa_atual = None
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room:
            # Mesa onde já estou sentado (restaurada do Mongo após
            # deploy): o lobby mostra "Voltar à minha mesa" pelo
            # servidor, sem depender do storage do aparelho.
            mesa_atual = {"code": room["code"],
                          "player_id": player["id"],
                          "nome": room.get("nome", "Mesa"),
                          "street": room.get("street", "")}
            _persistir_fim_da_mao(room)
            fichas = _minhas_fichas(room, player)
            if fichas:
                # saldo vivo disponível (pilha + guardado, sem o
                # apostado no pote), sem gravar no banco a cada
                # consulta: é o que o topo mostra em qualquer tela
                publica = {**publica, "perfil": {
                    **publica["perfil"], "saldo": fichas["disponivel"]},
                    "carteira": {**publica.get("carteira", {}),
                                 "saldo_fichas": fichas["disponivel"],
                                 "guardado": fichas["guardado_na_conta"]}}
    return jsonify({"ok": True, "conta": publica,
                    "mesa_atual": mesa_atual,
                    "modo_local": contas.modo_local()})


@api.route("/api/conta/saldo")
def api_saldo_tempo_real():
    """Saldo leve p/ tempo real: admin mexeu, jogador vê sem recarregar.

    As telas consultam isto a cada 2 segundos (fora da mesa, que já
    consulta o estado da mão). Devolve o disponível (o do topo, sem
    o apostado no pote) e o total da carteira.
    """
    conta = _conta_da_mesa()
    if not conta:
        return _erro("Sessão não encontrada. Entre de novo.", 401)
    if not conta.get("admin_jogador"):
        # Tempo real de verdade: relê do banco sem passar pelo
        # cache de 5s — ajuste do admin aparece na próxima
        # consulta (2s), mesmo se o cache estiver velho.
        fresca = banco.get_banco().buscar_conta(
            conta["usuario"], fresco=True)
        if fresca:
            conta = fresca
    total = max(0, int(conta["perfil"].get("saldo", 0) or 0))
    disponivel = total
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room:
            _persistir_fim_da_mao(room)
            fichas = _minhas_fichas(room, player)
            if fichas:
                disponivel = fichas["disponivel"]
                total = fichas["total"]
    return jsonify({
        "ok": True,
        "saldo_centavos": disponivel,
        "saldo_formatado": carteira.fmt_brl(disponivel),
        "saldo_total_centavos": total,
        "saldo_total_formatado": carteira.fmt_brl(total),
    })


@api.route("/api/conta/backup-local")
def api_backup_local():
    """Foto atual da conta p/ storage do navegador (só sem Mongo).

    Com Mongo configurado devolve modo_local=False e nenhum dado:
    quem manda é o banco, aparelho não guarda cópia.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Sessão não encontrada. Entre de novo.", 401)
    return jsonify({"ok": True, "modo_local": contas.modo_local(),
                    "backup_local": contas.snapshot_local(conta)})


@api.route("/api/conta/restaurar-local", methods=["POST"])
def api_restaurar_local():
    """Volta a conta guardada no aparelho (só sem Mongo, com senha).

    É o caminho de volta depois que o servidor reinicia e apaga o
    disco: o navegador manda a foto guardada + a senha digitada.
    """
    dados = request.get_json(force=True, silent=True) or {}
    snapshot = dados.get("snapshot")
    if not isinstance(snapshot, dict) or len(str(snapshot)) > 900_000:
        return _erro("Conta guardada neste aparelho não encontrada.", 400)
    conta, token, erro, status = contas.restaurar_local(
        snapshot, dados.get("senha"))
    if erro and status == 403 and conta and token:
        resp = make_response(jsonify({
            "error": erro, "bloqueada": True, "redirect": "/bloqueio",
            "motivo": str(conta.get("bloqueio_motivo") or "")}), 403)
        resp.set_cookie("poker_sessao", token,
                        max_age=SESSION_DAYS * 86400, httponly=True,
                        samesite="Lax", secure=_cookie_seguro(), path="/")
        return resp
    if erro:
        return _erro(erro, status)
    return _resposta_login(conta, token, status)


@api.route("/api/conta/sair", methods=["POST"])
def api_sair():
    contas.encerrar_sessao()
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("poker_sessao", path="/", httponly=True,
                       samesite="Lax", secure=_cookie_seguro())
    return resp


@api.route("/api/conta/perfil", methods=["POST"])
def api_atualizar_perfil():
    """Troca nome, avatar pronto e/ou foto de perfil (tela Perfil)."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para mexer no perfil.", 401)
    if request.files or request.form:
        dados = request.form
        if "foto" in request.files and request.files["foto"].filename:
            foto, erro_foto = contas.processar_foto(request.files["foto"])
            if erro_foto:
                return _erro(erro_foto, 400)
            conta["perfil"]["foto"] = foto
        if dados.get("remover_foto") == "1":
            conta["perfil"]["foto"] = ""
    else:
        dados = request.get_json(force=True, silent=True) or {}
    nome = str(dados.get("nome") or "").strip()[:24]
    if len(nome) >= 2:
        conta["nome"] = nome
    if dados.get("avatar"):
        conta["perfil"]["avatar"] = avatar_valido(dados.get("avatar"))
    banco.get_banco().salvar_conta(conta)
    return jsonify({"ok": True, "conta": contas.conta_publica(conta)})


@api.route("/api/conta/bonus-dia", methods=["POST"])
def api_bonus_dia():
    """Bônus do dia: 2% do saldo atual, 1x por dia (31/12/2026).

    Sem saldo não tem bônus — e não queima o bônus do dia: a pessoa
    pode depositar e pegar no mesmo dia. Saldo é o total vivo
    (na mesa: guardado + pilha + apostado + recompra pendente).
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para pegar o bônus.", 401)
    hoje = time.strftime("%Y-%m-%d")
    if conta["perfil"].get("bonus_dia") == hoje:
        return _erro("Você já pegou o bônus de hoje. Amanhã tem mais!", 409)
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room:
            _persistir_fim_da_mao(room)
            fichas = _minhas_fichas(room, player)
            saldo = fichas["total"] if fichas else 0
        else:
            saldo = max(0, int(conta["perfil"].get("saldo", 0)))
    if saldo <= 0:
        return _erro("Sem saldo, sem bônus: o bônus do dia é 2% do "
                     "seu saldo. Deposite na Carteira e pegue o bônus "
                     "de hoje.", 409)
    bonus = saldo * BONUS_DIA_PERCENTUAL // 100
    if bonus <= 0:
        return _erro("Seu saldo de "
                     f"{carteira.fmt_brl(saldo)} gera menos de "
                     "R$ 0,01 de bônus (2%). Deposite mais e pegue o "
                     "bônus de hoje.", 409)
    conta["perfil"]["bonus_dia"] = hoje
    banco.get_banco().salvar_conta(conta)
    carteira.creditar_bonus_carteira(conta, bonus)
    return jsonify({
        "ok": True, "bonus_centavos": bonus,
        "bonus_formatado": carteira.fmt_brl(bonus),
        "bonus_percentual": BONUS_DIA_PERCENTUAL,
        "saldo_base_centavos": saldo,
        "saldo_base_formatado": carteira.fmt_brl(saldo),
        "conta": contas.conta_publica(conta),
        "mensagem": f"Bônus do dia: +{carteira.fmt_brl(bonus)} "
                    f"(2% do seu saldo de {carteira.fmt_brl(saldo)})."})


@api.route("/api/carteira")
def api_carteira():
    """Carteira: um saldo só em R$, compra, saque Pix e histórico."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para ver a carteira.", 401)
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room:
            _persistir_fim_da_mao(room)
            fichas = _minhas_fichas(room, player)
            if fichas:
                conta = {**conta, "perfil": {
                    **conta["perfil"], "saldo": fichas["total"],
                    "guardado": fichas["guardado_na_conta"]}}
        publica = contas.conta_publica(conta)
    return jsonify({
        "ok": True,
        "carteira": publica["carteira"],
        "conta": publica,
    })


@api.route("/api/ranking")
def api_ranking():
    """Ranking: contas ordenadas pelo saldo fictício."""
    if not _exigir_login():
        return _erro("Entre na sua conta para ver o ranking.", 401)
    linhas = []
    for conta in banco.get_banco().listar_contas():
        perfil = conta.get("perfil", {})
        linhas.append({
            "nome": conta.get("nome", "Jogador"),
            "saldo": perfil.get("saldo", 0),
            "xp": perfil.get("xp", 0),
            "vitorias": perfil.get("stats", {}).get("vitorias", 0),
            "avatar": perfil.get("avatar", ""),
            "foto": perfil.get("foto", ""),
        })
    linhas.sort(key=lambda l: (l["saldo"], l["xp"]), reverse=True)
    return jsonify({"ranking": linhas[:20]})



# ------------------------------------------------------------------ afiliado
def _codigo_afiliado_limpo(codigo):
    return "".join(c for c in str(codigo or "").upper()
                   if c.isalnum())[:12]


def _dono_codigo_afiliado(codigo):
    codigo = _codigo_afiliado_limpo(codigo)
    if not codigo:
        return None
    for conta in banco.get_banco().listar_contas():
        if _codigo_afiliado_limpo(
                conta.get("perfil", {}).get("codigo_afiliado")) == codigo:
            return conta
    return None


def _validar_afiliado(conta, codigo):
    """(dono, erro): vazio = sem afiliado; próprio/inválido barra."""
    codigo = _codigo_afiliado_limpo(codigo)
    if not codigo:
        return None, None
    dono = _dono_codigo_afiliado(codigo)
    if not dono:
        return None, "Código de afiliado não encontrado. Confira o código."
    if dono["usuario"] == conta["usuario"]:
        return None, "Você não pode usar seu próprio código de afiliado."
    return dono, None


def _dono_afiliado_do_pedido(conta, pedido):
    """Usuário dono do código de afiliado guardado no pedido MP.

    A normalização da carteira (carteira._normalizar) reconstrói
    pagamentos_mp sem afiliado_codigo/afiliado_usuario/
    afiliado_creditado, então esses campos somem ao salvar/relêr o
    pedido. Por isso o código também vai na referência do pedido
    (external_reference, campo que sobrevive) e é recuperado daqui
    na confirmação; os campos afiliado_* continuam sendo passados
    ao registrar o pedido.
    """
    dono_usuario = str(pedido.get("afiliado_usuario") or "")
    if dono_usuario and dono_usuario != conta["usuario"]:
        return dono_usuario
    codigo = _codigo_afiliado_limpo(pedido.get("afiliado_codigo"))
    if not codigo:
        referencia = str(pedido.get("referencia") or "")
        if "-af-" in referencia:
            codigo = _codigo_afiliado_limpo(
                referencia.rsplit("-af-", 1)[1])
    dono = _dono_codigo_afiliado(codigo) if codigo else None
    if dono and dono["usuario"] != conta["usuario"]:
        return dono["usuario"]
    return ""


def _aplicar_bonus_afiliado(pagador, dono_usuario, preco, chave):
    """Approved: pagador e dono do código ganham 50% cada, 1x."""
    bonus = round(int(preco) / 2)
    if bonus <= 0 or not dono_usuario:
        return 0
    dono = banco.get_banco().buscar_conta(dono_usuario)
    if not dono or dono["usuario"] == pagador["usuario"]:
        return 0
    carteira.creditar_bonus_afiliado(
        pagador, bonus, chave + "-pagador",
        f"Bônus afiliado: +{carteira.fmt_brl(bonus)} (50% do depósito).")
    carteira.creditar_bonus_afiliado(
        dono, bonus, chave + "-dono",
        f"Bônus afiliado: +{carteira.fmt_brl(bonus)} "
        f"(50% do depósito do seu indicado).")
    return bonus


@api.route("/api/conta/afiliado", methods=["POST"])
def api_afiliado():
    """Botão Afiliado: gera (1x) e devolve código + link."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta.", 401)
    codigo = _codigo_afiliado_limpo(
        conta["perfil"].get("codigo_afiliado"))
    if not codigo:
        for _ in range(50):
            candidato = "".join(secrets.choice(
                "ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
            if not _dono_codigo_afiliado(candidato):
                codigo = candidato
                break
        conta["perfil"]["codigo_afiliado"] = codigo
        banco.get_banco().salvar_conta(conta)
    link = _base_url() + "/carteira?afiliado=" + codigo + "#comprar"
    curto, encurtado = bitly.encurtar(link)
    return jsonify({"ok": True, "codigo": codigo, "link": curto,
                    "encurtado": encurtado,
                    "mensagem": ("Quem depositar com seu código: "
                                 "vocês dois ganham 50% do valor, "
                                 "só com pagamento aprovado.")})


# ------------------------------------------------------------------ compra de saldo
def _pacote_publico(pacote, saldo_centavos):
    """Card de um pacote de saldo: valor em R$ e pronto."""
    preco = int(pacote["preco_centavos"])
    return {**pacote, "preco_formatado": carteira.fmt_brl(preco),
            "pode_comprar": True, "motivo": ""}


def _itens_da_compra(dados):
    """Lê os pacotes de saldo escolhidos e monta o detalhe.

    Aceita {"itens": {"saldo-10": 2}}, lista de {id, quantidade}
    ou {"valor_centavos": 3550} (valor digitado, mínimo R$ 0,50).
    Devolve (itens, total_centavos, total_saldo_centavos, erro):
    paga X, recebe X de saldo. Compra vazia é recusada.
    """
    if dados.get("valor_centavos") is not None:
        if dados.get("itens"):
            return None, 0, 0, "Escolha um valor só para comprar."
        valor = dados.get("valor_centavos")
        if isinstance(valor, bool) or not isinstance(valor, int):
            return None, 0, 0, "Digite um valor válido para comprar."
        if valor < COMPRA_MINIMA_CENTAVOS:
            return None, 0, 0, "Valor mínimo de compra: R$ 0,50."
        if valor > COMPRA_MAXIMA_CENTAVOS:
            return None, 0, 0, "Valor máximo de compra: R$ 100.000,00."
        formatado = carteira.fmt_brl(valor)
        item = {
            "id": "saldo-livre", "nome": f"Saldo {formatado}",
            "cor_nome": formatado, "quantidade": 1,
            "preco_unitario_centavos": valor,
            "fichas_unitarias": valor,
            "subtotal_centavos": valor, "subtotal_fichas": valor,
        }
        return [item], valor, valor, None
    bruto = dados.get("itens")
    quantidades = {}
    if isinstance(bruto, dict):
        quantidades = bruto
    elif isinstance(bruto, list):
        for item in bruto:
            if isinstance(item, dict) and item.get("id"):
                quantidades[str(item["id"])] = item.get("quantidade")
    if not quantidades:
        return None, 0, 0, "Escolha um pacote de saldo para comprar."
    itens, total_centavos, total_fichas = [], 0, 0
    for ficha in configuracao.pacotes_saldo():      # pacotes de saldo
        if ficha["id"] not in quantidades:
            continue
        qtd = quantidades[ficha["id"]]
        if isinstance(qtd, bool) or not isinstance(qtd, int) \
                or qtd < 0 or qtd > 999:
            return None, 0, 0, (
                f"Quantidade inválida para o pacote "
                f"{ficha['nome']}: use um número inteiro de 0 a 999.")
        if qtd == 0:
            continue
        itens.append({
            "id": ficha["id"], "nome": ficha["nome"],
            "cor_nome": ficha["cor_nome"], "quantidade": qtd,
            "preco_unitario_centavos": ficha["preco_centavos"],
            "fichas_unitarias": ficha["fichas"],
            "subtotal_centavos": qtd * ficha["preco_centavos"],
            "subtotal_fichas": qtd * ficha["fichas"],
        })
        total_centavos += qtd * ficha["preco_centavos"]
        total_fichas += qtd * ficha["fichas"]
    desconhecidas = [c for c in quantidades if c not in FICHA_POR_ID]
    if desconhecidas:
        return None, 0, 0, ("Pacote de saldo não encontrado: "
                            + ", ".join(sorted(desconhecidas)) + ".")
    if not itens or total_fichas <= 0:
        return None, 0, 0, "Escolha um pacote de saldo para comprar."
    return itens, total_centavos, total_fichas, None


@api.route("/api/loja/catalogo")
def api_catalogo():
    """Pacotes de saldo para comprar."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para comprar saldo.", 401)
    atual = carteira.garantir_carteira(conta)
    saldo = atual["saldo_carteira_centavos"]
    return jsonify({
        "fichas": [_pacote_publico(f, saldo)
                   for f in configuracao.pacotes_saldo()],
        "pacotes": [_pacote_publico(f, saldo)
                    for f in configuracao.pacotes_saldo()],
        "carteira": carteira.carteira_publica(conta),
        "saldo_fichas": conta["perfil"].get("saldo", 0),
        "mercadopago": {"ativo": mercadopago.ativo(), "modo": "teste",
                        "public_key": mercadopago.public_key()
                        if mercadopago.ativo() else "",
                        "contas": mercadopago.contas_publicas(),
                        "split_percentual":
                            mercadopago.SPLIT_PERCENTUAL},
    })



# ------------------------------------------------- Mercado Pago (teste)
# Checkout transparente Pix/cartão de teste. Token só do ambiente
# (MP_ACCESS_TOKEN_TESTE/MP_PUBLIC_KEY_TESTE no Render). Webhook é
# o servidor do William (notification_url exata); aqui NÃO tem
# webhook: saldo só cai consultando o pagamento e vendo approved.
_HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1"}


def _hostname_de(valor):
    """Hostname limpo de 'dominio', 'dominio:porta' ou URL inteira."""
    texto = str(valor or "").strip().lower()
    if not texto:
        return ""
    if "://" in texto:
        return urlparse(texto).hostname or ""
    return urlparse("//" + texto.split("/")[0]).hostname or ""


def _hosts_canonicos():
    """Hosts deste site vindos do ambiente (nunca do pedido).

    Render informa RENDER_EXTERNAL_HOSTNAME/URL; domínio próprio
    entra em POKER_HOSTS (ou POKER_HOST), separados por vírgula.
    """
    hosts = []
    for nome in ("RENDER_EXTERNAL_URL", "RENDER_EXTERNAL_HOSTNAME",
                 "POKER_HOST", "POKER_HOSTS"):
        for parte in re.split(r"[,\s]+", os.environ.get(nome, "")):
            host = _hostname_de(parte)
            if host and host not in hosts:
                hosts.append(host)
    return hosts


def _hosts_confiaveis():
    return set(_hosts_canonicos()) | _HOSTS_LOCAIS


def _base_url():
    """Base dos links gerados (afiliado/back_urls), sem Host forjado.

    O cabeçalho Host é do cliente: aceitar qualquer um deixava
    gerar/encurtar link p/ site externo com cara do jogo. Só vale
    host confiável do ambiente (ou localhost no desenvolvimento);
    fora disso usa o host canônico do ambiente, ou link relativo.
    """
    hostname = _hostname_de(request.host)
    if hostname in _hosts_confiaveis():
        esquema = ("http" if hostname in _HOSTS_LOCAIS else
                   "https" if request.is_secure
                   or hostname.endswith(".onrender.com")
                   or hostname in _hosts_canonicos() else "http")
        return f"{esquema}://{request.host}"
    canonicos = _hosts_canonicos()
    if canonicos:
        host = canonicos[0]
        esquema = "http" if host in _HOSTS_LOCAIS else "https"
        return f"{esquema}://{host}"
    return ""


EXPIRACAO_PAGAMENTO_SEGUNDOS = 15 * 60


def _expiracao_pagamento():
    """(epoch, ISO) da expiração de 15 minutos do pagamento MP."""
    instante = datetime.now(timezone.utc) + timedelta(
        seconds=EXPIRACAO_PAGAMENTO_SEGUNDOS)
    iso = instante.astimezone(
        ZoneInfo("America/Sao_Paulo")).isoformat(timespec="milliseconds")
    return int(instante.timestamp()), iso


def _epoch_iso(valor):
    try:
        return int(datetime.fromisoformat(
            str(valor).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


def _back_urls():
    base = _base_url()
    return {"success": base + "/carteira?pagamento=sucesso#comprar",
            "pending": base + "/carteira?pagamento=pendente#comprar",
            "failure": base + "/carteira?pagamento=falha#comprar"}


def _creditar_na_mesa(conta, dados, total, repetida):
    """Saldo creditado entra na pilha entre mãos (ou próxima mão)."""
    room = jogo.get_room(dados.get("code"))
    player = _jogador_da_conta(room, dados.get("player_id"), conta)
    if not player:
        room, player = _minha_mesa(conta)
    pendente = False
    if player and not repetida:
        if room["street"] in ("aguardando", "showdown"):
            player["chips"] += total
        else:
            player["recompra_pendente"] = \
                player.get("recompra_pendente", 0) + total
            pendente = True
    return player, pendente


def _resposta_compra(conta, itens, preco, total, repetida, player,
                     pendente, origem="simulado", extra=None):
    publica = contas.conta_publica(conta)
    detalhe = ", ".join(
        f"{i['quantidade']}× {i['cor_nome']}" for i in itens)
    rotulo = ("Pagamento Mercado Pago aprovado"
              if origem == "mercadopago_teste"
              else "Pagamento aprovado")
    corpo = {
        "ok": True, "moedas": total, "fichas": total, "itens": itens,
        "preco_centavos": preco,
        "preco_formatado": carteira.fmt_brl(preco),
        "saldo": conta["perfil"]["saldo"],
        "saldo_fichas": conta["perfil"]["saldo"],
        "carteira": publica["carteira"], "conta": publica,
        "repetida": repetida, "origem": origem,
        "back_urls": _back_urls(),
        "mensagem": (
            "Essa compra já tinha sido confirmada; nada foi "
            "creditado de novo." if repetida else
            f"{rotulo}: {carteira.fmt_brl(preco)}. "
            f"{detalhe} — saldo de {carteira.fmt_brl(total)} creditado. "
            + ("Como tem mão em andamento, o saldo entra na sua "
               "mesa na próxima mão. " if pendente else
               "Já caiu no seu saldo na mesa. " if player else "")),
    }
    if extra:
        corpo.update(extra)
    return jsonify(corpo)


def _confirmar_pedido_mp(conta, pedido, dados_req):
    """Consulta o MP e credita SÓ se approved batendo valor/ref.

    Devolve (resposta_json, status_http, creditou). Pagamento
    pendente/recusado não credita nada.
    """
    if pedido.get("creditado"):
        # Já processado: polling repetido NÃO consulta o MP de
        # novo, NÃO credita de novo e avisa ja_processado pro
        # cliente não repetir animação/push do mesmo pagamento.
        return _resposta_compra(
            conta, pedido["itens"], int(pedido["preco_centavos"]),
            int(pedido["saldo_centavos"]), True, None, False,
            origem="mercadopago_teste",
            extra={"status_pagamento": "approved",
                   "ja_processado": True,
                   "pagamento_id": pedido["pagamento_id"],
                   "metodo": pedido.get("metodo") or "pix"}), 200, False
    conta_mp = mercadopago.conta_por_id(pedido.get("conta_mp_id"))
    if pedido.get("conta_mp_id") not in ("", "principal") \
            and not conta_mp:
        raise mercadopago.ErroMercadoPago(
            "A conta Mercado Pago deste pagamento foi apagada; "
            "nenhum saldo foi creditado.")
    pagamento = mercadopago.consultar_pagamento(
        pedido["pagamento_id"],
        token=conta_mp["access_token"] if conta_mp else "")
    status = str(pagamento.get("status") or "")
    carteira.atualizar_pedido_mp(
        conta, pedido["referencia"], status=status,
        metodo=pagamento.get("payment_method_id") or pedido.get("metodo"))
    valor_mp = round(float(pagamento.get("transaction_amount") or 0) * 100)
    if (str(pagamento.get("external_reference") or "")
            != pedido["referencia"]
            or valor_mp != int(pedido["preco_centavos"])):
        return jsonify({
            "error": "Pagamento não confere com esta compra; "
                     "nenhum saldo foi creditado.",
            "status_pagamento": status}), 409, False
    expira_em = int(pedido.get("expira_em") or 0)
    aprovado_em = _epoch_iso(pagamento.get("date_approved"))
    expirado = bool(expira_em and time.time() > expira_em and (
        status != "approved"
        or (aprovado_em and aprovado_em > expira_em)))
    if expirado:
        carteira.atualizar_pedido_mp(
            conta, pedido["referencia"], status="expired")
        return jsonify({
            "ok": False, "status_pagamento": "expired",
            "status_mercadopago": status, "expirado": True,
            "pagamento_id": pedido["pagamento_id"],
            "expira_em": expira_em,
            "expiracao_segundos": EXPIRACAO_PAGAMENTO_SEGUNDOS,
            "mensagem": ("Pagamento expirado após 15 minutos; "
                         "nenhum saldo foi creditado. Gere um novo "
                         "pagamento para tentar de novo."),
            "saldo": conta["perfil"].get("saldo", 0),
            "conta": contas.conta_publica(conta),
            "back_urls": _back_urls()}), 200, False
    if status != "approved":
        return jsonify({
            "ok": False, "status_pagamento": status,
            "pagamento_id": pedido["pagamento_id"],
            "expira_em": expira_em,
            "expiracao_segundos": EXPIRACAO_PAGAMENTO_SEGUNDOS,
            "mensagem": ("Pagamento Pix aguardando: pague "
                         "o QR Code/copia e cola que o saldo cai "
                         "assim que aprovar."
                         if status in ("pending", "in_process")
                         else "Pagamento não aprovado "
                              f"({status}); nenhum saldo creditado."),
            "saldo": conta["perfil"].get("saldo", 0),
            "conta": contas.conta_publica(conta),
            "back_urls": _back_urls()}), 200, False
    with jogo.LOCK:
        atual, erro, http, campo, repetida = \
            carteira.comprar_saldo_direto(
                conta, pedido["itens"], pedido["preco_centavos"],
                pedido["saldo_centavos"], pedido["nome"],
                pedido["cpf_mascarado"], pedido["telefone"],
                chave="mp-" + str(pedido["pagamento_id"]),
                device_id=pedido.get("device_id", ""),
                origem="mercadopago_teste",
                pagamento_id=pedido["pagamento_id"],
                metodo=pedido.get("metodo") or pagamento.get("payment_method_id"),
                conta_mp_id=pedido.get("conta_mp_id", ""),
                conta_mp_nome=pedido.get("conta_mp_nome", ""))
        if erro:
            return jsonify({"error": erro, "campo": campo}), http, False
        bonus_afiliado = 0
        if not repetida and not pedido.get("afiliado_creditado"):
            # afiliado_* pode ter sido descartado ao salvar o
            # pedido: recupera o dono pelo código da referência.
            # Idempotente pela chave do bônus em cada conta.
            bonus_afiliado = _aplicar_bonus_afiliado(
                conta, _dono_afiliado_do_pedido(conta, pedido),
                int(pedido["preco_centavos"]),
                "afiliado-mp-" + str(pedido["pagamento_id"]))
        player, pendente = _creditar_na_mesa(
            conta, dados_req,
            int(pedido["saldo_centavos"]) + bonus_afiliado, repetida)
    carteira.atualizar_pedido_mp(
        conta, pedido["referencia"], status="approved", creditado=True,
        afiliado_creditado=True if bonus_afiliado else None)
    return _resposta_compra(
        conta, pedido["itens"], int(pedido["preco_centavos"]),
        int(pedido["saldo_centavos"]), repetida, player, pendente,
        origem="mercadopago_teste",
        extra={"status_pagamento": "approved",
               "ja_processado": bool(repetida),
               "pagamento_id": pedido["pagamento_id"],
               "bonus_afiliado_centavos": bonus_afiliado,
               "metodo": pedido.get("metodo") or "pix"}), 200, True


def _comprar_mercadopago(conta, dados, itens, preco, total):
    """Cria pagamento de teste (Pix/cartão do Brick) e confirma."""
    form = dados.get("pagamento_mp")
    if not isinstance(form, dict) or not form.get("payment_method_id"):
        return _erro("Escolha Pix ou cartão no Mercado Pago "
                     "para gerar o pagamento.", 400)
    dono_afiliado, erro_afiliado = _validar_afiliado(
        conta, dados.get("codigo_afiliado"))
    if erro_afiliado:
        return jsonify({"error": erro_afiliado,
                        "campo": "codigo_afiliado"}), 400
    comprador, erro, campo = carteira.validar_dados_compra(
        conta, dados.get("nome"), dados.get("cpf"),
        dados.get("telefone"))
    if erro:
        return jsonify({"error": erro, "campo": campo}), 400
    metodo = str(form.get("payment_method_id"))[:40]
    ligados = mercadopago.metodos()
    if metodo == "pix" and not ligados["pix"]:
        return _erro("Pix desligado pelo administrador. "
                     "Pague no cartão.", 400)
    if metodo != "pix" and not ligados["cartao"]:
        return _erro("Cartão desligado pelo administrador. "
                     "Pague no Pix.", 400)
    if metodo != "pix" and preco <= 1000:
        # Cartão de crédito só acima de R$ 10,00; até R$ 10,00, Pix.
        return _erro("Cartão de crédito só acima de R$ 10,00. "
                     "Até R$ 10,00, pague no Pix.", 400)
    token = str(form.get("token") or "")[:200]
    if metodo != "pix" and not token:
        return _erro("Cartão não foi tokenizado pelo "
                     "Mercado Pago; confira os dados do cartão.", 400)
    conta_mp = mercadopago.conta_por_id(dados.get("conta_mp"))
    if not conta_mp:
        return _erro("Conta Mercado Pago não encontrada. "
                     "Escolha uma conta pra depositar.", 400)
    split_centavos = (round(preco * mercadopago.SPLIT_PERCENTUAL / 100)
                      if not conta_mp["principal"] else 0)
    codigo_afiliado = _codigo_afiliado_limpo(dados.get("codigo_afiliado"))
    # O código de afiliado vai também na referência: a normalização
    # da carteira descarta afiliado_* ao salvar/relêr o pedido, mas
    # a referência (external_reference) sobrevive e permite pagar o
    # bônus no approved. Código de afiliado é p/ compartilhar, não
    # é segredo.
    referencia = "poker-" + uuid.uuid4().hex + (
        "-af-" + codigo_afiliado if dono_afiliado and codigo_afiliado
        else "")
    expira_em, date_of_expiration = _expiracao_pagamento()
    pedido = carteira.registrar_pedido_mp(
        conta, referencia, itens, preco, total, comprador,
        device_id=dados.get("device_id", ""), expira_em=expira_em,
        metodo=metodo, conta_mp_id=conta_mp["id"],
        conta_mp_nome=conta_mp["nome"],
        split_centavos=split_centavos,
        afiliado_codigo=codigo_afiliado,
        afiliado_usuario=dono_afiliado["usuario"] if dono_afiliado else "")
    nome_partes = comprador["nome"].split()
    payer_form = form.get("payer") if isinstance(
        form.get("payer"), dict) else {}
    email = str(payer_form.get("email") or "").strip()
    if "@" not in email:
        email = conta["usuario"] if "@" in conta["usuario"] \
            else conta["usuario"] + "@teste.com"
    corpo = {
        "transaction_amount": round(preco / 100, 2),
        "description": f"Cartão Passaporte {carteira.fmt_brl(total)}",
        "payment_method_id": metodo,
        "external_reference": referencia,
        # Pix e cartão expiram em 15 minutos.
        "date_of_expiration": date_of_expiration,
        # Webhook do servidor do William, URL exata que ele passou.
        "notification_url": mercadopago.NOTIFICATION_URL,
        "payer": {
            "email": email[:120],
            "first_name": nome_partes[0][:40],
            "last_name": " ".join(nome_partes[1:])[:60],
            "identification": {"type": "CPF",
                               "number": comprador["cpf"]},
        },
        "additional_info": {
            "items": [{
                # Id seguindo a descrição: saldo-30 vira
                # cartao-passaporte-30 (valor conforme a compra).
                "id": ("cartao-passaporte-" + (
                    str(int(i["preco_unitario_centavos"]) // 100)
                    if int(i["preco_unitario_centavos"]) % 100 == 0
                    else "%d-%02d" % (
                        int(i["preco_unitario_centavos"]) // 100,
                        int(i["preco_unitario_centavos"]) % 100)))[:40],
                "title": ("Cartão Passaporte " + carteira.fmt_brl(
                    int(i["preco_unitario_centavos"])))[:60],
                "quantity": int(i["quantidade"]),
                "unit_price": round(
                    int(i["preco_unitario_centavos"]) / 100, 2),
            } for i in itens],
            "payer": {
                "first_name": nome_partes[0][:40],
                "last_name": " ".join(nome_partes[1:])[:60],
                "phone": {"area_code": comprador["telefone"][:2],
                          "number": comprador["telefone"][2:]},
            },
        },
        "metadata": {"origem": "poker_modo_teste",
                     "conta_mp": conta_mp["nome"],
                     "split_percentual":
                         mercadopago.SPLIT_PERCENTUAL
                         if split_centavos else 0,
                     "back_url_success": _back_urls()["success"],
                     "back_url_pending": _back_urls()["pending"],
                     "back_url_failure": _back_urls()["failure"]},
    }
    if split_centavos:
        # Split 50%: application_fee vai pra conta principal
        # (dona da aplicação); resto fica na conta escolhida.
        corpo["application_fee"] = mercadopago.application_fee(preco)
    if token:
        corpo["token"] = token
        corpo["installments"] = max(
            1, min(12, int(form.get("installments") or 1)))
        if form.get("issuer_id"):
            corpo["issuer_id"] = str(form["issuer_id"])[:30]
    try:
        pagamento = mercadopago.criar_pagamento(
            corpo, idempotencia=referencia,
            device_id=dados.get("device_id", ""),
            token=conta_mp["access_token"])
    except mercadopago.ErroMercadoPago as exc:
        carteira.atualizar_pedido_mp(conta, referencia, status="erro")
        return _erro(str(exc), 502)
    pagamento_id = str(pagamento.get("id") or "")
    status = str(pagamento.get("status") or "")
    expira_mp = _epoch_iso(pagamento.get("date_of_expiration"))
    if expira_mp:
        expira_em = expira_mp
        date_of_expiration = str(pagamento["date_of_expiration"])
    pedido = carteira.atualizar_pedido_mp(
        conta, referencia, pagamento_id=pagamento_id, status=status,
        expira_em=expira_em,
        metodo=pagamento.get("payment_method_id") or metodo) or pedido
    if status == "approved":
        # Mesmo aprovado na criação, confirma CONSULTANDO o MP.
        try:
            resposta, http, _ = _confirmar_pedido_mp(conta, pedido, dados)
            return resposta, http
        except mercadopago.ErroMercadoPago as exc:
            return _erro(str(exc), 502)
    transacao = ((pagamento.get("point_of_interaction") or {})
                 .get("transaction_data") or {})
    return jsonify({
        "ok": False, "status_pagamento": status,
        "conta_mp": conta_mp["nome"],
        "split_percentual": mercadopago.SPLIT_PERCENTUAL
        if split_centavos else 0,
        "pagamento_id": pagamento_id, "referencia": referencia,
        "metodo": metodo, "expira_em": expira_em,
        "date_of_expiration": date_of_expiration,
        "expiracao_segundos": EXPIRACAO_PAGAMENTO_SEGUNDOS,
        "pix": {
            "qr_code": transacao.get("qr_code", ""),
            "qr_code_base64": transacao.get("qr_code_base64", ""),
            "ticket_url": transacao.get("ticket_url", ""),
            "recebedor": mercadopago.dados_recebedor(
                transacao.get("qr_code", ""),
                token=conta_mp["access_token"]),
        } if metodo == "pix" else None,
        "mensagem": (
            "Pix gerado: pague o QR Code/copia e cola "
            "em até 15 minutos. O saldo só cai quando o Mercado "
            "Pago aprovar."
            if metodo == "pix" and status in ("pending", "in_process")
            else f"Pagamento {status or 'não aprovado'}; "
                 "nenhum saldo foi creditado."),
        "saldo": conta["perfil"].get("saldo", 0),
        "conta": contas.conta_publica(conta),
        "back_urls": _back_urls(),
    }), 200


@api.route("/api/loja/pagamento/<pagamento_id>")
def api_consultar_pagamento(pagamento_id):
    """Polling do Pix: consulta o MP e credita só no approved."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para comprar saldo.", 401)
    if not mercadopago.ativo():
        return _erro("Mercado Pago não configurado.", 400)
    pedido = carteira.pedido_mp_por_pagamento(conta, pagamento_id)
    if not pedido:
        return _erro("Pagamento não encontrado nesta conta.", 404)
    try:
        resposta, http, _ = _confirmar_pedido_mp(conta, pedido, {})
        return resposta, http
    except mercadopago.ErroMercadoPago as exc:
        return _erro(str(exc), 502)

@api.route("/api/loja/comprar", methods=["POST"])
def api_comprar_saldo():
    """Comprar saldo direto: dados + pagamento simulado aprovado.

    Compra uma só: escolheu o pacote, preencheu os dados, o saldo
    cai na conta e joga. Na mesa, entra entre mãos (no meio da mão
    fica pendente para a próxima). Sem pagamento real.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para comprar saldo.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    itens, preco, total, erro_itens = _itens_da_compra(dados)
    if erro_itens:
        return _erro(erro_itens, 400)
    if mercadopago.ativo():
        # Com MP teste configurado, compra é pelo checkout
        # transparente; sem token/public key, simulação atual.
        return _comprar_mercadopago(conta, dados, itens, preco, total)
    metodo_sim = str(dados.get("metodo_pagamento")
                     or dados.get("metodo") or "pix")
    ligados = mercadopago.metodos()
    if metodo_sim == "pix" and not ligados["pix"]:
        return _erro("Pix desligado pelo administrador. "
                     "Pague no cartão.", 400)
    if metodo_sim != "pix" and not ligados["cartao"]:
        return _erro("Cartão desligado pelo administrador. "
                     "Pague no Pix.", 400)
    if metodo_sim != "pix" and preco <= 1000:
        return _erro("Cartão de crédito só acima de R$ 10,00. "
                     "Até R$ 10,00, pague no Pix.", 400)
    dono_afiliado, erro_afiliado = _validar_afiliado(
        conta, dados.get("codigo_afiliado"))
    if erro_afiliado:
        return jsonify({"error": erro_afiliado,
                        "campo": "codigo_afiliado"}), 400
    with jogo.LOCK:
        atual, erro, status, campo, repetida = carteira.comprar_saldo_direto(
            conta, itens, preco, total, dados.get("nome"),
            dados.get("cpf"), dados.get("telefone"),
            chave=dados.get("chave_idempotencia", ""),
            device_id=dados.get("device_id", ""),
            metodo=dados.get("metodo_pagamento") or dados.get("metodo") or "pix")
        if erro:
            return jsonify({"error": erro, "campo": campo}), status
        bonus_afiliado = 0
        if not repetida and dono_afiliado:
            bonus_afiliado = _aplicar_bonus_afiliado(
                conta, dono_afiliado["usuario"], preco,
                "afiliado-sim-" + str(dados.get("chave_idempotencia")
                                      or uuid.uuid4().hex))
        player, pendente = _creditar_na_mesa(
            conta, dados, total + bonus_afiliado, repetida)
    return _resposta_compra(conta, itens, preco, total, repetida,
                            player, pendente,
                            extra={"status_pagamento": "approved",
                                   "bonus_afiliado_centavos": bonus_afiliado,
                                   "metodo": dados.get("metodo_pagamento") or "pix"})


# ------------------------------------------------------------------ saque
def _minha_mesa(conta, code=None):
    """(sala, jogador) onde a conta está sentada, ou (None, None).

    Se vier o código da sala, prefere aquela; senão usa a mesa mais
    recente em que a pessoa está sentada.
    """
    candidatos = []
    for room in jogo.ROOMS.values():
        for p in room["players"]:
            if not p["is_bot"] and p.get("usuario") == conta["usuario"]:
                candidatos.append((room, p))
    if not candidatos:
        return None, None
    if code:
        for room, p in candidatos:
            if room["code"] == str(code).upper().strip():
                return room, p
    candidatos.sort(key=lambda rp: rp[0].get("created_at", 0), reverse=True)
    return candidatos[0]


def _numero_br(valor):
    """Número digitado no modelo brasileiro: 1.000 / 1.000,00 / 1000."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return int(valor)
    texto = str(valor or "").strip().replace(".", "").replace(",", ".")
    try:
        return int(float(texto))
    except ValueError:
        return None


def _fmt_br(numero):
    """5.000 no modelo brasileiro (ponto de milhar)."""
    return f"{int(numero):,}".replace(",", ".")


def _estado_saque(conta, code=None):
    """Foto do saque Pix: saldo, disponível, chave cadastrada, histórico.

    Disponível = saldo total fora de mão em andamento. Sacou, saiu:
    o valor baixa do saldo total, não fica guardado na Carteira.
    """
    perfil = conta["perfil"]
    room, player = _minha_mesa(conta, code)
    if room:
        _persistir_fim_da_mao(room)   # mão acabou? saldo total já fecha
    guardado = max(0, int(perfil.get("guardado", 0)))
    if player:
        na_mesa = player["chips"] + player.get("total_bet", 0)
        total = guardado + na_mesa + player.get("recompra_pendente", 0)
        entre_maos = room["street"] in ("aguardando", "showdown")
    else:
        na_mesa, entre_maos = 0, True
        total = max(0, int(perfil.get("saldo", 0)))
        guardado = total
    pode = bool(entre_maos and total > 0)
    if not entre_maos:
        motivo = ("Mão em andamento: o saque Pix só abre entre uma mão "
                  "e outra, para não tirar saldo do pote.")
    elif total <= 0:
        motivo = "Você está sem saldo para sacar. Compre saldo primeiro."
    else:
        motivo = ""
    publica = carteira.carteira_publica(conta)
    return {
        "ok": True,
        "na_mesa": na_mesa,
        "guardado_na_conta": guardado,
        "saldo": total,
        "total": total,
        "disponivel_saque": total if entre_maos else 0,
        "sala": room["code"] if room else "",
        "fase": room["street"] if room else "",
        "pode_sacar": pode,
        "motivo": motivo,
        "chave_pix": publica.get("dados_saque", {}),
        "historico": list(reversed(perfil.get("saques", [])))[:20],
        "carteira": publica,
        "conta": contas.conta_publica(conta),
    }


@api.route("/api/saque/estado")
def api_saque_estado():
    """Estado da tela de saque Pix (exige login)."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para ver o saque.", 401)
    with jogo.LOCK:
        return jsonify(_estado_saque(conta, request.args.get("code")))


@api.route("/api/saque", methods=["POST"])
def api_saque():
    """Saque Pix simulado: retira saldo de verdade.

    Exige chave Pix (cadastrada mascarada na conta ou digitada agora,
    que vira a cadastrada). Sacou, saiu: o valor baixa do saldo total
    (guardado, pilha e recompra pendente, nessa ordem), entra no
    histórico como saída e NÃO fica guardado na Carteira. Só entre
    mãos se estiver sentado; sem mesa, saca do saldo da conta.
    Confirmação simulada, sem transferência Pix real.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para sacar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    if dados.get("levar_de_volta"):
        return _erro("Saque agora é via Pix: o valor sai do seu saldo. "
                     "Não existe levar saldo de volta.", 400)
    with jogo.LOCK:
        room, player = _minha_mesa(conta, dados.get("code"))
        if room and room["street"] not in ("aguardando", "showdown"):
            return _erro("Mão em andamento: o saque Pix só abre entre "
                         "uma mão e outra, para não tirar saldo do pote.",
                         409)
        if room:
            _persistir_fim_da_mao(room)
        perfil = conta["perfil"]
        guardado = max(0, int(perfil.get("guardado", 0)))
        if player:
            total = (guardado + player["chips"]
                     + player.get("recompra_pendente", 0))
        else:
            total = max(0, int(perfil.get("saldo", 0)))
            guardado = total
        valor = total if dados.get("tudo") else _numero_br(dados.get("valor"))
        if valor is None or valor <= 0:
            return _erro("Digite um valor válido, por exemplo 10,00.", 400)
        if valor > total:
            return _erro(f"Você só tem {carteira.fmt_brl(total)} de saldo "
                         "para sacar.", 400)
        tipo, mascara, erro_pix = carteira.resolver_chave_pix(
            conta, dados.get("chave_pix"))
        if erro_pix:
            return jsonify({"error": erro_pix, "campo": "chave_pix"}), 400
        # Baixa de verdade: guardado -> pilha -> recompra pendente.
        restante = valor
        tirar = min(restante, guardado)
        guardado -= tirar
        restante -= tirar
        if player and restante:
            tirar = min(restante, player["chips"])
            player["chips"] -= tirar
            restante -= tirar
        if player and restante:
            player["recompra_pendente"] = max(
                0, player.get("recompra_pendente", 0) - restante)
            restante = 0
        saldo_depois = total - valor
        perfil["guardado"] = guardado
        perfil["saldo"] = saldo_depois
        ids_existentes = {
            item.get("id") for item in perfil.get("saques", [])
            if isinstance(item, dict)}
        saque_id = "SQ-" + secrets.token_hex(4).upper()
        while saque_id in ids_existentes:
            saque_id = "SQ-" + secrets.token_hex(4).upper()
        registro = {
            "id": saque_id,
            "tipo": "saque_pix",
            "valor": valor,
            "sala": room["code"] if room else "",
            "mesa_depois": player["chips"] if player else 0,
            "guardado_depois": guardado,
            "saldo_depois": saldo_depois,
            "chave_pix_mascarada": mascara,
            "quando": int(time.time()),
        }
        perfil.setdefault("saques", []).append(registro)
        perfil["saques"] = perfil["saques"][-50:]
        banco.get_banco().salvar_conta(conta)
        carteira.registrar_saque_pix(
            conta, valor, tipo, mascara,
            sala=room["code"] if room else "", saque_id=saque_id)
        if room and player:
            jogo.log(room,
                     f"{player['name']} sacou {carteira.fmt_brl(valor)} "
                     "via Pix (simulado). O saldo saiu da conta.",
                     player, "bonus")
        estado = _estado_saque(conta, room["code"] if room else None)
        estado["mensagem"] = (
            f"Você sacou {carteira.fmt_brl(valor)} via Pix para a "
            f"chave {mascara}. Seu saldo agora é "
            f"{carteira.fmt_brl(saldo_depois)}.")
        estado["saque"] = registro
        return jsonify(estado)

def _liberar_outras_mesas(conta, exceto_code=None):
    """Uma conta, um lugar: sair das outras mesas antes de sentar.

    Sem isso, criar sala nova copiava o saldo inteiro para a pilha
    nova e a antiga continuava viva — saldo criado do nada. Entre
    mãos, o lugar antigo é liberado e a pilha volta para o total da
    conta. No meio de uma mão, bloqueia: a pessoa volta para aquela
    mesa e termina a mão antes de sentar em outra.
    Retorna mensagem de erro ou None.
    """
    for room in list(jogo.ROOMS.values()):
        if exceto_code and room["code"] == exceto_code:
            continue
        player = next((p for p in room["players"]
                       if not p["is_bot"]
                       and p.get("usuario") == conta["usuario"]), None)
        if not player:
            continue
        if room["street"] not in ("aguardando", "showdown"):
            return (f"Você já está numa mão na sala {room['code']}. "
                    "Termine aquela mão antes de sentar em outra mesa.")
        _persistir_fim_da_mao(room)
        perfil = conta["perfil"]
        perfil["saldo"] = (int(perfil.get("guardado", 0)) + player["chips"]
                           + player.get("recompra_pendente", 0))
        banco.get_banco().salvar_conta(conta)
        carteira.sincronizar(conta)
        dealer_id = (room["players"][room["dealer"]]["id"]
                     if 0 <= room["dealer"] < len(room["players"]) else None)
        room["players"].remove(player)
        if dealer_id:
            room["dealer"] = next(
                (i for i, p in enumerate(room["players"])
                 if p["id"] == dealer_id), -1)
        humanos = [p for p in room["players"] if not p["is_bot"]]
        if not humanos:
            jogo.ROOMS.pop(room["code"], None)
        elif room["host_id"] == player["id"]:
            room["host_id"] = humanos[0]["id"]
    return None


# ------------------------------------------------------------------ mesas
def _resposta_mesa(room, player):
    return jsonify({"code": room["code"], "numero": room.get("numero", 1),
                    "nome_mesa": room.get("nome", "Mesa 1"),
                    "player_id": player["id"],
                    "baralho": room.get("baralho") or configuracao.baralho(),
                    "state": _estado(room, player["id"], player.get("usuario"))})


def _com_casa_dos_dados(dados):
    """Escolha do participante: com a casa (robôs) ou só jogadores.
    Sem escolha no pedido, vale com a casa (jeito de sempre)."""
    if not isinstance(dados, dict) or "com_casa" not in dados:
        return True
    valor = dados.get("com_casa")
    if isinstance(valor, str):
        return valor.strip().lower() not in ("false", "0", "nao", "não",
                                             "jogadores", "sem_casa")
    return bool(valor)


def _adversarios_dos_dados(dados):
    """Adversários da casa selecionados: 1 a 5 nomes válidos, sem repetir.
    None = não veio seleção; lista vazia/inválida = erro p/ mostrar."""
    if not isinstance(dados, dict) or "adversarios" not in dados:
        return None
    bruto = dados.get("adversarios")
    if not isinstance(bruto, list):
        return []
    nomes = []
    for n in bruto:
        n = str(n or "").strip()
        if n in BOT_NAMES and n not in nomes:
            nomes.append(n)
    return nomes[:MAX_PLAYERS - 1]


def _baralho_dos_dados(dados):
    """Baralho escolhido no convite: atual|cardmeister|webisso.
    None = não escolheu (vale padrão do admin); inválido = erro."""
    if not isinstance(dados, dict) or "baralho" not in dados:
        return None
    valor = str(dados.get("baralho") or "").strip().lower()
    return valor if valor in configuracao.BARALHOS else ""


def _criar_mesa_numerada(conta, com_casa=True, adversarios=None, baralho=None):
    """Cria a próxima Mesa numerada com a conta de anfitriã."""
    perfil = conta["perfil"]
    # Um saldo só: saldo inteiro vai pra mesa, nada fica fora.
    na_mesa = max(0, int(perfil["saldo"]))
    if int(perfil.get("guardado", 0)):
        perfil["guardado"] = 0
        banco.get_banco().salvar_conta(conta)
        carteira.sincronizar(conta)
    return jogo.make_room(
        conta["nome"], na_mesa, usuario=conta["usuario"],
        avatar=perfil["avatar"], foto=perfil["foto"],
        com_casa=com_casa, adversarios=adversarios,
        baralho=baralho or configuracao.baralho())


def _sentar(conta, room):
    """Senta a conta numa mesa com vaga de verdade. (player, erro)

    Robô NUNCA cede lugar: se os 6 lugares estão ocupados — mesmo
    sendo 1 pessoa + 5 robôs jogando — a mesa está lotada e ninguém
    entra no lugar de robô. Convite/código só entra com lugar livre.
    """
    for p in room["players"]:
        if p.get("usuario") == conta["usuario"] and not p["is_bot"]:
            return p, None
    if conta.get("admin_jogador"):
        return None, ("Entre nesta mesa pelo painel administrador, "
                      "escolhendo nome, avatar e saldo do seu jogador.")
    if len(room["players"]) >= MAX_PLAYERS \
            or len(jogo.humanos(room)) >= MAX_PLAYERS:
        return None, (f"{room.get('nome', 'Mesa')} lotada "
                      f"({MAX_PLAYERS} lugares). Entre para jogar e "
                      "você cai na próxima mesa numerada.")
    erro = _liberar_outras_mesas(conta, exceto_code=room["code"])
    if erro:
        return None, erro
    perfil = conta["perfil"]
    if int(perfil.get("guardado", 0)):
        perfil["guardado"] = 0
        banco.get_banco().salvar_conta(conta)
        carteira.sincronizar(conta)
    player = jogo.make_player(
        conta["nome"],
        chips=max(0, int(perfil["saldo"])),
        usuario=conta["usuario"], avatar=perfil["avatar"],
        foto=perfil["foto"])
    # Entrou no MEIO de uma mão (só por convite, com lugar livre):
    # espera a vez do big blind. Entre mãos (aguardando/showdown)
    # entra já na próxima mão — quem saiu da mesa e voltou pelo
    # código não pode ficar de fora esperando um blind que nunca
    # chega porque a mão não começa (bug 31/12/2026).
    player["esperando_blind"] = (
        room["hand_no"] > 0
        and room["street"] not in ("aguardando", "showdown"))
    room["players"].append(player)
    jogo.log(room, f"{player['name']} entrou na {room.get('nome', 'mesa')}.")
    if player["esperando_blind"]:
        room["message"] = (f"{player['name']} entrou e espera a vez "
                           "do big blind para jogar.")
    return player, None


@api.route("/api/jogar", methods=["POST"])
def api_jogar():
    """Entrar para jogar: mesa aguardando com vaga ou próxima numerada.

    - Já sentado: volta para a própria mesa (uma pessoa, uma mesa).
    - Primeira mesa numerada aguardando (ainda não começou) com vaga.
    - Se todas estão lotadas ou jogando, cria a próxima Mesa numerada.
    Mesa jogando — inclusive sozinho com 5 robôs — nunca recebe
    gente nova por aqui nem perde robô: quem chega monta a dele.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    com_casa = _com_casa_dos_dados(dados)
    adversarios = _adversarios_dos_dados(dados)
    if adversarios is not None and not adversarios:
        return _erro("Selecione de 1 a 5 adversários da casa para jogar.", 400)
    with jogo.LOCK:
        _limpar_inativas()
        if adversarios:
            # Já tem mesa contra a casa (ex.: deploy atualizou a
            # página no meio do jogo): volta pra MESMA mesa/mão em
            # vez de montar outra e perder o jogo que estava.
            # Só monta mesa nova entre mãos com adversários
            # diferentes dos que já estão sentados.
            room_atual, player_atual = _minha_mesa(conta)
            if room_atual and player_atual \
                    and room_atual.get("adversarios"):
                mao_rolando = room_atual["street"] not in (
                    "aguardando", "showdown")
                mesmos = sorted(room_atual["adversarios"]) \
                    == sorted(adversarios)
                if mao_rolando or mesmos:
                    return _resposta_mesa(room_atual, player_atual)
            # mesa própria contra os adversários escolhidos
            erro = _liberar_outras_mesas(conta)
            if erro:
                return _erro(erro, 409)
            room, host = _criar_mesa_numerada(
                conta, com_casa=True, adversarios=adversarios)
            return _resposta_mesa(room, host)
        room, player = _minha_mesa(conta)
        if room and player:
            return _resposta_mesa(room, player)
        # Só cai em mesa pública aguardando do MESMO modo escolhido:
        # quem quer só jogadores não cai em mesa com a casa, e mesa
        # contra a casa com adversários escolhidos é do anfitrião
        # (convidado só entra nela pelo código/link que ele mandar).
        candidatas = [r for r in jogo.ROOMS.values()
                      if jogo.mesa_aguardando_com_vaga(r)
                      and not r.get("adversarios")
                      and bool(r.get("com_casa", True)) == com_casa]
        candidatas.sort(key=lambda r: r.get("numero", 999))
        if candidatas:
            player, erro = _sentar(conta, candidatas[0])
            if erro:
                return _erro(erro, 409)
            return _resposta_mesa(candidatas[0], player)
        room, host = _criar_mesa_numerada(conta, com_casa=com_casa)
        return _resposta_mesa(room, host)


@api.route("/api/criar-sala", methods=["POST"])
def api_criar_sala():
    """Monta a própria mesa numerada (convidar gente ou robôs)."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para criar uma sala.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    with jogo.LOCK:
        erro = _liberar_outras_mesas(conta)
        if erro:
            return _erro(erro, 409)
        adversarios = _adversarios_dos_dados(dados)
        if adversarios is not None and not adversarios:
            return _erro("Selecione de 1 a 5 adversários da casa.", 400)
        baralho = _baralho_dos_dados(dados)
        if baralho == "":
            return _erro("Escolha o baralho atual, o CardMeister ou o Webisso.", 400)
        room, host = _criar_mesa_numerada(
            conta, com_casa=_com_casa_dos_dados(dados),
            adversarios=adversarios, baralho=baralho)
        return _resposta_mesa(room, host)


@api.route("/api/entrar", methods=["POST"])
def api_entrar_sala():
    """Entrar por convite/código daquela mesa, com vaga de verdade.

    Robô não sai para dar lugar: mesa com 6 lugares ocupados está
    lotada, mesmo com robôs. Com lugar livre, entra e espera o
    big blind se a mesa já começou.
    """
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para entrar na mesa.", 401)

    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada. Confira o código.", 404)
        player, erro = _sentar(conta, room)
        if erro:
            return _erro(erro, 409)
        return _resposta_mesa(room, player)


@api.route("/api/estado")
def api_estado():
    conta = _conta_da_mesa(request.args.get("code"))
    if not conta:
        return _erro("Entre na sua conta para ver a mesa.", 401)
    with jogo.LOCK:
        room = jogo.get_room(request.args.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        player = _jogador_da_conta(
            room, request.args.get("player_id"), conta)
        if not player:
            # Código da mesa + player_id alheio não é entrada:
            # convite entra por /api/entrar e recebe o próprio lugar.
            return _erro("Jogador não encontrado nesta mesa.", 403)
        return jsonify(_estado(room, player["id"], conta["usuario"]))


@api.route("/api/iniciar", methods=["POST"])
def api_iniciar():
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)

    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        anfitriao = _host_da_conta(room, dados.get("player_id"), conta)
        if not anfitriao:
            return _erro("Só quem criou a sala inicia a mão.", 403)
        _juntar_saldo_na_mesa(conta, anfitriao)
        if anfitriao["chips"] + anfitriao.get("recompra_pendente", 0) \
                < jogo.BIG_BLIND:
            # Abaixo do big blind a mão nem inicia: com R$ 0,50 a
            # pessoa zerava no small blind e travava sem poder
            # igualar nem desistir (print 31/12/2026).
            return _erro(
                f"Saldo insuficiente para iniciar a mão: você tem "
                f"{carteira.fmt_brl(anfitriao['chips'] + anfitriao.get('recompra_pendente', 0))} "
                f"e o mínimo para jogar é {carteira.fmt_brl(jogo.BIG_BLIND)} "
                f"(o big blind). Compre saldo na Carteira e depois "
                f"inicie a mão.", 409)
        if room["street"] not in ("aguardando", "showdown"):
            return _erro("Já tem uma mão em andamento.", 409)
        erro = jogo.start_hand(room)
        if erro:
            return _erro(erro, 409)
        return jsonify(_estado(room, anfitriao["id"], conta["usuario"]))


@api.route("/api/continuar", methods=["POST"])
def api_continuar():
    """Convidado decide a nova mão: continuar ou sair da mesa.

    A próxima mão não começa sem ele aceitar (trava no start_hand).
    Sair devolve a pilha inteira pro saldo da conta e libera o
    lugar — o anfitrião segue com quem ficou (ou aguarda outro).
    """
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        player = _jogador_da_conta(room, dados.get("player_id"), conta)
        if not player:
            return _erro("Jogador não encontrado nesta mesa.", 403)
        if room["street"] not in ("aguardando", "showdown"):
            return _erro("A mão ainda está em andamento.", 409)
        pendentes = room.get("continuar_pendente", [])
        if dados.get("continuar"):
            if player["id"] in pendentes:
                pendentes.remove(player["id"])
            room["message"] = (
                f"{player['name']} aceitou continuar. "
                "O anfitrião já pode iniciar a próxima mão.")
            jogo.log(room, room["message"], player, "mao")
            return jsonify(_estado(room, player["id"], conta["usuario"]))
        # Sair da mesa: saldo volta pra conta, lugar libera.
        _persistir_fim_da_mao(room)
        perfil = conta["perfil"]
        perfil["saldo"] = (int(perfil.get("guardado", 0))
                           + player["chips"]
                           + player.get("recompra_pendente", 0))
        banco.get_banco().salvar_conta(conta)
        carteira.sincronizar(conta)
        if player["id"] in pendentes:
            pendentes.remove(player["id"])
        dealer_id = (room["players"][room["dealer"]]["id"]
                     if 0 <= room["dealer"] < len(room["players"])
                     else None)
        nome = player["name"]
        room["players"].remove(player)
        room["dealer"] = next(
            (i for i, p in enumerate(room["players"])
             if p["id"] == dealer_id), -1)
        room["turn"] = -1
        humanos = [p for p in room["players"] if not p["is_bot"]]
        if humanos and room["host_id"] == player["id"]:
            room["host_id"] = humanos[0]["id"]
        room["message"] = f"{nome} saiu da mesa."
        jogo.log(room, room["message"], tipo="mao")
        return jsonify({"saiu": True, "redirect": "/lobby",
                        "message": room["message"]})


@api.route("/api/mesa/modo", methods=["POST"])
def api_mesa_modo():
    """Anfitrião escolhe entre mãos: com a casa ou só jogadores.
    Sem casa, os robôs saem da mesa na hora e não voltam."""
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)

    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        anfitriao = _host_da_conta(room, dados.get("player_id"), conta)
        if not anfitriao:
            return _erro("Só quem criou a sala troca o modo da mesa.", 403)
        if room["street"] not in ("aguardando", "showdown"):
            return _erro("Troque o modo entre uma mão e outra.", 409)
        com_casa = _com_casa_dos_dados(dados)
        room["com_casa"] = com_casa
        if not com_casa:
            dealer_id = (room["players"][room["dealer"]]["id"]
                         if 0 <= room["dealer"] < len(room["players"])
                         else None)
            room["players"] = [p for p in room["players"]
                               if not p["is_bot"]]
            room["dealer"] = next(
                (i for i, p in enumerate(room["players"])
                 if p["id"] == dealer_id), -1)
            room["turn"] = -1
            room["message"] = ("Mesa só de jogadores: a casa saiu. "
                               "Compartilhe o código e inicie com "
                               "pelo menos 2 jogadores.")
        else:
            room["message"] = ("Mesa com a casa: os jogadores da casa "
                               "completam os lugares na próxima mão.")
        jogo.log(room, room["message"])
        return jsonify(_estado(room, anfitriao["id"], conta["usuario"]))


@api.route("/api/acao", methods=["POST"])
def api_acao():
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)

    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        player = _jogador_da_conta(room, dados.get("player_id"), conta)
        if not player:
            return _erro("Jogador não encontrado.", 404)
        erro = jogo.apply_action(room, player, dados.get("action"),
                                 dados.get("amount", 0))
        if erro:
            return _erro(erro, 400)
        return jsonify(_estado(room, player["id"], conta["usuario"]))


@api.route("/api/mesas")
def api_mesas():
    """Mesas numeradas em ordem: Mesa 1, Mesa 2, Mesa 3...

    Cada uma mostra humanos, vagas de verdade, se está aguardando
    ou jogando e se dá para entrar por aqui. Mesa jogando não
    recebe gente nova por esta lista: só por convite/código e com
    lugar livre, sem robô ceder lugar.

    O código (convite) só vai para quem já está na mesa ou para
    mesa pública aguardando com vaga (botão Entrar desta lista).
    Mesa jogando/lotada alheia e mesa contra a casa com adversários
    escolhidos não entregam o código a qualquer logado: sem ele,
    ninguém entra sem convite nem espia a mesa dos outros.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para ver as mesas.", 401)
    with jogo.LOCK:
        _limpar_inativas()
        mesas = []
        for room in sorted(jogo.ROOMS.values(),
                           key=lambda r: r.get("numero", 999)):
            humanos = jogo.humanos(room)
            host = jogo.find_player(room, room["host_id"])
            estou_nela = any(p.get("usuario") == conta["usuario"]
                             for p in humanos)
            # Contra a casa com adversários escolhidos é a mesa do
            # anfitrião, não mesa pública da lista.
            contra_casa = bool(room.get("adversarios"))
            aguardando = (jogo.mesa_aguardando_com_vaga(room)
                          and (estou_nela or not contra_casa))
            jogando = not (room["street"] == "aguardando"
                           and room["hand_no"] == 0)
            vagas = max(0, MAX_PLAYERS - len(room["players"]))
            mesas.append({
                "code": room["code"] if (estou_nela or aguardando) else "",
                "numero": room.get("numero", 1),
                "nome": room.get("nome", "Mesa 1"),
                "host": host["name"] if host else "Jogador",
                "humanos": len(humanos),
                "com_casa": bool(room.get("com_casa", True)),
                "robos": len(room["players"]) - len(humanos),
                "jogadores": len(room["players"]),
                "vagas": vagas, "maximo": MAX_PLAYERS,
                "street": room["street"],
                "status": "jogando" if jogando else "aguardando",
                "jogando": jogando, "aguardando": not jogando,
                "pode_entrar": aguardando,
                "estou_nela": estou_nela,
                "hand_no": room["hand_no"], "pot": jogo.pot(room),
                "big_blind": jogo.BIG_BLIND,
            })
        return jsonify({"mesas": mesas})


@api.route("/api/chat", methods=["POST"])
def api_chat():
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para conversar na mesa.", 401)

    texto = str(dados.get("text") or "").strip()[:80]
    if not texto:
        return _erro("Mensagem vazia.", 400)
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        player = _jogador_da_conta(room, dados.get("player_id"), conta)
        if not room or not player:
            return _erro("Sala ou jogador não encontrado.", 404)
        jogo.tocar_atividade(room)
        room.setdefault("chat", []).append({
            "name": player["name"], "text": texto, "hora": time.time(),
            "avatar": player.get("avatar", ""), "foto": player.get("foto", "")})
        room["chat"] = room["chat"][-30:]
        return jsonify(_estado(room, player["id"], conta["usuario"]))



@api.route("/api/chat/audio", methods=["POST"])
def api_chat_audio():
    """Mensagem de áudio da mesa: grava no aparelho, sobe pro
    Cloudinary (se configurado) e entra no chat pra tocar.
    Sem Cloudinary: 409 discreto, chat segue só texto."""
    conta = _conta_da_mesa(request.form.get("code"))
    if not conta:
        return _erro("Entre na sua conta para conversar na mesa.", 401)
    if not cloudinary_audio.ativo():
        return _erro("Áudio indisponível: Cloudinary não configurado. "
                     "O chat continua em texto.", 409)
    arquivo = request.files.get("audio")
    if not arquivo or not arquivo.filename:
        return _erro("Nenhum áudio recebido.", 400)
    mime = str(arquivo.mimetype or "")
    if not mime.startswith("audio/"):
        return _erro("Arquivo não é áudio.", 400)
    dados = arquivo.read(cloudinary_audio.AUDIO_MAX_BYTES + 1)
    if not dados or len(dados) > cloudinary_audio.AUDIO_MAX_BYTES:
        return _erro("Áudio vazio ou grande demais (máx. 5 MB).", 400)
    try:
        duracao = max(1, min(60, int(float(
            request.form.get("duracao") or 1))))
    except Exception:
        duracao = 1
    with jogo.LOCK:
        room = jogo.get_room(request.form.get("code"))
        player = _jogador_da_conta(
            room, request.form.get("player_id"), conta)
        if not room or not player:
            return _erro("Sala ou jogador não encontrado.", 404)
    try:
        url = cloudinary_audio.upload_audio(
            dados, arquivo.filename, mime)
    except cloudinary_audio.ErroCloudinary as exc:
        return _erro(str(exc), 502)
    with jogo.LOCK:
        room = jogo.get_room(request.form.get("code"))
        player = _jogador_da_conta(
            room, request.form.get("player_id"), conta)
        if not room or not player:
            return _erro("Sala ou jogador não encontrado.", 404)
        jogo.tocar_atividade(room)
        room.setdefault("chat", []).append({
            "id": secrets.token_hex(8), "player_id": player["id"],
            "name": player["name"], "text": "", "audio_url": url,
            "duracao": duracao, "hora": time.time(),
            "avatar": player.get("avatar", ""),
            "foto": player.get("foto", "")})
        room["chat"] = room["chat"][-30:]
        return jsonify(_estado(room, player["id"], conta["usuario"]))

# ------------------------------------------------------------- Live (câmera)
# Vídeo ao vivo na mesa via WebRTC: o vídeo vai direto de um
# aparelho pro outro; aqui só passa a SINALIZAÇÃO (presença +
# offer/answer/ICE) entre jogadores humanos da MESMA mesa.
# Nada de vídeo/áudio gravado nem guardado no servidor.
LIVE_PRESENCA_SEGUNDOS = 12
LIVE_SINAL_SEGUNDOS = 30


def _live_limpar(room):
    agora = time.time()
    presenca = room.setdefault("live", {})
    for pid in [p for p, ts in presenca.items()
                if agora - ts > LIVE_PRESENCA_SEGUNDOS]:
        presenca.pop(pid, None)
    room["live_sinais"] = [
        s for s in room.get("live_sinais", [])
        if agora - s["hora"] <= LIVE_SINAL_SEGUNDOS][-120:]
    return presenca


def _live_jogador(conta, code, player_id):
    room = jogo.get_room(code)
    player = _jogador_da_conta(room, player_id, conta)
    if not room or not player:
        return None, None
    return room, player


@api.route("/api/live/config")
def api_live_config():
    """Servidores ICE do Live: STUN público + TURN do ambiente
    (POKER_TURN_URL / POKER_TURN_USUARIO / POKER_TURN_SENHA),
    se o Ferrari configurar um pra atravessar rede fechada."""
    if not _conta_da_mesa():
        return _erro("Entre na sua conta para usar o Live.", 401)
    servidores = [{"urls": "stun:stun.l.google.com:19302"},
                  {"urls": "stun:stun1.l.google.com:19302"}]
    turn = os.environ.get("POKER_TURN_URL", "").strip()
    if turn:
        item = {"urls": turn}
        usuario = os.environ.get("POKER_TURN_USUARIO", "").strip()
        senha = os.environ.get("POKER_TURN_SENHA", "").strip()
        if usuario:
            item["username"] = usuario
        if senha:
            item["credential"] = senha
        servidores.append(item)
    return jsonify({"iceServers": servidores})


@api.route("/api/live", methods=["POST"])
def api_live_presenca():
    """Liga/desliga meu Live e renova a presença (heartbeat)."""
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para usar o Live.", 401)

    with jogo.LOCK:
        room, player = _live_jogador(
            conta, dados.get("code"), dados.get("player_id"))
        if not room:
            return _erro("Sala ou jogador não encontrado.", 404)
        presenca = _live_limpar(room)
        if dados.get("ativo"):
            presenca[player["id"]] = time.time()
        else:
            presenca.pop(player["id"], None)
            room["live_sinais"] = [
                s for s in room["live_sinais"]
                if s["de"] != player["id"] and s["para"] != player["id"]]
        return jsonify({"ok": True, "live": sorted(presenca)})


@api.route("/api/live/sinal", methods=["POST"])
def api_live_sinal():
    """Manda um sinal WebRTC (offer/answer/ice) pra outro da mesa."""
    dados = request.get_json(force=True, silent=True) or {}
    conta = _conta_da_mesa(dados.get("code"))
    if not conta:
        return _erro("Entre na sua conta para usar o Live.", 401)

    tipo = str(dados.get("tipo") or "")
    if tipo not in ("offer", "answer", "ice"):
        return _erro("Sinal inválido.", 400)
    with jogo.LOCK:
        room, player = _live_jogador(
            conta, dados.get("code"), dados.get("player_id"))
        if not room:
            return _erro("Sala ou jogador não encontrado.", 404)
        destino = jogo.find_player(room, dados.get("para"))
        if not destino or destino.get("is_bot") \
                or destino["id"] == player["id"]:
            return _erro("Jogador de destino não está na mesa.", 404)
        presenca = _live_limpar(room)
        if player["id"] not in presenca or destino["id"] not in presenca:
            return _erro("Live desligado de um dos lados.", 409)
        room["live_sinais"].append({
            "de": player["id"], "para": destino["id"], "tipo": tipo,
            "dados": dados.get("dados") or {}, "hora": time.time()})
        room["live_sinais"] = room["live_sinais"][-120:]
        return jsonify({"ok": True})


@api.route("/api/live/sinais")
def api_live_sinais():
    """Presença Live da mesa + sinais endereçados a mim (consome)."""
    conta = _conta_da_mesa(request.args.get("code"))
    if not conta:
        return _erro("Entre na sua conta para usar o Live.", 401)
    with jogo.LOCK:
        room, player = _live_jogador(
            conta, request.args.get("code"),
            request.args.get("player_id"))
        if not room:
            return _erro("Sala ou jogador não encontrado.", 404)
        presenca = _live_limpar(room)
        meus = [s for s in room["live_sinais"]
                if s["para"] == player["id"]]
        room["live_sinais"] = [
            s for s in room["live_sinais"]
            if s["para"] != player["id"]]
        return jsonify({
            "live": sorted(presenca),
            "sinais": [{"de": s["de"], "tipo": s["tipo"],
                        "dados": s["dados"]} for s in meus]})


@api.route("/api/encurtar-link", methods=["POST"])
def api_encurtar_link():
    """Encurta link de compartilhar pelo Bitly (variável BITLY).

    Só link deste próprio site e só pra jogador logado ou admin.
    Sem BITLY ou com erro da API, devolve o link normal: o
    compartilhar nunca quebra. Token nunca vai na resposta.

    Host forjado não vale: o host do link tem que ser o mesmo do
    pedido E um host confiável do ambiente (Render/POKER_HOSTS ou
    localhost), sem usuário/senha na URL, e só caminho de
    compartilhar deste site. O link encurtado é reconstruído aqui,
    nunca o texto cru que o cliente mandou.
    """
    from .admin import admin_logado
    if not _exigir_login() and not admin_logado():
        return _erro("Entre para compartilhar.", 401)
    dados = request.get_json(silent=True) or {}
    link = str(dados.get("url") or "").strip()
    partes = urlparse(link)
    hostname = (partes.hostname or "").lower()
    caminho_ok = bool(re.fullmatch(
        r"/|/mesa/[A-Za-z0-9]{6}|/carteira|/lobby|/mesas|/login"
        r"|/registro", partes.path or ""))
    if (partes.scheme not in ("http", "https")
            or partes.username or partes.password
            or hostname not in _hosts_confiaveis()
            or hostname != _hostname_de(request.host)
            or not caminho_ok):
        return _erro("Link inválido.", 400)
    esquema = ("http" if hostname in _HOSTS_LOCAIS else
               "https" if request.is_secure
               or hostname.endswith(".onrender.com")
               or hostname in _hosts_canonicos() else partes.scheme)
    link_limpo = urlunparse((esquema, partes.netloc, partes.path,
                             "", partes.query, partes.fragment))
    curto, encurtado = bitly.encurtar(link_limpo)
    return jsonify({"link": curto, "encurtado": encurtado})


@api.route("/api/saude")
def api_saude():
    """Saúde do sistema: modo do banco (mongodb/demonstração) e salas."""
    db = banco.get_banco()
    return jsonify({"ok": True, "salas": len(jogo.ROOMS),
                    "banco": db.modo, "modo_local": contas.modo_local(),
                    "erro_mongo": getattr(db, "erro_mongo", "")})
