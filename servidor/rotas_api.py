# -*- coding: utf-8 -*-
"""
rotas_api.py — As rotas /api/... que as telas chamam por trás (JSON).

Tudo aqui exige login, menos registrar/entrar e /api/saude.
Jogo com SALDO em reais brasileiros, um saldo só: todo mundo
começa com R$ 10,00, aposta/pote/pilha são esse saldo em R$ e a
compra é uma só — comprar saldo direto (dados + pagamento
simulado), sem ficha e sem conversão. Sem Pix, cartão ou prêmio.
Sacar da mesa só move saldo para a Carteira, entre mãos.
"""
import time

from flask import Blueprint, jsonify, make_response, request

from . import banco, carteira, contas, jogo
from .configuracao import (BONUS_DIA_CENTAVOS, COMPRA_MAXIMA_CENTAVOS,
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


def _resposta_login(conta, token, status=200):
    """Resposta de registrar/entrar já deixando o cookie de sessão."""
    # Sem Mongo, manda junto a foto da conta p/ o navegador guardar
    # no storage do aparelho e restaurar depois de reinício.
    resp = make_response(jsonify({
        "ok": True, "token": token,
        "conta": contas.conta_publica(conta),
        "modo_local": contas.modo_local(),
        "backup_local": contas.snapshot_local(conta)}), status)
    resp.set_cookie("poker_sessao", token, max_age=SESSION_DAYS * 86400,
                    httponly=True, samesite="Lax",
                    secure=request.is_secure, path="/")
    return resp


def _persistir_fim_da_mao(room):
    """Quando a mão termina, salva saldo/estatísticas nas contas (1 vez)."""
    if room["street"] != "showdown" or room.get("persistido_hand") == room["hand_no"]:
        return
    room["persistido_hand"] = room["hand_no"]
    db = banco.get_banco()
    for p in room["players"]:
        if p["is_bot"] or not p.get("usuario") or not p.get("participou"):
            continue
        conta = db.buscar_conta(p["usuario"])
        if not conta:
            continue
        perfil = conta["perfil"]
        # recompra comprada no meio da mão já está no saldo da conta e
        # só entra na pilha na próxima mão: não pode sumir aqui
        # saldo é o TOTAL: guardado na conta (sacado da mesa) + pilha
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



def _minhas_fichas(room, player):
    """Foto ao vivo do saldo de quem está olhando a mesa.

    Um saldo só. Total = saldo sacado na Carteira + pilha na mesa
    + tudo que já foi apostado nesta mão (está no pote) + recompra
    pendente. Disponível = sacado + pilha + recompra (SEM o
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
    preco_minimo = min(f["preco_centavos"] for f in FICHAS_LOJA)
    # Bloqueio sem saldo na mesa: só quando não há saldo na
    # mesa/recompra para a próxima mão e a pessoa não está
    # disputando a mão atual (all-in com saldo no pote não é
    # "sem saldo"). Saldo sacado não entra sozinho: a tela manda
    # levar de volta pela Carteira.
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


def _estado(room, player_id):
    """Estado público da mesa + persistência se a mão acabou agora.

    Também manda minhas_fichas/saldo_topo ao vivo para a tela mexer
    o saldo do topo e o painel de saldo na hora de cada aposta,
    ganho, perda, compra, bônus e saque.
    """
    estado = jogo.public_state(room, player_id)
    _persistir_fim_da_mao(room)
    player = jogo.find_player(room, player_id)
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
                        samesite="Lax", secure=request.is_secure, path="/")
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
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room:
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
                    "modo_local": contas.modo_local()})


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
                        samesite="Lax", secure=request.is_secure, path="/")
        return resp
    if erro:
        return _erro(erro, status)
    return _resposta_login(conta, token, status)


@api.route("/api/conta/sair", methods=["POST"])
def api_sair():
    contas.encerrar_sessao()
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("poker_sessao", path="/")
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
    """Bônus diário de saldo (1x por dia), direto no saldo."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para pegar o bônus.", 401)
    hoje = time.strftime("%Y-%m-%d")
    if conta["perfil"].get("bonus_dia") == hoje:
        return _erro("Você já pegou o bônus de hoje. Amanhã tem mais!", 409)
    conta["perfil"]["bonus_dia"] = hoje
    banco.get_banco().salvar_conta(conta)
    carteira.creditar_bonus_carteira(conta, BONUS_DIA_CENTAVOS)
    return jsonify({
        "ok": True, "bonus_centavos": BONUS_DIA_CENTAVOS,
        "bonus_formatado": carteira.fmt_brl(BONUS_DIA_CENTAVOS),
        "conta": contas.conta_publica(conta),
        "mensagem": f"Bônus do dia: +{carteira.fmt_brl(BONUS_DIA_CENTAVOS)} "
                    "de saldo."})


@api.route("/api/carteira")
def api_carteira():
    """Carteira: um saldo só em R$, compra, saque e histórico."""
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


# ------------------------------------------------------------------ compra de saldo
def _pacote_publico(pacote, saldo_centavos):
    """Card de um pacote de saldo: valor em R$ e pronto."""
    preco = int(pacote["preco_centavos"])
    return {**pacote, "preco_formatado": carteira.fmt_brl(preco),
            "pode_comprar": True, "motivo": ""}


def _itens_da_compra(dados):
    """Lê os pacotes de saldo escolhidos e monta o detalhe.

    Aceita {"itens": {"saldo-10": 2}}, lista de {id, quantidade}
    ou {"valor_centavos": 3550} (valor digitado, mínimo R$ 3,00).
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
            return None, 0, 0, "Valor mínimo de compra: R$ 3,00."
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
    for ficha in FICHAS_LOJA:      # pacotes de saldo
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
        "fichas": [_pacote_publico(f, saldo) for f in FICHAS_LOJA],
        "pacotes": [_pacote_publico(f, saldo) for f in FICHAS_LOJA],
        "carteira": carteira.carteira_publica(conta),
        "saldo_fichas": conta["perfil"].get("saldo", 0),
    })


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
    with jogo.LOCK:
        atual, erro, status, campo, repetida = carteira.comprar_saldo_direto(
            conta, itens, preco, total, dados.get("nome"),
            dados.get("cpf"), dados.get("telefone"),
            chave=dados.get("chave_idempotencia", ""))
        if erro:
            return jsonify({"error": erro, "campo": campo}), status
        room = jogo.get_room(dados.get("code"))
        player = jogo.find_player(room, dados.get("player_id")) if room else None
        if not player or player.get("usuario") != conta["usuario"]:
            # sem código válido (ex.: comprou pelo lobby), credita na
            # mesa mais recente onde a conta está sentada
            room, player = _minha_mesa(conta)
        pendente = False
        if player and not repetida:
            if room["street"] in ("aguardando", "showdown"):
                player["chips"] += total   # entre mãos: entra na pilha já
            else:
                # recompra só entre mãos, como no poker real
                player["recompra_pendente"] = \
                    player.get("recompra_pendente", 0) + total
                pendente = True
    publica = contas.conta_publica(conta)
    detalhe = ", ".join(
        f"{i['quantidade']}× {i['cor_nome']}" for i in itens)
    return jsonify({
        "ok": True, "moedas": total, "fichas": total, "itens": itens,
        "preco_centavos": preco,
        "preco_formatado": carteira.fmt_brl(preco),
        "saldo": conta["perfil"]["saldo"],
        "saldo_fichas": conta["perfil"]["saldo"],
        "carteira": publica["carteira"],
        "conta": publica,
        "repetida": repetida,
        "mensagem": (
            "Essa compra já tinha sido confirmada; nada foi "
            "creditado de novo." if repetida else
            f"Pagamento simulado aprovado: {carteira.fmt_brl(preco)}. "
            f"{detalhe} — saldo de {carteira.fmt_brl(total)} creditado. "
            + ("Como tem mão em andamento, o saldo entra na sua "
               "mesa na próxima mão. " if pendente else
               "Já caiu no seu saldo na mesa. " if player else "")
           
        ),
    })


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
    """Foto do saque: na mesa, guardado na conta, total e histórico."""
    perfil = conta["perfil"]
    guardado = max(0, int(perfil.get("guardado", 0)))
    room, player = _minha_mesa(conta, code)
    if room:
        _persistir_fim_da_mao(room)   # mão acabou? saldo total já fecha
    total = int(perfil.get("saldo", 0))
    if player:
        # na mesa = pilha + TUDO que já foi apostado nesta mão (está
        # no pote). Usar só a aposta da rodada escondia o que já tinha
        # saído da pilha nas ruas anteriores.
        na_mesa = player["chips"] + player.get("total_bet", 0)
        total = (guardado + na_mesa
                 + player.get("recompra_pendente", 0))
        entre_maos = room["street"] in ("aguardando", "showdown")
        pode = entre_maos and player["chips"] > 0
        if not entre_maos:
            motivo = ("Mão em andamento: o saque só abre entre uma mão "
                      "e outra, para não quebrar a regra do poker.")
        elif player["chips"] <= 0:
            motivo = ("Você não tem saldo na mesa para sacar. Compre "
                      "saldo ou leve de volta o saldo sacado.")
        else:
            motivo = ""
    else:
        na_mesa, pode = 0, False
        guardado = total      # sem mesa: o saldo está na Carteira
        motivo = ("Você não está sentado em nenhuma mesa agora. Entre "
                  "numa mesa e, entre uma mão e outra, saque daqui.")
    return {
        "ok": True,
        "na_mesa": na_mesa,
        "guardado_na_conta": guardado,
        "total": total,
        "sala": room["code"] if room else "",
        "fase": room["street"] if room else "",
        "pode_sacar": pode,
        "pode_levar_de_volta": bool(player and guardado > 0
                                    and room["street"] in ("aguardando", "showdown")),
        "motivo": motivo,
        "historico": list(reversed(perfil.get("saques", [])))[:20],
        "carteira": carteira.carteira_publica(conta),
        "conta": contas.conta_publica(conta),
    }


@api.route("/api/saque/estado")
def api_saque_estado():
    """Estado da tela de saque (exige login)."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para ver o saque.", 401)
    with jogo.LOCK:
        return jsonify(_estado_saque(conta, request.args.get("code")))


@api.route("/api/saque", methods=["POST"])
def api_saque():
    """Sacar saldo da mesa para a Carteira (um saldo só).

    Só entre mãos (nunca no meio da mão). O total da conta não muda:
    nenhum saldo é criado nem some. Sem Pix, banco ou dinheiro real.
    Com {"levar_de_volta": true} faz o caminho contrário (conta -> mesa).
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para sacar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    voltar = bool(dados.get("levar_de_volta"))
    with jogo.LOCK:
        room, player = _minha_mesa(conta, dados.get("code"))
        if not player:
            return _erro("Você não está sentado em nenhuma mesa agora. "
                         "Entre numa mesa para sacar.", 409)
        if room["street"] not in ("aguardando", "showdown"):
            return _erro("Mão em andamento: o saque só abre entre uma "
                         "mão e outra, para não quebrar a regra do poker.", 409)
        _persistir_fim_da_mao(room)
        perfil = conta["perfil"]
        guardado = max(0, int(perfil.get("guardado", 0)))
        disponivel = guardado if voltar else player["chips"]
        valor = disponivel if dados.get("tudo") else _numero_br(dados.get("valor"))
        if valor is None or valor <= 0:
            return _erro("Digite um valor válido, por exemplo 10,00.", 400)
        if valor > disponivel:
            onde = "sacado" if voltar else "na mesa"
            return _erro(f"Você só tem {carteira.fmt_brl(disponivel)} "
                         f"{onde}.", 400)
        if voltar:
            guardado -= valor
            player["chips"] += valor
        else:
            player["chips"] -= valor
            guardado += valor
        perfil["guardado"] = guardado
        # total conferindo: guardado + pilha + recompra pendente
        perfil["saldo"] = (guardado + player["chips"]
                           + player.get("recompra_pendente", 0))
        registro = {
            "tipo": "volta" if voltar else "saque",
            "valor": valor, "sala": room["code"],
            "mesa_depois": player["chips"],
            "guardado_depois": guardado,
            "quando": int(time.time()),
        }
        perfil.setdefault("saques", []).append(registro)
        perfil["saques"] = perfil["saques"][-50:]
        banco.get_banco().salvar_conta(conta)
        # Registra no histórico; o saldo total não muda.
        carteira.sincronizar(conta, {
            "tipo": "saque_saldo" if not voltar else "volta_mesa",
            "descricao": (
                f"{carteira.fmt_brl(valor)} de saldo levado de "
                "volta para a mesa." if voltar else
                f"{carteira.fmt_brl(valor)} de saldo sacado da mesa "
                "para a sua Carteira."),
            "valor_carteira_centavos": 0,
            "fichas": valor,
            "sala": room["code"],
        })
        jogo.log(room,
                 f"{player['name']} "
                 + (f"levou {carteira.fmt_brl(valor)} de saldo "
                    "de volta para a mesa." if voltar else
                    f"sacou {carteira.fmt_brl(valor)} de saldo da "
                    "mesa para a Carteira."),
                 player, "bonus")
        estado = _estado_saque(conta, room["code"])
        estado["mensagem"] = (
            f"Pronto! {carteira.fmt_brl(valor)} de saldo "
            + ("voltou para a mesa." if voltar else
               "saiu da mesa e ficou na sua Carteira.")
           )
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
                    "state": _estado(room, player["id"])})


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


def _criar_mesa_numerada(conta, com_casa=True):
    """Cria a próxima Mesa numerada com a conta de anfitriã."""
    perfil = conta["perfil"]
    # Um saldo só: para a mesa vai o saldo menos o que foi sacado
    # (o sacado fica na Carteira até levar de volta).
    na_mesa = max(0, perfil["saldo"] - int(perfil.get("guardado", 0)))
    return jogo.make_room(
        conta["nome"], na_mesa, usuario=conta["usuario"],
        avatar=perfil["avatar"], foto=perfil["foto"],
        com_casa=com_casa)


def _sentar(conta, room):
    """Senta a conta numa mesa com vaga de verdade. (player, erro)

    Robô NUNCA cede lugar: se os 6 lugares estão ocupados — mesmo
    sendo 1 pessoa + 5 robôs jogando — a mesa está lotada e ninguém
    entra no lugar de robô. Convite/código só entra com lugar livre.
    """
    for p in room["players"]:
        if p.get("usuario") == conta["usuario"] and not p["is_bot"]:
            return p, None
    if len(room["players"]) >= MAX_PLAYERS \
            or len(jogo.humanos(room)) >= MAX_PLAYERS:
        return None, (f"{room.get('nome', 'Mesa')} lotada "
                      f"({MAX_PLAYERS} lugares). Entre para jogar e "
                      "você cai na próxima mesa numerada.")
    erro = _liberar_outras_mesas(conta, exceto_code=room["code"])
    if erro:
        return None, erro
    perfil = conta["perfil"]
    player = jogo.make_player(
        conta["nome"],
        chips=max(0, perfil["saldo"] - int(perfil.get("guardado", 0))),
        usuario=conta["usuario"], avatar=perfil["avatar"],
        foto=perfil["foto"])
    # mesa já começada (só por convite, com lugar livre):
    # entra esperando a vez do big blind
    player["esperando_blind"] = room["hand_no"] > 0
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
    with jogo.LOCK:
        room, player = _minha_mesa(conta)
        if room and player:
            return _resposta_mesa(room, player)
        # Só cai em mesa aguardando do MESMO modo escolhido:
        # quem quer só jogadores não cai em mesa com a casa.
        candidatas = [r for r in jogo.ROOMS.values()
                      if jogo.mesa_aguardando_com_vaga(r)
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
        room, host = _criar_mesa_numerada(
            conta, com_casa=_com_casa_dos_dados(dados))
        return _resposta_mesa(room, host)


@api.route("/api/entrar", methods=["POST"])
def api_entrar_sala():
    """Entrar por convite/código daquela mesa, com vaga de verdade.

    Robô não sai para dar lugar: mesa com 6 lugares ocupados está
    lotada, mesmo com robôs. Com lugar livre, entra e espera o
    big blind se a mesa já começou.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para entrar na mesa.", 401)
    dados = request.get_json(force=True, silent=True) or {}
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
    if not _exigir_login():
        return _erro("Entre na sua conta para ver a mesa.", 401)
    with jogo.LOCK:
        room = jogo.get_room(request.args.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        return jsonify(_estado(room, request.args.get("player_id")))


@api.route("/api/iniciar", methods=["POST"])
def api_iniciar():
    if not _exigir_login():
        return _erro("Entre na sua conta para jogar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        if dados.get("player_id") != room["host_id"]:
            return _erro("Só quem criou a sala inicia a mão.", 403)
        anfitriao = jogo.find_player(room, dados.get("player_id"))
        if anfitriao and anfitriao["chips"] + anfitriao.get("recompra_pendente", 0) <= 0:
            conta = _exigir_login()
            sacado = int(conta["perfil"].get("guardado", 0)) if conta else 0
            if sacado > 0:
                return _erro(
                    "Seu saldo está sacado na Carteira. Leve de "
                    "volta para a mesa na Carteira ou compre saldo "
                    "por lá.", 409)
            return _erro(
                "Você está sem saldo. Para jogar, compre saldo "
                "na Carteira e depois inicie a mão.", 409)
        if room["street"] not in ("aguardando", "showdown"):
            return _erro("Já tem uma mão em andamento.", 409)
        erro = jogo.start_hand(room)
        if erro:
            return _erro(erro, 409)
        return jsonify(_estado(room, dados.get("player_id")))


@api.route("/api/mesa/modo", methods=["POST"])
def api_mesa_modo():
    """Anfitrião escolhe entre mãos: com a casa ou só jogadores.
    Sem casa, os robôs saem da mesa na hora e não voltam."""
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        if dados.get("player_id") != room["host_id"]:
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
        return jsonify(_estado(room, dados.get("player_id")))


@api.route("/api/acao", methods=["POST"])
def api_acao():
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para jogar.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        if not room:
            return _erro("Sala não encontrada.", 404)
        player = jogo.find_player(room, dados.get("player_id"))
        if not player or player["is_bot"] \
                or player.get("usuario") != conta["usuario"]:
            return _erro("Jogador não encontrado.", 404)
        erro = jogo.apply_action(room, player, dados.get("action"),
                                 dados.get("amount", 0))
        if erro:
            return _erro(erro, 400)
        return jsonify(_estado(room, player["id"]))


@api.route("/api/mesas")
def api_mesas():
    """Mesas numeradas em ordem: Mesa 1, Mesa 2, Mesa 3...

    Cada uma mostra humanos, vagas de verdade, se está aguardando
    ou jogando e se dá para entrar por aqui. Mesa jogando não
    recebe gente nova por esta lista: só por convite/código e com
    lugar livre, sem robô ceder lugar.
    """
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para ver as mesas.", 401)
    with jogo.LOCK:
        mesas = []
        for room in sorted(jogo.ROOMS.values(),
                           key=lambda r: r.get("numero", 999)):
            humanos = jogo.humanos(room)
            host = jogo.find_player(room, room["host_id"])
            aguardando = jogo.mesa_aguardando_com_vaga(room)
            jogando = not (room["street"] == "aguardando"
                           and room["hand_no"] == 0)
            vagas = max(0, MAX_PLAYERS - len(room["players"]))
            mesas.append({
                "code": room["code"], "numero": room.get("numero", 1),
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
                "estou_nela": any(p.get("usuario") == conta["usuario"]
                                  for p in humanos),
                "hand_no": room["hand_no"], "pot": jogo.pot(room),
                "big_blind": jogo.BIG_BLIND,
            })
        return jsonify({"mesas": mesas})


@api.route("/api/chat", methods=["POST"])
def api_chat():
    conta = _exigir_login()
    if not conta:
        return _erro("Entre na sua conta para conversar na mesa.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    texto = str(dados.get("text") or "").strip()[:80]
    if not texto:
        return _erro("Mensagem vazia.", 400)
    with jogo.LOCK:
        room = jogo.get_room(dados.get("code"))
        player = jogo.find_player(room, dados.get("player_id")) if room else None
        if not room or not player or player.get("usuario") != conta["usuario"]:
            return _erro("Sala ou jogador não encontrado.", 404)
        room.setdefault("chat", []).append({
            "name": player["name"], "text": texto, "hora": time.time(),
            "avatar": player.get("avatar", ""), "foto": player.get("foto", "")})
        room["chat"] = room["chat"][-30:]
        return jsonify(_estado(room, player["id"]))


@api.route("/api/saude")
def api_saude():
    """Saúde do sistema: modo do banco (mongodb/demonstração) e salas."""
    db = banco.get_banco()
    return jsonify({"ok": True, "salas": len(jogo.ROOMS),
                    "banco": db.modo, "modo_local": contas.modo_local(),
                    "erro_mongo": getattr(db, "erro_mongo", "")})
