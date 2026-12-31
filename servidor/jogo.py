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
                           MIN_RAISE, SMALL_BLIND, START_CHIPS,
                           TURN_SECONDS)

def brl(centavos):
    """Centavos de saldo -> 'R$ 10,00' (dinheiro brasileiro)."""
    centavos = int(centavos or 0)
    sinal = "-" if centavos < 0 else ""
    reais, cent = divmod(abs(centavos), 100)
    return f"{sinal}R$ {reais:,}".replace(",", ".") + f",{cent:02d}"


# Pausa entre flop/turn/river quando ninguém mais pode apostar
# (all-in igualado): as cartas abrem UMA rua por vez na tela de
# todos, nunca as 5 de uma vez direto no showdown (31/12/2026).
ABERTURA_SEGUNDOS = 1.0
PAUSA_RUA_SEGUNDOS = 1.1  # cartas abrem, pausa, só depois a vez

# Rake da casa (31/12/2026, ordem do Ferrari): mesa SÓ de
# jogadores (amigo convidado, 2 a 6 pessoas jogando entre si)
# a casa fica com 5% de cada pote. Sai do prêmio de quem
# ganhou (vencedor recebe o líquido) e o total acumulado
# aparece no admin. Contra os robôs NÃO tem rake: ali a casa
# já ganha quando o jogador perde pros robôs.
RAKE_PERCENTUAL = 5

LOCK = threading.Lock()   # uma trava só: mesas são acessadas por várias pessoas
ROOMS = {}                # código da sala -> sala (memória; foto salva
                          # no banco por salas_salvas.py a cada mudança)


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
        "rake_mao": 0,  # quanto a casa tirou do prêmio dele (5%)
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


def make_room(host_name, chips, usuario="", avatar="", foto="", com_casa=True,
              adversarios=None, baralho="atual"):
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
        # Baralho ÚNICO desta mesa, escolhido na criação (convite)
        # ou padrão do admin; vale pra todos e não muda depois —
        # pra trocar, só mesa nova (30/12/2026).
        "baralho": baralho if baralho in ("atual", "cardmeister", "webisso") else "atual",
        # adversários da casa escolhidos pelo anfitrião (nomes); vazio = sorteia
        "adversarios": [n for n in (adversarios or []) if n in BOT_NAMES][:MAX_PLAYERS-1],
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
        "winners": [], "resultado_detalhe": None,
        "rake_mao": 0, "pote_bruto_mao": 0,  # rake 5% da última mão
        "continuar_pendente": [],  # convidados que precisam aceitar a nova mão
        "bot_due": 0, "log": [],
        "abrindo": False, "abrindo_em": 0,
        "chat": [],  # sem mensagem genérica/modelo; só o que a família escrever
        "eventos": [],
        "history": [], "turn_since": 0, "created_at": time.time(),
        "ultima_atividade": time.time(),
    }
    ROOMS[code] = room
    if room["adversarios"]:
        # Adversários escolhidos sentam NA HORA, visíveis nos
        # assentos antes de iniciar a mão (não só no start_hand).
        fill_bots(room)
        room["message"] = (
            f"{', '.join(room['adversarios'])} já estão na mesa. "
            "Aperte Iniciar mão para jogar contra eles.")
    return room, host


def find_player(room, player_id):
    for p in room["players"]:
        if p["id"] == player_id:
            return p
    return None


def jogador_da_conta(room, player_id, usuario):
    """Jogador humano da mesa SÓ se o lugar for da conta logada.

    player_id sozinho não é credencial: quem souber o id de outro
    jogador (estado da mesa, chat, Live) não pode ver as cartas dele
    nem agir/iniciar/conversar no lugar dele. Robô nunca é da conta.
    """
    if not room or not usuario:
        return None
    player = find_player(room, player_id)
    if not player or player.get("is_bot") \
            or player.get("usuario") != usuario:
        return None
    return player


def tocar_atividade(room):
    """Marca uso de verdade da mesa (ação/chat/iniciar/entrar).
    Consulta de estado (polling) NÃO marca: mesa só olhada e
    parada continua inativa e pode ser encerrada na limpeza."""
    room["ultima_atividade"] = time.time()


# Mesa parada entre mãos por mais que isto é encerrada e sai da
# memória/banco: não fica mesa fechada pesando nem demorando.
MESA_INATIVA_SEGUNDOS = 30 * 60


def limpar_mesas_inativas(agora=None, limite=MESA_INATIVA_SEGUNDOS):
    """Encerra mesas inativas entre mãos; devolve as encerradas.

    Só aguardando/showdown (mão rolando nunca é cortada) e sem
    atividade de verdade há `limite` segundos. Quem chama salva
    o saldo antes (showdown) — aqui só sai da memória; a foto
    no banco é apagada pela sincronização de salas_salvas.
    """
    agora = time.time() if agora is None else agora
    encerradas = []
    for code, room in list(ROOMS.items()):
        if room.get("street") not in ("aguardando", "showdown"):
            continue
        ultima = room.get("ultima_atividade") or room.get("created_at") or 0
        if agora - ultima >= limite:
            room["bot_due"] = 0
            ROOMS.pop(code, None)
            encerradas.append(room)
    return encerradas


def log(room, text, player=None, tipo="sistema"):
    """Registra no histórico: texto simples (compatível) + evento rico
    com hora, tipo e foto/avatar para o terminal colorido da tela."""
    tocar_atividade(room)
    room["log"] = ([text] + room["log"])[:30]
    evento = {"hora": time.time(), "tipo": tipo, "texto": text,
              "mao_no": room.get("hand_no", 0),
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
def saldo_referencia_adversarios(room):
    """Saldo com que o adversário da casa começa: o MESMO do jogador.

    Referência é o anfitrião humano da mesa (quem montou a mesa
    contra a casa); sem anfitrião humano, o primeiro jogador humano.
    Nada de pilha fixa maior que a do jogador (31/12/2026)."""
    host = find_player(room, room.get("host_id"))
    if host and not host.get("is_bot"):
        return max(0, int(host["chips"]) + int(host.get("recompra_pendente", 0)))
    for p in room["players"]:
        if not p["is_bot"]:
            return max(0, int(p["chips"]) + int(p.get("recompra_pendente", 0)))
    return START_CHIPS


def fill_bots(room):
    """Completa a mesa sorteando nome de jogador e avatarzinho dos 60,
    sem repetir nome nem avatar de quem já está sentado.
    Mesa só de jogadores (com_casa=False): robô NÃO entra."""
    if not room.get("com_casa", True):
        return
    used_names = {p["name"] for p in room["players"]}
    used_avatars = {p.get("avatar") for p in room["players"]}
    escolhidos = [n for n in room.get("adversarios") or []
                  if n in BOT_NAMES and n not in used_names]
    # com escolha: só os adversários selecionados (quantidade = seleção);
    # sem escolha: sorteia e completa a mesa como sempre
    limite = (min(MAX_PLAYERS, len(humanos(room)) + len(room.get("adversarios") or []))
              if room.get("adversarios") else MAX_PLAYERS)
    names = escolhidos or [n for n in BOT_NAMES if n not in used_names]
    avatars = [a["id"] for a in AVATARES if a["id"] not in used_avatars]
    if not escolhidos:
        random.shuffle(names)
    random.shuffle(avatars)
    while len(room["players"]) < limite and names and avatars:
        nome = names.pop(0)
        # avatar fixo por adversário: o rosto escolhido no lobby é o da mesa
        preferido = f"avatar-{BOT_NAMES.index(nome) % 60 + 1:02d}"
        avatar = preferido if preferido in avatars else avatars.pop()
        if avatar in avatars:
            avatars.remove(avatar)
        room["players"].append(make_player(
            nome, is_bot=True,
            chips=saldo_referencia_adversarios(room), avatar=avatar))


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
    # Nova mão com convidado (link) NÃO começa sem ele aceitar
    # continuar (31/12/2026): ele escolhe Continuar ou Sair da
    # mesa na tela dele; enquanto não responder, iniciar é recusado
    # sem mexer em nada da mesa.
    pendentes = [p for p in room["players"]
                 if p["id"] in room.get("continuar_pendente", [])]
    if pendentes:
        nomes = ", ".join(p["name"] for p in pendentes)
        return (f"Aguardando {nomes} aceitar continuar para a "
                "próxima mão. A nova mão só começa depois que o "
                "convidado aceitar ou sair da mesa.")
    fill_bots(room)
    players = room["players"]
    for p in players:
        if p.get("recompra_pendente"):
            p["chips"] += p["recompra_pendente"]
            log(room, f"{p['name']} colocou {brl(p['recompra_pendente'])} "
                      "de saldo comprado na mesa (entre mãos).", p, "bonus")
            p["recompra_pendente"] = 0
    # Adversário começa com o mesmo saldo do jogador: na primeira
    # mão todos igualam o anfitrião (mesa antiga com pilha maior
    # também acerta aqui); depois o saldo anda com o jogo, e quem
    # quebrar recompra no mesmo valor atual do jogador.
    referencia = saldo_referencia_adversarios(room)
    for p in players:
        if p["is_bot"] and (room["hand_no"] == 0 or p["chips"] < BIG_BLIND):
            if room["hand_no"] > 0:
                log(room, f"{p['name']} recomprou saldo entre mãos.",
                    p, "bonus")
            p["chips"] = referencia
        p.update(cards=[], folded=True, sitting_out=True, bet=0, total_bet=0,
                 acted=False, agiu_desde_aumento_completo=False,
                 participou=False, last_action="", hand_name="", won=0,
                 resultado_mao=0, investido_mao=0, rake_mao=0)

    # Saldo menor que o big blind NÃO entra na mão: com R$ 0,50 a
    # pessoa postava o small blind, zerava a pilha e a vez caía
    # nela sem poder igualar nem desistir (print 31/12/2026).
    # Mínimo para jogar é o big blind; abaixo disso fica de fora
    # com aviso de saldo insuficiente até comprar saldo.
    com_saldo = lambda p: p["chips"] >= BIG_BLIND
    ativo = lambda p: p["chips"] >= BIG_BLIND and not p.get("esperando_blind")
    # Quem saiu e voltou pelo código entre mãos NÃO trava a mesa:
    # ele conta como jogador com saldo e entra postando o big
    # blind (lógica abaixo). Contar só "ativo" aqui fazia a mesa
    # só de jogadores com 2 pessoas recusar a nova mão pra sempre
    # — o convidado esperando o blind nunca recebia o blind
    # porque a mão nunca começava (bug 31/12/2026).
    if not room.get("com_casa", True) and \
            sum(1 for p in players if com_saldo(p) and not p["is_bot"]) < 2:
        return ("Mesa só de jogadores: precisa de pelo menos 2 "
                "jogadores com saldo. Compartilhe o código/link da "
                "mesa ou troque para jogar com a casa.")
    if sum(1 for p in players if ativo(p)) < 1:
        if sum(1 for p in players if com_saldo(p)) < 2:
            return ("Você está sem saldo. Compre saldo na Carteira "
                    "e tente de novo.")
        # Todos esperando o blind (ex.: os dois saíram e voltaram
        # pelo código): a mesa recomeça, ninguém fica de fora.
        for p in players:
            if com_saldo(p):
                p["esperando_blind"] = False
    # dealer: próximo jogador ativo depois do dealer anterior
    dealer = _proximo_lugar(room, room["dealer"], ativo)
    # small blind: próximo ativo; big blind: próximo com saldo depois
    # dele — se for quem estava esperando, ele entra postando o blind
    sb = _proximo_lugar(room, dealer, ativo)
    if sb == dealer:  # só um ativo: precisa de um esperando no big blind
        bb = _proximo_lugar(room, dealer, com_saldo)
        if bb == dealer:
            return (f"Saldo insuficiente para iniciar a mão: precisa de "
                    f"dois jogadores com {brl(BIG_BLIND)} ou mais "
                    f"(o big blind). Compre saldo na Carteira e tente de novo.")
        sb = dealer
    else:
        bb = _proximo_lugar(room, sb, com_saldo)
    if players[bb].get("esperando_blind"):
        players[bb]["esperando_blind"] = False
        log(room, f"{players[bb]['name']} entrou no jogo postando o big blind.",
            players[bb], "mao")
    participantes = [p for p in players if ativo(p)]
    if len(participantes) < 2:
        return (f"Saldo insuficiente para iniciar a mão: precisa de "
                f"dois jogadores com {brl(BIG_BLIND)} ou mais "
                f"(o big blind). Compre saldo na Carteira e tente de novo.")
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
        elif p["chips"] < BIG_BLIND:
            p["last_action"] = (f"Saldo insuficiente — mínimo "
                                f"{brl(BIG_BLIND)} para jogar")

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
    room["abrindo"] = False
    room["abrindo_em"] = 0
    room["winners"] = []
    room["resultado_detalhe"] = None
    room["rake_mao"] = 0
    room["pote_bruto_mao"] = 0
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
    if not needs_action(players[primeiro], room):
        # Primeiro a falar já está all-in no blind (pilha = blind):
        # a vez pula para quem pode agir — nunca fica travada em
        # quem não tem pilha para igualar/aumentar.
        advance(room)
    schedule_bot(room)
    return None

def schedule_bot(room):
    if room.get("abrindo") or room["street"] in ("aguardando", "showdown"):
        room["bot_due"] = 0  # mesa inativa: robô parado, sem demora
    elif 0 <= room["turn"] < len(room["players"]):
        if room["players"][room["turn"]]["is_bot"]:
            room["bot_due"] = time.time() + 0.6  # rua abre sem demora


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


def _pedir_continuar(room):
    """Fim da mão: convidado humano (entrou por link/código, não é
    o anfitrião, não é robô nem jogador do admin) precisa aceitar
    continuar antes da próxima mão — ou sair da mesa."""
    room["continuar_pendente"] = [
        p["id"] for p in room["players"]
        if not p["is_bot"] and p["id"] != room["host_id"]
        and not p.get("admin_jogador") and p.get("participou")]


def _devolver_sem_cobertura(room):
    """Devolve na hora a parte da aposta que ninguém cobriu.

    Vídeo 31/12/2026: all-in de R$ 44 contra all-in de R$ 15 fazia
    o pote saltar p/ R$ 59 — os R$ 29 sem cobertura não estão em
    disputa e voltam pra pilha de quem apostou, pote fica R$ 30.
    Só chamar com a rodada fechada (ninguém mais precisa agir)."""
    vivos = [p for p in room["players"] if not p["folded"] and p["cards"]]
    for p in vivos:
        outros = [q["total_bet"] for q in vivos if q is not p]
        excesso = p["total_bet"] - (max(outros) if outros else 0)
        if excesso > 0:
            p["chips"] += excesso
            p["total_bet"] -= excesso
            p["bet"] = max(0, p["bet"] - excesso)
            log(room, f"{p['name']}: {brl(excesso)} sem cobertura "
                      "voltaram pra pilha dele.", p, "sistema")


def _rake_do_pote(room, pote_bruto):
    """Rake da casa nesta mão: 5% do pote, só mesa só de jogadores.

    Mesa com robôs (com_casa) não paga rake. Mesa só de jogadores
    precisa de pelo menos 2 pessoas que puseram dinheiro no pote
    (jogando entre si); jogador do admin não conta como pessoa
    pagante pra ligar o rake, mas se ganhar também recebe líquido.
    Centavo fracionado fica com o vencedor (piso)."""
    if room.get("com_casa", True) or pote_bruto <= 0:
        return 0
    pagantes = [p for p in room["players"]
                if not p["is_bot"] and not p.get("admin_jogador")
                and p.get("participou") and p["total_bet"] > 0]
    if len(pagantes) < 2:
        return 0
    return pote_bruto * RAKE_PERCENTUAL // 100


def _descontar_rake(room, ganhos_brutos):
    """Desconta o rake proporcional de cada ganhador.

    ganhos_brutos: {id: centavos}. Devolve (ganhos_liquidos,
    rake_total, desconto_por_id). A soma dos descontos é
    exatamente o rake (maior resto leva o centavo que falta)."""
    pote_bruto = sum(ganhos_brutos.values())
    rake = _rake_do_pote(room, pote_bruto)
    room["rake_mao"] = rake
    room["pote_bruto_mao"] = pote_bruto
    if rake <= 0 or pote_bruto <= 0:
        return dict(ganhos_brutos), 0, {}
    descontos, restos = {}, []
    for pid, valor in ganhos_brutos.items():
        exato = rake * valor
        descontos[pid] = exato // pote_bruto
        restos.append((exato % pote_bruto, pid))
    faltam = rake - sum(descontos.values())
    for _resto, pid in sorted(restos, reverse=True)[:faltam]:
        descontos[pid] += 1
    liquidos = {pid: valor - descontos.get(pid, 0)
                for pid, valor in ganhos_brutos.items()}
    return liquidos, rake, descontos


def _texto_rake(rake, pote_bruto):
    if rake <= 0:
        return ""
    return (f" Casa ficou com {RAKE_PERCENTUAL}% do pote "
            f"({brl(rake)} de {brl(pote_bruto)}); o vencedor "
            f"recebeu o líquido.")


def award_single(room, winner):
    bruto = pot(room)
    liquidos, rake, descontos = _descontar_rake(room, {winner["id"]: bruto})
    amount = liquidos[winner["id"]]
    winner["chips"] += amount
    winner["won"] = amount
    winner["rake_mao"] = descontos.get(winner["id"], 0)
    room["street"] = "showdown"
    set_turn(room, -1)
    room["revelados"] = []        # venceu sem showdown: não mostra as cartas
    room["ordem_showdown"] = []
    room["winners"] = [{"id": winner["id"], "name": winner["name"], "amount": amount, "hand": "todos os outros desistiram"}]
    room["resultado_detalhe"] = {
        "tipo": "um_vencedor",
        "titulo": "Vencedor da mão",
        "explicacao": (f"{winner['name']} venceu {brl(amount)} "
                       "porque todos os outros desistiram."
                       + _texto_rake(rake, bruto)),
        "rake": rake, "rake_percentual": RAKE_PERCENTUAL if rake else 0,
        "pote_bruto": bruto,
        "potes": [{"tipo": "principal", "rotulo": "Pote",
                   "valor": bruto,
                   "vencedores": [{"id": winner["id"],
                                   "name": winner["name"],
                                   "amount": amount,
                                   "hand": "todos os outros desistiram"}]}],
        "community": list(room["community"]),
    }
    _pedir_continuar(room)
    room["message"] = f"{winner['name']} venceu {brl(amount)} — todos os outros desistiram."
    log(room, room["message"], winner, "vitoria")
    resultados = _fechar_contas_da_mao(room)   # pote pago zera na tela
    room["history"] = ([{"hand_no": room["hand_no"], "pot": bruto,
                          "rake": rake,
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
    potes_detalhe = []   # cada pote pago, p/ explicar na tela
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
        vencedores_pote = []
        for i, champ in enumerate(champs):
            gain = share + (1 if i < rest else 0)
            # crédito só depois do rake: ganhos aqui é o BRUTO
            ganhos[champ["id"]] = ganhos.get(champ["id"], 0) + gain
            vencedores_pote.append({"id": champ["id"],
                                    "name": champ["name"],
                                    "amount": gain,
                                    "hand": champ["hand_name"]})
        ordem_pote = len(potes_detalhe)
        potes_detalhe.append({
            "tipo": "principal" if ordem_pote == 0 else "lateral",
            "rotulo": ("Pote principal" if ordem_pote == 0
                       else "Pote lateral" if ordem_pote == 1
                       else f"Pote lateral {ordem_pote}"),
            "valor": layer,
            "empate": len(champs) > 1,
            "vencedores": vencedores_pote,
        })
    # Rake 5% da casa (só jogadores entre si): desconta do
    # prêmio de cada ganhador e credita o LÍQUIDO na pilha.
    ganhos, rake, descontos = _descontar_rake(room, ganhos)
    pote_bruto = room.get("pote_bruto_mao", 0)
    for p in room["players"]:
        if p["id"] in ganhos:
            p["chips"] += ganhos[p["id"]]
            p["won"] = ganhos[p["id"]]
            p["rake_mao"] = descontos.get(p["id"], 0)
    # vencedores de cada pote mostram o líquido também
    entradas = {}
    for pote in potes_detalhe:
        for v in pote["vencedores"]:
            entradas.setdefault(v["id"], []).append(v)
    for pid, lista in entradas.items():
        desconto = descontos.get(pid, 0)
        bruto_pid = sum(v["amount"] for v in lista)
        if not desconto or not bruto_pid:
            continue
        cortes, restos = {}, []
        for i, v in enumerate(lista):
            exato = desconto * v["amount"]
            cortes[i] = exato // bruto_pid
            restos.append((exato % bruto_pid, i))
        for _r, i in sorted(restos, reverse=True)[:desconto - sum(cortes.values())]:
            cortes[i] += 1
        for i, v in enumerate(lista):
            v["amount"] -= cortes.get(i, 0)
    winners = [{"id": p["id"], "name": p["name"], "amount": ganhos[p["id"]],
                "hand": p["hand_name"]}
               for p in room["players"] if p["id"] in ganhos]
    # Explicação clara do resultado (31/12/2026): dois nomes com
    # dinheiro NÃO é "dois vencedores iguais" — ou é empate de
    # verdade (mesma força, pote dividido) ou pote lateral de
    # all-in curto (melhor mão leva o principal; quem cobriu mais
    # disputa o lateral). A tela mostra título + esta explicação.
    def _nomes(vs):
        nomes = [v["name"] for v in vs]
        return " e ".join(nomes) if len(nomes) <= 2 else \
            ", ".join(nomes[:-1]) + " e " + nomes[-1]
    tem_lateral = len(potes_detalhe) > 1
    tem_empate = any(p["empate"] for p in potes_detalhe)
    if len(winners) == 1:
        w = winners[0]
        titulo = "Vencedor da mão"
        explicacao = (f"{w['name']} tinha a melhor mão ({w['hand']}) "
                      f"e levou {brl(w['amount'])}.")
        tipo_resultado = "um_vencedor"
    elif tem_lateral:
        principal = potes_detalhe[0]
        laterais = potes_detalhe[1:]
        total_lateral = {}
        for pote in laterais:
            for v in pote["vencedores"]:
                total_lateral[v["name"]] = \
                    total_lateral.get(v["name"], 0) + v["amount"]
        titulo = "Pote principal e pote lateral"
        explicacao = (
            f"{_nomes(principal['vencedores'])} "
            f"{'empataram com' if principal['empate'] else 'tinha a melhor mão'} "
            f"({principal['vencedores'][0]['hand']}) e "
            f"{'dividiram' if principal['empate'] else 'levou'} o "
            f"pote principal de {brl(principal['valor'])}. "
            + "; ".join(
                f"{nome} levou {brl(valor)} do pote lateral"
                for nome, valor in total_lateral.items())
            + ", porque quem estava all-in com menos só disputava "
              "o dinheiro até o valor que ele cobriu — o resto "
              "formou o pote lateral entre quem apostou mais.")
        tipo_resultado = "potes_laterais"
    else:
        pote = potes_detalhe[0] if potes_detalhe else {"valor": 0}
        titulo = "Empate — pote dividido"
        explicacao = (
            f"{_nomes(winners)} empataram com a mesma força "
            f"({winners[0]['hand']}) e dividiram o pote de "
            f"{brl(pote['valor'])}.")
        tipo_resultado = "empate"
    explicacao += _texto_rake(rake, pote_bruto)
    room["resultado_detalhe"] = {
        "tipo": tipo_resultado,
        "titulo": titulo,
        "explicacao": explicacao,
        "rake": rake, "rake_percentual": RAKE_PERCENTUAL if rake else 0,
        "pote_bruto": pote_bruto,
        "empate": tem_empate,
        "potes": potes_detalhe,
        "community": list(room["community"]),
    }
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
    _pedir_continuar(room)
    room["message"] = f"{titulo}: {explicacao}"
    champ = next((p for p in room["players"] if winners and p["name"] == winners[0]["name"]), None)
    log(room, room["message"], champ, "vitoria")
    resultados = _fechar_contas_da_mao(room)   # pote pago zera na tela
    room["history"] = ([{"hand_no": room["hand_no"],
                          "pot": pote_bruto, "rake": rake,
                          "winners": winners, "resultados": resultados,
                          "community": list(room["community"])}]
                        + room["history"])[:10]

_RUAS = ["preflop", "flop", "turn", "river"]
_NOMES_RUA = {"flop": "Flop", "turn": "Turn", "river": "River"}


def _abrir_rua(room):
    """Abre a próxima rua (flop 3 cartas; turn/river 1), queimando
    uma carta antes, e zera a rodada de apostas."""
    room["street"] = _RUAS[_RUAS.index(room["street"]) + 1]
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
    room["message"] = (f"{_NOMES_RUA[room['street']]} na mesa. "
                       f"Pote: {brl(pot(room))}.")
    log(room, room["message"], tipo="rua")


def _agendar_abertura(room):
    """All-in igualado: ninguém mais aposta, mas as cartas da mesa
    abrem em etapas (flop -> pausa -> turn -> pausa -> river ->
    pausa -> showdown), visíveis em tempo real para todos.
    Antes abria tudo de uma vez e só se via as 5 cartas depois de
    perder, sem acompanhar a mão (31/12/2026)."""
    room["abrindo"] = True
    room["abrindo_em"] = time.time() + ABERTURA_SEGUNDOS
    room["bot_due"] = 0
    set_turn(room, -1)
    nome = _NOMES_RUA.get(room["street"], "Cartas")
    room["message"] = (f"All-in! {nome} na mesa. "
                       f"Abrindo as cartas… Pote: {brl(pot(room))}.")


def processar_abertura(room):
    """Avança a abertura em etapas quando a pausa vence. Chamado a
    cada consulta de estado (polling de qualquer jogador/admin),
    então flop/turn/river chegam em tempo real em todas as telas."""
    if not room.get("abrindo"):
        return
    if time.time() < float(room.get("abrindo_em") or 0):
        return
    if room["street"] == "river" or len(room["community"]) >= 5:
        room["abrindo"] = False
        room["abrindo_em"] = 0
        showdown(room)
        return
    _abrir_rua(room)
    _agendar_abertura(room)


def next_street(room):
    if room["street"] == "river":
        # River fechou: com all-in na mesa, pausa com as 5 cartas
        # visíveis antes do showdown; sem all-in, fecha na hora.
        if any(not p["folded"] and p["cards"] and p["chips"] == 0
               and p["total_bet"] > 0 for p in room["players"]):
            _agendar_abertura(room)
        else:
            showdown(room)
        return
    _abrir_rua(room)
    actors = [p for p in room["players"]
              if can_act(p) and not p["folded"] and p["cards"]]
    if len(actors) <= 1:
        # todo mundo all-in (ou só um com saldo, sem ninguém para
        # igualar): abre o resto EM ETAPAS, rua por rua
        _agendar_abertura(room)
        return
    # Ordem visual (31/12/2026): as cartas da rua aparecem
    # PRIMEIRO, pausa p/ todo mundo ver, só depois a vez do
    # próximo jogador — ninguém joga antes de ver o flop/turn/river.
    n = len(room["players"])
    for step in range(1, n + 1):
        cand = (room["dealer"] + step) % n
        if can_act(room["players"][cand]):
            room["vez_pendente"] = cand
            break
    if PAUSA_RUA_SEGUNDOS <= 0:
        set_turn(room, room.get("vez_pendente", -1))
        room["vez_pendente"] = -1
        schedule_bot(room)
        return
    set_turn(room, -1)
    room["pausa_rua_ate"] = time.time() + PAUSA_RUA_SEGUNDOS
    room["bot_due"] = 0
    room["message"] += " Veja as cartas da mesa…"


def processar_pausa_rua(room):
    """Venceu a pausa da rua: agora sim entra a vez de jogar."""
    if not room.get("pausa_rua_ate"):
        return
    if time.time() < float(room["pausa_rua_ate"]):
        return
    room["pausa_rua_ate"] = 0
    cand = room.get("vez_pendente", -1)
    room["vez_pendente"] = -1
    if 0 <= cand < len(room["players"]) and can_act(room["players"][cand]):
        set_turn(room, cand)
        room["message"] = (f"{_NOMES_RUA.get(room['street'], 'Cartas')} "
                           f"na mesa. Pote: {brl(pot(room))}. "
                           f"Vez de {room['players'][cand]['name']}.")
        schedule_bot(room)
    else:
        advance(room)

def advance(room):
    if room.get("abrindo"):
        return
    alive = active_players(room)
    if len(alive) == 1:
        _devolver_sem_cobertura(room)
        award_single(room, alive[0])
        return
    n = len(room["players"])
    for step in range(1, n + 1):
        cand = (room["turn"] + step) % n
        if needs_action(room["players"][cand], room):
            set_turn(room, cand)
            schedule_bot(room)
            return
    _devolver_sem_cobertura(room)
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
    processar_pausa_rua(room)
    if room.get("pausa_rua_ate"):
        return "Veja as cartas da mesa primeiro."
    if room.get("abrindo"):
        return "All-in! As cartas da mesa estão abrindo."
    if room["street"] in ("aguardando", "showdown"):
        return "A mão não está em andamento."
    if idx != room["turn"]:
        return "Não é a sua vez."
    if player["folded"] or not player["cards"]:
        return "Você não está nesta mão."
    # Desistir SEMPRE funciona, mesmo com a pilha zerada no blind:
    # barrar o fold de quem está all-in travava a mão inteira
    # (print 31/12/2026). All-in de R$ 0,00 nunca existe: sem
    # pilha, qualquer outra ação é recusada.
    if player["chips"] <= 0 and action != "fold":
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

def _score7(cards):
    """Pontuação comparável de 7 cartas (rápida, p/ simulação do robô).
    Mesma ordem de best_hand(): categoria + desempates."""
    values = [RANK_VALUE[c[0]] for c in cards]
    counts = {}
    naipes = {}
    for c, v in zip(cards, values):
        counts[v] = counts.get(v, 0) + 1
        naipes[c[1]] = naipes.get(c[1], 0) + 1
    grupos = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]),
                    reverse=True)
    naipe_flush = next((s for s, n in naipes.items() if n >= 5), None)
    if naipe_flush:
        do_flush = sorted((RANK_VALUE[c[0]] for c in cards
                           if c[1] == naipe_flush), reverse=True)
        presentes = set(do_flush)
        for topo in range(14, 4, -1):
            janela = {topo, topo - 1, topo - 2, topo - 3, topo - 4} \
                if topo > 5 else {14, 5, 4, 3, 2}
            if janela <= presentes:
                return (8, topo)
    else:
        do_flush = []
    if grupos[0][1] == 4:
        quadra = grupos[0][0]
        kicker = max(v for v in values if v != quadra)
        return (7, quadra, kicker)
    trincas = [v for v, n in grupos if n >= 3]
    pares = [v for v, n in grupos if n >= 2]
    if trincas and len(pares) >= 2:
        trinca = max(trincas)
        par = max(v for v in pares if v != trinca)
        return (6, trinca, par)
    if naipe_flush:
        return (5, *do_flush[:5])
    presentes = set(values)
    for topo in range(14, 4, -1):
        janela = {topo, topo - 1, topo - 2, topo - 3, topo - 4} \
            if topo > 5 else {14, 5, 4, 3, 2}
        if janela <= presentes:
            return (4, topo)
    if trincas:
        trinca = max(trincas)
        kickers = sorted((v for v in values if v != trinca),
                         reverse=True)[:2]
        return (3, trinca, *kickers)
    if len(pares) >= 2:
        p1, p2 = sorted(pares, reverse=True)[:2]
        kicker = max(v for v in values if v not in (p1, p2))
        return (2, p1, p2, kicker)
    if pares:
        par = pares[0]
        kickers = sorted((v for v in values if v != par),
                         reverse=True)[:3]
        return (1, par, *kickers)
    return (0, *sorted(values, reverse=True)[:5])


def _chen(cartas):
    """Força pré-flop (fórmula de Chen, ~0 a 20): par alto, cartas
    altas, suited e conectadas valem mais. Só as cartas do robô."""
    valores = sorted((RANK_VALUE[c[0]] for c in cartas), reverse=True)
    alto, baixo = valores
    base = {14: 10, 13: 8, 12: 7, 11: 6}.get(alto, alto / 2)
    if alto == baixo:
        return max(5.0, base * 2)
    pontos = base
    if cartas[0][1] == cartas[1][1]:
        pontos += 2
    gap = alto - baixo - 1
    pontos -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5)
    if gap <= 1 and alto < 12:
        pontos += 1
    return pontos


def _forca_amostra(mao, comunidade):
    """Força 0..1 de uma mão SORTEADA (range do adversário) na rua
    atual: pré-flop pelo Chen; pós-flop pela categoria já feita."""
    if not comunidade:
        return max(0.0, min(1.0, _chen(mao) / 18))
    categoria = _score7(mao + comunidade)[0]
    # par feito já vale; dois pares+ é range forte de verdade
    return min(1.0, 0.18 + categoria * 0.16)


def bot_strength(room, bot, forca_range=0.0):
    """Equidade estimada da mão do robô (0 a 1) por simulação Monte
    Carlo: sorteia cartas DESCONHECIDAS para os adversários ainda na
    mão e completa a mesa. Usa SÓ as cartas do robô e as comunitárias
    — nunca as cartas dos outros jogadores (nem as que eles têm).
    Com forca_range > 0, as mãos sorteadas dos adversários são
    ponderadas pela força: quem apostou/aumentou forte tende a ter
    mão melhor que aleatória, então a equidade cai como deve cair
    contra um range forte (sem ver carta de ninguém).
    Semente fixa derivada das próprias cartas: mesma situação, mesma
    força (a variação de decisão entra depois, no bot_act)."""
    comunidade = list(room["community"])
    adversarios = max(1, sum(
        1 for p in room["players"]
        if p is not bot and not p["folded"] and p["cards"]))
    conhecidas = set(bot["cards"]) | set(comunidade)
    baralho = [r + s for r in RANKS for s in SUITS if r + s not in conhecidas]
    faltam_mesa = 5 - len(comunidade)
    iteracoes = {0: 110, 3: 150, 4: 180, 5: 220}.get(len(comunidade), 150)
    rng = random.Random(
        "|".join(sorted(bot["cards"])) + "#" + ",".join(comunidade)
        + f"#{adversarios}")
    pontos = 0.0
    pesos = 0.0
    for _ in range(iteracoes):
        sorteio = rng.sample(baralho, faltam_mesa + 2 * adversarios)
        mesa = comunidade + sorteio[:faltam_mesa]
        meu = _score7(bot["cards"] + mesa)
        melhor_outro = None
        empatados = 0
        peso = 1.0
        for i in range(adversarios):
            mao = sorteio[faltam_mesa + 2 * i: faltam_mesa + 2 * i + 2]
            if forca_range:
                # range forte pesa mais; range fraco quase some
                peso *= 0.12 + 3.5 * _forca_amostra(mao, comunidade) ** (
                    1.0 + forca_range)
            score = _score7(mao + mesa)
            if melhor_outro is None or score > melhor_outro:
                melhor_outro, empatados = score, 1
            elif score == melhor_outro:
                empatados += 1
        if meu > melhor_outro:
            pontos += peso
        elif meu == melhor_outro:
            pontos += peso / (empatados + 1)
        pesos += peso
    return pontos / pesos if pesos else 0.0


def _perfil_robo(bot):
    """Personalidade estável por nome: uns mais agressivos/soltos,
    outros mais fechados. Variação pequena, ninguém vira maluco."""
    semente = sum(ord(c) * (i + 7) for i, c in enumerate(bot["name"]))
    rng = random.Random(semente)
    return {
        "agressao": rng.uniform(0.95, 1.3),    # frequência/tamanho aposta
        "solto": rng.uniform(-0.02, 0.02),     # folga no limiar de pagar
        "blefe": rng.uniform(0.03, 0.08),      # blefe ocasional controlado
    }


def _posicao_robo(room, bot):
    """0 = falando cedo (ruim), 1 = botão/último a falar (bom).
    Posição de verdade em relação ao dealer, só com informação
    pública da mesa (lugares e quem ainda está na mão)."""
    jogadores = room["players"]
    vivos = [p for p in jogadores if not p["folded"] and p["cards"]]
    if len(vivos) <= 1:
        return 1.0
    idx = jogadores.index(bot)
    dealer = room.get("dealer", -1)
    if len(vivos) == 2:
        # heads-up: dealer é botão (bom pré-flop, fala primeiro pós)
        no_botao = idx == dealer
        if not room["community"]:
            return 1.0 if no_botao else 0.35
        return 0.3 if no_botao else 1.0
    # distância do dealer no sentido do jogo: SB=1, BB=2, UTG=3...
    # botão (distância 0) é a melhor; cutoff logo antes dele
    distancia = (idx - dealer) % len(jogadores)
    ordem = sorted(
        ((jogadores.index(p) - dealer) % len(jogadores), p) for p in vivos)
    posicoes = [p for _, p in ordem]
    # reordena começando do small blind p/ o botão fechar a lista
    if posicoes and jogadores.index(posicoes[0]) == dealer:
        posicoes = posicoes[1:] + posicoes[:1]
    if bot not in posicoes:
        return 0.5
    return posicoes.index(bot) / max(1, len(posicoes) - 1)


def _tem_draw(room, bot):
    """Flush draw ou straight draw (4 cartas p/ sequência) usando só
    as cartas do robô + mesa: base do semi-blefe."""
    cartas = bot["cards"] + room["community"]
    if len(room["community"]) >= 5:
        return False
    naipes = Counter(c[1] for c in cartas)
    if any(n == 4 for n in naipes.values()):
        return True
    valores = {RANK_VALUE[c[0]] for c in cartas}
    if 14 in valores:
        valores.add(1)
    for topo in range(14, 4, -1):
        janela = {topo, topo - 1, topo - 2, topo - 3, topo - 4}
        if len(janela & valores) == 4:
            return True
    return False


def bot_act(room):
    """Decisão do robô difícil de ganhar (sem ver carta de ninguém):

    - Pré-flop por range (Chen) e posição: abre/aumenta com mão boa,
      isola limper, 3-bet com premium, desiste de mão fraca e de
      especulativa contra aumento grande. All-in só paga com premium
      ou preço muito bom — nunca com mão média.
    - Pós-flop: equidade Monte Carlo contra o RANGE de quem apostou
      (mão sorteada forte pesa mais), pot odds com margem conforme
      tamanho/rua/adversários, valor com mão forte (quase sempre,
      tamanho maior), proteção em mesa molhada, semi-blefe com draw
      e blefe raro controlado heads-up/em posição.
    """
    bot = room["players"][room["turn"]]
    perfil = _perfil_robo(bot)
    to_call = room["current_bet"] - bot["bet"]
    pote = pot(room)
    posicao = _posicao_robo(room, bot)
    adversarios = max(1, sum(
        1 for p in room["players"]
        if p is not bot and not p["folded"] and p["cards"]))
    minimo = (room["current_bet"] + room["min_raise"]
              if room["current_bet"] else BIG_BLIND)
    pilha_total = bot["bet"] + bot["chips"]
    pode_aumentar = not bot.get("agiu_desde_aumento_completo")
    maior_pilha_outro = max(
        (p["bet"] + p["chips"] for p in room["players"]
         if p is not bot and not p["folded"] and p["cards"]),
        default=pilha_total)
    # pilha efetiva: não adianta aumentar além do que os outros têm
    teto = min(pilha_total, max(minimo, maior_pilha_outro))
    efetiva = min(pilha_total, maior_pilha_outro)
    preflop = not room["community"]
    chen = _chen(bot["cards"]) if preflop else 0.0

    def apostar(fracao_pote):
        """Aposta/aumento dimensionado pelo pote (valor ou blefe).
        Se o tamanho compromete a pilha efetiva, vai all-in de uma
        vez em vez de deixar troco atrás."""
        alvo = room["current_bet"] + max(
            room["min_raise"], int((pote + to_call) * fracao_pote))
        alvo = min(teto, max(minimo, alvo))
        if alvo <= room["current_bet"]:
            return False
        if alvo >= efetiva * 0.72 and efetiva > room["current_bet"]:
            alvo = teto
        return apply_action(room, bot, "raise", alvo) is None

    def aumentar_para(alvo):
        alvo = min(teto, max(minimo, int(alvo)))
        if alvo <= room["current_bet"]:
            return False
        return apply_action(room, bot, "raise", alvo) is None

    # ---------------------------------------------------------- pré-flop
    if preflop:
        aposta_bb = room["current_bet"] / BIG_BLIND
        limpers = sum(1 for p in room["players"]
                      if p is not bot and not p["folded"] and p["cards"]
                      and p["bet"] == BIG_BLIND)
        # faixas: premium QQ+/AK, forte JJ-99/AQ/AJs/KQs,
        # média pares baixos/ broadway, especulativa suited/conector
        premium = chen >= 11
        forte = chen >= 8.5
        media = chen >= 6.5
        especulativa = chen >= 5
        if to_call <= 0:
            # BB sem aumento: isola limper com mão boa, senão check
            if (forte or (media and posicao > 0.4)) and pode_aumentar:
                if aumentar_para(BIG_BLIND * (3 + limpers)):
                    return
            apply_action(room, bot, "check")
            return
        if aposta_bb <= 1.01:
            # ninguém aumentou: abre por posição, isola limper
            abre = premium or forte \
                or (media and posicao >= 0.45) \
                or (especulativa and posicao >= 0.8 and adversarios <= 3)
            if abre and pode_aumentar \
                    and random.random() < 0.92:
                tamanho = BIG_BLIND * random.uniform(2.5, 3.2) \
                    + limpers * BIG_BLIND
                if aumentar_para(tamanho):
                    return
            # limp só barato, em posição e com mão que joga pós-flop;
            # mão fraca desiste até do limp (nada de pagar p/ ver flop)
            if (media or (especulativa and posicao >= 0.55)) \
                    and to_call <= BIG_BLIND:
                apply_action(room, bot, "call")
            elif to_call < BIG_BLIND and especulativa:
                apply_action(room, bot, "call")   # SB completando barato
            else:
                apply_action(room, bot, "fold")
            return
        # enfrentando aumento pré-flop
        pot_odds = to_call / max(1, pote + to_call)
        if to_call >= bot["chips"] or aposta_bb >= 12:
            # all-in / aumento gigante: só premium paga; forte só com
            # preço excelente (pote já grande) — mão média nunca
            ja_pagaram = sum(1 for p in room["players"]
                             if p is not bot and not p["folded"]
                             and p["bet"] >= room["current_bet"])
            # já pagaram o all-in: range dos outros aperta junto
            pagar = premium or (ja_pagaram == 0 and chen >= 10
                                and pot_odds < 0.38) \
                or (ja_pagaram == 0 and forte and pot_odds < 0.32)
            apply_action(room, bot, "allin" if pagar and to_call >= bot["chips"]
                         else "call" if pagar else "fold")
            return
        if premium and pode_aumentar:
            # 3-bet/4-bet forte; contra pilha curta efetiva, shova
            if efetiva <= room["current_bet"] * 4:
                apply_action(room, bot, "allin")
                return
            if aumentar_para(room["current_bet"] * random.uniform(2.8, 3.4)):
                return
        if forte and pode_aumentar and aposta_bb <= 4 \
                and random.random() < 0.55 * perfil["agressao"]:
            if aumentar_para(room["current_bet"] * random.uniform(2.6, 3.2)):
                return
        # pagar aumento: forte sempre até ~6BB; média só aumento
        # pequeno em posição; especulativa só barata e multiway
        if forte and aposta_bb <= 7:
            apply_action(room, bot, "call")
        elif media and aposta_bb <= 3.2 and (posicao >= 0.45
                                             or bot["bet"] >= BIG_BLIND):
            apply_action(room, bot, "call")   # defesa de blind incluída
        elif especulativa and aposta_bb <= 2.2 and posicao >= 0.7 \
                and adversarios >= 3:
            apply_action(room, bot, "call")
        else:
            apply_action(room, bot, "fold")
        return

    # ---------------------------------------------------------- pós-flop
    equidade = bot_strength(room, bot)
    categoria = _score7(bot["cards"] + room["community"])[0]
    draw = _tem_draw(room, bot)
    if to_call <= 0:
        # valor: limiar cai heads-up/em posição, sobe multiway.
        # Mão forte aposta quase sempre (disfarçar é raro).
        limiar_valor = 0.50 + 0.035 * (adversarios - 1) \
            - 0.06 * posicao - perfil["solto"]
        if equidade > limiar_valor and pode_aumentar \
                and random.random() < 0.88 * perfil["agressao"]:
            fracao = random.uniform(0.55, 0.8) if equidade < 0.8 \
                else random.uniform(0.7, 1.05)
            if apostar(fracao):
                return
        elif pode_aumentar and draw and equidade > 0.30 \
                and adversarios <= 3 \
                and random.random() < 0.5 * perfil["agressao"]:
            if apostar(random.uniform(0.55, 0.8)):   # semi-blefe
                return
        elif pode_aumentar and adversarios == 1 and posicao > 0.5 \
                and categoria == 0 and equidade < 0.35 \
                and random.random() < perfil["blefe"]:
            if apostar(random.uniform(0.6, 0.8)):    # blefe controlado
                return
        apply_action(room, bot, "check")
        return

    # enfrentando aposta: equidade contra o range do agressor
    pot_odds = to_call / max(1, pote + to_call)
    razao = to_call / max(1, pote)
    intensidade = 0.7 if razao < 0.4 else 1.1 if razao < 0.75 \
        else 1.5 if razao < 1.2 else 1.9
    if len(room["community"]) == 5:
        intensidade += 0.3       # aposta no river é range mais forte
    equidade_range = bot_strength(room, bot, forca_range=intensidade)
    # margem: ruas futuras ajudam um pouco; river/multiway exigem mais
    margem = {3: -0.02, 4: 0.0, 5: 0.035}.get(len(room["community"]), 0.0)
    margem += 0.015 * (adversarios - 1) - 0.02 * posicao - perfil["solto"]
    necessario = pot_odds + margem

    if to_call >= bot["chips"]:
        # all-in p/ igualar: só com equidade contra range acima do
        # preço + margem de segurança — mão média desiste
        pagar = equidade_range > pot_odds + 0.07 + 0.02 * (adversarios - 1)
        apply_action(room, bot, "allin" if pagar else "fold")
        return

    # mão forte: aumenta por valor/proteção quase sempre
    if pode_aumentar and (equidade_range > 0.66
                          or (categoria >= 2 and equidade > 0.62)) \
            and random.random() < 0.82 * perfil["agressao"]:
        if apostar(random.uniform(0.65, 1.0)):
            return
    # draw forte: semi-blefe em vez de só pagar (nunca multiway grande)
    if pode_aumentar and draw and equidade > 0.32 and adversarios <= 2 \
            and razao < 0.9 \
            and random.random() < 0.38 * perfil["agressao"]:
        if apostar(random.uniform(0.8, 1.1)):
            return
    if equidade_range >= necessario:
        apply_action(room, bot, "call")
    elif equidade_range >= necessario - 0.03 and adversarios == 1 \
            and len(room["community"]) < 5 \
            and random.random() < 0.25:
        apply_action(room, bot, "call")   # defesa rara, sem calling station
    else:
        apply_action(room, bot, "fold")

def process_bot(room):
    processar_pausa_rua(room)
    processar_abertura(room)
    if room.get("abrindo") or room["street"] in ("aguardando", "showdown"):
        room["bot_due"] = 0
        return
    if 0 <= room["turn"] < len(room["players"]) and room["players"][room["turn"]]["is_bot"]:
        if time.time() >= room["bot_due"]:
            bot_act(room)
            schedule_bot(room)


# ---------------------------------------------------------------- serialização
def public_state(room, viewer_id, viewer_usuario=None):
    """Estado da mesa para quem olha.

    Com viewer_usuario (caminho das rotas, conta logada), só vê as
    próprias cartas quem é dono do lugar: player_id alheio vira
    espectador sem cartas, sem is_host e sem host_id. Sem
    viewer_usuario é uso interno/teste do motor, sem conta.
    """
    process_bot(room)
    viewer = find_player(room, viewer_id)
    if viewer_usuario is not None:
        viewer = jogador_da_conta(room, viewer_id, viewer_usuario)
    showdown_now = room["street"] == "showdown"
    abrindo_now = bool(room.get("abrindo"))
    players = []
    for i, p in enumerate(room["players"]):
        mine = viewer is not None and p is viewer
        # all-in abrindo: cartas de quem disputa ficam viradas,
        # como no poker real, enquanto flop/turn/river abrem
        reveal = mine or (abrindo_now and not p["folded"] and bool(p["cards"])) \
            or (showdown_now and p["id"] in room.get("revelados", []))
        players.append({
            "id": p["id"], "name": p["name"], "is_bot": p["is_bot"],
            "chips": p["chips"], "bet": p["bet"], "total_bet": p["total_bet"],
            "resultado_mao": p.get("resultado_mao", 0),
            "investido_mao": p.get("investido_mao", 0),
            "rake_mao": p.get("rake_mao", 0) if showdown_now else 0,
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
    me = viewer
    is_host = bool(me) and me["id"] == room["host_id"]
    my_turn = bool(me) and not abrindo_now \
        and room["players"].index(me) == room["turn"] \
        and room["street"] not in ("aguardando", "showdown")
    return {
        "code": room["code"], "numero": room.get("numero", 1),
        "nome_mesa": room.get("nome", f"Mesa {room.get('numero', 1)}"),
        "humanos": len(humanos(room)),
        "com_casa": bool(room.get("com_casa", True)),
        "rake_percentual": 0 if room.get("com_casa", True) else RAKE_PERCENTUAL,
        "rake_mao": room.get("rake_mao", 0) if showdown_now else 0,
        "baralho": room.get("baralho") if room.get("baralho") in ("atual", "cardmeister", "webisso") else None,
        "vagas": max(0, MAX_PLAYERS - len(room["players"])),
        # host_id só para o próprio anfitrião: id de outro jogador
        # não é credencial p/ iniciar/trocar o modo da mesa dele
        "host_id": room["host_id"] if is_host else "",
        "players": players,
        "community": room["community"], "pot": pot(room), "street": room["street"],
        "abrindo": abrindo_now,
        "pausa_rua": bool(room.get("pausa_rua_ate")),
        "current_bet": room["current_bet"], "min_raise_to": (
            room["current_bet"] + room["min_raise"] if room["current_bet"] else BIG_BLIND),
        "pode_aumentar": bool(me) and not me.get("agiu_desde_aumento_completo"),
        "big_blind": BIG_BLIND, "small_blind": SMALL_BLIND, "hand_no": room["hand_no"],
        "message": room["message"], "winners": room["winners"],
        "resultado_detalhe": (room.get("resultado_detalhe")
                              if showdown_now else None),
        "log": room["log"],
        "ordem_showdown": room.get("ordem_showdown", []),
        "continuar_pendente": [
            p["name"] for p in room["players"]
            if p["id"] in room.get("continuar_pendente", [])],
        "eu_preciso_aceitar": bool(
            me and me["id"] in room.get("continuar_pendente", [])),
        "queimadas": room.get("queimadas", 0),
        "eventos": room.get("eventos", []),
        "my_turn": my_turn,
        "to_call": max(0, room["current_bet"] - me["bet"]) if me else 0,
        "my_chips": me["chips"] if me else 0,
        "my_bet": me["bet"] if me else 0,
        "my_total_bet": me["total_bet"] if me else 0,
        "my_resultado_mao": me.get("resultado_mao", 0) if me else 0,
        "my_investido_mao": me.get("investido_mao", 0) if me else 0,
        "is_host": is_host,
        "chat": room.get("chat", [])[-30:],
        "history": room.get("history", []),
        "turn_seconds": TURN_SECONDS,
        "turn_left": (max(0, round(TURN_SECONDS - (time.time() - room.get("turn_since", 0))))
                      if room["turn"] >= 0 and room["street"] not in ("aguardando", "showdown")
                      else TURN_SECONDS),
    }


def get_room(code):
    return ROOMS.get((code or "").upper().strip())



