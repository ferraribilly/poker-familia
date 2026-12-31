# -*- coding: utf-8 -*-
"""
salas_salvas.py — As mesas/salas sobrevivem a deploy e reinício.

Antes as salas viviam só na memória (jogo.ROOMS): cada edição
subida pro Render reiniciava o servidor e todas as salas se
perdiam — código, jogadores sentados, pilha e mão em andamento.

Agora, depois de cada chamada /api/... (criar sala, sentar,
iniciar mão, agir, chat, compra, saque, admin mexendo...), a foto
de cada sala que MUDOU é salva no banco (coleção salas_poker do
Mongo; sem MONGO_URI, no JSON local do modo demonstração, igual às
contas). Na subida do servidor as salas voltam pra memória com o
mesmo código, mesmos jogadores/pilhas e a mão do ponto em que
estava — entre mãos ou no meio dela. Sala que acabou (todo mundo
saiu) é apagada do banco também.

Presença/sinais do Live NÃO são salvos: são do momento, câmera
religa sozinha quando a pessoa volta pra mesa.
"""
import copy
import hashlib
import json
import time

from flask import jsonify, request

from . import banco, jogo

# campos do momento: não vão pro banco (voltam zerados na restauração)
_EFEMEROS = ("live", "live_sinais", "bot_due", "turn_since")

_hashes = {}       # código -> hash da última foto salva (só grava mudança)
_restaurado = False


def _foto(room):
    """Cópia serializável da sala, sem o que é só do momento."""
    foto = {k: copy.deepcopy(v) for k, v in room.items()
            if k not in _EFEMEROS}
    return foto


def _hash(foto):
    bruto = json.dumps(foto, sort_keys=True, ensure_ascii=False,
                       default=str)
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def salvar_todas():
    """Salva no banco as salas que mudaram e apaga as que acabaram.

    Chamado depois de cada /api/...; sala igual à última foto não
    gera escrita (polling de estado não martela o Mongo). Devolve
    True se salvou; se o banco falhar, devolve False e quem chama
    responde erro em vez de fingir que a mesa está salva — a foto
    fica pendente e a próxima chamada tenta de novo.
    """
    try:
        db = banco.get_banco()
        with jogo.LOCK:
            atuais = {}
            for code, room in list(jogo.ROOMS.items()):
                foto = _foto(room)
                marca = _hash(foto)
                atuais[code] = marca
                if _hashes.get(code) != marca:
                    foto["_salva_em"] = time.time()
                    db.salvar_sala(foto)
                    _hashes[code] = marca
            for code in [c for c in _hashes if c not in atuais]:
                db.apagar_sala(code)
                _hashes.pop(code, None)
        return True
    except Exception as exc:  # banco fora: erro visível, nunca silêncio
        print("[Poker] Não consegui salvar as salas:", exc)
        return False


def _normalizar(sala):
    """Completa campos que uma sala salva antiga pode não ter e
    devolve a sala pronta pra voltar pra memória (ou None)."""
    if not isinstance(sala, dict):
        return None
    code = str(sala.get("code") or "").upper().strip()
    players = sala.get("players")
    if not code or not isinstance(players, list) or not players:
        return None
    if not any(isinstance(p, dict) and not p.get("is_bot")
               for p in players):
        return None  # sala só de robôs não volta: ninguém é dono dela
    sala = {k: v for k, v in sala.items()
            if k not in _EFEMEROS and k not in ("_salva_em", "_id")}
    sala["code"] = code
    padroes = {
        "numero": 1, "nome": f"Mesa {sala.get('numero', 1)}",
        "com_casa": True, "adversarios": [], "baralho": "atual",
        "deck": [], "community": [],
        "street": "aguardando", "dealer": -1, "turn": -1,
        "current_bet": 0, "min_raise": jogo.MIN_RAISE,
        "aumento_acumulado": 0, "ultimo_agressor": -1,
        "revelados": [], "ordem_showdown": [], "queimadas": 0,
        "abrindo": False, "abrindo_em": 0,
        "pausa_rua_ate": 0, "resultado_detalhe": None,
        "continuar_pendente": [],
        "hand_no": 0, "persistido_hand": 0, "message": "",
        "rake_mao": 0, "pote_bruto_mao": 0, "rake_persistido_hand": 0,
        "winners": [], "log": [], "chat": [], "eventos": [],
        "history": [], "created_at": time.time(),
        "ultima_atividade": sala.get("ultima_atividade")
        or sala.get("created_at") or time.time(),
    }
    for chave, valor in padroes.items():
        sala.setdefault(chave, valor)
    # Mesa salva por versão antiga do código: jogador sem campo
    # novo (rake_mao, resultado_mao...) NÃO pode derrubar o
    # estado nem travar voltar/criar outra mesa (31/12/2026:
    # "algo deu errado" nos dois depois do deploy do rake).
    # Completa cada jogador e força o tipo dos números.
    def _inteiro(valor, padrao=0):
        try:
            return int(valor)
        except (TypeError, ValueError):
            return padrao
    jogadores = []
    for p in players:
        if not isinstance(p, dict) or not p.get("id"):
            continue
        p = dict(p)
        for chave, valor in {
                "usuario": "", "name": "Jogador", "is_bot": False,
                "avatar": "", "foto": "", "cards": [],
                "folded": True, "sitting_out": True, "acted": False,
                "agiu_desde_aumento_completo": False,
                "esperando_blind": False, "participou": False,
                "last_action": "", "hand_name": ""}.items():
            p.setdefault(chave, valor)
        for chave in ("chips", "bet", "total_bet", "recompra_pendente",
                      "won", "resultado_mao", "investido_mao", "rake_mao"):
            p[chave] = _inteiro(p.get(chave))
        if not isinstance(p["cards"], list):
            p["cards"] = []
        jogadores.append(p)
    if not jogadores or not any(not p["is_bot"] for p in jogadores):
        return None
    sala["players"] = jogadores
    players = jogadores
    for chave in ("current_bet", "min_raise", "aumento_acumulado",
                  "hand_no", "persistido_hand", "rake_mao",
                  "pote_bruto_mao", "rake_persistido_hand", "queimadas"):
        sala[chave] = _inteiro(sala.get(chave), padroes.get(chave, 0))
    for chave in ("deck", "community", "revelados", "ordem_showdown",
                  "winners", "log", "chat", "eventos", "history",
                  "continuar_pendente", "adversarios"):
        if not isinstance(sala.get(chave), list):
            sala[chave] = []
    if sala.get("host_id") not in {p["id"] for p in players}:
        humanos = [p for p in players if not p["is_bot"]]
        sala["host_id"] = humanos[0]["id"]
    # relógios do momento recomeçam: vez não nasce vencida e robô
    # na vez joga logo em seguida, como se nada tivesse caído
    sala["live"] = {}
    sala["live_sinais"] = []
    sala["turn_since"] = time.time()
    sala["bot_due"] = 0
    if sala.get("abrindo"):
        # deploy no meio da abertura all-in: retoma a próxima rua
        # logo em seguida, sem pular flop/turn/river
        sala["turn"] = -1
        sala["abrindo_em"] = time.time() + 0.8
    if sala["street"] not in ("aguardando", "showdown") \
            and 0 <= sala["turn"] < len(players) \
            and players[sala["turn"]].get("is_bot"):
        sala["bot_due"] = time.time() + 0.6
    return sala


def restaurar(forcar=False):
    """Traz as salas salvas de volta pra memória (subida do servidor).

    Roda uma vez por processo; forcar=True é p/ teste simular o
    reinício. Sala que já está viva em memória não é sobrescrita.
    Devolve quantas salas voltaram. Se o Mongo estiver fora na
    subida, NÃO marca como restaurado: a próxima requisição tenta
    de novo, em vez de a mesa sumir até o próximo deploy.
    """
    global _restaurado
    if _restaurado and not forcar:
        return 0
    voltaram = 0
    try:
        salvas = banco.get_banco().listar_salas()
    except Exception as exc:
        print("[Poker] Não consegui restaurar as salas:", exc)
        return 0
    _restaurado = True
    with jogo.LOCK:
        for doc in salvas:
            sala = _normalizar(doc)
            if not sala or sala["code"] in jogo.ROOMS:
                continue
            # mesa fechada/inativa há muito tempo não ressuscita
            if sala["street"] in ("aguardando", "showdown") and \
                    time.time() - (sala.get("ultima_atividade") or 0) \
                    >= jogo.MESA_INATIVA_SEGUNDOS:
                try:
                    banco.get_banco().apagar_sala(sala["code"])
                except Exception:
                    pass
                continue
            jogo.ROOMS[sala["code"]] = sala
            _hashes[sala["code"]] = _hash(_foto(sala))
            voltaram += 1
    if voltaram:
        print(f"[Poker] {voltaram} sala(s) restaurada(s) do banco.")
    return voltaram


def registrar(app):
    """Restaura na subida e salva depois de cada chamada /api/..."""
    restaurar()

    @app.before_request
    def _restaurar_se_faltou():
        # Mongo fora na subida do deploy: tenta restaurar de novo
        # na primeira requisição de verdade (asset estático não).
        if not _restaurado and not request.path.startswith(
                ("/static/", "/sw.js", "/manifest")):
            restaurar()

    @app.after_request
    def _salvar_salas_depois(resposta):
        # Leitura pura (saldo/mesas/admin ao vivo) não salva nem
        # hasheia todas as salas: era peso a cada polling e
        # demorava com mesa fechada/inativa na lista. Estado da
        # mesa entra porque robô pode ter jogado nessa consulta.
        if request.path.startswith("/api/") and (
                request.method != "GET"
                or request.path == "/api/estado"):
            if not salvar_todas() and resposta.status_code < 400:
                # Não finge sucesso: sem salvar no Mongo, um deploy
                # agora apagaria a mesa/mão. O cliente mostra o
                # erro e o polling tenta salvar de novo.
                return jsonify({
                    "error": "Não consegui salvar a mesa no banco "
                             "(MongoDB). Confira a conexão e tente "
                             "de novo — sem salvar, o deploy apaga "
                             "a mesa."}), 503
        return resposta
