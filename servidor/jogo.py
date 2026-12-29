# -*- coding: utf-8 -*-
"""
jogo.py — O motor do Texas Hold'em (regras, salas, robôs e tempo real).

Este arquivo NÃO sabe nada de login nem de banco de dados: ele só cuida
das mesas em memória. Quem chama (rotas_api.py) garante que só entra
quem está logado e salva o saldo na conta quando a mão termina.

Resumo do fluxo de uma mão (regras do Texas Hold'em real; só o saldo em R$
são fictícias e os robôs completam a mesa):
  start_hand() distribui cartas a partir do small blind e posta os
  blinds (R$ 0,50/R$ 1,00) -> apply_action() trata desistir/passar/igualar/
  aumentar/all-in, com aumento mínimo e all-in incompleto sem reabrir
  a aposta para quem já agiu -> advance() passa a vez ou abre a
  próxima rua queimando uma carta (flop/turn/river) -> showdown()
  mostra as mãos na ordem certa e paga o pote (inclusive potes
  laterais de all-in e pote dividido com centavo ímpar à esquerda do
  dealer). Quem entra numa mesa já começada espera a vez do big blind.
  Recompra simulada só entra na pilha entre mãos.
Robôs completam a mesa até 6 lugares e jogam sozinhos via process_bot(),
chamado a cada consulta de estado (o navegador pergunta a cada ~1,5s).
"""
import itertools
import random
import string
import threading
import time
import uuid
from collections import Counter

from .configuracao import (AVATARES, BIG_BLIND, BOT_NAMES, MAX_PLAYERS,
                           MIN_RAISE, BOT_CHIPS, SMALL_BLIND, START_CHIPS,
                           TURN_SECONDS)

def brl(centavos):
    """Centavos de saldo -> 'R$ 10,00' (dinheiro brasileiro)."""
    centavos = int(centavos or 0)
    sinal = "-" if centavos < 0 else ""
    reais, cent = divmod(abs(centavos), 100)
    return f"{sinal}R$ {reais:,}".replace(",", ".") + f",{cent:02d}"


LOCK = threading.Lock()   # uma trava só: mesas são acessadas por várias pessoas
ROOMS = {}                # código da sala -> sala (em memória, tempo real)


RANKS = "23456789TJQKA"
SUITS = "shdc"
RANK_VALUE = {r: i + 2 for i, r in enumerate(RANKS)}
HAND_NAMES = {
    8: "Straight Flush", 7: "Quadra", 6: "Full House", 5: "Flush",
    4: "Sequência", 3: "Trinca", 2: "Dois Pares", 1: "Um Par", 0: "Carta Alta",
}


# ---------------------------------------------------------------- baralho/mãos
def new_deck():
    """Baralho padrão de 52 cartas, sem repetição, embaralhado com
    aleatoriedade do sistema operacional (ninguém prevê a ordem)."""
    deck = [r + s for r in RANKS for s in SUITS]
    random.SystemRandom().shuffle(deck)
    return deck


def evaluate5(cards):
    values = sorted((RANK_VALUE[c[0]] for c in cards), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    uniq = sorted(set(values), reverse=True)
    straight_high = None
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_high = uniq[0]
        elif uniq == [14, 5, 4, 3, 2]:
            straight_high = 5
    counts = Counter(values)
    groups = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    pattern = [g[1] for g in groups]
    kickers = [g[0] for g in groups]
    if straight_high and flush:
        return (8, straight_high)
    if pattern[0] == 4:
        return (7, *kickers)
    if pattern == [3, 2]:
        return (6, *kickers)
    if flush:
        return (5, *values)
    if straight_high:
        return (4, straight_high)
    if pattern[0] == 3:
        return (3, *kickers)
    if pattern == [2, 2, 1]:
        return (2, *kickers)
    if pattern[0] == 2:
        return (1, *kickers)
    return (0, *values)


def best_hand(cards):
    """cards: 5 a 7 cartas. Retorna (score, nome em português)."""
    best = max(evaluate5(list(combo)) for combo in itertools.combinations(cards, 5))
    return best, HAND_NAMES[best[0]]


# ---------------------------------------------------------------- jogadores/salas
def make_player(name, is_bot=False, chips=START_CHIPS, usuario="",
                avatar="", foto=""):
    """Cria um jogador (pessoa logada ou robô) com foto/avatar para a mesa."""
    return {
        "id": uuid.uuid4().hex,
        "usuario": usuario,          # conta dona do lugar ("" = robô)
        "name": (name or "Jogador").strip()[:24] or "Jogador",
        "is_bot": is_bot,
        "avatar": avatar, "foto": foto,
        "chips": int(chips),
        "cards": [], "folded": True, "sitting_out": True,
        "bet": 0, "total_bet": 0, "acted": False,
        # já agiu desde o último aumento completo: se um all-in
        # incompleto não reabrir a aposta, só pode igualar/desistir
        "agiu_desde_aumento_completo": False,
        "esperando_blind": False,   # entrou depois: espera o big blind
        "recompra_pendente": 0,     # saldo comprado no meio da mão
        "participou": False,        # recebeu cartas nesta mão
        "last_action": "", "hand_name": "", "won": 0,
        # resultado líquido da última mão (ganho - investido) e quanto
        # a pessoa colocou no pote: é o que a tela mostra como
        # "+R$ 12,00 / -R$ 1,00 nesta mão" para ninguém ficar no escuro
        "resultado_mao": 0, "investido_mao": 0,
    }


def proximo_numero_mesa():
    """Menor número livre: Mesa 1, Mesa 2, Mesa 3... conforme lota."""
    usados = {r.get("numero") for r in ROOMS.values()}
    numero = 1
    while numero in usados:
        numero += 1
    return numero


def humanos(room):
    return [p for p in room["players"] if not p["is_bot"]]


def mesa_aguardando_com_vaga(room):
    """Mesa que ainda não começou e tem vaga humana de verdade.

    Só essa mesa recebe gente pelo caminho automático (Jogar agora).
    Mesa já jogando — inclusive sozinho com 5 robôs — não é
    interrompida: quem chega depois monta a mesa dele.
    """
    return (room["street"] == "aguardando" and room["hand_no"] == 0
            and len(humanos(room)) < MAX_PLAYERS
            and len(room["players"]) < MAX_PLAYERS)


def make_room(host_name, chips, usuario="", avatar="", foto="", com_casa=True):
    """Cria a próxima mesa numerada, com código p/ convidar."""
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    while code in ROOMS:
        code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    numero = proximo_numero_mesa()
    host = make_player(host_name, chips=chips, usuario=usuario,
                       avatar=avatar, foto=foto)
    room = {
        "code": code, "numero": numero, "nome": f"Mesa {numero}",
        "com_casa": bool(com_casa),  # True: robôs completam; False: só jogadores
        "host_id": host["id"], "players": [host],
        "deck": [], "community": [], "street": "aguardando",
        "dealer": -1, "turn": -1, "current_bet": 0, "min_raise": MIN_RAISE,
        # soma dos aumentos incompletos desde o último aumento completo
        "aumento_acumulado": 0,
        "ultimo_agressor": -1,      # quem fez a última aposta/aumento
        "revelados": [],            # ids que mostraram a mão no showdown
        "ordem_showdown": [],       # nomes na ordem em que mostraram
        "queimadas": 0,             # cartas queimadas antes de cada rua
        "hand_no": 0, "persistido_hand": 0,
        "message": f"Mesa {numero} criada! Compartilhe o código com os jogadores e aperte Iniciar mão.",
        "winners": [], "bot_due": 0, "log": [],
        "chat": [],  # sem mensagem genérica/modelo; só o que a família escrever
        "eventos": [],
        "history": [], "turn_since": 0, "created_at": time.time(),
    }
    ROOMS[code] = room
    return room, host


def find_player(room, player_id):
    for p in room["players"]:
        if p["id"] == player_id:
            return p
    return None


def log(room, text, player=None, tipo="sistema"):
    """Registra no histórico: texto simples (compatível) + evento rico
    com hora, tipo e foto/avatar para o terminal colorido da tela."""
    room["log"] = ([text] + room["log"])[:30]
    evento = {"hora": time.time(), "tipo": tipo, "texto": text,
              "nome": player["name"] if player else "Mesa",
              "avatar": player.get("avatar", "") if player else "",
              "foto": player.get("foto", "") if player else ""}
    room["eventos"] = ([evento] + room.get("eventos", []))[:40]


def set_turn(room, idx):
    room["turn"] = idx
    room["turn_since"] = time.time()


def pot(room):
    return sum(p["total_bet"] for p in room["players"])


def active_players(room):
    return [p for p in room["players"] if not p["folded"]]


def can_act(p):
    return not p["folded"] and p["chips"] > 0


def needs_action(p, room):
    return can_act(p) and (not p["acted"] or p["bet"] < room["current_bet"])


# ---------------------------------------------------------------- fluxo da mão
def fill_bots(room):
    """Completa a mesa sorteando nome de jogador e avatarzinho dos 60,
    sem repetir nome nem avatar de quem já está sentado.
    Mesa só de jogadores (com_casa=False): robô NÃO entra."""
    if not room.get("com_casa", True):
        return
    used_names = {p["name"] for p in room["players"]}
    used_avatars = {p.get("avatar") for p in room["players"]}
    names = [n for n in BOT_NAMES if n not in used_names]
    avatars = [a["id"] for a in AVATARES if a["id"] not in used_avatars]
    random.shuffle(names)
    random.shuffle(avatars)
    while len(room["players"]) < MAX_PLAYERS and names and avatars:
        room["players"].append(make_player(
            names.pop(), is_bot=True, chips=BOT_CHIPS,
            avatar=avatars.pop()))


def post_blind(room, idx, amount, label):
    p = room["players"][idx]
    paid = min(amount, p["chips"])
    p["chips"] -= paid
    p["bet"] += paid
    p["total_bet"] += paid
    p["last_action"] = f"{label} {brl(paid)}"
    return paid


def _proximo_lugar(room, desde, aceita):
    """Próximo índice de lugar, no sentido do jogo, que aceita() aprova."""
    n = len(room["players"])
    for passo in range(1, n + 1):
        idx = (desde + passo) % n
        if aceita(room["players"][idx]):
            return idx
    return -1


def start_hand(room):
    """Começa uma mão pelas regras reais. Retorna erro (str) ou None.

    - Robôs completam a mesa; robô sem saldo recompra entre mãos.
    - Pessoa sem saldo fica de fora até comprar saldo
      da carteira simulada (entre mãos); recompra feita no meio da
      mão só entra na pilha aqui.
    - Quem entrou numa mesa já começada espera a vez do big blind:
      fica de fora até o big blind chegar no lugar dele.
    - Dealer roda a cada mão; com 2 jogadores o dealer é o small
      blind e fala primeiro no pré-flop. Cartas são distribuídas uma
      a uma a partir do small blind.
    """
    fill_bots(room)
    players = room["players"]
    for p in players:
        if p.get("recompra_pendente"):
            p["chips"] += p["recompra_pendente"]
            log(room, f"{p['name']} colocou {brl(p['recompra_pendente'])} "
                      "de saldo comprado na mesa (entre mãos).", p, "bonus")
            p["recompra_pendente"] = 0
        if p["is_bot"] and p["chips"] <= 0:
            p["chips"] = BOT_CHIPS   # robô recompra da pilha dele
            log(room, f"{p['name']} recomprou saldo entre mãos.", p, "bonus")
        p.update(cards=[], folded=True, sitting_out=True, bet=0, total_bet=0,
                 acted=False, agiu_desde_aumento_completo=False,
                 participou=False, last_action="", hand_name="", won=0,
                 resultado_mao=0, investido_mao=0)

    com_saldo = lambda p: p["chips"] > 0
    ativo = lambda p: p["chips"] > 0 and not p.get("esperando_blind")
    if not room.get("com_casa", True) and \
            sum(1 for p in players if ativo(p) and not p["is_bot"]) < 2:
        return ("Mesa só de jogadores: precisa de pelo menos 2 "
                "jogadores com saldo. Compartilhe o código/link da "
                "mesa ou troque para jogar com a casa.")
    if sum(1 for p in players if ativo(p)) < 1:
        return ("Você está sem saldo. Compre saldo na Carteira "
                "e tente de novo.")
    # dealer: próximo jogador ativo depois do dealer anterior
    dealer = _proximo_lugar(room, room["dealer"], ativo)
    # small blind: próximo ativo; big blind: próximo com saldo depois
    # dele — se for quem estava esperando, ele entra postando o blind
    sb = _proximo_lugar(room, dealer, ativo)
    if sb == dealer:  # só um ativo: precisa de um esperando no big blind
        bb = _proximo_lugar(room, dealer, com_saldo)
        if bb == dealer:
            return "Precisa de pelo menos 2 jogadores com saldo."
        sb = dealer
    else:
        bb = _proximo_lugar(room, sb, com_saldo)
    if players[bb].get("esperando_blind"):
        players[bb]["esperando_blind"] = False
        log(room, f"{players[bb]['name']} entrou no jogo postando o big blind.",
            players[bb], "mao")
    participantes = [p for p in players if ativo(p)]
    if len(participantes) < 2:
        return "Precisa de pelo menos 2 jogadores com saldo."
    if len(participantes) == 2:
        # heads-up: dealer é o small blind, o outro é o big blind
        sb = dealer
        bb = next(i for i, p in enumerate(players)
                  if ativo(p) and i != dealer)
    for p in players:
        if ativo(p):
            p.update(folded=False, sitting_out=False, participou=True)
        elif p.get("esperando_blind"):
            p["last_action"] = "Esperando o big blind"
        elif p["chips"] <= 0:
            p["last_action"] = "Sem saldo — comprar saldo"

    room["deck"] = new_deck()
    room["community"] = []
    room["street"] = "preflop"
    room["current_bet"] = 0
    room["min_raise"] = MIN_RAISE
    room["aumento_acumulado"] = 0
    room["ultimo_agressor"] = -1
    room["revelados"] = []
    room["ordem_showdown"] = []
    room["queimadas"] = 0
    room["winners"] = []
    room["hand_no"] += 1
    room["dealer"] = dealer
    # distribui uma carta por vez, começando pelo small blind
    ordem = []
    idx = sb
    while len(ordem) < len(participantes):
        if ativo(players[idx]):
            ordem.append(idx)
        idx = (idx + 1) % len(players)
    for _ in range(2):
        for i in ordem:
            players[i]["cards"].append(room["deck"].pop())
    post_blind(room, sb, SMALL_BLIND, "Small blind")
    post_blind(room, bb, BIG_BLIND, "Big blind")
    # mesmo com big blind curto (all-in menor), igualar custa o blind cheio
    room["current_bet"] = BIG_BLIND
    if len(participantes) == 2:
        primeiro = sb          # heads-up: dealer/small blind fala primeiro
    else:
        primeiro = _proximo_lugar(room, bb, ativo)   # UTG, depois do big blind
    set_turn(room, primeiro)
    room["message"] = f"Mão #{room['hand_no']} começou. Aposta mínima: {brl(BIG_BLIND)}."
    log(room, room["message"], tipo="mao")
    schedule_bot(room)
    return None

def schedule_bot(room):
    if room["street"] not in ("aguardando", "showdown") and 0 <= room["turn"] < len(room["players"]):
        if room["players"][room["turn"]]["is_bot"]:
            room["bot_due"] = time.time() + 0.9


def _fechar_contas_da_mao(room):
    """Fecha a conta da mão depois que o pote foi pago.

    Para cada pessoa: investido = tudo que ela colocou no pote;
    resultado = o que ganhou - o que investiu (pode ser negativo).
    Depois zera aposta/pote: pote pago NÃO continua cheio na tela
    (antes o pote ficava mostrando o valor já pago e parecia que
    o saldo não mexia / eram criadas do nada). O histórico
    guarda o tamanho do pote e o resultado de cada pessoa.
    """
    resultados = {}
    for p in room["players"]:
        if p.get("participou") or p["total_bet"] or p["won"]:
            p["investido_mao"] = p["total_bet"]
            p["resultado_mao"] = p["won"] - p["total_bet"]
            resultados[p["name"]] = p["resultado_mao"]
            if p.get("usuario") and not p["is_bot"]:
                sinal = "+" if p["resultado_mao"] > 0 else ""
                log(room,
                    f"{p['name']}: resultado da mão "
                    f"{sinal}{brl(p['resultado_mao'])} "
                    f"(investiu {brl(p['investido_mao'])}, ganhou "
                    f"{brl(p['won'])}; saldo na mesa agora "
                    f"{brl(p['chips'])}).",
                    p, "vitoria" if p["resultado_mao"] > 0 else "derrota")
        p["bet"] = 0
        p["total_bet"] = 0
    return resultados


def award_single(room, winner):
    amount = pot(room)
    winner["chips"] += amount
    winner["won"] = amount
    room["street"] = "showdown"
    set_turn(room, -1)
    room["revelados"] = []        # venceu sem showdown: não mostra as cartas
    room["ordem_showdown"] = []
    room["winners"] = [{"name": winner["name"], "amount": amount, "hand": "todos os outros desistiram"}]
    room["message"] = f"{winner['name']} venceu {brl(amount)} — todos os outros desistiram."
    log(room, room["message"], winner, "vitoria")
    resultados = _fechar_contas_da_mao(room)   # pote pago zera na tela
    room["history"] = ([{"hand_no": room["hand_no"], "pot": amount,
                          "winners": room["winners"], "resultados": resultados,
                          "community": list(room["community"])}]
                        + room["history"])[:10]


def showdown(room):
    """Fecha a mão: compara, paga potes laterais e mostra na ordem real.

    - Pote dividido: o centavo ímpar vai para o vencedor mais perto,
      à esquerda do dealer.
    - Quem mostra primeiro é o último agressor da última rua (ou o
      primeiro ativo à esquerda do dealer se ninguém apostou); quem
      perde para a mão já mostrada pode esconder as cartas, como no
      jogo real. Se alguém está all-in, todas as mãos são mostradas.
    - Vencedor de qualquer pote (principal ou lateral) sempre mostra.
    """
    while len(room["community"]) < 5:
        if room["deck"]:
            room["deck"].pop()               # queima antes de abrir
            room["queimadas"] = room.get("queimadas", 0) + 1
        room["community"].append(room["deck"].pop())
    room["street"] = "showdown"
    set_turn(room, -1)
    contenders = [p for p in room["players"] if not p["folded"] and p["cards"]]
    # confere all-in ANTES de pagar (depois do pagamento a pilha volta)
    alguem_allin = any(p["chips"] == 0 and p["total_bet"] > 0
                       for p in contenders)
    scores = {}
    for p in contenders:
        score, name = best_hand(p["cards"] + room["community"])
        scores[p["id"]] = score
        p["hand_name"] = name
    # potes laterais por nível de contribuição
    ganhos = {}          # id -> total ganho (soma pote principal + laterais)
    levels = sorted({p["total_bet"] for p in room["players"] if p["total_bet"] > 0})
    previous = 0
    n = len(room["players"])
    for level in levels:
        contributors = [p for p in room["players"] if p["total_bet"] >= level]
        layer = (level - previous) * len(contributors)
        previous = level
        eligible = [p for p in contenders if p["total_bet"] >= level]
        if layer <= 0:
            continue
        if not eligible:
            # aposta sem cobertura de quem continua: volta para quem pôs
            for p in contributors:
                p["chips"] += level - (levels[levels.index(level) - 1]
                                       if levels.index(level) else 0)
            continue
        best = max(scores[p["id"]] for p in eligible)
        champs = [p for p in eligible if scores[p["id"]] == best]
        # centavo ímpar: primeiro vencedor à esquerda do dealer
        champs.sort(key=lambda p: (room["players"].index(p) - room["dealer"]) % n)
        share, rest = divmod(layer, len(champs))
        for i, champ in enumerate(champs):
            gain = share + (1 if i < rest else 0)
            champ["chips"] += gain
            champ["won"] += gain
            ganhos[champ["id"]] = ganhos.get(champ["id"], 0) + gain
    winners = [{"name": p["name"], "amount": ganhos[p["id"]],
                "hand": p["hand_name"]}
               for p in room["players"] if p["id"] in ganhos]
    # ordem de mostrar as cartas
    ordem = []
    inicio = room.get("ultimo_agressor", -1)
    if inicio < 0 or room["players"][inicio] not in contenders:
        inicio = _proximo_lugar(room, room["dealer"],
                                lambda p: p in contenders)
    idx = inicio
    while len(ordem) < len(contenders):
        if room["players"][idx] in contenders:
            ordem.append(room["players"][idx])
        idx = (idx + 1) % n
    revelados, melhor_mostrada = [], None
    for p in ordem:
        mostra = (alguem_allin or p["id"] in ganhos
                  or melhor_mostrada is None
                  or scores[p["id"]] >= melhor_mostrada)
        if mostra:
            revelados.append(p["id"])
            if melhor_mostrada is None or scores[p["id"]] > melhor_mostrada:
                melhor_mostrada = scores[p["id"]]
    room["revelados"] = revelados
    room["ordem_showdown"] = [p["name"] for p in ordem if p["id"] in revelados]
    room["winners"] = winners
    room["message"] = "Showdown! " + "; ".join(
        f"{w['name']} ganhou {brl(w['amount'])} com {w['hand']}" for w in winners)
    champ = next((p for p in room["players"] if winners and p["name"] == winners[0]["name"]), None)
    log(room, room["message"], champ, "vitoria")
    pote_pago = sum(w["amount"] for w in winners)
    resultados = _fechar_contas_da_mao(room)   # pote pago zera na tela
    room["history"] = ([{"hand_no": room["hand_no"],
                          "pot": pote_pago,
                          "winners": winners, "resultados": resultados,
                          "community": list(room["community"])}]
                        + room["history"])[:10]

def next_street(room):
    order = ["preflop", "flop", "turn", "river"]
    idx = order.index(room["street"])
    if idx == len(order) - 1:
        showdown(room)
        return
    room["street"] = order[idx + 1]
    deal = 3 if room["street"] == "flop" else 1
    room["deck"].pop()                       # queima uma carta, como no real
    room["queimadas"] = room.get("queimadas", 0) + 1
    for _ in range(deal):
        room["community"].append(room["deck"].pop())
    room["current_bet"] = 0
    room["min_raise"] = MIN_RAISE
    room["aumento_acumulado"] = 0
    room["ultimo_agressor"] = -1
    for p in room["players"]:
        p["bet"] = 0
        p["acted"] = False
        p["agiu_desde_aumento_completo"] = False
        if not p["folded"] and p["chips"] > 0:
            p["last_action"] = ""
        # quem está all-in mantém o selo ALL-IN nas ruas seguintes
    actors = [p for p in room["players"] if can_act(p)]
    if len(actors) <= 1:
        # todo mundo all-in (ou só um com saldo): abre o resto das cartas
        while room["street"] != "river":
            room["street"] = order[order.index(room["street"]) + 1]
            room["deck"].pop()               # queima antes de cada rua
            room["queimadas"] = room.get("queimadas", 0) + 1
            need = 5 - len(room["community"])
            for _ in range(min(need, 3 if room["street"] == "flop" else 1)):
                room["community"].append(room["deck"].pop())
            log(room, f"{room['street'].capitalize()} na mesa. "
                      f"Pote: {brl(pot(room))}.", tipo="rua")
        showdown(room)
        return
    n = len(room["players"])
    for step in range(1, n + 1):
        cand = (room["dealer"] + step) % n
        if can_act(room["players"][cand]):
            set_turn(room, cand)
            break
    names = {"flop": "Flop", "turn": "Turn", "river": "River"}
    room["message"] = f"{names[room['street']]} na mesa. Pote: {brl(pot(room))}."
    log(room, room["message"], tipo="rua")
    schedule_bot(room)


def advance(room):
    alive = active_players(room)
    if len(alive) == 1:
        award_single(room, alive[0])
        return
    n = len(room["players"])
    for step in range(1, n + 1):
        cand = (room["turn"] + step) % n
        if needs_action(room["players"][cand], room):
            set_turn(room, cand)
            schedule_bot(room)
            return
    next_street(room)


def _registrar_aumento(room, player, increment):
    """Atualiza aposta atual e se o aumento reabre a rodada.

    Aumento completo (igual ou maior que o último aumento completo)
    reabre: todo mundo pode aumentar de novo e o novo aumento mínimo
    passa a ser o tamanho dele. All-in incompleto NÃO reabre para
    quem já agiu desde o último aumento completo — essas pessoas só
    podem igualar ou desistir. Vários all-ins incompletos somados,
    se alcançarem um aumento completo, reabrem a rodada.
    """
    room["current_bet"] = player["bet"]
    room["ultimo_agressor"] = room["players"].index(player)
    if increment >= room["min_raise"]:
        room["min_raise"] = increment
        room["aumento_acumulado"] = 0
        for other in room["players"]:
            other["acted"] = False
            other["agiu_desde_aumento_completo"] = False
    else:
        room["aumento_acumulado"] = room.get("aumento_acumulado", 0) + increment
        if room["aumento_acumulado"] >= room["min_raise"]:
            room["aumento_acumulado"] = 0
            for other in room["players"]:
                other["acted"] = False
                other["agiu_desde_aumento_completo"] = False


def apply_action(room, player, action, amount=0):
    """Aplica a ação de quem está na vez. Retorna erro (str) ou None."""
    idx = room["players"].index(player)
    if room["street"] in ("aguardando", "showdown"):
        return "A mão não está em andamento."
    if idx != room["turn"]:
        return "Não é a sua vez."
    if player["folded"] or not player["cards"]:
        return "Você não está nesta mão."
    if player["chips"] <= 0:
        return "Você já está all-in."
    to_call = room["current_bet"] - player["bet"]
    if action == "fold":
        player["folded"] = True
        player["last_action"] = "Desistiu"
    elif action == "check":
        if to_call > 0:
            return f"Não dá para passar: faltam {brl(to_call)} para igualar."
        player["last_action"] = "Passou"
    elif action == "call":
        if to_call <= 0:
            return "Não há aposta para igualar: passe (check) ou aposte."
        paid = min(to_call, player["chips"])
        player["chips"] -= paid
        player["bet"] += paid
        player["total_bet"] += paid
        player["last_action"] = (f"Igualou {brl(player['bet'])}"
                                 if paid == to_call
                                 else f"ALL-IN igualando {brl(player['bet'])}")
    elif action in ("raise", "bet"):
        try:
            target = int(amount)
        except (TypeError, ValueError):
            return "Valor de aposta inválido."
        if target <= room["current_bet"]:
            return "Para aumentar, o valor tem que passar da aposta atual."
        if player.get("agiu_desde_aumento_completo"):
            return ("O all-in incompleto não reabriu a aposta: "
                    "você só pode igualar ou desistir.")
        minimum = (room["current_bet"] + room["min_raise"]
                   if room["current_bet"] else BIG_BLIND)
        paid = target - player["bet"]
        if paid > player["chips"]:
            return "Você não tem saldo suficiente para esse aumento."
        # abaixo do mínimo só vale se for all-in com a pilha inteira
        if target < minimum and paid < player["chips"]:
            return (f"Aposta mínima é {brl(BIG_BLIND)} e o aumento "
                    f"mínimo agora é para {brl(minimum)}.")
        increment = target - room["current_bet"]
        player["chips"] -= paid
        player["bet"] = target
        player["total_bet"] += paid
        _registrar_aumento(room, player, increment)
        player["last_action"] = (f"Aumentou para {brl(target)}"
                                 if player["chips"]
                                 else f"ALL-IN {brl(target)}")
    elif action == "allin":
        paid = player["chips"]
        player["chips"] = 0
        player["bet"] += paid
        player["total_bet"] += paid
        if player["bet"] > room["current_bet"]:
            if player.get("agiu_desde_aumento_completo"):
                # desfaz: sem reabrir, não pode virar aumento
                player["chips"] = paid
                player["bet"] -= paid
                player["total_bet"] -= paid
                return ("O all-in incompleto não reabriu a aposta: "
                        "você só pode igualar ou desistir.")
            _registrar_aumento(room, player,
                               player["bet"] - room["current_bet"])
        player["last_action"] = f"ALL-IN {brl(player['bet'])}"
    else:
        return "Ação desconhecida."
    player["acted"] = True
    player["agiu_desde_aumento_completo"] = True
    log(room, f"{player['name']}: {player['last_action']}", player, action)
    advance(room)
    return None

def bot_strength(room, bot):
    values = [RANK_VALUE[c[0]] for c in bot["cards"]]
    if len(room["community"]) >= 3:
        score, _ = best_hand(bot["cards"] + room["community"])
        return score[0] / 8.0
    if values[0] == values[1]:
        return 0.55 + values[0] / 40.0
    return max(values) / 30.0 + (0.08 if bot["cards"][0][1] == bot["cards"][1][1] else 0)


def bot_act(room):
    """Decisão do robô usando SÓ as cartas dele e as da mesa."""
    bot = room["players"][room["turn"]]
    to_call = room["current_bet"] - bot["bet"]
    strength = bot_strength(room, bot) + random.uniform(-0.12, 0.12)
    minimo = (room["current_bet"] + room["min_raise"]
              if room["current_bet"] else BIG_BLIND)
    pilha_total = bot["bet"] + bot["chips"]
    pode_aumentar = not bot.get("agiu_desde_aumento_completo")
    if to_call <= 0:
        if (strength > 0.62 and pode_aumentar and random.random() < 0.7
                and pilha_total > room["current_bet"]):
            size = min(pilha_total,
                       max(minimo, room["current_bet"]
                           + random.choice([100, 200, 300, 500])))
            apply_action(room, bot, "raise", size)
        else:
            apply_action(room, bot, "check")
    elif to_call >= bot["chips"]:
        apply_action(room, bot, "allin" if strength > 0.55 else "fold")
    elif strength < 0.28 and to_call > 300 and random.random() < 0.8:
        apply_action(room, bot, "fold")
    elif strength > 0.72 and pode_aumentar and random.random() < 0.45 \
            and pilha_total > room["current_bet"]:
        target = min(pilha_total,
                     max(minimo, room["current_bet"]
                         + random.choice([100, 200, 400])))
        apply_action(room, bot, "raise", target)
    else:
        apply_action(room, bot, "call")

def process_bot(room):
    if room["street"] in ("aguardando", "showdown"):
        return
    if 0 <= room["turn"] < len(room["players"]) and room["players"][room["turn"]]["is_bot"]:
        if time.time() >= room["bot_due"]:
            bot_act(room)
            schedule_bot(room)


# ---------------------------------------------------------------- serialização
def public_state(room, viewer_id):
    process_bot(room)
    showdown_now = room["street"] == "showdown"
    players = []
    for i, p in enumerate(room["players"]):
        mine = p["id"] == viewer_id
        reveal = mine or (showdown_now and p["id"] in room.get("revelados", []))
        players.append({
            "id": p["id"], "name": p["name"], "is_bot": p["is_bot"],
            "chips": p["chips"], "bet": p["bet"], "total_bet": p["total_bet"],
            "resultado_mao": p.get("resultado_mao", 0),
            "investido_mao": p.get("investido_mao", 0),
            "folded": p["folded"],
            "sitting_out": p["sitting_out"], "allin": p["chips"] == 0 and not p["folded"] and bool(p["cards"]),
            "cards": p["cards"] if reveal else (["back"] * len(p["cards"])),
            "is_dealer": i == room["dealer"], "is_turn": i == room["turn"],
            "last_action": p["last_action"],
            "hand_name": p["hand_name"] if (showdown_now and reveal) else "",
            "esperando_blind": bool(p.get("esperando_blind")),
            "won": p["won"] if showdown_now else 0, "mine": mine,
            "avatar": p.get("avatar",""), "foto": p.get("foto",""),
        })
    me = find_player(room, viewer_id)
    my_turn = bool(me) and room["players"].index(me) == room["turn"] \
        and room["street"] not in ("aguardando", "showdown")
    return {
        "code": room["code"], "numero": room.get("numero", 1),
        "nome_mesa": room.get("nome", f"Mesa {room.get('numero', 1)}"),
        "humanos": len(humanos(room)),
        "com_casa": bool(room.get("com_casa", True)),
        "vagas": max(0, MAX_PLAYERS - len(room["players"])),
        "host_id": room["host_id"], "players": players,
        "community": room["community"], "pot": pot(room), "street": room["street"],
        "current_bet": room["current_bet"], "min_raise_to": (
            room["current_bet"] + room["min_raise"] if room["current_bet"] else BIG_BLIND),
        "pode_aumentar": bool(me) and not me.get("agiu_desde_aumento_completo"),
        "big_blind": BIG_BLIND, "small_blind": SMALL_BLIND, "hand_no": room["hand_no"],
        "message": room["message"], "winners": room["winners"], "log": room["log"],
        "ordem_showdown": room.get("ordem_showdown", []),
        "queimadas": room.get("queimadas", 0),
        "eventos": room.get("eventos", []),
        "my_turn": my_turn,
        "to_call": max(0, room["current_bet"] - me["bet"]) if me else 0,
        "my_chips": me["chips"] if me else 0,
        "my_bet": me["bet"] if me else 0,
        "my_total_bet": me["total_bet"] if me else 0,
        "my_resultado_mao": me.get("resultado_mao", 0) if me else 0,
        "my_investido_mao": me.get("investido_mao", 0) if me else 0,
        "is_host": viewer_id == room["host_id"],
        "chat": room.get("chat", [])[-30:],
        "history": room.get("history", []),
        "turn_seconds": TURN_SECONDS,
        "turn_left": (max(0, round(TURN_SECONDS - (time.time() - room.get("turn_since", 0))))
                      if room["turn"] >= 0 and room["street"] not in ("aguardando", "showdown")
                      else TURN_SECONDS),
    }


def get_room(code):
    return ROOMS.get((code or "").upper().strip())



