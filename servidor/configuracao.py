# -*- coding: utf-8 -*-
"""
configuracao.py — Todas as constantes do Poker num lugar só.

Se um parente quiser mudar aposta mínima, pacotes de saldo ou os
avatares prontos, é aqui que mexe. O jogo é com SALDO em reais
brasileiros (R$), um saldo só: aposta, pote, pilha e compra são
todos em R$, sem ficha e sem conversão. Por dentro o saldo é
guardado em centavos (inteiro) para não ter erro de arredondamento.
Simulação: sem dinheiro real, Pix, cartão ou prêmio.
"""

# ------------------------------------------------------------------ jogo
SMALL_BLIND = 50           # R$ 0,50 (centavos)
BIG_BLIND = 100            # R$ 1,00 = aposta mínima (centavos)
MIN_RAISE = 100            # aumento mínimo R$ 1,00 (centavos)
SALDO_INICIAL_CENTAVOS = 1000  # começa com R$ 10,00 de saldo
START_CHIPS = SALDO_INICIAL_CENTAVOS
# Adversário da casa NÃO tem pilha fixa: começa com o MESMO saldo
# do jogador anfitrião da mesa (ordem 31/12/2026), igual pra todos.
CARTEIRA_INICIAL_CENTAVOS = SALDO_INICIAL_CENTAVOS
MAX_PLAYERS = 6            # lugares na mesa (pessoas + robôs)
TURN_SECONDS = 30          # relógio visual de cada vez
SESSION_DAYS = 90          # quantos dias o login fica lembrado no aparelho
BONUS_DIA_PERCENTUAL = 2   # bônus diário: 2% do saldo (sem saldo, sem bônus)
ABASTECER_MINIMO_CENTAVOS = 1000  # abastecer carteira: mínimo R$ 10,00
ABASTECER_MAXIMO_CENTAVOS = 10000000  # teto de sanidade: R$ 100.000,00

# Jogadores que completam a mesa quando falta gente da família.
# Nome de jogador de verdade, nada de "Robô X": a cada mesa eles entram
# sorteados desta lista, cada um com um avatarzinho aleatório dos 60.
BOT_NAMES = [
    "Zé do All-In", "Maria do Pote", "Tio Beto", "Ana Flush", "Carlos Blefe",
    "Lúcia Royal", "Rafa River", "Bia do Pote", "Diego Curinga",
    "Fernanda Ás", "Gustavo Trinca", "Helena Dama", "Igor Rei de Copas",
    "Juliana Quadra", "Kaique Call", "Larissa Raise", "Marcos Full House",
    "Natália Straight", "Otávio Pote Alto", "Paula Showdown",
    "Renato Chip Leader", "Sabrina Blefe Fino", "Thiago Turn",
    "Vanessa Valete", "Wesley Mão Boa", "Yasmin Cartas Altas",
    "André Sem Medo", "Bruna Paga Pra Ver", "Caio Senta e Joga",
    "Débora Olho no Flop", "Eduardo All-In", "Flávia Mesa Final",
    "Gabriel Rei do Blefe", "Ingrid Dama de Espadas", "João Pote Cheio",
    "Kelly All-In", "Leandro Carta Alta", "Mônica Dois Pares",
    "Nando River Mágico", "Patrícia Boa de Mesa",
]

# Chat sem mensagens prontas/modelo: a família escreve a própria mensagem.

# ------------------------------------------------------------------ saldo
# Compra UMA só: comprar SALDO direto. Escolhe o pacote, preenche os
# dados, pagamento simulado aprovado e o saldo cai na conta para
# jogar. Não existe ficha, crédito separado nem conversão.
PACOTES_SALDO = [
    {"id": "saldo-3", "nome": "Saldo R$ 3,00", "cor_nome": "R$ 3,00",
     "preco_centavos": 300, "fichas": 300,
     "serve": "Depósito rapidinho",
     "cor": "#178a4c", "borda": "#ffffff", "texto": "#ffffff"},
    {"id": "saldo-10", "nome": "Saldo R$ 10,00", "cor_nome": "R$ 10,00",
     "preco_centavos": 1000, "fichas": 1000,
     "serve": "Para começar a jogar",
     "cor": "#178a4c", "borda": "#ffffff", "texto": "#ffffff"},
    {"id": "saldo-20", "nome": "Saldo R$ 20,00", "cor_nome": "R$ 20,00",
     "preco_centavos": 2000, "fichas": 2000,
     "serve": "Uma sessão tranquila",
     "cor": "#1d6fd1", "borda": "#ffffff", "texto": "#ffffff"},
    {"id": "saldo-30", "nome": "Saldo R$ 30,00", "cor_nome": "R$ 30,00",
     "preco_centavos": 3000, "fichas": 3000,
     "serve": "Um valor no meio do caminho",
     "cor": "#178a4c", "borda": "#ffffff", "texto": "#ffffff"},
    {"id": "saldo-50", "nome": "Saldo R$ 50,00", "cor_nome": "R$ 50,00",
     "preco_centavos": 5000, "fichas": 5000,
     "serve": "Para jogar sem parar toda hora",
     "cor": "#c0392b", "borda": "#ffffff", "texto": "#ffffff"},
    {"id": "saldo-100", "nome": "Saldo R$ 100,00", "cor_nome": "R$ 100,00",
     "preco_centavos": 10000, "fichas": 10000,
     "serve": "Potes maiores",
     "cor": "#171717", "borda": "#f2c14e", "texto": "#ffffff"},
]
COMPRA_MINIMA_CENTAVOS = 50        # depósito/valor digitado: mínimo R$ 0,50
COMPRA_MAXIMA_CENTAVOS = 10000000  # teto de sanidade: R$ 100.000,00
FICHAS_LOJA = PACOTES_SALDO
FICHA_POR_ID = {f["id"]: f for f in PACOTES_SALDO}


def valores_deposito():
    """Valores (centavos) dos botões de depósito/compra da Carteira.

    O admin pode alterar no painel; fica salvo na configuração do
    banco (configuracao_poker.valores_deposito_centavos), sem mexer
    nas credenciais MP/Cloudinary/Bitly que moram no mesmo documento.
    Sem nada salvo (ou valor inválido), valem os padrões acima."""
    padrao = [f["preco_centavos"] for f in PACOTES_SALDO]
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
        valores = doc.get("valores_deposito_centavos")
    except Exception:
        return padrao
    if not isinstance(valores, list) or len(valores) != len(padrao):
        return padrao
    limpos = []
    for v in valores:
        if isinstance(v, bool) or not isinstance(v, int) \
                or v < COMPRA_MINIMA_CENTAVOS or v > COMPRA_MAXIMA_CENTAVOS:
            return padrao
        limpos.append(v)
    return limpos


def salvar_valores_deposito(valores):
    """Salva os valores dos botões (centavos), preservando o resto
    da configuração (credenciais cifradas ficam intactas)."""
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    doc["valores_deposito_centavos"] = list(valores)
    db.salvar_configuracao(doc)
    return valores_deposito()


BARALHOS = ("atual", "cardmeister", "webisso")


def baralho():
    """Baralho escolhido no admin: "atual" (desenho próprio),
    "cardmeister" (SVG do CardMeister, Unlicense) ou "webisso"
    (SVG do Webisso playing-cards, MIT). Padrão: atual."""
    try:
        from . import banco
        doc = banco.get_banco().buscar_configuracao() or {}
    except Exception:
        return "atual"
    escolhido = doc.get("baralho")
    return escolhido if escolhido in BARALHOS else "atual"


def salvar_baralho(escolhido):
    if escolhido not in BARALHOS:
        raise ValueError("baralho inválido")
    from . import banco
    db = banco.get_banco()
    doc = dict(db.buscar_configuracao() or {})
    doc["baralho"] = escolhido
    db.salvar_configuracao(doc)
    return baralho()


def pacotes_saldo():
    """Pacotes com os valores atuais (admin pode ter alterado)."""
    pacotes = []
    for base, valor in zip(PACOTES_SALDO, valores_deposito()):
        reais = f"R$ {valor // 100},{valor % 100:02d}"
        pacotes.append({**base, "nome": f"Saldo {reais}",
                        "cor_nome": reais, "preco_centavos": valor,
                        "fichas": valor})
    return pacotes

# ------------------------------------------------------------------ avatares
# Avatares prontos para quem não quer mandar foto: os 60 personagens sem
# fundo em static/img/avatares/ (avatar-01.png ... avatar-60.png).
AVATARES = [
    {"id": f"avatar-{i:02d}", "nome": f"Avatar {i}",
     "img": f"/static/img/avatares/avatar-{i:02d}.png"}
    for i in range(1, 61)
]
AVATAR_PADRAO = "avatar-01"


def avatar_valido(avatar_id):
    """Confere se o id de avatar escolhido existe; senão devolve o padrão."""
    ids = {a["id"] for a in AVATARES}
    return avatar_id if avatar_id in ids else AVATAR_PADRAO
