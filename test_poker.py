# -*- coding: utf-8 -*-
"""
test_poker.py — Testes do Poker reorganizado (demonstração).

Cobre: telas separadas, bloqueio sem login, registro com foto e com
avatar pronto começando com R$ 10,00 de saldo, compra de saldo
direta, sair/entrar recuperando saldo, senha errada,
pacotes de saldo (sem cosméticos), mão completa com 2º jogador,
destaque SUA VEZ, música liga/desliga, PWA e camada MongoDB com mock.

Rode:  python test_poker.py     (não precisa de MongoDB de verdade)
"""
import io
import pathlib
import json
import os
import tempfile

# Modo demonstração: arquivo temporário, sem MONGO_URI.
os.environ.pop("MONGO_URI", None)
# Render tem segredo p/ cifrar (senha admin/MONGO_URI): idem aqui.
os.environ.setdefault("POKER_SENHA_ADMIN", "senha-teste-local-admin")
os.environ["POKER_DATA_FILE"] = os.path.join(tempfile.mkdtemp(), "contas.json")

from servidor import admin as admin_mod
from servidor import (banco, carteira, configuracao, contas, criar_app, jogo,
                      salas_salvas)

app = criar_app()
jogo.PAUSA_RUA_SEGUNDOS = 0  # testes sequenciais sem esperar a pausa visual
ok = 0


def check(nome, condicao):
    global ok
    assert condicao, f"FALHOU: {nome}"
    ok += 1
    print(f"OK {ok:02d} - {nome}")


def foto_png_teste():
    """Gera uma foto PNG pequena de verdade para testar o upload."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (30, 120, 60)).save(buf, "PNG")
    buf.seek(0)
    return buf


# ---------------------------------------------------------- sem login: barrado
anon = app.test_client()
DADOS_COMPRA = {"nome": "Teste Silva", "cpf": "529.982.247-25", "telefone": "(16) 99999-8888"}
for rota in ("/lobby", "/mesas", "/mesa/ABC123", "/carteira", "/loja", "/saque", "/perfil",
             "/ranking", "/regras", "/configuracoes"):
    resp = anon.get(rota)
    check(f"deslogado é mandado ao login em {rota}",
          resp.status_code == 302 and "/login" in resp.headers["Location"])
for rota in ("/api/estado?code=ABC123", "/api/mesas", "/api/carteira", "/api/loja/catalogo",
             "/api/ranking", "/api/conta/eu"):
    check(f"API sem login retorna 401 em {rota}", anon.get(rota).status_code == 401)
check("criar sala sem login retorna 401",
      anon.post("/api/criar-sala", json={}).status_code == 401)
check("comprar saldo sem login retorna 401",
      anon.post("/api/loja/comprar", json={**DADOS_COMPRA, "itens": {"saldo-10": 1}}).status_code == 401)
for rota in ("/", "/login", "/registro"):
    check(f"tela pública abre deslogado: {rota}", anon.get(rota).status_code == 200)
check("não existe botão de visitante",
      "visitante" not in anon.get("/login").get_data(as_text=True).lower()
      .replace("não existe entrada como visitante", ""))

# ---------------------------------------------------------- registro c/ foto
william = app.test_client()
resp = william.post("/api/conta/registrar", data={
    "nome": "William", "usuario": "william@familia.com", "senha": "segredo123",
    "avatar": "ficha-dourada",
    "foto": (foto_png_teste(), "minha-foto.png"),
}, content_type="multipart/form-data")
conta_w = resp.get_json()["conta"]
check("registrar com foto de perfil", resp.status_code == 201
      and conta_w["perfil"]["foto"].startswith("data:image/jpeg;base64,"))
check("foto foi reduzida (arquivo leve)", len(conta_w["perfil"]["foto"]) < 60_000)
check("começa com R$ 10,00 de saldo, um saldo só",
      conta_w["perfil"]["saldo"] == 1000
      and conta_w["carteira"]["saldo_carteira_centavos"] == 1000
      and conta_w["carteira"]["saldo_carteira_formatado"] == "R$ 10,00")
check("conta duplicada recusada", william.post("/api/conta/registrar", json={
    "nome": "Outro", "usuario": "william@familia.com",
    "senha": "segredo123"}).status_code == 409)
check("foto inválida recusada", app.test_client().post(
    "/api/conta/registrar", data={
        "nome": "Teste", "usuario": "teste@familia.com", "senha": "segredo123",
        "foto": (io.BytesIO(b"isto nao e foto"), "foto.png"),
    }, content_type="multipart/form-data").status_code == 400)

# ---------------------------------------------------------- registro c/ avatar
prima = app.test_client()
resp = prima.post("/api/conta/registrar", json={
    "nome": "Prima nos EUA", "usuario": "prima@familia.com",
    "senha": "segredo456", "avatar": "avatar-07"})
conta_p = resp.get_json()["conta"]
check("registrar com avatar pronto (sem foto)", resp.status_code == 201
      and conta_p["perfil"]["avatar"] == "avatar-07"
      and conta_p["perfil"]["foto"] == "")

# ---------------------------------------------------------- telas separadas
for rota in ("/lobby", "/mesas", "/carteira", "/perfil", "/ranking",
             "/regras", "/configuracoes"):
    check(f"tela separada abre logado: {rota}",
          william.get(rota).status_code == 200)
html_abertura = william.get("/").get_data(as_text=True)
check("abertura logado aponta para o lobby",
      'data-destino="/lobby"' in html_abertura)
check("loading só tem logo e barra, sem monte de coisas",
      'class="abertura-logo"' in html_abertura
      and 'id="abertura-progresso"' in html_abertura
      and "abertura-luzes" not in html_abertura
      and "abertura-cartas" not in html_abertura
      and "btn-pular-abertura" not in html_abertura
      and "Preparando a mesa" not in html_abertura
      and "Texas Hold'em em tempo real • só diversão" not in html_abertura)
check("foto aparece no lobby (window.CONTA)",
      "data:image/jpeg" in william.get("/lobby").get_data(as_text=True))

# ---------------------------------------------------------- pacotes de saldo
catalogo = william.get("/api/loja/catalogo").get_json()
tabela = [(f["id"], f["preco_centavos"], f["fichas"])
          for f in catalogo["fichas"]]
check("catálogo é pacote de saldo em R$ (paga X, recebe X)",
      tabela == [("saldo-3", 300, 300), ("saldo-10", 1000, 1000),
                 ("saldo-20", 2000, 2000), ("saldo-30", 3000, 3000),
                 ("saldo-50", 5000, 5000), ("saldo-100", 10000, 10000)]
      and catalogo["carteira"]["saldo_carteira_centavos"] == 1000)
html_loja = william.get("/carteira").get_data(as_text=True)  # compra é seção da Carteira
html_loja_min = html_loja.lower()
check("seção de compra da carteira sem cosméticos", "cosmét" not in html_loja_min
      and "moldura" not in html_loja_min and "verso de carta" not in html_loja_min)
check("compra limpa, sem aviso repetido e com carteira",
      "simulação" not in html_loja_min and "fictíci" not in html_loja_min and "carteira" in html_loja_min
      and "Comprar saldo" in html_loja and "R$ 10,00" in html_loja)
check("compra 6 botões compactos R$3/10/20/30/50/100 + valor digitado",
      "Carregando pacotes" not in html_loja
      and all(f'data-comprar-valor="{c}"' in html_loja for c in
              ("saldo-3", "saldo-10", "saldo-20", "saldo-30", "saldo-50", "saldo-100"))
      and 'id="valor-livre"' in html_loja and "mínimo R$ 0,50" in html_loja
      and "saldo-250" not in html_loja and "saldo-500" not in html_loja
      and "ficha-card" not in html_loja
      and "Deposite para jogar" in html_loja and "Abastecer" not in html_loja
      and "ficha" not in __import__("re").sub(r"<[^>]+>"," ",__import__("re").sub(r"<script.*?</script>","",html_loja_min,flags=__import__("re").S)))
js_loja = anon.get("/static/js/loja.js").get_data(as_text=True)
check("loja não recarrega sozinha (só polling do Pix MP, sem catálogo)",
      js_loja.count("setInterval") == 1 and "mpPolling = setTimeout(consultar, 4000)" in js_loja
      and "marcarPagamentoAprovadoVisto" in js_loja and "pararPollingMP" in js_loja
      and "mpExpiracaoTimer = setInterval" in js_loja
      and "/api/loja/catalogo" not in js_loja
      and "location.reload" not in js_loja
      and "chave_idempotencia" in js_loja)
# compra de saldo: botão de R$ 100,00 direto, sem saldo antes
resp_caro = william.post("/api/loja/comprar", json={**DADOS_COMPRA, "itens": {"saldo-100": 1}})
eu_caro = william.get("/api/conta/eu").get_json()["conta"]
check("compra de saldo R$ 100: pagamento simulado e saldo cai",
      resp_caro.status_code == 200
      and eu_caro["perfil"]["saldo"] == 11000
      and eu_caro["carteira"]["saldo_carteira_centavos"] == 11000)
 # compra mista: 2x R$10 + 1x R$20
compra = william.post("/api/loja/comprar", json={**DADOS_COMPRA, 
    "itens": {"saldo-10": 2, "saldo-20": 1},
    "chave_idempotencia": "teste-compra-william"}).get_json()
check("compra mista de saldo credita R$ 40,00",
      compra["saldo"] == 15000 and compra["preco_centavos"] == 4000
      and compra["carteira"]["saldo_carteira_centavos"] == 15000
      and [i["id"] for i in compra["itens"]] == ["saldo-10", "saldo-20"])
hist_compra = compra["carteira"]["historico"][0]
check("histórico detalha a compra de saldo",
      hist_compra["tipo"] == "compra_saldo"
      and [(i["id"], i["quantidade"]) for i in hist_compra["itens"]]
      == [("saldo-10", 2), ("saldo-20", 1)]
      and "Compra de saldo" in hist_compra["descricao"])
compra_repetida = william.post("/api/loja/comprar", json={**DADOS_COMPRA, 
    "itens": {"saldo-10": 2, "saldo-20": 1},
    "chave_idempotencia": "teste-compra-william"}).get_json()
check("clique duplo não credita saldo duas vezes",
      compra_repetida["repetida"] and compra_repetida["saldo"] == 15000
      and compra_repetida["carteira"]["saldo_carteira_centavos"] == 15000)
# mais um pacote de R$ 50,00
compra2 = william.post("/api/loja/comprar", json={**DADOS_COMPRA, 
    "itens": {"saldo-50": 1}}).get_json()
check("segunda compra soma saldo",
      compra2["saldo"] == 20000
      and compra2["carteira"]["saldo_carteira_centavos"] == 20000)
# prima compra saldo também
compra_prima = prima.post("/api/loja/comprar",
                          json={**DADOS_COMPRA, "itens": {"saldo-100": 1}}).get_json()
check("segunda jogadora compra R$ 100,00 de saldo",
      compra_prima["saldo"] == 11000
      and compra_prima["carteira"]["saldo_carteira_centavos"] == 11000)
check("pacote inexistente recusado sem mexer no saldo",
      william.post("/api/loja/comprar",
                   json={**DADOS_COMPRA, "itens": {"dourada": 1}}).status_code == 400)
check("compra vazia recusada",
      william.post("/api/loja/comprar", json={**DADOS_COMPRA, "itens": {}}).status_code == 400)
check("rota antiga de cosmético não existe",
      william.post("/api/loja/item", json={"item": "verso-azul"}).status_code == 404)

# ---------------------------------------------------------- sair / entrar
check("sair da conta", william.post("/api/conta/sair", json={}).status_code == 200)
check("depois de sair, lobby volta a barrar",
      william.get("/lobby").status_code == 302)
check("senha errada recusada", william.post("/api/conta/entrar", json={
    "usuario": "william@familia.com", "senha": "errada123"}).status_code == 401)
resp = william.post("/api/conta/entrar", json={
    "usuario": "william@familia.com", "senha": "segredo123"})
conta_w = resp.get_json()["conta"]
check("entrar de novo recupera saldo e foto",
      resp.status_code == 200 and conta_w["perfil"]["saldo"] == 20000
      and conta_w["carteira"]["saldo_carteira_centavos"] == 20000
      and conta_w["perfil"]["foto"].startswith("data:image/"))
arquivo = open(os.environ["POKER_DATA_FILE"], encoding="utf-8").read()
check("senha não fica em texto puro", "segredo123" not in arquivo
      and "senha_hash" in arquivo)

# ---------------------------------------------------------- mesa / tempo real
sala = william.post("/api/criar-sala", json={}).get_json()
code, host = sala["code"], sala["player_id"]
check("sala criada com código de 6", len(code) == 6)
check("tela da mesa abre logado", william.get(f"/mesa/{code}").status_code == 200)
check("link antigo /sala redireciona para /mesa",
      william.get(f"/sala/{code}").status_code == 302)
entrada = prima.post("/api/entrar", json={"code": code}).get_json()
guest = entrada["player_id"]
check("segundo jogador entrou na mesma mesa", guest != host)
eu_na_mesa = next(p for p in entrada["state"]["players"] if p["name"] == "William")
check("foto do anfitrião aparece na mesa", eu_na_mesa["foto"].startswith("data:image/"))
check("avatar pronto da prima aparece na mesa",
      next(p for p in entrada["state"]["players"] if p["mine"])["avatar"] == "avatar-07")

estado = william.post("/api/iniciar",
                      json={"code": code, "player_id": host}).get_json()
check("robôs completaram a mesa até 6", len(estado["players"]) == 6)
check("aposta mínima/big blind = R$ 1,00",
      estado["big_blind"] == 100 and estado["current_bet"] == 100)
check("pote inicial = blinds R$ 1,50", estado["pot"] == 150)
meu = next(p for p in estado["players"] if p["mine"])
outro = next(p for p in estado["players"] if not p["mine"])
check("minhas cartas visíveis, as dos outros escondidas",
      "back" not in meu["cards"] and outro["cards"] == ["back", "back"])
check("convidado não inicia a mão", prima.post(
    "/api/iniciar", json={"code": code, "player_id": guest}).status_code in (403, 409))

# mão completa: humanos igualam/passam, robôs jogam, até o showdown
room = jogo.ROOMS[code]
clientes = {host: william, guest: prima}
for _ in range(300):
    if room["street"] in ("aguardando", "showdown"):
        break
    if room.get("abrindo"):
        room["abrindo_em"] = 0
        jogo.processar_abertura(room)
        continue
    atual = room["players"][room["turn"]]
    if atual["is_bot"]:
        room["bot_due"] = 0
        jogo.process_bot(room)
        continue
    cliente = clientes[atual["id"]]
    if room["current_bet"] > atual["bet"]:
        # aumento abaixo do mínimo tem de ser recusado pela API
        minimo = room["current_bet"] + room["min_raise"]
        # abaixo do mínimo só é recusado se não for all-in curto
        if minimo - 50 - atual["bet"] < atual["chips"]:
            recusado = cliente.post("/api/acao", json={
                "code": code, "player_id": atual["id"],
                "action": "raise", "amount": minimo - 50})
            check("aumento abaixo do mínimo recusado",
                  recusado.status_code == 400
                  and "mínim" in recusado.get_json()["error"])
        acao = "call"
    else:
        acao = "check"
    resp = cliente.post("/api/acao", json={
        "code": code, "player_id": atual["id"], "action": acao})
    assert resp.status_code == 200, resp.get_json()
check("mão completa chegou ao showdown", room["street"] == "showdown")
check("5 cartas comunitárias abertas", len(room["community"]) == 5)
check("vencedor com nome da mão em português",
      bool(room["winners"]) and all(w["hand"] for w in room["winners"]))
e_host = william.get(f"/api/estado?code={code}&player_id={host}").get_json()
e_guest = prima.get(f"/api/estado?code={code}&player_id={guest}").get_json()
check("mesma mesa em tempo real para os dois",
      e_host["community"] == e_guest["community"] and e_host["pot"] == e_guest["pot"])
saldo_depois = william.get("/api/conta/eu").get_json()["conta"]["perfil"]
check("saldo/estatísticas salvos na conta após a mão",
      saldo_depois["stats"]["maos"] == 1 and saldo_depois["saldo"] >= 0)

# chat e mesas abertas
chat = prima.post("/api/chat", json={
    "code": code, "player_id": guest,
    "text": "Mensagem escrita pela prima"}).get_json()
check("chat funciona só com mensagem escrita",
      any(m["text"] == "Mensagem escrita pela prima" for m in chat["chat"])
      and "quick_chat" not in chat)
mesas = william.get("/api/mesas").get_json()["mesas"]
check("mesas abertas listam a sala", any(m["code"] == code for m in mesas))
ranking = william.get("/api/ranking").get_json()["ranking"]
check("ranking lista as contas", len(ranking) == 2
      and ranking[0]["saldo"] >= ranking[1]["saldo"])

# ---------------------------------------------------------- avaliação de mãos
check("straight flush reconhecido",
      jogo.best_hand(["As", "Ks", "Qs", "Js", "Ts", "2d", "3c"])[1] == "Straight Flush")
check("sequência com ás baixo",
      jogo.best_hand(["5s", "4d", "3c", "2h", "As", "Kd", "Qc"])[1] == "Sequência")

# ---------------------------------------------------------- regras reais
# Auditoria Texas Hold'em: cada regra com caso dirigido, sem robôs
# completando a mesa (fill_bots desligado só nestes testes).
_fill_original = jogo.fill_bots
jogo.fill_bots = lambda room: None


def nova_mesa(pilhas, dealer=-1):
    """Mesa de teste com jogadores humanos e pilhas controladas."""
    room, host = jogo.make_room("Teste", pilhas[0])
    room["players"] = [jogo.make_player(f"J{i}", chips=c)
                       for i, c in enumerate(pilhas)]
    room["host_id"] = room["players"][0]["id"]
    room["dealer"] = dealer
    return room


check("baralho tem 52 cartas sem repetição",
      len(jogo.new_deck()) == 52 and len(set(jogo.new_deck())) == 52)
check("kicker decide par igual",
      jogo.best_hand(["As", "Ad", "Kc", "7h", "4s", "2d", "3c"])[0]
      > jogo.best_hand(["Ah", "Ac", "Qc", "7h", "4s", "2d", "3c"])[0])
check("sequência 6 alta ganha da roda (ás baixo)",
      jogo.best_hand(["6s", "5d", "4c", "3h", "2s", "Kd", "Qc"])[0]
      > jogo.best_hand(["5s", "4d", "3c", "2h", "As", "Kd", "Qc"])[0])
check("flush desempata carta a carta",
      jogo.best_hand(["As", "9s", "7s", "4s", "2s", "Kd", "Qc"])[0]
      > jogo.best_hand(["Ks", "Qs", "7s", "4s", "2s", "Ad", "Qc"])[0])

# heads-up: dealer é small blind, fala primeiro; big blind tem opção
room = nova_mesa([1000, 1000])
check("heads-up começa sem erro", jogo.start_hand(room) is None)
check("heads-up: dealer=small blind R$ 0,50, outro big blind R$ 1,00",
      room["dealer"] == 0 and room["players"][0]["bet"] == 50
      and room["players"][1]["bet"] == 100 and room["turn"] == 0)
jogo.apply_action(room, room["players"][0], "call")
check("heads-up: big blind tem a opção (vez dele)", room["turn"] == 1)
jogo.apply_action(room, room["players"][1], "check")
check("flop abre com queima de carta e big blind fala primeiro",
      room["street"] == "flop" and len(room["community"]) == 3
      and room["queimadas"] == 1 and room["turn"] == 1)
todas = room["community"] + [c for p in room["players"] for c in p["cards"]]
check("nenhuma carta repetida entre mãos e mesa", len(todas) == len(set(todas)))

# all-in igualado pré-flop: flop/turn/river abrem EM ETAPAS na tela
# de todos, nunca as 5 de uma vez só depois de perder (31/12/2026)
room = nova_mesa([3000, 3000])
jogo.start_hand(room)
jogo.apply_action(room, room["players"][room["turn"]], "allin")
jogo.apply_action(room, room["players"][room["turn"]], "call")
check("all-in igualado abre só o flop primeiro, sem showdown direto",
      room["street"] == "flop" and len(room["community"]) == 3
      and room.get("abrindo") and room["turn"] == -1
      and not room["winners"])
_estado_abrindo = jogo.public_state(room, room["players"][0]["id"])
check("abrindo: cartas de quem disputa viradas p/ todos, flag no estado",
      _estado_abrindo["abrindo"]
      and "back" not in _estado_abrindo["players"][1]["cards"]
      and len(_estado_abrindo["community"]) == 3)
check("ninguém age enquanto as cartas abrem",
      jogo.apply_action(room, room["players"][0], "check") is not None)
room["abrindo_em"] = 0
jogo.processar_abertura(room)
check("depois da pausa abre o turn (4 cartas)",
      room["street"] == "turn" and len(room["community"]) == 4)
room["abrindo_em"] = 0
jogo.processar_abertura(room)
check("depois da pausa abre o river (5 cartas, ainda sem pagar)",
      room["street"] == "river" and len(room["community"]) == 5
      and not room["winners"])
room["abrindo_em"] = 0
jogo.processar_abertura(room)
check("só depois do river visível vem o showdown e o pagamento",
      room["street"] == "showdown" and bool(room["winners"])
      and sum(p["chips"] for p in room["players"]) == 6000)

# saldo abaixo do big blind: mão nem inicia (print 31/12/2026 —
# R$ 0,50 zerava no small blind e travava sem desistir)
room = nova_mesa([50, 1000])
erro_curto = jogo.start_hand(room)
check("R$ 0,50 não inicia a mão: saldo insuficiente",
      erro_curto is not None and "Saldo insuficiente" in erro_curto
      and room["street"] == "aguardando"
      and all(not p["cards"] and p["bet"] == 0 for p in room["players"]))
room = nova_mesa([100, 1000])
check("exatamente o big blind joga (small blind + igualar all-in)",
      jogo.start_hand(room) is None and room["turn"] == 0
      and jogo.apply_action(room, room["players"][0], "call") is None
      and room["players"][0]["chips"] == 0)
# desistir sempre funciona, mesmo all-in com pilha zerada;
# all-in de R$ 0,00 nunca (estado travado do print, sala restaurada)
room["players"][0].update(chips=0, bet=50, total_bet=50)
room["turn"] = 0
room["current_bet"] = 100
check("all-in de R$ 0,00 recusado",
      jogo.apply_action(room, room["players"][0], "allin") is not None)
check("desistir funciona com a pilha zerada (all-in)",
      jogo.apply_action(room, room["players"][0], "fold") is None
      and room["street"] == "showdown")

# 4 jogadores: posições, UTG, opção do big blind, primeiro pós-flop
room = nova_mesa([1000] * 4)
jogo.start_hand(room)
check("posições: dealer 0, SB 1, BB 2, UTG 3 fala primeiro",
      room["dealer"] == 0 and room["players"][1]["bet"] == 50
      and room["players"][2]["bet"] == 100 and room["turn"] == 3)
jogo.apply_action(room, room["players"][3], "call")
jogo.apply_action(room, room["players"][0], "call")
jogo.apply_action(room, room["players"][1], "call")
check("big blind tem opção quando ninguém aumentou", room["turn"] == 2)
jogo.apply_action(room, room["players"][2], "check")
check("pós-flop fala primeiro quem está à esquerda do dealer",
      room["street"] == "flop" and room["turn"] == 1)

# aumento mínimo = tamanho do último aumento completo
room = nova_mesa([1000] * 4)
jogo.start_hand(room)
jogo.apply_action(room, room["players"][3], "raise", 300)  # aumento de R$ 2,00
check("aumento abaixo do último completo recusado",
      jogo.apply_action(room, room["players"][0], "raise", 400) is not None
      and room["turn"] == 0)
check("aumento igual ao último completo aceito",
      jogo.apply_action(room, room["players"][0], "raise", 500) is None)

# all-in incompleto não reabre para quem já agiu
room = nova_mesa([10000, 400, 10000, 10000])
jogo.start_hand(room)                       # SB=J1 (R$ 4,00), BB=J2, UTG=J3
jogo.apply_action(room, room["players"][3], "raise", 300)  # aumento completo R$ 2,00
jogo.apply_action(room, room["players"][0], "call")
jogo.apply_action(room, room["players"][1], "allin")       # total R$ 4,00: +R$ 1,00 incompleto
jogo.apply_action(room, room["players"][2], "call")        # BB ainda não tinha agido
check("vez volta para quem aumentou antes do all-in incompleto",
      room["turn"] == 3)
check("all-in incompleto não reabre: aumentar recusado",
      jogo.apply_action(room, room["players"][3], "raise", 1000) is not None)
check("all-in incompleto não reabre: all-in como aumento recusado",
      jogo.apply_action(room, room["players"][3], "allin") is not None)
check("mas igualar a diferença é permitido",
      jogo.apply_action(room, room["players"][3], "call") is None)

# vários all-ins incompletos somando um aumento completo reabrem
room = nova_mesa([2100, 10000, 10000, 10000, 1600])
jogo.start_hand(room)                       # SB=J1, BB=J2, UTG=J3, depois J4, J0
jogo.apply_action(room, room["players"][3], "raise", 1100)  # aumento completo R$ 10,00
jogo.apply_action(room, room["players"][4], "allin")       # R$ 16,00: +R$ 5,00 incompleto
jogo.apply_action(room, room["players"][0], "allin")       # R$ 21,00: +R$ 5,00, soma R$ 10,00
jogo.apply_action(room, room["players"][1], "fold")
jogo.apply_action(room, room["players"][2], "fold")
check("incompletos somando aumento completo reabrem a aposta",
      room["turn"] == 3
      and jogo.apply_action(room, room["players"][3], "raise", 3100) is None)

# pote lateral: curto all-in só ganha a parte que cobriu
room = nova_mesa([1000, 1000, 1000])
room["players"][0].update(cards=["As", "Ad"], folded=False, total_bet=100, chips=0)
room["players"][1].update(cards=["Ks", "Kd"], folded=False, total_bet=300, chips=700)
room["players"][2].update(cards=["Qs", "Qd"], folded=False, total_bet=300, chips=700)
room["community"] = ["2c", "7h", "9d", "Jc", "3s"]
room["dealer"] = 0
antes = sum(p["chips"] + p["total_bet"] for p in room["players"])
jogo.showdown(room)
check("pote lateral: curto ganha o principal, outro ganha o lateral",
      room["players"][0]["won"] == 300 and room["players"][1]["won"] == 400
      and sum(p["chips"] for p in room["players"]) == antes)
check("all-in no showdown mostra todas as mãos",
      len(room["revelados"]) == 3)

# saldo curto não iguala acima do que tem: comprou R$ 3,00, perdeu
# R$ 1,00 antes e restam R$ 2,00 diante de aposta de R$ 5,00 —
# "igualar" vira all-in de R$ 2,00, saldo nunca fica negativo e ele
# só concorre à parte do pote que cobriu (pote lateral).
room = nova_mesa([300, 1000, 1000])
for p in room["players"]:
    p.update(cards=["2s", "3d"], folded=False, sitting_out=False,
             participou=True)
room["street"] = "flop"
room["community"] = ["2c", "7d", "9h"]
room["deck"] = jogo.new_deck()
room["dealer"] = 0
room["players"][0].update(chips=200, bet=0, total_bet=100, acted=False)
room["players"][1].update(chips=500, bet=500, total_bet=500, acted=True)
room["players"][2].update(chips=500, bet=500, total_bet=500, acted=True)
room["current_bet"] = 500
jogo.set_turn(room, 0)
check("curto: igualar R$ 5 com R$ 2 vira all-in de R$ 2, sem negativo",
      jogo.apply_action(room, room["players"][0], "call") is None
      and room["players"][0]["chips"] == 0
      and room["players"][0]["total_bet"] == 300
      and "ALL-IN" in room["players"][0]["last_action"])
room["players"][0]["cards"] = ["As", "Ah"]
room["players"][1]["cards"] = ["2s", "3s"]
room["players"][2]["cards"] = ["4s", "5s"]
room["community"] = ["Ad", "7c", "9h", "Jd", "Qc"]
jogo.showdown(room)
check("curto ganhando só leva a parte que cobriu, lateral vai aos outros",
      room["players"][0]["won"] == 900
      and room["players"][1]["won"] == 200
      and room["players"][2]["won"] == 200
      and all(p["chips"] >= 0 for p in room["players"]))

# pote dividido: centavo ímpar para o vencedor à esquerda do dealer
room = nova_mesa([1000, 1000, 1000])
room["dealer"] = 0
room["players"][0].update(cards=["2s", "3d"], folded=True, total_bet=25, chips=975)
room["players"][1].update(cards=["4s", "5d"], folded=False, total_bet=25, chips=975)
room["players"][2].update(cards=["6s", "7d"], folded=False, total_bet=25, chips=975)
room["community"] = ["Ts", "Jd", "Qc", "Kh", "As"]   # sequência na mesa: empate
jogo.showdown(room)
check("empate divide e centavo ímpar vai à esquerda do dealer",
      room["players"][1]["won"] == 38 and room["players"][2]["won"] == 37)

# resultado explicado: pote lateral não é "dois vencedores iguais"
room = nova_mesa([1000, 1000, 1000])
room["players"][0].update(cards=["As", "Ad"], folded=False, total_bet=100,
                          chips=0, participou=True)
room["players"][1].update(cards=["Ks", "Kd"], folded=False, total_bet=300,
                          chips=700, participou=True)
room["players"][2].update(cards=["Qs", "Qd"], folded=False, total_bet=300,
                          chips=700, participou=True)
room["community"] = ["2c", "7h", "9d", "Jc", "3s"]
room["dealer"] = 0
jogo.showdown(room)
_det = room["resultado_detalhe"]
check("pote lateral explicado: principal p/ melhor mão, lateral separado",
      _det["tipo"] == "potes_laterais"
      and _det["titulo"] == "Pote principal e pote lateral"
      and _det["potes"][0]["rotulo"] == "Pote principal"
      and _det["potes"][0]["vencedores"][0]["name"] == "J0"
      and _det["potes"][1]["rotulo"] == "Pote lateral"
      and "melhor mão" in _det["explicacao"]
      and "all-in com menos" in _det["explicacao"]
      and _det["community"] == room["community"])
check("showdown: cartas da mesa no estado e detalhe p/ overlay",
      jogo.public_state(room, room["players"][0]["id"])["community"]
      == ["2c", "7h", "9d", "Jc", "3s"]
      and jogo.public_state(room, room["players"][0]["id"])
          ["resultado_detalhe"]["tipo"] == "potes_laterais")

# empate de verdade: título e explicação de pote dividido
room = nova_mesa([1000, 1000, 1000])
room["dealer"] = 0
room["players"][0].update(cards=["2s", "3d"], folded=True, total_bet=25,
                          chips=975, participou=True)
room["players"][1].update(cards=["4s", "5d"], folded=False, total_bet=25,
                          chips=975, participou=True)
room["players"][2].update(cards=["6s", "7d"], folded=False, total_bet=25,
                          chips=975, participou=True)
room["community"] = ["Ts", "Jd", "Qc", "Kh", "As"]
jogo.showdown(room)
check("empate explicado como pote dividido",
      room["resultado_detalhe"]["tipo"] == "empate"
      and room["resultado_detalhe"]["titulo"] == "Empate — pote dividido"
      and "mesma força" in room["resultado_detalhe"]["explicacao"])

# fluxo normal rua a rua: flop/turn/river visíveis DURANTE as
# apostas (não só no fim), conferindo o estado de cada jogador
room = nova_mesa([1000, 1000])
room["com_casa"] = False
check("fluxo normal: mão começa pré-flop sem cartas da mesa",
      jogo.start_hand(room) is None and room["street"] == "preflop"
      and room["community"] == [])
jogo.apply_action(room, room["players"][room["turn"]], "call")
jogo.apply_action(room, room["players"][room["turn"]], "check")
check("fluxo normal: flop com 3 cartas visível p/ os dois apostando",
      room["street"] == "flop" and len(room["community"]) == 3
      and len(jogo.public_state(room, room["players"][0]["id"])
              ["community"]) == 3
      and len(jogo.public_state(room, room["players"][1]["id"])
              ["community"]) == 3)
jogo.apply_action(room, room["players"][room["turn"]], "check")
jogo.apply_action(room, room["players"][room["turn"]], "check")
check("fluxo normal: turn com 4 cartas visível apostando",
      room["street"] == "turn" and len(room["community"]) == 4)
jogo.apply_action(room, room["players"][room["turn"]], "check")
jogo.apply_action(room, room["players"][room["turn"]], "check")
check("fluxo normal: river com 5 cartas visível apostando",
      room["street"] == "river" and len(room["community"]) == 5)
jogo.apply_action(room, room["players"][room["turn"]], "check")
jogo.apply_action(room, room["players"][room["turn"]], "check")
check("fluxo normal: showdown mantém as 5 cartas da mesa",
      room["street"] == "showdown" and len(room["community"]) == 5
      and room["resultado_detalhe"]["community"] == room["community"])
# nova mão com convidado: não começa sem ele aceitar continuar
check("convidado precisa aceitar continuar p/ nova mão",
      room["continuar_pendente"] == [room["players"][1]["id"]]
      and jogo.public_state(room, room["players"][1]["id"])
          ["eu_preciso_aceitar"] is True
      and jogo.public_state(room, room["players"][0]["id"])
          ["continuar_pendente"] == ["J1"])
_erro_continuar = jogo.start_hand(room)
check("nova mão recusada sem aceite do convidado, sem mexer na mesa",
      _erro_continuar is not None and "aceitar continuar" in _erro_continuar
      and room["street"] == "showdown" and len(room["community"]) == 5)
room["continuar_pendente"] = []   # convidado aceitou (endpoint)
check("depois do aceite a próxima mão começa",
      jogo.start_hand(room) is None and room["street"] == "preflop")

# saiu da mesa e voltou pelo código: reentrada NÃO trava a mesa
# (bug 31/12/2026: convidado voltava "esperando o big blind" e a
# mesa só de jogadores recusava a nova mão pra sempre)
_re_host = app.test_client()
_re_guest = app.test_client()
_re_host.post("/api/conta/registrar", json={
    "nome": "Re Host", "usuario": "rehost@familia.com",
    "senha": "segredo123", "avatar": "avatar-01"})
_re_guest.post("/api/conta/registrar", json={
    "nome": "Re Guest", "usuario": "reguest@familia.com",
    "senha": "segredo123", "avatar": "avatar-02"})
_re_sala = _re_host.post("/api/criar-sala",
                         json={"com_casa": False}).get_json()
_re_code, _re_host_id = _re_sala["code"], _re_sala["player_id"]
_re_entra = _re_guest.post("/api/entrar", json={"code": _re_code}).get_json()
_re_guest_id = _re_entra["player_id"]
_re_ini = _re_host.post("/api/iniciar", json={
    "code": _re_code, "player_id": _re_host_id})
check("reentrada: mão inicial começa com os dois",
      _re_ini.status_code == 200
      and _re_ini.get_json()["street"] == "preflop")
_re_room = jogo.ROOMS[_re_code]
_re_room["street"] = "showdown"          # mão acabou
jogo._pedir_continuar(_re_room)
_re_saiu = _re_guest.post("/api/continuar", json={
    "code": _re_code, "player_id": _re_guest_id, "continuar": False})
check("reentrada: convidado sai da mesa pelo botão",
      _re_saiu.status_code == 200 and _re_saiu.get_json()["saiu"] is True
      and len(_re_room["players"]) == 1)
_re_volta = _re_guest.post("/api/entrar", json={"code": _re_code})
_re_volta_json = _re_volta.get_json()
_re_eu = next(p for p in _re_volta_json["state"]["players"] if p["mine"])
check("reentrada: voltou pelo código entre mãos sem esperar blind",
      _re_volta.status_code == 200 and _re_eu["esperando_blind"] is False
      and len(_re_room["players"]) == 2)
_re_ini2 = _re_host.post("/api/iniciar", json={
    "code": _re_code, "player_id": _re_host_id})
check("reentrada: nova mão começa com quem voltou pelo código",
      _re_ini2.status_code == 200
      and _re_ini2.get_json()["street"] == "preflop"
      and all(len(p["cards"]) == 2 for p in _re_room["players"]))
# mesa já travada do jeito antigo (esperando blind entre mãos)
# também destrava no iniciar, sem precisar sair/entrar de novo
room = nova_mesa([1000, 1000])
room["com_casa"] = False
room["hand_no"] = 3
room["street"] = "showdown"
room["players"][1]["esperando_blind"] = True
check("reentrada: mesa travada esperando blind destrava no iniciar",
      jogo.start_hand(room) is None and room["street"] == "preflop"
      and all(p["participou"] for p in room["players"])
      and room["players"][1]["esperando_blind"] is False)

# showdown sem all-in: último agressor mostra, perdedor pode esconder
room = nova_mesa([1000, 1000, 1000])
room["dealer"] = 2
room["ultimo_agressor"] = 0
room["players"][0].update(cards=["As", "Ad"], folded=False, total_bet=50, chips=950)
room["players"][1].update(cards=["Ks", "Kd"], folded=False, total_bet=50, chips=950)
room["players"][2].update(cards=["Qs", "Qd"], folded=False, total_bet=50, chips=950)
room["community"] = ["2c", "7h", "9d", "Jc", "3s"]
jogo.showdown(room)
estado = jogo.public_state(room, room["players"][1]["id"])
check("último agressor mostra primeiro e perdedor esconde a mão",
      room["ordem_showdown"] == ["J0"]
      and estado["players"][0]["cards"] == ["As", "Ad"]
      and estado["players"][2]["cards"] == ["back", "back"])

# vencedor por desistência não mostra as cartas
room = nova_mesa([1000, 1000])
jogo.start_hand(room)
jogo.apply_action(room, room["players"][0], "fold")
estado = jogo.public_state(room, room["players"][0]["id"])
check("vencedor por desistência não mostra as cartas",
      room["street"] == "showdown"
      and estado["players"][1]["cards"] == ["back", "back"])

# quem entra em mesa começada espera o big blind
room = nova_mesa([1000] * 4)
room["players"][3]["esperando_blind"] = True
entrou_no_blind = False
for _ in range(8):
    room["street"] = "showdown"
    for p in room["players"]:
        p["chips"] = 1000
    jogo.start_hand(room)
    if room["players"][3]["participou"]:
        entrou_no_blind = room["players"][3]["last_action"].startswith("Big blind")
        break
    assert room["players"][3]["cards"] == [], "esperando blind não recebe cartas"
check("quem entra espera e só joga postando o big blind", entrou_no_blind)

# sem saldo fica de fora; saldo comprado entra entre mãos
room = nova_mesa([1000, 0, 1000, 1000])
jogo.start_hand(room)
check("sem saldo fica de fora, sem saldo grátis no meio",
      room["players"][1]["cards"] == [] and room["players"][1]["chips"] == 0)
room["street"] = "showdown"
room["players"][1]["recompra_pendente"] = 5000
jogo.start_hand(room)
check("saldo comprado entra na mesa na mão seguinte",
      room["players"][1]["participou"]
      and room["players"][1]["chips"] + room["players"][1]["bet"] == 5000)

# robô decide só com as cartas dele (mudar as dos outros não muda a força)
room = nova_mesa([1000, 1000])
room["players"][0]["cards"] = ["As", "Kd"]
room["players"][1]["cards"] = ["2s", "3d"]
forca1 = jogo.bot_strength(room, room["players"][0])
room["players"][1]["cards"] = ["Ah", "Ac"]
check("robô não vê carta dos outros",
      jogo.bot_strength(room, room["players"][0]) == forca1)

# robôs mais difíceis: equidade de verdade, fold ruim, valor com mão forte
room = nova_mesa([10000, 10000, 10000])
for p in room["players"]:
    p["is_bot"] = True
    p["folded"] = False
    p["cards"] = ["back", "back"]
room["players"][0]["cards"] = ["As", "Ah"]
forca_aa = jogo.bot_strength(room, room["players"][0])
room["players"][0]["cards"] = ["7s", "2d"]
check("equidade: AA bem acima de 72o pré-flop",
      forca_aa > 0.55
      and jogo.bot_strength(room, room["players"][0]) < 0.25)
# 72o enfrentando aposta grande no flop seco: desiste (pot odds)
room["street"] = "flop"
room["community"] = ["As", "Kd", "Qc"]
room["current_bet"] = 2000
room["min_raise"] = 2000
room["turn"] = 0
room["players"][1]["bet"] = 2000
room["players"][1]["total_bet"] = 2000
jogo.bot_act(room)
check("robô desiste de mão ruim enfrentando aposta grande",
      room["players"][0]["folded"])
# trinca de ases sem aposta: aposta por valor (seed fixa p/ determinismo)
import random as _rnd_robo
room = nova_mesa([10000, 10000, 10000])
for p in room["players"]:
    p["is_bot"] = True
    p["folded"] = False
    p["cards"] = ["back", "back"]
    p["acted"] = True
room["players"][0]["cards"] = ["As", "Ah"]
room["players"][0]["acted"] = False
room["street"] = "flop"
room["community"] = ["Ad", "7c", "2s"]
room["current_bet"] = 0
room["turn"] = 0
_rnd_robo.seed(3)
jogo.bot_act(room)
check("robô aposta por valor com trinca",
      room["players"][0]["bet"] >= jogo.BIG_BLIND)

# robôs difíceis: range pré-flop, fold fraco, all-in só premium
def _mesa_robo(cartas, aposta, pilha=50000):
    room = nova_mesa([pilha, pilha, pilha])
    for p in room["players"]:
        p["is_bot"] = True
        p["folded"] = False
        p["cards"] = ["back", "back"]
    room["players"][0]["cards"] = cartas
    room["street"] = "preflop"
    room["community"] = []
    room["current_bet"] = aposta
    room["min_raise"] = max(jogo.BIG_BLIND, aposta - jogo.BIG_BLIND)
    room["turn"] = 0
    room["dealer"] = 2
    return room

room = _mesa_robo(["7s", "2d"], 300)
jogo.bot_act(room)
check("robô desiste de 72o contra aumento pré-flop",
      room["players"][0]["folded"])
room = _mesa_robo(["8s", "7s"], 3000)
jogo.bot_act(room)
check("robô não paga all-in grande com especulativa",
      room["players"][0]["folded"])
room = _mesa_robo(["As", "Ah"], 3000)
jogo.bot_act(room)
check("robô paga all-in grande com AA",
      not room["players"][0]["folded"]
      and room["players"][0]["bet"] >= 3000)
room = _mesa_robo(["Ks", "Kd"], 100)
_rnd_robo.seed(5)
jogo.bot_act(room)
check("robô abre/aumenta com KK em vez de só igualar",
      room["players"][0]["bet"] > 200)
check("equidade contra range forte cai (sem ver cartas)",
      jogo.bot_strength(_mesa_robo(["9s", "9h"], 0),
                        _mesa_robo(["9s", "9h"], 0)["players"][0],
                        forca_range=1.5)
      < jogo.bot_strength(_mesa_robo(["9s", "9h"], 0),
                          _mesa_robo(["9s", "9h"], 0)["players"][0]))

# conservação de saldo numa mão inteira com ações variadas
import random as _random
_random.seed(7)
room = nova_mesa([5000, 3000, 8000, 2000])
total_inicial = sum(p["chips"] for p in room["players"])
jogo.start_hand(room)
for _ in range(500):
    if room["street"] in ("aguardando", "showdown"):
        break
    if room.get("abrindo"):
        room["abrindo_em"] = 0
        jogo.processar_abertura(room)
        continue
    atual = room["players"][room["turn"]]
    faltam = room["current_bet"] - atual["bet"]
    escolha = _random.choice(["call", "raise", "fold", "allin"])
    if faltam <= 0 and escolha == "call":
        escolha = "check"
    if escolha == "raise":
        alvo = room["current_bet"] + room["min_raise"]
        if atual.get("agiu_desde_aumento_completo") or \
                alvo - atual["bet"] > atual["chips"]:
            escolha = "call" if faltam > 0 else "check"
        else:
            jogo.apply_action(room, atual, "raise", alvo)
            continue
    jogo.apply_action(room, atual, escolha)
check("saldo conservado: nada cria nem some numa mão inteira",
      room["street"] == "showdown"
      and sum(p["chips"] for p in room["players"]) == total_inicial)

jogo.fill_bots = _fill_original


# ---------------------------------------------------------- saque de saldo
# Sacar = retirar saldo via Pix. Sacou, saiu: total diminui.
sacador = app.test_client()
resp = sacador.post("/api/conta/registrar", json={
    "nome": "Sacador", "usuario": "saque@familia.com", "senha": "segredo123"})
check("conta do saque nasce com R$ 10,00 de saldo",
      resp.status_code == 201
      and resp.get_json()["conta"]["perfil"]["saldo"] == 1000
      and resp.get_json()["conta"]["carteira"]["saldo_carteira_centavos"] == 1000)
# zera o saldo para testar o bloqueio sem saldo
_conta_saque = banco.get_banco().buscar_conta("saque@familia.com")
_conta_saque["perfil"]["saldo"] = 0
_conta_saque["perfil"]["guardado"] = 0
banco.get_banco().salvar_conta(_conta_saque)
carteira.sincronizar(_conta_saque)
sala_sem_fichas = sacador.post("/api/criar-sala", json={}).get_json()
check("sem saldo bloqueia, comprar saldo sempre disponível",
      sala_sem_fichas["state"]["minhas_fichas"]["bloqueado_sem_fichas"] is True
      and sala_sem_fichas["state"]["minhas_fichas"][
          "carteira_suficiente_para_comprar"] is True
      and sala_sem_fichas["state"]["chat"] == [])
resp_sem = sacador.post("/api/iniciar", json={
    "code": sala_sem_fichas["code"], "player_id": sala_sem_fichas["player_id"]})
check("tentar jogar sem saldo orienta comprar saldo",
      resp_sem.status_code == 409
      and "compre saldo" in resp_sem.get_json()["error"].lower())
compra_saque = sacador.post("/api/loja/comprar", json={**DADOS_COMPRA, 
    "itens": {"saldo-10": 1}, "code": sala_sem_fichas["code"],
    "player_id": sala_sem_fichas["player_id"]}).get_json()
check("comprar R$ 10,00 na mesa sem saldo credita na mesa",
      compra_saque["saldo"] == 1000
      and compra_saque["carteira"]["saldo_carteira_centavos"] == 1000)
estado_desbloqueado = sacador.get(
    f"/api/estado?code={sala_sem_fichas['code']}"
    f"&player_id={sala_sem_fichas['player_id']}").get_json()
check("depois de comprar, bloqueio sem saldo some sozinho",
      estado_desbloqueado["minhas_fichas"]["bloqueado_sem_fichas"] is False
      and estado_desbloqueado["minhas_fichas"]["pilha"] == 1000)
# saldo zerado na mesa: bloqueia sem prometer saldo grátis
jogo.ROOMS[sala_sem_fichas["code"]]["players"][0]["chips"] = 0
estado_sem_saldo = sacador.get(
    f"/api/estado?code={sala_sem_fichas['code']}"
    f"&player_id={sala_sem_fichas['player_id']}").get_json()
check("sem saldo: bloqueado, comprar saldo sempre disponível",
      estado_sem_saldo["minhas_fichas"]["bloqueado_sem_fichas"] is True
      and estado_sem_saldo["minhas_fichas"][
          "carteira_suficiente_para_comprar"] is True)
jogo.ROOMS[sala_sem_fichas["code"]]["players"][0]["chips"] = 1000
check("saque sem login retorna 401",
      anon.post("/api/saque", json={"valor": 1000}).status_code == 401
      and anon.get("/api/saque/estado").status_code == 401)
sala_saque = sala_sem_fichas
code_saque, host_saque = sala_saque["code"], sala_saque["player_id"]
check("saque Pix na Carteira, sem saque interno da mesa",
      sacador.get("/saque").status_code == 302
      and sacador.get("/saque").headers["Location"].endswith("/carteira#saque")
      and "Sacar via Pix" in sacador.get("/carteira").get_data(as_text=True)
      and 'id="saque-chave-pix"' in sacador.get("/carteira").get_data(as_text=True)
      and "Sacar saldo da mesa" not in sacador.get("/carteira").get_data(as_text=True)
      and "Levar o saldo sacado" not in sacador.get("/carteira").get_data(as_text=True))
est = sacador.get(f"/api/saque/estado?code={code_saque}").get_json()
check("estado do saque Pix: saldo R$ 10,00 disponível, sem chave salva",
      est["total"] == 1000 and est["disponivel_saque"] == 1000
      and est["pode_sacar"] and not est["chave_pix"]["salva"])
check("sacar sem chave Pix é recusado sem baixar saldo",
      sacador.post("/api/saque", json={"code": code_saque,
                                       "valor": 400}).status_code == 400
      and sacador.get(f"/api/saque/estado?code={code_saque}"
                      ).get_json()["total"] == 1000)
check("IP 127.0.0.1 não é chave Pix e é recusado sem baixar saldo",
      sacador.post("/api/saque", json={"code": code_saque, "valor": 400,
                                       "chave_pix": "127.0.0.1"}
                   ).status_code == 400
      and sacador.get(f"/api/saque/estado?code={code_saque}"
                      ).get_json()["total"] == 1000)
_html_saque = sacador.get("/carteira").get_data(as_text=True)
check("saque sem caixas de saldo duplicadas, campo chave vazio",
      "Disponível para saque" not in _html_saque
      and 'id="saque-total"' not in _html_saque
      and 'id="saque-disponivel"' not in _html_saque
      and 'placeholder="Digite sua chave Pix' in _html_saque
      and 'value=""' in _html_saque and "readonly" in _html_saque)
check("chave Pix inválida é recusada sem baixar saldo",
      sacador.post("/api/saque", json={"code": code_saque, "valor": 400,
                                       "chave_pix": "nao-e-chave"}
                   ).status_code == 400
      and sacador.get(f"/api/saque/estado?code={code_saque}"
                      ).get_json()["total"] == 1000)
resp = sacador.post("/api/saque", json={
    "code": code_saque, "valor": 400, "chave_pix": "529.982.247-25"})
est = resp.get_json()
check("sacar R$ 4,00 via Pix: sacou, saiu — saldo R$ 10,00 vira R$ 6,00",
      resp.status_code == 200 and est["total"] == 600
      and est["disponivel_saque"] == 600 and est["na_mesa"] == 600
      and est["conta"]["perfil"]["saldo"] == 600
      and est["carteira"]["saldo_carteira_centavos"] == 600
      and "Você sacou R$ 4,00" in est["mensagem"]
      and "Seu saldo agora é R$ 6,00" in est["mensagem"])
check("chave Pix cadastrada só mascarada e editável",
      est["chave_pix"]["salva"]
      and est["chave_pix"]["chave_pix_mascarada"] == "***.***.***-25"
      and est["chave_pix"]["chave_pix_tipo"] == "cpf"
      and "529.982.247-25" in str(est))
import re as _re_saque
_id_saque_1 = est["historico"][0].get("id", "") if est["historico"] else ""
check("histórico do saque Pix com ID, saída, chave mascarada e saldo depois",
      len(est["historico"]) == 1
      and bool(_re_saque.fullmatch(r"SQ-[0-9A-F]{8}", _id_saque_1))
      and est["saque"]["id"] == _id_saque_1
      and est["historico"][0]["tipo"] == "saque_pix"
      and est["historico"][0]["valor"] == 400
      and est["historico"][0]["saldo_depois"] == 600
      and est["historico"][0]["chave_pix_mascarada"] == "***.***.***-25"
      and est["historico"][0]["quando"] > 0
      and any(i["tipo"] == "saque_pix"
              and i["valor_carteira_centavos"] == -400
              and i["saldo_carteira_centavos_depois"] == 600
              and i.get("saque_id") == _id_saque_1
              for i in est["carteira"]["historico"]))
check("sacar mais do que o saldo é recusado",
      sacador.post("/api/saque", json={"code": code_saque,
                                       "valor": 999999,
                                       "chave_pix": "***.***.***-25"}
                   ).status_code == 400)
check("valor inválido é recusado",
      sacador.post("/api/saque", json={"code": code_saque,
                                       "valor": "abc",
                                       "chave_pix": "***.***.***-25"}
                   ).status_code == 400)
# segunda vez reaproveita a chave mascarada salva; trocar = chave nova
est = sacador.post("/api/saque", json={
    "code": code_saque, "valor": 100,
    "chave_pix": "***.***.***-25"}).get_json()
check("segundo saque com chave salva mascarada baixa de novo (R$ 5,00)",
      est["total"] == 500 and len(est["historico"]) == 2
      and est["historico"][0]["id"] != _id_saque_1
      and bool(_re_saque.fullmatch(r"SQ-[0-9A-F]{8}",
                                   est["historico"][0]["id"])))
est = sacador.post("/api/saque", json={
    "code": code_saque, "valor": 100,
    "chave_pix": "jogador@exemplo.com"}).get_json()
check("trocar chave Pix: nova fica cadastrada mascarada, saldo R$ 4,00",
      est["total"] == 400
      and est["chave_pix"]["chave_pix_mascarada"] == "j***@exemplo.com"
      and est["chave_pix"]["chave_pix_tipo"] == "email")
est = sacador.post("/api/saque", json={"code": code_saque,
                                       "tudo": True}).get_json()
check("sacar tudo via Pix: saldo zera de verdade",
      est["total"] == 0 and est["disponivel_saque"] == 0
      and est["na_mesa"] == 0 and not est["pode_sacar"]
      and est["conta"]["perfil"]["saldo"] == 0)
# recompõe saldo p/ testar bloqueio no meio da mão
sacador.post("/api/loja/comprar", json={**DADOS_COMPRA,
                                        "itens": {"saldo-10": 1},
                                        "code": code_saque,
                                        "player_id": host_saque})
sacador.post("/api/iniciar", json={"code": code_saque,
                                   "player_id": host_saque})
resp = sacador.post("/api/saque", json={"code": code_saque, "valor": 100})
check("saque Pix no meio da mão é bloqueado",
      resp.status_code == 409 and "entre uma mão" in resp.get_json()["error"])
est = sacador.get(f"/api/saque/estado?code={code_saque}").get_json()
check("estado no meio da mão avisa que não pode sacar",
      not est["pode_sacar"] and est["disponivel_saque"] == 0
      and "Mão em andamento" in est["motivo"])

# ---------------------------------------------------------- saldo ao vivo
fichas_cli = app.test_client()
fichas_cli.post("/api/conta/registrar", json={
    "nome": "Fichas", "usuario": "fichas@familia.com", "senha": "segredo123"})
fichas_cli.post("/api/loja/comprar", json={**DADOS_COMPRA, "itens": {"saldo-10": 1}})
sala_f = fichas_cli.post("/api/criar-sala", json={}).get_json()
code_f, host_f = sala_f["code"], sala_f["player_id"]
estado_f = fichas_cli.post("/api/iniciar", json={
    "code": code_f, "player_id": host_f}).get_json()
mf = estado_f["minhas_fichas"]
check("saldo topo vivo: disponível sem apostado (blind já desce)",
      mf["total"] == 2000
      and mf["total"] == mf["guardado_na_conta"] + mf["pilha"]
      + mf["apostado_na_mao"] + mf["recompra_pendente"]
      and mf["disponivel"] == mf["guardado_na_conta"] + mf["pilha"]
      + mf["recompra_pendente"]
      and estado_f["saldo_topo"] == mf["disponivel"]
      == mf["total"] - mf["apostado_na_mao"])
check("criar outra sala no meio da mão é bloqueado (não duplica saldo)",
      fichas_cli.post("/api/criar-sala", json={}).status_code == 409)
room_f = jogo.ROOMS[code_f]
apostou_e_mexeu = False
for _ in range(300):
    if room_f["street"] in ("aguardando", "showdown"):
        break
    room_f["bot_due"] = 0
    if room_f.get("abrindo"):
        room_f["abrindo_em"] = 0
    estado_f = fichas_cli.get(
        f"/api/estado?code={code_f}&player_id={host_f}").get_json()
    if estado_f["street"] == "showdown":
        break
    if estado_f["my_turn"]:
        antes_f = estado_f["minhas_fichas"]
        topo_antes_f = estado_f["saldo_topo"]
        acao_f = "call" if estado_f["to_call"] > 0 else "check"
        estado_f = fichas_cli.post("/api/acao", json={
            "code": code_f, "player_id": host_f, "action": acao_f}).get_json()
        depois_f = estado_f["minhas_fichas"]
        if acao_f == "call":
            # Acumula (OR): o último call pode fechar a mão e a resposta
            # já vem em showdown (apostado zera, total vira resultado),
            # o que apagava a prova dos calls do meio da mão e fazia
            # esta verificação falhar de forma intermitente.
            apostou_e_mexeu = apostou_e_mexeu or (
                depois_f["pilha"] == antes_f["pilha"] - estado_f["my_total_bet"]
                + antes_f["apostado_na_mao"]
                and depois_f["apostado_na_mao"] > antes_f["apostado_na_mao"]
                and depois_f["total"] == antes_f["total"]
                # topo DESCE o valor apostado na hora (print: R$ 10
                # apostando R$ 2 tem que mostrar R$ 8, não R$ 10)
                and estado_f["saldo_topo"] == depois_f["disponivel"]
                == topo_antes_f - (depois_f["apostado_na_mao"]
                                   - antes_f["apostado_na_mao"])
                and estado_f["saldo_topo"] < topo_antes_f)
check("apostar desce saldo do topo na hora, total do painel confere",
      apostou_e_mexeu)
check("fim da mão: pote pago zera na tela (não fica cheio)",
      estado_f["street"] == "showdown" and estado_f["pot"] == 0)
mf = estado_f["minhas_fichas"]
check("fim da mão: topo = disponível final (ganho sobe, perda desce)",
      mf["resultado_mao"] == mf["ganhou_mao"] - mf["investido_mao"]
      and mf["disponivel"] == 2000 + mf["resultado_mao"]
      and fichas_cli.get("/api/conta/eu").get_json(
      )["conta"]["perfil"]["saldo"] == mf["disponivel"]
      == estado_f["saldo_topo"])
check("histórico registra meu ganho/perda da mão",
      estado_f["history"][0]["resultados"]["Fichas"] == mf["resultado_mao"]
      and any("resultado da mão" in ev["texto"]
              for ev in estado_f["eventos"]))
pilha_antes_compra = mf["pilha"]
_bonus_resp = fichas_cli.post("/api/conta/bonus-dia", json={}).get_json()
_bonus_dia = mf["total"] * 2 // 100   # bônus = 2% do saldo (31/12/2026)
check("bônus do dia é 2% do saldo (sem saldo, sem bônus)",
      _bonus_resp.get("bonus_centavos", 0) == _bonus_dia
      and (_bonus_dia > 0 or "Sem saldo" in _bonus_resp.get("error", "")))
compra_f = fichas_cli.post("/api/loja/comprar", json={**DADOS_COMPRA, 
    "itens": {"saldo-20": 1}, "code": code_f, "player_id": host_f}).get_json()
estado_f = fichas_cli.get(
    f"/api/estado?code={code_f}&player_id={host_f}").get_json()
check("comprar R$ 20,00 entre mãos aumenta saldo na mesa",
      compra_f["saldo"] == mf["total"] + 2000 + _bonus_dia
      # bônus de 2% junta na pilha entre mãos: nada fica fora
      and estado_f["minhas_fichas"]["pilha"] == pilha_antes_compra + 2000 + _bonus_dia
      and estado_f["saldo_topo"] == mf["total"] + 2000 + _bonus_dia)
total_antes_saque_f = mf["total"] + 2000 + _bonus_dia
est_f = fichas_cli.post("/api/saque", json={
    "code": code_f, "valor": 1000,
    "chave_pix": "(16) 99999-8888"}).get_json()
check("sacar R$ 10,00 via Pix: total desce R$ 10,00 de verdade",
      est_f["total"] == total_antes_saque_f - 1000
      and est_f["conta"]["perfil"]["saldo"] == total_antes_saque_f - 1000
      and est_f["chave_pix"]["chave_pix_mascarada"] == "(16) *****-8888")
sala_f2 = fichas_cli.post("/api/criar-sala", json={}).get_json()
check("sala nova entre mãos não duplica nem ressuscita saldo sacado",
      next(p for p in sala_f2["state"]["players"] if p["mine"])["chips"]
      == total_antes_saque_f - 1000
      and code_f not in jogo.ROOMS)

# ---------------------------------------------------------- compra direta
abastece_cli = app.test_client()
abastece_cli.post("/api/conta/registrar", json={
    "nome": "Direta", "usuario": "direta@familia.com", "senha": "segredo123"})
html_direta = abastece_cli.get("/carteira").get_data(as_text=True)
check("carteira sem abastecer, comprar saldo com dados no card",
      "Abastecer carteira" not in html_direta
      and 'id="pag-nome"' in html_direta and 'id="pag-cpf"' in html_direta
      and 'id="pag-telefone"' in html_direta
      and "Finalizar compra" in html_direta and "Forma de pagamento" in html_direta)
resp_cpf = abastece_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "itens": {"saldo-10": 1}, "cpf": "529.982.247-24"})
check("CPF inválido recusado sem creditar",
      resp_cpf.status_code == 400 and resp_cpf.get_json()["campo"] == "cpf"
      and abastece_cli.get("/api/conta/eu").get_json()["conta"]["perfil"]["saldo"] == 1000)
resp_direta = abastece_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "itens": {"saldo-10": 1}, "chave_idempotencia": "direta-1"})
direta = resp_direta.get_json()
check("pagamento simulado aprovado, saldo cai direto",
      resp_direta.status_code == 200 and direta["saldo"] == 2000
      and direta["carteira"]["saldo_carteira_centavos"] == 2000
      and "Pagamento aprovado" in direta["mensagem"] and "simulado" not in direta["mensagem"]
      and "529.982.247-25" in resp_direta.get_data(as_text=True))
rep = abastece_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "itens": {"saldo-10": 1}, "chave_idempotencia": "direta-1"}).get_json()
check("clique duplo compra de saldo não credita duas vezes",
      rep["repetida"] and rep["saldo"] == 2000)
# dados da compra salvos na conta: próxima vem preenchida
dados_salvos = direta["carteira"]["dados_compra"]
check("compra salva nome/telefone e CPF sem máscara p/ próxima",
      dados_salvos == {"nome": "Teste Silva",
                       "cpf": "529.982.247-25",
                       "cpf_mascarado": "529.982.247-25",
                       "telefone": "(16) 99999-8888",
                       "telefone_mascarado": "(16) *****-8888",
                       "salvo": True, "cpf_salvo": True}
      and "cpf_cifrado" not in str(dados_salvos)
      and "52998224725" in open(os.environ["POKER_DATA_FILE"],
                                    encoding="utf-8").read())
html_salvos = abastece_cli.get("/carteira").get_data(as_text=True)
check("tela da próxima compra traz dados salvos p/ preencher",
      "Teste Silva" in html_salvos and "529.982.247-25" in html_salvos and "***.***.***-25" not in html_salvos
      and "(16) 99999-8888" in html_salvos
      and "preencherDadosCompraSalvos" in js_loja)
# segunda compra só com o que veio preenchido (CPF na máscara)
segunda = abastece_cli.post("/api/loja/comprar", json={
    "nome": dados_salvos["nome"], "cpf": dados_salvos["cpf_mascarado"],
    "telefone": dados_salvos["telefone"],
    "itens": {"saldo-3": 1}, "chave_idempotencia": "direta-2"})
check("segunda compra com dados preenchidos credita sem redigitar CPF",
      segunda.status_code == 200 and segunda.get_json()["saldo"] == 2300)
# editável: nome/telefone novos passam a ser os salvos
editada = abastece_cli.post("/api/loja/comprar", json={
    "nome": "Teste Souza", "cpf": "***.***.***-25",
    "telefone": "(16) 98888-7777",
    "itens": {"saldo-3": 1}, "chave_idempotencia": "direta-3"}).get_json()
check("dados editados na compra viram os novos salvos",
      editada["saldo"] == 2600
      and editada["carteira"]["dados_compra"]["nome"] == "Teste Souza"
      and editada["carteira"]["dados_compra"]["telefone"]
      == "(16) 98888-7777"
      and editada["carteira"]["dados_compra"]["cpf"]
      == "529.982.247-25")

# ---------------------------------------------------------- PWA e arquivos
manifest = anon.get("/manifest.json")
manifest_json = manifest.get_json() or {}
check("manifest.json PWA responde com campos de app",
      manifest.status_code == 200
      and "application/manifest+json" in manifest.content_type
      and manifest_json.get("name") == "Poker"
      and manifest_json.get("short_name") == "Poker"
      and manifest_json.get("start_url") == "/"
      and manifest_json.get("scope") == "/"
      and manifest_json.get("display") == "standalone"
      and manifest_json.get("lang") == "pt-BR"
      and manifest_json.get("theme_color") == "#05070d"
      and manifest_json.get("background_color") == "#05070d")
check("manifest.json tem ícones any e maskable 192/512",
      {(i.get("sizes"), i.get("purpose")) for i in manifest_json.get("icons", [])}
      == {("192x192", "any"), ("512x512", "any"),
          ("192x192", "maskable"), ("512x512", "maskable")})
check("manifest.webmanifest antigo continua respondendo igual",
      anon.get("/manifest.webmanifest").get_json() == manifest_json)
sw = anon.get("/sw.js")
check("service worker responde e guarda manifest.json/ícones",
      sw.status_code == 200 and b"poker-v125-iniciar-perto-mesa" in sw.data
      and b"/manifest.json" in sw.data
      and b"icon-maskable-512.png" in sw.data)
_mesa_js = pathlib.Path("static/js/mesa.js").read_text(encoding="utf-8")
_mesa_html = pathlib.Path("telas/mesa.html").read_text(encoding="utf-8")
check("toque nas minhas cartas amplia e volta (classe preservada)",
      "minhasCartasAmpliadas" in _mesa_js and "ampliadas" in _mesa_js
      and "alternarMinhasCartas" in _mesa_js)
check("toque nas cartas viradas do adversário amplia e volta",
      "cartasAdversarioAmpliadasId" in _mesa_js
      and "mini-cartas.viradas" in _mesa_js
      and 'p.cards.some((c) => c !== "back")' in _mesa_js
      and "cartas-adversario-ampliadas" in _mesa_js)
check("overlay mostra cartas da mesa e explicação do resultado",
      "vencedor-comunitarias" in _mesa_js
      and "Cartas da mesa" in _mesa_js
      and "resultado_detalhe" in _mesa_js
      and "vencedor-explicacao" in _mesa_js
      and "card-continuar" in _mesa_html
      and "Continuar para a próxima mão?" in _mesa_html
      and "Sair da mesa" in _mesa_html
      and "/api/continuar" in _mesa_js)
check("vencedor showdown: overlay troféu foto valor, 10s, toque fecha",
      "mostrarVencedorOverlay" in _mesa_js
      and "vencedor-overlay" in _mesa_js and "🏆" in _mesa_js
      and "setTimeout(fecharVencedorOverlay, 10000)" in _mesa_js
      and "vencedorOverlayChave" in _mesa_js)
check("compartilhar vitória: botão só quando eu ganho, imagem foto/valor/mão, Web Share/baixar",
      "vencedor-compartilhar" in _mesa_js and "compartilharVitoria" in _mesa_js
      and "gerarImagemVitoria" in _mesa_js and "navigator.share" in _mesa_js
      and "ganhei" in _mesa_js
      and "stopPropagation" in _mesa_js)
check("card resultado próprio: vencedor ganhou, perdedor perdeu, sem duplicar",
      "Você ganhou!" in _mesa_js and "Você perdeu esta mão" in _mesa_js
      and "resultado-perdeu" in _mesa_js and "meuResultado" in _mesa_js
      and "perdeu-${codigo}" not in _mesa_js)
check("rua abre na hora: polling 450ms só mão ativa + conferência após ação",
      "ativa ? 450 : 5000" in _mesa_js
      and "conferirRuaJa" in _mesa_js)
check("ícones do PWA respondem",
      anon.get("/static/icons/icon-192.png").status_code == 200
      and anon.get("/static/icons/icon-512.png").status_code == 200
      and anon.get("/static/icons/icon-maskable-192.png").status_code == 200
      and anon.get("/static/icons/icon-maskable-512.png").status_code == 200
      and anon.get("/static/icons/apple-touch-icon.png").status_code == 200)
for js in ("comum", "abertura", "login", "registro", "lobby", "mesas",
           "mesa", "carteira", "loja", "perfil", "ranking",
           "configuracoes"):
    check(f"JS da tela {js} responde",
          anon.get(f"/static/js/{js}.js").status_code == 200)
check("CSS base responde", anon.get("/static/css/base.css").status_code == 200)
mp3_mesa = anon.get("/static/audio/poker-game-night.mp3")
check("som ambiente da mesa (MP3 do Ferrari) responde",
      mp3_mesa.status_code == 200
      and "audio" in mp3_mesa.content_type
      and len(mp3_mesa.data) > 1000000)
js_comum_som = anon.get("/static/js/comum.js").get_data(as_text=True)
js_mesa_som = anon.get("/static/js/mesa.js").get_data(as_text=True)
check("ambiente antigo fora; MP3 em loop baixo ao entrar na mesa",
      "tocarNota" not in js_comum_som and "NOTAS" not in js_comum_som
      and "/static/audio/poker-game-night.mp3" in js_comum_som
      and "musicaMesa.loop = true" in js_comum_som
      and "!musicaLigadaSessao || !prefs.som" in js_comum_som
      and "iniciarMusica();" in js_mesa_som)

html_mesa = william.get(f"/mesa/{code}").get_data(as_text=True)
js_mesa = anon.get("/static/js/mesa.js").get_data(as_text=True)
js_comum = anon.get("/static/js/comum.js").get_data(as_text=True)
css = anon.get("/static/css/base.css").get_data(as_text=True)
check("destaque visual SUA VEZ presente", "SUA VEZ" in html_mesa
      and "faixa-sua-vez" in html_mesa and "minha-vez" in js_mesa
      and "assentoMinhaVez" in css)
check("nenhum código de voz falada", "speechSynthesis" not in js_mesa + js_comum)
check("loading logo+barra ao clicar em link/ação, sem travar o toque",
      'id="loading-global"' in html_mesa
      and "loading-global-logo" in html_mesa
      and "mostrarLoadingGlobal" in js_comum
      and "esconderLoadingGlobal" in js_comum
      and "pointer-events:none" in css.replace(" ", "")
      and ".loading-global{" in css
      and '"/api/live"' in js_comum and '"/api/chat"' in js_comum)
check("som ambiente inicia desligado; botão flutuante arrastável na mesa",
      "musica: false" in js_comum and "musicaLigadaSessao = false" in js_comum
      and 'id="btn-som-flutuante"' in html_mesa
      and "poker-som-posicao" in js_comum and "arrastou" in js_comum
      and "suprimirClique" in js_comum and ".som-flutuante" in css)
check("música liga/desliga presente só em Configurações",
      "iniciarMusica" in js_comum and "pararMusica" in js_comum
      and 'id="cfg-musica"' in william.get("/configuracoes").get_data(as_text=True)
      and 'id="btn-musica"' not in william.get("/lobby").get_data(as_text=True))
html_lobby = william.get("/lobby").get_data(as_text=True)
check("botão baixar app com X, prompt PWA e instruções Android/iPhone",
      "Baixar app" in html_lobby and 'id="btn-fechar-instalar"' in html_lobby
      and '<link rel="manifest" href="/manifest.json">' in html_lobby
      and "beforeinstallprompt" in js_comum
      and "convite.prompt()" in js_comum
      and "abrirInstrucoesInstalar" in js_comum
      and "Android (Chrome)" in html_lobby
      and "iPhone (Safari)" in html_lobby
      and "poker-instalar-dispensado" in js_comum
      and "display-mode: standalone" in js_comum
      and 'navigator.serviceWorker.register("/sw.js"' in js_comum)
check("instalar: fechar só na sessão, volta na próxima visita instalável",
      'sessionStorage.setItem(CHAVE_INSTALAR_DISPENSADO, "1")' in js_comum
      and "localStorage.removeItem(CHAVE_INSTALAR_DISPENSADO)" in js_comum
      and 'localStorage.setItem(CHAVE_INSTALAR_DISPENSADO' not in js_comum
      and 'id="btn-instalar"' in html_lobby
      and ".baixar-card .baixar-card-botao{display:inline-flex" in css)
check("carteira: campo outro valor sem R$ do lado",
      '<span aria-hidden="true">R$</span>' not in html_loja
      and ".compra-livre-linha{display:block}" in css)
html_ranking = william.get("/ranking").get_data(as_text=True)
js_ranking = anon.get("/static/js/ranking.js").get_data(as_text=True)
check("nome visível só Poker e ranking com troféus/foto abaixo",
      "<strong>Poker</strong>" in html_lobby
      and "Poker da Família" not in html_lobby + html_ranking
      and "<title>Ranking — Poker</title>" in html_ranking
      and "trofeuSvg" in js_ranking and "podio-trofeu" in js_ranking
      and "podio-foto" in js_ranking and "podio-posicao" in js_ranking
      and ".podio-lugar.ouro" in css and ".podio-lugar.prata" in css
      and ".podio-lugar.bronze" in css)
check("mesa deitada no celular, sem rolar para jogar",
      "Mesa deitada no celular" in css
      and "orientation:portrait" in css and "orientation:landscape" in css
      and "[50, 82], [13, 62], [23, 22], [50, 15], [77, 22], [87, 62]" in js_mesa
      and "POKER DA FAMÍLIA" not in html_mesa
      and ">POKER<" in html_mesa)
check("sem anúncio no topo de nenhuma tela",
      "espaco-anuncio" not in html_lobby
      and "Espaço reservado para anúncio" not in html_lobby
      and ".anuncio" not in css)
html_mesa = william.get(f"/mesa/{code}").get_data(as_text=True)
html_cfg = william.get("/configuracoes").get_data(as_text=True)
check("meta viewport com id p/ alternar celular/computador",
      'id="viewport-meta"' in html_lobby
      and "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" in html_lobby)
check("Versão para Computador em Configurações + voltar flutuante, header fixo e baixar flutuante",
      html_lobby.count("data-modo-tela") == 1
      and html_mesa.count("data-modo-tela") == 1
      and html_cfg.count("data-modo-tela") == 2
      and "btn-voltar-celular-flutuante" in html_lobby
      and "btn-modo-tela-config" in html_cfg
      and "instalar-flutuante" in html_lobby
      and ".topo{position:sticky" in css.replace(" ", "")
      and ".instalar-flutuante{position:fixed" in css.replace(" ", ""))
check("modo computador troca viewport p/ width=1280 e lembra no aparelho",
      'VIEWPORT_COMPUTADOR = "width=1280, user-scalable=yes"' in js_comum
      and 'VIEWPORT_CELULAR = "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover"' in js_comum
      and "poker-modo-tela" in js_comum
      and "Voltar para Versão Celular" in js_comum
      and "alternarModoComputador" in js_comum)
_css_admin = pathlib.Path("static/css/admin.css").read_text(encoding="utf-8")
check("modo computador igual nativo Chrome: overflow livre, pinça/rolagem soltas",
      "html.modo-computador,html.modo-computador body{" in css
      and "overflow:visible;overscroll-behavior:auto;touch-action:auto"
      in css.replace(" ", "")
      and "html.modo-computador body *{touch-action:auto}" in css)
check("admin largura total: sidebar+centro+chat preenchendo, tabela larga",
      "grid-template-columns:220px minmax(0,1fr) 300px" in _css_admin
      and "table-layout:fixed" in _css_admin
      and ".adm-sidebar,.adm-chat{align-self:start}" in _css_admin)
check("compra sem zoom sozinho: toque duplo desligado e campos >=16px",
      "touch-action:manipulation" in css.replace(" ", "")
      and "font-size:max(16px,1rem)" in css.replace(" ", "")
      and "overflow-x:clip" in css.replace(" ", ""))
check("card de confirmação em tamanho de celular e restaura a tela",
      "prepararTelaParaConfirmacao" in js_loja
      and "restaurarTelaDepoisDaConfirmacao" in js_loja
      and "aplicarModoTela(\"celular\")" in js_loja
      and "aplicarModoTela(\"computador\")" in js_loja
      and "maximum-scale=1, user-scalable=no" in js_loja + html_lobby)
check("app standalone sem 100vh nos pais e sem pintura decorativa",
      "min-height:100vh" not in css.replace(" ", "")
      and "@media(display-mode:standalone)" in css.replace(" ", "")
      and "body::before,body::after{display:none!important" in css.replace(" ", "")
      and "no-store" in (sw.headers.get("Cache-Control") or "")
      and "SKIP_WAITING" in sw.get_data(as_text=True))
check("arquivos da correção com versão p/ o celular não usar cache velho",
      "base.css?v=" in html_lobby and "loja.js?v=" in html_loja
      and "poker-v125-iniciar-perto-mesa" in sw.get_data(as_text=True))
# navegação enxuta: compra e saque dentro da carteira, sem abas
menu_topo = html_lobby.split('class="menu-topo"')[1].split("</nav>")[0]
menu_cel = html_lobby.split('class="menu-celular"')[1].split("</nav>")[0]
check("menus sem Loja/Saque: só Início, Mesas, Carteira, Ranking, Perfil",
      'href="/loja"' not in menu_topo + menu_cel
      and 'href="/saque"' not in menu_topo + menu_cel
      and all(rotulo in menu_cel for rotulo in
              ("Início", "Mesas", "Carteira", "Ranking", "Perfil"))
      and menu_cel.count("<a ") == 5)
html_carteira = william.get("/carteira").get_data(as_text=True)
check("carteira sem card saldo duplicado e saque oculto atrás do botão",
      "carteira-abas" not in html_carteira
      and "?aba=" not in html_carteira
      and 'id="carteira-saldo"' not in html_carteira
      and "saldo total em reais" not in html_carteira
      and html_carteira.count('id="saldo-topo"') == 1
      and "Solicitação de saque" in html_carteira
      and 'id="area-saque" class="area-saque oculto"' in html_carteira
      and html_carteira.count('id="comprar"') == 1
      and html_carteira.count('id="saque"') == 1
      and "Histórico da carteira" in html_carteira
      and "Comprar saldo" in html_carteira
      and "Sacar via Pix" in html_carteira
      and "Fora da mesa" not in html_carteira
      and "fora da mesa" not in html_carteira)
check("link antigo cai na seção certa da carteira",
      william.get("/carteira?aba=comprar").headers["Location"].endswith("/carteira#comprar")
      and william.get("/carteira?aba=saque").headers["Location"].endswith("/carteira#saque")
      and william.get("/loja").headers["Location"].endswith("/carteira#comprar")
      and william.get("/saque?sala=ABC123").headers["Location"].endswith("/carteira?sala=ABC123#saque"))
# auditoria de botões repetidos: cada ação num lugar só
html_perfil = william.get("/perfil").get_data(as_text=True)
html_mesas = william.get("/mesas").get_data(as_text=True)
check("sem botão repetido: comprar só dentro da carteira (+ aviso sem saldo)",
      "#comprar" not in html_lobby + html_perfil
      and "#saque" not in html_lobby + html_perfil
      and "Fora da mesa" not in html_mesa
      and html_carteira.count('id="comprar"') == 1
      and html_carteira.count('id="saque"') == 1
      and html_mesa.count("/carteira#comprar") == 1
      and "aviso-sem-fichas" in html_mesa)
check("sem botão repetido: baixar no topo + caminho em Configurações",
      html_lobby.count('id="btn-instalar"') == 1
      and html_lobby.count('id="btn-baixar-app-config"') == 0
      and html_cfg.count('id="btn-baixar-app-config"') == 1
      and 'id="btn-sair-topo"' not in html_lobby
      and html_perfil.count('id="btn-sair-conta"') == 1
      and 'href="/configuracoes"' not in html_lobby and 'href="/regras"' in html_lobby
      and 'id="btn-regras-inicio"' in html_lobby
      and 'href="/configuracoes"' in html_perfil and 'href="/regras"' not in html_perfil)
check("footer alinhado: 5 colunas iguais e mesma altura no celular",
      "grid-template-columns:repeat(5,minmax(0,1fr))!important" in css.replace(" ", "")
      and "grid-template-rows:25px auto" in css
      and "height:calc(68px + env(safe-area-inset-bottom))" in css)
check("card sem saldo bloqueia com botão Ir para a carteira",
      "Você está sem saldo" in html_mesa
      and 'id="sem-fichas-ir-carteira"' in html_mesa
      and "Ir para a carteira" in html_mesa
      and "bloqueado_sem_fichas" in js_mesa
      and "carteira_suficiente_para_comprar" in js_mesa)
check("chat em botão flutuante redondo, sem mensagens genéricas",
      'id="btn-chat-flutuante"' in html_mesa
      and 'id="painel-chat"' in html_mesa
      and "chat-rapido" not in html_mesa + js_mesa + css
      and "quick_chat" not in js_mesa
      and ".chat-flutuante{" in css and "border-radius:50%" in css)
check("sem botão repetido: jogar/convidar só no início, copiar link da mesa só na mesa",
      'id="btn-contra-casa"' in html_lobby
      and 'id="btn-convidar"' in html_lobby
      and 'id="btn-solo"' not in html_lobby
      and 'id="btn-criar"' not in html_lobby
      and "btn-criar-2" not in html_mesas
      and html_mesa.count('id="btn-copiar"') == 1
      and "btn-copiar" not in html_lobby)
saude = anon.get("/api/saude").get_json()
check("saúde indica modo demonstração sem MONGO_URI",
      saude["banco"] == "demonstracao")

# Sem Mongo: conta/saldo guardados no storage do navegador e
# restaurados ao entrar com a senha depois de reinício (disco novo).
storage_cli = app.test_client()
resp_storage = storage_cli.post("/api/conta/registrar", json={
    "nome": "Storage", "usuario": "storage@familia.com",
    "senha": "segredo123"})
snap_storage = resp_storage.get_json().get("backup_local") or {}
check("sem Mongo registro manda foto da conta p/ storage do aparelho",
      resp_storage.status_code == 201
      and resp_storage.get_json().get("modo_local") is True
      and snap_storage.get("conta", {}).get("perfil", {}).get("saldo") == 1000
      and "segredo123" not in resp_storage.get_data(as_text=True))
backup_storage = storage_cli.get("/api/conta/backup-local").get_json()
check("backup-local devolve foto atual só no modo local",
      backup_storage.get("modo_local") is True
      and backup_storage["backup_local"]["conta"]["usuario"]
      == "storage@familia.com")
# servidor reiniciou e apagou o disco: arquivo novo, conta some...
from servidor import banco as _banco_storage
_arquivo_antes = os.environ["POKER_DATA_FILE"]
os.environ["POKER_DATA_FILE"] = os.path.join(
    tempfile.mkdtemp(), "contas.json")
_banco_storage.reiniciar_banco()
volta_cli = app.test_client()
check("reinício sem Mongo: entrar direto falha (disco apagado)",
      volta_cli.post("/api/conta/entrar", json={
          "usuario": "storage@familia.com",
          "senha": "segredo123"}).status_code == 401)
check("restaurar do aparelho com senha errada recusado",
      volta_cli.post("/api/conta/restaurar-local", json={
          "snapshot": snap_storage,
          "senha": "errada123"}).status_code == 401)
resp_volta = volta_cli.post("/api/conta/restaurar-local", json={
    "snapshot": snap_storage, "senha": "segredo123"})
check("restaurar do aparelho com senha certa volta conta e saldo",
      resp_volta.status_code == 200
      and resp_volta.get_json()["conta"]["perfil"]["saldo"] == 1000
      and volta_cli.get("/api/conta/eu").status_code == 200)
snap_velho = json.loads(json.dumps(snap_storage))
snap_velho["conta"]["perfil"]["saldo"] = 999999
check("snapshot velho não sobrescreve conta que já existe",
      app.test_client().post("/api/conta/restaurar-local", json={
          "snapshot": snap_velho, "senha": "segredo123"}
      ).get_json()["conta"]["perfil"]["saldo"] == 1000)
os.environ["POKER_DATA_FILE"] = _arquivo_antes
_banco_storage.reiniciar_banco()
js_comum_storage = open(os.path.join(
    os.path.dirname(__file__), "static", "js", "comum.js"),
    encoding="utf-8").read()
js_login_storage = open(os.path.join(
    os.path.dirname(__file__), "static", "js", "login.js"),
    encoding="utf-8").read()
check("navegador guarda/restaura conta no localStorage sem Mongo",
      "poker-conta-local-v1" in js_comum_storage
      and "sincronizarBackupLocal" in js_comum_storage
      and "Conta guardada neste aparelho" in js_comum_storage
      and "/api/conta/restaurar-local" in js_login_storage)


# ---------------------------------------------------------- painel administrador
# Senha do administrador só de teste local, via ambiente (nunca a real).
import os as _os_teste
_os_teste.environ.setdefault("POKER_SENHA_ADMIN", "senha-teste-local-admin")
SENHA_ADMIN_FIXA = _os_teste.environ["POKER_SENHA_ADMIN"]
adm = app.test_client()
html_admin = adm.get("/admin").get_data(as_text=True)
check("admin: login direto com senha fixa, sem criar senha",
      adm.get("/admin").status_code == 200
      and "Entrar no painel" in html_admin
      and "Criar senha" not in html_admin
      and "primeiro acesso" not in html_admin.lower())
check("admin: jogadores sem login do painel retorna 401",
      adm.get("/api/admin/jogadores").status_code == 401)
check("admin: rota de criar senha não existe mais",
      adm.post("/api/admin/criar-senha", json={
          "senha": "qualquer1", "confirmar": "qualquer1"}).status_code == 404)
check("admin: senha errada não entra",
      adm.post("/api/admin/entrar", json={
          "senha": "senha-errada1"}).status_code == 401)
check("admin: senha fixa entra no painel",
      adm.post("/api/admin/entrar", json={
          "senha": SENHA_ADMIN_FIXA}).status_code == 200
      and "Painel administrador" in adm.get("/admin").get_data(as_text=True))
check("admin: rota de trocar senha não existe mais",
      adm.post("/api/admin/trocar-senha", json={
          "atual": SENHA_ADMIN_FIXA, "nova": "outra-senha1",
          "confirmar": "outra-senha1"}).status_code == 404)
dados_adm = adm.get("/api/admin/jogadores").get_json()
jog_w = next(j for j in dados_adm["jogadores"]
             if j["usuario"] == "william@familia.com")
check("admin: lista jogador com saldo e sacado",
      jog_w["nome"] == "William" and "carteira_centavos" in jog_w
      and "fichas" in jog_w and "guardado" in jog_w
      and jog_w["ultima_atividade_br"] != "—"
      and dados_adm["totais"]["jogadores"] >= 2)
check("admin: jogador traz historico compra/saque mascarado, sem senha",
      isinstance(jog_w.get("historico"), list)
      and all(h["tipo"] in ("compra_saldo", "saque_pix")
              for h in jog_w["historico"])
      and "senha_hash" not in jog_w and "salt" not in jog_w
      and "cpf_mascarado" in jog_w and "chave_pix_mascarada" in jog_w)
js_admin_lista = adm.get(
    "/static/js/admin.js?v=20261229-admin-jogadores").get_data(as_text=True)
check("admin: lista clicavel abre dados e historico, busca mantida",
      "admin-abrir" in js_admin_lista
      and "Histórico de compra e saque" in js_admin_lista
      and "admin-busca" in js_admin_lista)
antes_cart = jog_w["carteira_centavos"]
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "carteira",
    "operacao": "adicionar", "valor": 500, "motivo": "teste do painel"})
check("admin: adicionar R$ 5,00 de saldo",
      resp.status_code == 200
      and resp.get_json()["jogador"]["carteira_centavos"] == antes_cart + 500)
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "carteira",
    "operacao": "retirar", "valor": 200})
check("admin: retirar R$ 2,00 de saldo",
      resp.status_code == 200
      and resp.get_json()["jogador"]["carteira_centavos"] == antes_cart + 300)
check("admin: retirar mais que o saldo não deixa negativo",
      adm.post("/api/admin/ajustar", json={
          "usuario": "william@familia.com", "campo": "carteira",
          "operacao": "retirar", "valor": 999999}).status_code == 409)
antes_fichas = adm.get("/api/admin/jogadores").get_json()
antes_fichas = next(j for j in antes_fichas["jogadores"]
                    if j["usuario"] == "william@familia.com")["fichas"]
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "fichas",
    "operacao": "adicionar", "valor": 200, "motivo": "recompra da família"})
check("admin: adicionar R$ 2,00 de saldo na mesa",
      resp.status_code == 200
      and resp.get_json()["jogador"]["fichas"] == antes_fichas + 200)
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "fichas",
    "operacao": "retirar", "valor": 50})
check("admin: retirar R$ 0,50 de saldo",
      resp.status_code == 200
      and resp.get_json()["jogador"]["fichas"] == antes_fichas + 150)
check("admin: retirar saldo demais é recusado sem negativar",
      adm.post("/api/admin/ajustar", json={
          "usuario": "william@familia.com", "campo": "fichas",
          "operacao": "retirar", "valor": 999999}).status_code == 409)
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "guardado",
    "operacao": "adicionar", "valor": 40})
check("admin: guardar R$ 0,40 sacado pelo painel",
      resp.status_code == 200
      and resp.get_json()["jogador"]["guardado"] >= 40)
guardado_antes = resp.get_json()["jogador"]["guardado"]
resp = adm.post("/api/admin/ajustar", json={
    "usuario": "william@familia.com", "campo": "guardado",
    "operacao": "zerar"})
check("admin: zerar o saldo sacado",
      resp.status_code == 200
      and resp.get_json()["jogador"]["guardado"] == 0
      and guardado_antes >= 40)
eu_w = william.get("/api/conta/eu").get_json()["conta"]
check("admin: jogador vê o saldo novo",
      eu_w["carteira"]["saldo_carteira_centavos"] == antes_cart + 450)
auditoria = adm.get("/api/admin/jogadores").get_json()["auditoria"]
check("admin: auditoria registra ajustes com data brasileira",
      any(a["acao"] == "ajustar_saldo" for a in auditoria)
      and all("/" in a["quando_br"] and "às" in a["quando_br"]
              for a in auditoria))
check("admin: link discreto no Perfil",
      'href="/admin"' in william.get("/perfil").get_data(as_text=True))
# bloquear / desbloquear (prima, para não derrubar o William dos testes)
check("admin: bloquear sem motivo é recusado",
      adm.post("/api/admin/bloquear", json={
          "usuario": "prima@familia.com",
          "bloquear": True}).status_code == 400)
MOTIVO_BLOQUEIO = "Combinou de jogar só no sábado e entrou na sexta."
check("admin: bloquear conta da prima com motivo real",
      adm.post("/api/admin/bloquear", json={
          "usuario": "prima@familia.com", "bloquear": True,
          "motivo": MOTIVO_BLOQUEIO}).status_code == 200)
# já estava logada: cai na página de bloqueio com o motivo, sem lobby/API
resp_bloqueio = prima.get("/lobby")
html_bloqueio = prima.get("/bloqueio").get_data(as_text=True)
check("bloqueio: já logada é direcionada p/ página com o motivo",
      resp_bloqueio.status_code == 302
      and "/bloqueio" in resp_bloqueio.headers.get("Location", "")
      and "Conta bloqueada" in html_bloqueio
      and MOTIVO_BLOQUEIO in html_bloqueio
      and prima.get("/carteira").status_code == 302)
resp_api_bloq = prima.get("/api/conta/eu")
check("bloqueio: API barra e aponta p/ página de bloqueio",
      resp_api_bloq.status_code == 403
      and resp_api_bloq.get_json().get("redirect") == "/bloqueio"
      and resp_api_bloq.get_json().get("motivo") == MOTIVO_BLOQUEIO)
# tentando entrar de novo com a senha certa: também cai no bloqueio
prima2 = app.test_client()
resp_entrar_bloq = prima2.post("/api/conta/entrar", json={
    "usuario": "prima@familia.com", "senha": "segredo456"})
check("bloqueio: entrar com senha certa direciona p/ bloqueio c/ motivo",
      resp_entrar_bloq.status_code == 403
      and resp_entrar_bloq.get_json().get("redirect") == "/bloqueio"
      and MOTIVO_BLOQUEIO in prima2.get("/bloqueio").get_data(as_text=True)
      and prima2.get("/lobby").status_code == 302)
auditoria_bloq = adm.get("/api/admin/jogadores").get_json()["auditoria"]
check("admin: auditoria registra bloqueio com motivo e data brasileira",
      any(a["acao"] == "bloquear_conta"
          and a["motivo"] == MOTIVO_BLOQUEIO
          and "/" in a["quando_br"] for a in auditoria_bloq))
check("admin: desbloquear conta da prima limpa o motivo",
      adm.post("/api/admin/bloquear", json={
          "usuario": "prima@familia.com",
          "bloquear": False}).status_code == 200
      and prima.get("/lobby").status_code == 200
      and prima.get("/bloqueio").status_code == 302)
resp = adm.post("/api/admin/redefinir-senha", json={
    "usuario": "prima@familia.com"})
temporaria = resp.get_json().get("senha_temporaria", "")
check("admin: redefinir senha gera temporária mostrada uma vez",
      resp.status_code == 200 and len(temporaria) >= 8
      and temporaria not in str(
          adm.get("/api/admin/jogadores").get_json()["auditoria"]))
check("admin: entrar com a senha temporária e antiga falha",
      app.test_client().post("/api/conta/entrar", json={
          "usuario": "prima@familia.com",
          "senha": temporaria}).status_code == 200
      and app.test_client().post("/api/conta/entrar", json={
          "usuario": "prima@familia.com",
          "senha": "segredo456"}).status_code == 401)
# sair, senha errada e bloqueio por tentativas
check("admin: sair do painel encerra a sessão",
      adm.post("/api/admin/sair", json={}).status_code == 200
      and adm.get("/api/admin/jogadores").status_code == 401)
check("admin: senha errada não entra",
      adm.post("/api/admin/entrar", json={
          "senha": "senha-errada1"}).status_code == 401)
check("admin: senha fixa entra de novo",
      adm.post("/api/admin/entrar", json={
          "senha": SENHA_ADMIN_FIXA}).status_code == 200)
adm.post("/api/admin/sair", json={})
for _ in range(5):
    adm.post("/api/admin/entrar", json={"senha": "chute-errado1"})
check("admin: 5 senhas erradas bloqueiam novas tentativas",
      adm.post("/api/admin/entrar", json={
          "senha": SENHA_ADMIN_FIXA}).status_code == 429)
admin_mod._ERROS.clear()   # libera p/ o resto da suíte não herdar o bloqueio
check("admin: depois do bloqueio, a senha fixa entra",
      adm.post("/api/admin/entrar", json={
          "senha": SENHA_ADMIN_FIXA}).status_code == 200)


# ---------------------------------------------------------- mesas numeradas
# Mesa 1, 2, 3... conforme lota. Robô NÃO cede lugar: mesa jogando
# (inclusive sozinho com 5 robôs) continua sem parar e ninguém entra
# nela pelo caminho automático; quem chega monta a mesa dele.
def jogador_numerado(nome, usuario):
    cli = app.test_client()
    resp = cli.post("/api/conta/registrar", json={
        "nome": nome, "usuario": usuario, "senha": "segredo123",
        "avatar": "avatar-02"})
    assert resp.status_code == 201, resp.get_json()
    compra = cli.post("/api/loja/comprar", json={**DADOS_COMPRA, "itens": {"saldo-10": 1}})
    assert compra.status_code == 200, compra.get_json()  # +R$ 10,00 de saldo
    return cli


jogo.ROOMS.clear()
familia = [jogador_numerado(f"Família {i}", f"familia{i}@familia.com")
           for i in range(1, 10)]
entradas = [cli.post("/api/jogar", json={}).get_json() for cli in familia[:7]]
check("mesas numeradas: 6 primeiros lotam a Mesa 1 aguardando",
      all(e["numero"] == 1 and e["nome_mesa"] == "Mesa 1"
          for e in entradas[:6])
      and len({e["code"] for e in entradas[:6]}) == 1)
check("mesas numeradas: sétimo cai na Mesa 2 sem esperar acabar",
      entradas[6]["numero"] == 2 and entradas[6]["nome_mesa"] == "Mesa 2"
      and entradas[6]["code"] != entradas[0]["code"])
lista_num = familia[0].get("/api/mesas").get_json()["mesas"]
check("tela Mesas: Mesa 1 e 2 em ordem, humanos, vagas e status",
      [m["nome"] for m in lista_num] == ["Mesa 1", "Mesa 2"]
      and lista_num[0]["humanos"] == 6 and lista_num[0]["vagas"] == 0
      and lista_num[0]["status"] == "aguardando"
      and lista_num[0]["pode_entrar"] is False
      and lista_num[1]["humanos"] == 1 and lista_num[1]["vagas"] == 5
      and lista_num[1]["pode_entrar"] is True)
check("uma pessoa, uma mesa: jogar de novo volta para a mesma mesa",
      familia[0].post("/api/jogar", json={}).get_json()["code"]
      == entradas[0]["code"])
# sétimo, sozinho na Mesa 2, inicia com robôs; oitavo monta a Mesa 3
inicio_m2 = familia[6].post("/api/iniciar", json={
    "code": entradas[6]["code"],
    "player_id": entradas[6]["player_id"]}).get_json()
check("sozinho na Mesa 2 joga com 5 robôs",
      sum(1 for p in inicio_m2["players"] if p["is_bot"]) == 5
      and sum(1 for p in inicio_m2["players"] if not p["is_bot"]) == 1)
oitavo = familia[7].post("/api/jogar", json={}).get_json()
room_m2 = jogo.ROOMS[entradas[6]["code"]]
check("quem chega depois monta a Mesa 3, sem interromper a Mesa 2",
      oitavo["numero"] == 3
      and sum(1 for p in room_m2["players"] if p["is_bot"]) == 5
      and sum(1 for p in room_m2["players"] if not p["is_bot"]) == 1)
convite_m2 = familia[8].post("/api/entrar",
                             json={"code": entradas[6]["code"]})
check("convite não entra no lugar de robô em mesa jogando lotada",
      convite_m2.status_code == 409
      and sum(1 for p in room_m2["players"] if p["is_bot"]) == 5)
lista_num = familia[0].get("/api/mesas").get_json()["mesas"]
m2_lista = next(m for m in lista_num if m["numero"] == 2)
check("tela Mesas: Mesa 2 jogando, sem vaga e sem entrar por aqui",
      m2_lista["status"] == "jogando" and m2_lista["vagas"] == 0
      and m2_lista["pode_entrar"] is False and m2_lista["robos"] == 5)

# sozinho com robôs desde o começo: parente monta a mesa dele
jogo.ROOMS.clear()
solo = jogador_numerado("Solo", "solo@familia.com")
parente = jogador_numerado("Parente", "parente@familia.com")
mesa_solo = solo.post("/api/jogar", json={}).get_json()
solo.post("/api/iniciar", json={"code": mesa_solo["code"],
                                "player_id": mesa_solo["player_id"]})
ids_antes = [p["id"] for p in jogo.ROOMS[mesa_solo["code"]]["players"]]
mesa_parente = parente.post("/api/jogar", json={}).get_json()
check("parente que entra depois monta a Mesa 2 dele",
      mesa_solo["numero"] == 1 and mesa_parente["numero"] == 2)
check("partida solo com 5 robôs continua intacta, robô não cedeu lugar",
      [p["id"] for p in jogo.ROOMS[mesa_solo["code"]]["players"]]
      == ids_antes
      and sum(1 for p in jogo.ROOMS[mesa_solo["code"]]["players"]
              if p["is_bot"]) == 5)
inicio_parente = parente.post("/api/iniciar", json={
    "code": mesa_parente["code"],
    "player_id": mesa_parente["player_id"]}).get_json()
check("parente escolhe jogar com robôs na mesa dele",
      sum(1 for p in inicio_parente["players"] if p["is_bot"]) == 5)

# convite com vaga de verdade em mesa aguardando; trocar sem duplicar
jogo.ROOMS.clear()
anfitriao = jogador_numerado("Anfitrião", "anfitriao@familia.com")
convidado = jogador_numerado("Convidado", "convidado@familia.com")
mesa_convite = anfitriao.post("/api/jogar", json={}).get_json()
entrada_convite = convidado.post(
    "/api/entrar", json={"code": mesa_convite["code"]}).get_json()
check("convite/código entra em mesa aguardando com vaga",
      entrada_convite["numero"] == 1
      and len(jogo.humanos(jogo.ROOMS[mesa_convite["code"]])) == 2)
saldo_antes_troca = convidado.get(
    "/api/conta/eu").get_json()["conta"]["perfil"]["saldo"]
mesa_propria = convidado.post("/api/criar-sala", json={}).get_json()
lugares_convidado = [r for r in jogo.ROOMS.values()
                     if any(p.get("usuario") == "convidado@familia.com"
                            for p in r["players"])]
check("trocar de mesa sai da anterior sem duplicar saldo nem lugar",
      mesa_propria["numero"] == 2 and len(lugares_convidado) == 1
      and convidado.get("/api/conta/eu").get_json()
      ["conta"]["perfil"]["saldo"] == saldo_antes_troca)
html_mesas_num = anfitriao.get("/mesas").get_data(as_text=True)
js_mesas_num = anon.get("/static/js/mesas.js").get_data(as_text=True)
js_lobby_num = anon.get("/static/js/lobby.js").get_data(as_text=True)
check("telas: Jogar agora automático e Mesas numeradas com status/vagas",
      '"/api/jogar"' in js_lobby_num
      and "Mesa 1" in html_mesas_num and "aguardando" in html_mesas_num
      and "Entrar nesta mesa" in js_mesas_num
      and "Jogando" in js_mesas_num and "vagas" in js_mesas_num)
jogo.ROOMS.clear()


# ---------------------------------------------------------- camada MongoDB (mock)
class CursorFalso(list):
    """Lista com .sort()/.limit() igual ao cursor do pymongo."""
    def sort(self, campo, direcao=1):
        return CursorFalso(sorted(self, key=lambda d: d.get(campo, 0),
                                  reverse=direcao < 0))
    def limit(self, n):
        return CursorFalso(self[:n])


class ColecaoFalsa:
    """Coleção MongoDB de mentirinha, só para testar a camada do banco."""
    def __init__(self):
        self.docs = {}
    def create_index(self, *a, **k):
        pass
    def find_one(self, filtro, projecao=None):
        for doc in self.docs.values():
            if all(doc.get(k) == v for k, v in filtro.items()):
                return {k: v for k, v in doc.items() if k != "_id"} \
                    if projecao else dict(doc)
        return None
    def replace_one(self, filtro, doc, upsert=False):
        chave = filtro.get("usuario") or filtro.get("code") \
            or filtro.get("_id")
        self.docs[chave] = dict(doc)
    def find(self, filtro, projecao=None):
        return CursorFalso([{k: v for k, v in d.items() if k != "_id"}
                            for d in self.docs.values()])
    def delete_one(self, filtro):
        self.docs.pop(filtro.get("code") or filtro.get("_id"), None)
    def delete_many(self, filtro):
        if not filtro:
            self.docs.clear(); return
        if "usuario" in filtro:
            for chave in [k for k, v in self.docs.items()
                          if v.get("usuario") == filtro["usuario"]]:
                del self.docs[chave]
            return
        limite = filtro["expira"]["$lte"]
        for chave in [k for k, v in self.docs.items() if v.get("expira", 0) <= limite]:
            del self.docs[chave]
    def insert_one(self, doc):
        self.docs[len(self.docs)] = dict(doc)
    def sort(self, campo, direcao=1):
        self._ordenados = sorted(self.docs.values(),
                                 key=lambda d: d.get(campo, 0),
                                 reverse=direcao < 0)
        return self
    def limit(self, n):
        return [{k: v for k, v in d.items() if k != "_id"}
                for d in getattr(self, "_ordenados",
                                 list(self.docs.values()))[:n]]


mongo = banco.BancoMongo.__new__(banco.BancoMongo)  # sem conectar de verdade
mongo.contas, mongo.sessoes = ColecaoFalsa(), ColecaoFalsa()
mongo.carteira_poker = ColecaoFalsa()
mongo.admin_poker, mongo.sessoes_admin = ColecaoFalsa(), ColecaoFalsa()
mongo.auditoria_admin = ColecaoFalsa()
mongo.configuracao_poker = ColecaoFalsa()
mongo.salas_poker = ColecaoFalsa()
banco._BANCO = mongo
conta_m, token_m, erro_m, status_m = contas.registrar(
    "Mongo Teste", "mongo@familia.com", "segredo789", avatar="avatar-02")
check("MongoDB (mock): registrar grava na coleção contas",
      status_m == 201 and "mongo@familia.com" in mongo.contas.docs)
doc_carteira = mongo.carteira_poker.docs.get("mongo@familia.com", {})
check("MongoDB (mock): carteira_poker nasce com R$ 10,00 de saldo",
      doc_carteira.get("saldo_carteira_centavos") == 1000
      and doc_carteira.get("saldo_carteira") == 10.0
      and doc_carteira.get("modelo") == "saldo_reais"
      and doc_carteira.get("guardado") == 0
      and doc_carteira.get("historico"))
itens_m = [
    {"id": "saldo-10", "nome": "Saldo R$ 10,00", "cor_nome": "R$ 10,00",
     "quantidade": 2, "preco_unitario_centavos": 1000,
     "fichas_unitarias": 1000, "subtotal_centavos": 2000,
     "subtotal_fichas": 2000},
]
carteira.comprar_saldo_direto(
    conta_m, itens_m, 2000, 2000, "Mongo Teste",
    "529.982.247-25", "(16) 99999-9999", chave="mongo-compra")
doc_carteira = mongo.carteira_poker.docs.get("mongo@familia.com", {})
check("MongoDB (mock): compra de saldo credita R$ 20,00",
      doc_carteira.get("saldo_carteira_centavos") == 3000
      and doc_carteira["historico"][-1]["tipo"] == "compra_saldo"
      and doc_carteira["historico"][-1]["itens"][0]["id"] == "saldo-10")
check("MongoDB (mock): sessão guardada só como hash",
      token_m not in mongo.sessoes.docs
      and contas.hash_token(token_m) in mongo.sessoes.docs)
conta_m2, _, erro_m2, status_m2 = contas.entrar("mongo@familia.com", "segredo789")
check("MongoDB (mock): entrar recupera a conta",
      status_m2 == 200 and conta_m2["perfil"]["avatar"] == "avatar-02")
check("MongoDB (mock): listar contas p/ ranking",
      len(mongo.listar_contas()) == 1)
mongo.salvar_admin({"salt": "aa", "senha_hash": "bb"})
mongo.registrar_auditoria({"acao": "teste", "quando": 1,
                           "quando_br": "14/12/2026 às 14:00:00"})
check("MongoDB (mock): admin_poker e auditoria_admin",
      mongo.buscar_admin()["senha_hash"] == "bb"
      and mongo.listar_auditoria(5)[0]["acao"] == "teste")
mongo.salvar_sala({"code": "ABC123", "numero": 1,
                   "players": [{"name": "Mongo Teste"}]})
check("MongoDB (mock): sala salva na coleção salas_poker",
      [s["code"] for s in mongo.listar_salas()] == ["ABC123"])
mongo.apagar_sala("ABC123")
check("MongoDB (mock): sala apagada sai da coleção",
      mongo.listar_salas() == [])
banco.reiniciar_banco()

# ------------------------------------------------- R$ 3,00 e com/sem casa
from servidor.configuracao import PACOTES_SALDO
check("depósito de R$ 3,00 existe junto dos outros valores",
      [x["preco_centavos"] for x in PACOTES_SALDO] == [300, 1000, 2000, 3000, 5000, 10000])
sala_sc, host_sc = jogo.make_room("Solo", 1000, usuario="solo@teste",
                                  com_casa=False)
check("só jogadores: 1 pessoa não inicia e robô não entra",
      jogo.start_hand(sala_sc) is not None
      and len(sala_sc["players"]) == 1
      and not any(x["is_bot"] for x in sala_sc["players"]))
sala_sc["players"].append(jogo.make_player("Amigo", chips=1000,
                                           usuario="amigo@teste"))
check("só jogadores: 2 pessoas jogam sem nenhum robô",
      jogo.start_hand(sala_sc) is None
      and len(sala_sc["players"]) == 2
      and not any(x["is_bot"] for x in sala_sc["players"]))
jogo.ROOMS.pop(sala_sc["code"], None)
sala_cc, _ = jogo.make_room("Casa", 1000, usuario="casa@teste",
                            com_casa=True)
check("com a casa: robôs completam a mesa",
      jogo.start_hand(sala_cc) is None
      and len(sala_cc["players"]) == 6
      and sum(1 for x in sala_cc["players"] if x["is_bot"]) == 5)
jogo.ROOMS.pop(sala_cc["code"], None)

# ------------------------------------------------- botão R$ 30 + valor livre
livre_cli = app.test_client()
livre_cli.post("/api/conta/registrar", json={
    "nome": "Valor Livre", "usuario": "livre@familia.com",
    "senha": "segredo123", "avatar": "avatar-03"})
resp30 = livre_cli.post("/api/loja/comprar",
                        json={**DADOS_COMPRA, "itens": {"saldo-30": 1}})
check("botão R$ 30,00 credita saldo",
      resp30.status_code == 200 and resp30.get_json()["saldo"] == 4000)
resp_livre = livre_cli.post("/api/loja/comprar",
                            json={**DADOS_COMPRA, "valor_centavos": 3550})
check("valor digitado R$ 35,50 credita saldo",
      resp_livre.status_code == 200
      and resp_livre.get_json()["saldo"] == 7550
      and resp_livre.get_json()["itens"][0]["id"] == "saldo-livre")
resp_abaixo = livre_cli.post("/api/loja/comprar",
                             json={**DADOS_COMPRA, "valor_centavos": 49})
check("valor digitado abaixo de R$ 0,50 recusado com aviso",
      resp_abaixo.status_code == 400
      and "R$ 0,50" in resp_abaixo.get_json()["error"]
      and livre_cli.get("/api/conta/eu").get_json()["conta"]["perfil"]["saldo"] == 7550)


# ------------------------------------------------- contra a casa / convidar
sala_adv, _ = jogo.make_room("Escolha", 1000, usuario="esc@teste",
                             com_casa=True,
                             adversarios=["Ana Flush", "Carlos Blefe"])
check("contra a casa: adversários já sentados antes de iniciar",
      sorted(x["name"] for x in sala_adv["players"] if x["is_bot"])
          == ["Ana Flush", "Carlos Blefe"]
      and sala_adv["street"] == "aguardando"
      and sala_adv["hand_no"] == 0)
check("contra a casa: só os adversários selecionados entram",
      jogo.start_hand(sala_adv) is None
      and sorted(x["name"] for x in sala_adv["players"] if x["is_bot"])
          == ["Ana Flush", "Carlos Blefe"]
      and len(sala_adv["players"]) == 3)
jogo.ROOMS.pop(sala_adv["code"], None)
adv_cli = app.test_client()
adv_cli.post("/api/conta/registrar", json={
    "nome": "Contra Casa", "usuario": "casa2@familia.com",
    "senha": "segredo123", "avatar": "avatar-04"})
resp_adv = adv_cli.post("/api/jogar", json={
    "com_casa": True, "adversarios": ["Zé do All-In", "Maria do Pote",
                                      "Tio Beto"]})
cod_adv = resp_adv.get_json()["code"]
resp_ini = adv_cli.post("/api/iniciar", json={
    "code": cod_adv, "player_id": resp_adv.get_json()["player_id"]})
check("contra a casa: mesa nasce com os 3 escolhidos e joga",
      resp_adv.status_code == 200 and resp_ini.status_code == 200
      and sorted(x["name"] for x in jogo.ROOMS[cod_adv]["players"]
                 if x["is_bot"]) == ["Maria do Pote", "Tio Beto",
                                     "Zé do All-In"])
resp_vazio = adv_cli.post("/api/jogar", json={
    "com_casa": True, "adversarios": []})
check("contra a casa: seleção vazia recusada com aviso",
      resp_vazio.status_code == 400)
conv_cli = app.test_client()
conv_cli.post("/api/conta/registrar", json={
    "nome": "Convida", "usuario": "convida@familia.com",
    "senha": "segredo123", "avatar": "avatar-05"})
resp_conv = conv_cli.post("/api/criar-sala", json={"com_casa": False})
check("convidar jogador: mesa só de jogadores com código p/ compartilhar",
      resp_conv.status_code == 200
      and len(resp_conv.get_json()["code"]) == 6
      and jogo.ROOMS[resp_conv.get_json()["code"]]["com_casa"] is False)
_lobby_html = open("telas/lobby.html", encoding="utf-8").read()
check("início: amarelo contra a casa e azul convidar, um debaixo do outro",
      'id="btn-contra-casa" class="btn-grande amarelo"' in _lobby_html
      and 'id="btn-convidar" class="btn-grande azul"' in _lobby_html
      and _lobby_html.index("btn-contra-casa")
          < _lobby_html.index("btn-convidar")
      and 'id="painel-adversarios"' in _lobby_html)
_lobby_js = open("static/js/lobby.js", encoding="utf-8").read()
check("adversários: começa sem marcados, fotos no topo, máximo 5 marca/desmarca",
      "começa sempre sem ninguém marcado" in _lobby_js
      and 'localStorage.removeItem("poker-adversarios")' in _lobby_js
      and "MAX_ADVERSARIOS = 5" in _lobby_js
      and "adv-foto-selecionada" in _lobby_js
      and 'id="adv-selecionados"' in _lobby_html
      and "adv-qtd" not in _lobby_html
      and "btnJogar.disabled = !selecionados.length" in _lobby_js)

_base_css = open("static/css/base.css", encoding="utf-8").read()
check("adversários: grade flex sem rolagem interna, painel sem sticky rola junto",
      ".adv-grade{display:flex;flex-wrap:wrap" in _base_css
      and ".adv-grade>.adv-card{flex:0 0 calc(50% - 4px)" in _base_css
      and "max-height:none;overflow:visible" in _base_css
      and "max-height:340px" not in _base_css
      and "#btn-jogar-casa{position:sticky" not in _base_css
      and "#painel-adversarios,#painel-adversarios .adv-topo" in _base_css
      and "position:static!important" in _base_css
      and "position:static!important" in _lobby_html
      and 'id="adv-grade"' in _lobby_html
      and "loading=\"lazy\"" not in _lobby_html)
check("adversários: CSS crítico inline flex na página, cards 50% e gap 8 sem cache",
      'id="css-grade-adversarios-inline"' in _lobby_html
      and "#adv-grade{display:flex!important;flex-wrap:wrap!important" in _lobby_html
      and "#adv-grade>.adv-card{flex:0 0 calc(50% - 4px)!important" in _lobby_html
      and "align-content:flex-start!important" in _lobby_html
      and "gap:8px!important" in _lobby_html
      and 'style="display:flex;flex-wrap:wrap;align-content:flex-start;align-items:flex-start;justify-content:flex-start;gap:8px;height:auto;min-height:0;max-height:none;overflow:visible"' in _lobby_html
      and 'style="flex:0 0 calc(50% - 4px);width:calc(50% - 4px)' in _lobby_html
      and 'id="css-grade-adversarios-inline"' in html_lobby
      and 'id="btn-contra-casa"' in html_lobby
      and 'id="painel-adversarios"' in html_lobby
      and 'id="adv-grade"' in html_lobby)
check("adversários: pais altura natural inline, dica visível, sem espaço",
      "main,.hero,.botoes-jogar,#painel-adversarios" in _lobby_html
      and "min-height:0!important;max-height:none!important" in _lobby_html
      and "justify-content:flex-start!important" in _lobby_html
      and "#painel-adversarios:not(.oculto){display:block!important" in _lobby_html
      and "#painel-adversarios.oculto{display:none!important}" in _lobby_html
      and 'class="painel-adversarios oculto"' in _lobby_html
      and "hidden style=" in _lobby_html
      and "fecharAdversarios();" in _lobby_js
      and 'class="hero" style="display:block;height:auto;min-height:0' in _lobby_html
      and 'id="adv-dica" style="display:block;visibility:visible;opacity:1' in _lobby_html
      and "main,.hero,.botoes-jogar,#painel-adversarios{height:auto;min-height:0" in _base_css)
check("mesa: painel/botão azul largura total sem sobra na direita",
      "#mesa-wrap #btn-iniciar" in _base_css
      and "width:100%;max-width:100%;margin-left:0;margin-right:0" in _base_css
      and "#mesa-wrap #mesa-wrap @media" not in _base_css)

# admin: valores de depósito + limpar banco mantendo saldos
_admin_js3 = pathlib.Path("static/js/admin.js").read_text(encoding="utf-8")
check("admin tem valores de depósito e limpar banco com confirmação",
      "btn-admin-deposito-salvar" in _admin_js3
      and "btn-admin-limpar-banco" in _admin_js3
      and 'confirmacao: "LIMPAR"' in _admin_js3)
from servidor import configuracao as _cfg
_db_t = banco.get_banco()
_cfg.salvar_valores_deposito([50, 1500, 2500, 4000, 6000, 20000])
check("depósito R$ 0,50 salva e reflete nos pacotes do jogador",
      [f["preco_centavos"] for f in _cfg.pacotes_saldo()]
      == [50, 1500, 2500, 4000, 6000, 20000]
      and _cfg.pacotes_saldo()[0]["nome"] == "Saldo R$ 0,50"
      and "v < 50" in _admin_js3
      and r"/^\d+\.\d{3}(\.\d{3})*$/" in _admin_js3)
_cfg.salvar_valores_deposito([300, 1000, 2000, 3000, 5000, 10000])
_contas_antes = {c["usuario"]: (c["perfil"].get("saldo"),
                                 c["perfil"].get("guardado"))
                 for c in _db_t.listar_contas()}
_res_limpar = _db_t.limpar_dados()
_contas_depois = {c["usuario"]: (c["perfil"].get("saldo"),
                                  c["perfil"].get("guardado"))
                  for c in _db_t.listar_contas()}
check("limpar banco mantém contas e saldo de cada um intacto",
      _contas_antes == _contas_depois and bool(_contas_depois)
      and _db_t.listar_salas() == []
      and (_db_t.buscar_configuracao() or {}).get(
          "valores_deposito_centavos") == [300, 1000, 2000, 3000, 5000, 10000])


# histórico colorido/ícones + push pagamento aprovado
from servidor import carteira as _cart_mod
_comum_js = pathlib.Path("static/js/comum.js").read_text(encoding="utf-8")
_loja_js = pathlib.Path("static/js/loja.js").read_text(encoding="utf-8")
_cart_js = pathlib.Path("static/js/carteira.js").read_text(encoding="utf-8")
_css_hist = pathlib.Path("static/css/base.css").read_text(encoding="utf-8")
_base_hist = pathlib.Path("telas/base.html").read_text(encoding="utf-8")
check("histórico: aprovado verde/azul, pendente laranja, recusado/saque vermelho",
      "hist-aprovado" in _css_hist and "#16a34a" in _css_hist
      and "#0284c7" in _css_hist and "hist-pendente" in _css_hist
      and "#f59e0b" in _css_hist and "hist-recusado" in _css_hist
      and "hist-saque" in _css_hist and "#dc2626" in _css_hist
      and "status_classe" in _cart_js and "status_rotulo" in _cart_js)
check("histórico: ícone Pix/cartão/saque e sem texto teste/simulado",
      'id="i-pix"' in _base_hist and 'id="i-cartao"' in _base_hist
      and 'item.metodo === "pix"' in _cart_js
      and 'item.metodo === "cartao"' in _cart_js
      and _cart_mod._limpar_descricao_historico(
          "Pagamento Mercado Pago de teste aprovado") == "Pagamento aprovado"
      and _cart_mod._limpar_descricao_historico(
          "Saque via Pix (simulado): -R$ 1,00") == "Saque via Pix: -R$ 1,00")
check("push pagamento aprovado: permissão no Pagar + notificação no approved",
      "notificarPagamentoAprovado" in _comum_js
      and "prepararNotificacoesPagamento" in _comum_js
      and "Pagamento aprovado 👍" in _comum_js
      and "notificarPagamentoAprovado(entrou" in _loja_js
      and "prepararNotificacoesPagamento();" in _loja_js
      and "metodo_pagamento: metodoMP" in _loja_js)
check("approved uma vez por ID: push sem Date.now, dedupe cliente",
      "pagamentosNotificados" in _comum_js
      and "poker-pagamento-${id || valorCentavos}`" in _comum_js
      and "renotify: false" in _comum_js
      and "pagamentosAprovadosVistos" in _loja_js
      and "mpPollingGeracao" in _loja_js)


# -------------------------------------- baralho CardMeister (30/12/2026)
_adm_bar = app.test_client()
check("baralho: sem login admin não troca",
      _adm_bar.post("/api/admin/configuracao/baralho",
                    json={"baralho": "cardmeister"}).status_code == 401)
_adm_bar.post("/api/admin/entrar", json={"senha": SENHA_ADMIN_FIXA})
_r = _adm_bar.post("/api/admin/configuracao/baralho",
                   json={"baralho": "cardmeister"})
check("baralho: admin escolhe CardMeister e salva",
      _r.status_code == 200
      and _r.get_json()["configuracao"]["baralho"] == "cardmeister"
      and configuracao.baralho() == "cardmeister")
check("baralho: inválido recusado",
      _adm_bar.post("/api/admin/configuracao/baralho",
                    json={"baralho": "x"}).status_code == 400)
_mesa_js_bar = open("static/js/mesa.js", encoding="utf-8").read()
check("baralho: mesa usa playing-card cid quando CardMeister",
      '<playing-card cid="${cid}">' in _mesa_js_bar
      and 'estado.baralho' in _mesa_js_bar)
check("baralho: arquivo CardMeister no projeto",
      pathlib.Path("static/js/cardmeister.min.js").stat().st_size > 10000)
_adm_bar.post("/api/admin/configuracao/baralho", json={"baralho": "atual"})
check("baralho: volta pro atual", configuracao.baralho() == "atual")
# Baralho no convite: escolha única da mesa, vale pra todos;
# admin é só padrão de mesa nova (30/12/2026).
_adm_bar.post("/api/admin/configuracao/baralho", json={"baralho": "atual"})
def _cliente_bar(nome):
    _cli = app.test_client()
    _cli.post("/api/conta/registrar", json={
        "nome": nome, "usuario": nome + "@familia.com",
        "senha": "segredo123", "avatar": "avatar-05"})
    return _cli
_c1, _c2 = _cliente_bar("convitebar1"), _cliente_bar("convitebar2")
_r = _c1.post("/api/criar-sala", json={"com_casa": False, "baralho": "cardmeister"})
_d = _r.get_json()
check("convite: cria mesa com baralho escolhido",
      _r.status_code == 200 and _d["baralho"] == "cardmeister"
      and _d["state"]["baralho"] == "cardmeister")
_r2 = _c2.post("/api/entrar", json={"code": _d["code"]})
check("convite: quem entra vê o mesmo baralho da mesa",
      _r2.status_code == 200
      and _r2.get_json()["state"]["baralho"] == "cardmeister")
_adm_bar.post("/api/admin/configuracao/baralho", json={"baralho": "atual"})
_est = _c2.get(f"/api/estado?code={_d['code']}&player_id={_r2.get_json()['player_id']}")
check("convite: admin mudar padrão não troca mesa já criada",
      _est.get_json()["baralho"] == "cardmeister")
check("convite: baralho inválido recusado",
      _cliente_bar("convitebar3").post(
          "/api/criar-sala", json={"com_casa": False, "baralho": "x"}
      ).status_code == 400)
_lobby_bar = _c1.get("/lobby").get_data(as_text=True)
check("convite: lobby tem escolha Atual/CardMeister/Webisso",
      'name="convite-baralho" value="atual"' in _lobby_bar
      and 'name="convite-baralho" value="cardmeister"' in _lobby_bar
      and 'name="convite-baralho" value="webisso"' in _lobby_bar
      and 'id="convite-criar"' in _lobby_bar)
# Terceiro baralho Webisso (MIT): admin salva, convite cria mesa
# com ele e quem entra vê o mesmo (escolha única).
_r = _adm_bar.post("/api/admin/configuracao/baralho",
                   json={"baralho": "webisso"})
check("baralho: admin escolhe Webisso e salva",
      _r.status_code == 200
      and _r.get_json()["configuracao"]["baralho"] == "webisso"
      and configuracao.baralho() == "webisso")
_cw1, _cw2 = _cliente_bar("conviteweb1"), _cliente_bar("conviteweb2")
_r = _cw1.post("/api/criar-sala", json={"com_casa": False, "baralho": "webisso"})
_dw = _r.get_json()
check("convite: cria mesa com baralho Webisso",
      _r.status_code == 200 and _dw["baralho"] == "webisso"
      and _dw["state"]["baralho"] == "webisso")
_r2 = _cw2.post("/api/entrar", json={"code": _dw["code"]})
check("convite: quem entra vê o Webisso da mesa",
      _r2.status_code == 200
      and _r2.get_json()["state"]["baralho"] == "webisso")
check("baralho: mesa monta URL SVG do Webisso",
      "/static/cartas-webisso/" in _mesa_js_bar
      and 'baralhoAtual === "webisso"' in _mesa_js_bar)
_adm_bar.post("/api/admin/configuracao/baralho", json={"baralho": "atual"})


# ---------------------------------------------------------- afiliado 50%
_dono_af = app.test_client()
_dono_af.post("/api/conta/registrar", json={
    "nome": "Dono Afiliado", "usuario": "donoaf@familia.com",
    "senha": "senha123"})
_r_af = _dono_af.post("/api/conta/afiliado", json={})
_cod_af = _r_af.get_json()["codigo"]
_r_af2 = _dono_af.post("/api/conta/afiliado", json={})
check("afiliado: botão gera código único e link com código",
      _r_af.status_code == 200 and len(_cod_af) == 8
      and _cod_af in _r_af.get_json()["link"]
      and _r_af2.get_json()["codigo"] == _cod_af)
_saldo_dono_af = banco.get_banco().buscar_conta(
    "donoaf@familia.com")["perfil"]["saldo"]
_pag_af = app.test_client()
_pag_af.post("/api/conta/registrar", json={
    "nome": "Pagador Afiliado", "usuario": "pagaf@familia.com",
    "senha": "senha123"})
_saldo_pag_af = banco.get_banco().buscar_conta(
    "pagaf@familia.com")["perfil"]["saldo"]
check("afiliado: código inválido e próprio são barrados",
      _pag_af.post("/api/loja/comprar", json={
          **DADOS_COMPRA, "valor_centavos": 1000,
          "codigo_afiliado": "XXXX9999"}).status_code == 400
      and _dono_af.post("/api/loja/comprar", json={
          **DADOS_COMPRA, "valor_centavos": 1000,
          "codigo_afiliado": _cod_af}).status_code == 400)
_compra_af = _pag_af.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 1000,
    "codigo_afiliado": _cod_af, "chave_idempotencia": "af-teste-1"})
_compra_af_rep = _pag_af.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 1000,
    "codigo_afiliado": _cod_af, "chave_idempotencia": "af-teste-1"})
check("afiliado: approved paga 50% pros dois, uma vez só",
      _compra_af.get_json().get("bonus_afiliado_centavos") == 500
      and banco.get_banco().buscar_conta(
          "pagaf@familia.com")["perfil"]["saldo"]
      == _saldo_pag_af + 1000 + 500
      and banco.get_banco().buscar_conta(
          "donoaf@familia.com")["perfil"]["saldo"]
      == _saldo_dono_af + 500
      and _compra_af_rep.get_json().get("repetida") is True
      and banco.get_banco().buscar_conta(
          "donoaf@familia.com")["perfil"]["saldo"]
      == _saldo_dono_af + 500)
_html_af = _pag_af.get("/carteira").get_data(as_text=True)
check("afiliado: botão e campo do código na carteira/checkout",
      "btn-afiliado" in _html_af and "pag-afiliado" in _html_af
      and "50% do valor" in _html_af)



# vídeo 31/12/2026: all-in 15 contra 44 — pote não salta p/ 59,
# sem cobertura volta; cartas abrem antes da vez; histórico da mão
jogo.PAUSA_RUA_SEGUNDOS = 5
room = nova_mesa([1500, 4400]); room["com_casa"] = False
jogo.start_hand(room)
jogo.apply_action(room, room["players"][room["turn"]], "allin")
jogo.apply_action(room, room["players"][room["turn"]], "allin")
check("all-in sem cobertura: pote R$ 30, excesso volta pra pilha",
      jogo.pot(room) == 3000
      and sum(p["chips"] for p in room["players"]) == 2900
      and any("sem cobertura" in e["texto"] for e in room["eventos"]))
check("histórico marcado com o número da mão atual",
      all(e.get("mao_no") == room["hand_no"] for e in room["eventos"]))
room = nova_mesa([1000, 1000]); room["com_casa"] = False
jogo.start_hand(room)
jogo.apply_action(room, room["players"][0], "call")
jogo.apply_action(room, room["players"][1], "check")
check("flop aparece primeiro, vez só depois da pausa",
      room["street"] == "flop" and len(room["community"]) == 3
      and room["turn"] == -1 and room.get("pausa_rua_ate")
      and jogo.apply_action(room, room["players"][1], "check") is not None)
room["pausa_rua_ate"] = 1
jogo.processar_pausa_rua(room)
check("depois da pausa entra a vez de jogar", room["turn"] == 1)
jogo.PAUSA_RUA_SEGUNDOS = 0
_mesa_js = (pathlib.Path(__file__).parent / "static/js/mesa.js").read_text()
check("overlay é o card do meu resultado, sem perdeu duplicado depois",
      "resultado-perdeu" in _mesa_js and "Você perdeu esta mão" in _mesa_js
      and "perdeu-${codigo}" not in _mesa_js
      and "ev.mao_no === estado.hand_no" in _mesa_js)

print(f"\n{ok} verificações OK")


# card flutuante: Comprar saldo fecha o card (não segue a tela)
_comum_js = open("static/js/comum.js", encoding="utf-8").read()
check("card acabou saldo: ação Comprar fecha o card de verdade",
      'acao.addEventListener("click", fecharAlertaFlutuante)' in _comum_js)

# notificações push no saque: botão único em Configurações,
# saque dispara só com valor+ID, negado cai no aviso na tela
_comum_js = open("static/js/comum.js", encoding="utf-8").read()
_saque_js = open("static/js/saque.js", encoding="utf-8").read()
_cfg_html = open("telas/configuracoes.html", encoding="utf-8").read()
_sw_js = open("static/sw.js", encoding="utf-8").read()
check("push saque: botão ativar só em Configurações, sem duplicar",
      _cfg_html.count("btn-notificacoes-config") == 1
      and "btn-notificacoes-config" not in open("telas/carteira.html", encoding="utf-8").read())
check("push saque: pede permissão só no botão e respeita negado",
      "Notification.requestPermission" in _comum_js
      and "estadoNotificacoes" in _comum_js)
check("push saque: notificação só com valor + ID, mais nada",
      "notificarSaque(valorSacado, saque.id)" in _saque_js
      and "mostrarNotificacao(fmtBRL(valorCentavos)" in _comum_js
      and "`ID: ${saqueId}`" in _comum_js
      and "Saldo depois:" not in _comum_js
      and "Saque Pix confirmado" not in _comum_js
      and "valor e o saldo depois" not in _comum_js
      and "valor e o saldo depois" not in _cfg_html)
check("push saque: permissão negada mantém aviso na tela",
      "Notificações bloqueadas" in _saque_js)
check("push saque: SW registra já e espera ficar ativo (sem getRegistration vazio)",
      "navigator.serviceWorker.ready" in _comum_js
      and "registroSW" in _comum_js
      and 'addEventListener("load"' not in _comum_js.split("registroSW")[0][-200:])
check("push saque: ao entrar pede permissão no primeiro toque, sem repetir negado",
      "pedirNotificacoesAoEntrar" in _comum_js
      and "poker-notif-pedida" in _comum_js
      and 'estadoNotificacoes() !== "default"' in _comum_js)
check("push saque: sem VAPID/variável de ambiente para notificar no aparelho",
      "VAPID" not in _comum_js and "pushManager.subscribe" not in _comum_js)
check("push saque: service worker mostra push e clique abre Carteira",
      'addEventListener("push"' in _sw_js
      and 'addEventListener("notificationclick"' in _sw_js)

check("push saque: ícone da notificação é o símbolo do Pix, não a logo",
      _comum_js.count('"/static/icons/pix-192.png"') >= 2
      and _sw_js.count('"/static/icons/pix-192.png"') >= 2
      and anon.get("/static/icons/pix-192.png").status_code == 200)

# deviceId Mercado Pago: security.js v2 na Carteira (página de
# compra), device_id vai na compra e fica só no servidor
_cart_html = open("telas/carteira.html", encoding="utf-8").read()
_loja_js = open("static/js/loja.js", encoding="utf-8").read()
check("deviceId MP: security.js v2 checkout na página de compra",
      'src="https://www.mercadopago.com/v2/security.js" view="checkout"'
      in _cart_html)
check("deviceId MP: compra envia device_id do MP_DEVICE_SESSION_ID",
      "device_id: window.MP_DEVICE_SESSION_ID" in _loja_js)

# ------------------------------------------------- Mercado Pago modo teste
# Token/public key só do ambiente; sem eles, simulação (acima).
# Com eles (mock da API, sem rede): Pix pendente NÃO credita,
# approved consultado credita uma vez só, recusado não credita.
from servidor import mercadopago as mp_mod

_comprar_html = open("telas/_comprar_fichas.html", encoding="utf-8").read()
check("MP teste: sem variáveis no ambiente, fica simulado",
      not mp_mod.ativo()
      and 'data-metodo-simulado="pix"' in _comprar_html
      and "Pagamento simulado, sem dinheiro real" not in _comprar_html)
os.environ["MP_ACCESS_TOKEN_TESTE"] = "TEST-token-de-teste"
os.environ["MP_PUBLIC_KEY_TESTE"] = "TEST-public-key"
check("MP teste: ativo só com token + public key do ambiente",
      mp_mod.ativo() and mp_mod.public_key() == "TEST-public-key")
check("MP teste: notification_url exata do servidor do William",
      mp_mod.NOTIFICATION_URL
      == "https://wfsvp.onrender.com/checkout_trasparente/notificacoes")

_mp_criados = []
_mp_estado = {"status": "pending"}

def _mp_criar_mock(corpo, idempotencia="", device_id="", token=""):
    _mp_criados.append({"corpo": corpo, "idempotencia": idempotencia,
                        "device_id": device_id})
    return {"id": 123456788 + len(_mp_criados),
            "status": _mp_estado["status"],
            "external_reference": corpo["external_reference"],
            "transaction_amount": corpo["transaction_amount"],
            "point_of_interaction": {"transaction_data": {
                "qr_code": "pix-copia-e-cola-teste",
                "qr_code_base64": "iVBORw0KGgo=",
                "ticket_url": "https://mp.test/ticket"}}}

def _mp_consultar_mock(pagamento_id, token=""):
    corpo = _mp_criados[-1]["corpo"]
    resposta = {"id": int(pagamento_id), "status": _mp_estado["status"],
            "external_reference": corpo["external_reference"],
            "transaction_amount": corpo["transaction_amount"]}
    if _mp_estado.get("date_approved"):
        resposta["date_approved"] = _mp_estado["date_approved"]
    return resposta

mp_mod.criar_pagamento = _mp_criar_mock
mp_mod.consultar_pagamento = _mp_consultar_mock
mp_mod.recebedor_conta = lambda *a, **k: {"nome": "Empresa Exemplo",
                                  "conta": "EMPRESA_EXEMPLO"}
check("Pix: recebedor lido do copia e cola (nome 59, cidade 60)",
      mp_mod.recebedor_do_qr(
          "00020126250014br.gov.bcb.pix0136abc520400005303986"
          "54040.505802BR5915EMPRESA EXEMPLO6009SAO PAULO62070503***")
      == {"nome": "EMPRESA EXEMPLO", "cidade": "SAO PAULO"}
      and mp_mod.dados_recebedor("sem-emv")["nome"]
          == "Empresa Exemplo")

mp_cli = app.test_client()
mp_cli.post("/api/conta/registrar", json={
    "nome": "MP Teste", "usuario": "mp@familia.com",
    "senha": "segredo123", "avatar": "avatar-05"})
html_mp = mp_cli.get("/carteira").get_data(as_text=True)
check("MP teste: Carteira carrega SDK + public key, sem token",
      "sdk.mercadopago.com/js/v2" in html_mp
      and "TEST-public-key" in html_mp
      and "TEST-token-de-teste" not in html_mp
      and "Mercado Pago em modo teste" not in html_mp
      and "dados-salvos-aviso" not in html_mp
      and "Dados salvos na sua conta" not in html_mp)
check("MP teste: botão Pagar nosso nunca some no checkout",
      'confirmar.classList.add("oculto")' not in _loja_js
      and "function mostrarBotaoPagar()" in _loja_js
      and 'data-metodo-mp="pix"' in html_mp
      and 'id="modal-confirmar"' in html_mp
      and "Erro do Mercado Pago: " in _loja_js)
check("MP teste: sem Pix/cartão do Brick, compra é recusada",
      mp_cli.post("/api/loja/comprar",
                  json={**DADOS_COMPRA,
                        "itens": {"saldo-10": 1}}).status_code == 400)
resp_pix = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "itens": {"saldo-10": 1},
    "device_id": "device-teste-123",
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "mp@familia.com"}}})
dados_pix = resp_pix.get_json()
check("MP teste: Pix pendente gera QR e NÃO credita saldo",
      resp_pix.status_code == 200 and not dados_pix["ok"]
      and dados_pix["status_pagamento"] == "pending"
      and dados_pix["pix"]["qr_code"] == "pix-copia-e-cola-teste"
      and dados_pix["pix"]["recebedor"]["nome"] == "Empresa Exemplo"
      and "de teste" not in dados_pix["mensagem"]
      and "Pix copia e cola de teste" not in html_mp
      and 'id="mp-pix-recebedor"' in html_mp
      and "pix-gerado" in _loja_js
      and dados_pix["saldo"] == 1000
      and mp_cli.get("/api/conta/eu").get_json()
          ["conta"]["perfil"]["saldo"] == 1000)
corpo_mp = _mp_criados[-1]["corpo"]
check("MP teste: corpo leva notification_url exata, device e valor",
      corpo_mp["notification_url"]
      == "https://wfsvp.onrender.com/checkout_trasparente/notificacoes"
      and corpo_mp["transaction_amount"] == 10.0
      and corpo_mp["description"] == "Cartão Passaporte R$ 10,00"
      and corpo_mp["additional_info"]["items"][0]["title"]
          == "Cartão Passaporte R$ 10,00"
      and corpo_mp["additional_info"]["items"][0]["id"]
          == "cartao-passaporte-10"
      and corpo_mp["payment_method_id"] == "pix"
      and _mp_criados[-1]["device_id"] == "device-teste-123"
      and dados_pix["back_urls"]["success"].endswith(
          "/carteira?pagamento=sucesso#comprar"))
resp_poll = mp_cli.get("/api/loja/pagamento/123456789").get_json()
check("MP teste: polling pendente continua sem creditar",
      not resp_poll["ok"] and resp_poll["saldo"] == 1000)
_mp_estado["status"] = "approved"
resp_ok = mp_cli.get("/api/loja/pagamento/123456789").get_json()
check("MP teste: approved consultado credita o saldo",
      resp_ok["ok"] and resp_ok["saldo"] == 2000
      and "Mercado Pago aprovado" in resp_ok["mensagem"]
      and "de teste" not in resp_ok["mensagem"])
resp_rep = mp_cli.get("/api/loja/pagamento/123456789").get_json()
check("MP teste: approved de novo não credita duas vezes",
      resp_rep["ok"] and resp_rep["repetida"] and resp_rep["ja_processado"]
      and resp_rep["saldo"] == 2000)
_mp_estado["status"] = "rejected"
resp_cartao = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 3000,
    "pagamento_mp": {"payment_method_id": "visa",
                     "token": "token-cartao-teste",
                     "installments": 1, "issuer_id": "25",
                     "payer": {"email": "mp@familia.com"}}}).get_json()
check("MP teste: cartão recusado não credita saldo",
      not resp_cartao["ok"]
      and resp_cartao["status_pagamento"] == "rejected"
      and resp_cartao["saldo"] == 2000
      and _mp_criados[-1]["corpo"]["token"] == "token-cartao-teste")
_mp_estado["status"] = "approved"
resp_cartao_ok = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 3000,
    "pagamento_mp": {"payment_method_id": "visa",
                     "token": "token-cartao-teste",
                     "installments": 1, "issuer_id": "25",
                     "payer": {"email": "mp@familia.com"}}}).get_json()
check("MP teste: cartão approved credita na hora (consultando)",
      resp_cartao_ok["ok"] and resp_cartao_ok["saldo"] == 5000)
# CPF salvo cifrado: próxima compra só com a máscara, sem redigitar.
_mp_estado["status"] = "pending"
resp_mascara = mp_cli.post("/api/loja/comprar", json={
    "nome": DADOS_COMPRA["nome"], "cpf": "***.***.***-25",
    "telefone": DADOS_COMPRA["telefone"], "valor_centavos": 1000,
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "mp@familia.com"}}})
check("MP teste: CPF salvo sem máscara usa banco, sem redigitar",
      resp_mascara.status_code == 200
      and _mp_criados[-1]["corpo"]["payer"]["identification"]["number"]
          == "52998224725"
      and "529.982.247-25" in resp_mascara.get_data(as_text=True)
      and "***.***.***-25" not in resp_mascara.get_data(as_text=True)
      and "cpf_cifrado" not in resp_mascara.get_data(as_text=True))
# Expiração de 15 minutos: corpo MP, contador na tela, expirado
# não credita e dá para gerar um novo pagamento.
import time as _time_mod
from datetime import datetime as _dt_mod
_exp_iso = _mp_criados[-1]["corpo"].get("date_of_expiration", "")
_exp_epoch = int(_dt_mod.fromisoformat(_exp_iso).timestamp())
check("MP expiração: date_of_expiration é daqui a 15 minutos",
      14 * 60 < _exp_epoch - int(_time_mod.time()) <= 15 * 60
      and dados_pix.get("expiracao_segundos") == 900
      and dados_pix.get("expira_em", 0) > int(_time_mod.time()))
check("MP expiração: contador e gerar novo estão no checkout",
      'id="mp-expiracao"' in html_mp
      and "Este pagamento expira em" in _loja_js
      and "Gerar novo pagamento" in _loja_js
      and "expirarPagamentoMP" in _loja_js)
_conta_mp = _banco_mod.get_banco().buscar_conta("mp@familia.com") \
    if "_banco_mod" in globals() else None
from servidor import banco as _banco_exp, carteira as _cart_exp
_conta_mp = _banco_exp.get_banco().buscar_conta("mp@familia.com")
_cart_mp = _cart_exp.garantir_carteira(_conta_mp)
_cart_mp["pagamentos_mp"][-1]["expira_em"] = int(_time_mod.time()) - 1
_cart_exp._salvar(_cart_mp, _conta_mp)
_id_expirado = dados_pix["pagamento_id"]
# O último criado é o da máscara; expira ele e consulta.
_resp_exp = mp_cli.get(
    "/api/loja/pagamento/"
    + str(_cart_mp["pagamentos_mp"][-1]["pagamento_id"])).get_json()
check("MP expiração: expirado não credita saldo",
      not _resp_exp["ok"] and _resp_exp.get("expirado")
      and _resp_exp["status_pagamento"] == "expired"
      and _resp_exp["saldo"] == 5000
      and "Gere um novo" in _resp_exp["mensagem"])
_resp_novo = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 1000,
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "mp@familia.com"}}}).get_json()
check("MP expiração: depois de expirar gera novo pagamento",
      not _resp_novo["ok"]
      and _resp_novo["pagamento_id"]
          != _cart_mp["pagamentos_mp"][-1]["pagamento_id"]
      and _resp_novo["expira_em"] > int(_time_mod.time()) + 14 * 60
      and _resp_novo["pix"]["qr_code"])
# Aprovado só depois do prazo também não credita.
_cart_mp = _cart_exp.garantir_carteira(_conta_mp)
_cart_mp["pagamentos_mp"][-1]["expira_em"] = int(_time_mod.time()) - 60
_cart_exp._salvar(_cart_mp, _conta_mp)
_mp_estado["status"] = "approved"
_mp_estado["date_approved"] = _dt_mod.now(
    _dt_mod.now().astimezone().tzinfo).isoformat()
_resp_tarde = mp_cli.get(
    "/api/loja/pagamento/" + str(_resp_novo["pagamento_id"])).get_json()
check("MP expiração: approved depois do prazo não credita",
      not _resp_tarde["ok"] and _resp_tarde.get("expirado")
      and _resp_tarde["saldo"] == 5000)
_mp_estado.pop("date_approved", None)
_mp_estado["status"] = "pending"
# Cartão de crédito só acima de R$ 10,00: R$ 10,00 exato barra
# no servidor (sem criar pagamento), R$ 10,01 passa.
_mp_estado["status"] = "approved"
_criados_antes = len(_mp_criados)
_resp_min = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 1000,
    "pagamento_mp": {"payment_method_id": "visa",
                     "token": "token-cartao-teste",
                     "installments": 1, "issuer_id": "25",
                     "payer": {"email": "mp@familia.com"}}})
check("cartão: R$ 10,00 exato é barrado, só Pix",
      _resp_min.status_code == 400
      and "só acima de R$ 10,00" in _resp_min.get_json()["error"]
      and len(_mp_criados) == _criados_antes
      and 'id="checkout-cartao-minimo"' in html_mp
      and "Cartão de crédito só acima de R$ 10,00" in html_mp
      and "aplicarMinimoCartao" in _loja_js)
_resp_acima = mp_cli.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "valor_centavos": 1001,
    "pagamento_mp": {"payment_method_id": "visa",
                     "token": "token-cartao-teste",
                     "installments": 1, "issuer_id": "25",
                     "payer": {"email": "mp@familia.com"}}}).get_json()
check("cartão: acima de R$ 10,00 (R$ 10,01) passa",
      _resp_acima["ok"] and _resp_acima["saldo"] == 6001)
_mp_estado["status"] = "pending"
# Registro antigo só com máscara: nunca pede editar.
mig_cli = app.test_client()
mig_cli.post("/api/conta/registrar", json={
    "nome": "Migra Teste", "usuario": "migra@familia.com",
    "senha": "segredo123", "avatar": "avatar-05"})
from servidor import banco as _banco_mod, carteira as _cart_mod
_conta_mig = _banco_mod.get_banco().buscar_conta("migra@familia.com")
_cart_mig = _cart_mod.garantir_carteira(_conta_mig)
_cart_mig["dados_compra"] = {"nome": "Migra Teste",
    "cpf_mascarado": "***.***.***-25", "telefone": "16999998888"}
_cart_mod._salvar(_cart_mig, _conta_mig)
resp_mig = mig_cli.post("/api/loja/comprar", json={
    "nome": "Migra Teste", "cpf": "***.***.***-25",
    "telefone": "(16) 99999-8888", "valor_centavos": 1000,
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "migra@familia.com"}}})
check("MP teste: registro antigo não pede CPF, usa documento teste",
      resp_mig.status_code == 200
      and bool(resp_mig.get_json().get("pix"))
      and _mp_criados[-1]["corpo"]["payer"]["identification"]["number"]
          == "12345678909")
# CPF inteiro em qualquer campo do banco: usa sem pedir de novo.
_leg_cli = app.test_client()
_leg_cli.post("/api/conta/registrar", json={
    "nome": "Legado Teste", "usuario": "legado@familia.com",
    "senha": "segredo123", "avatar": "avatar-05"})
_conta_leg = _banco_mod.get_banco().buscar_conta("legado@familia.com")
_conta_leg.setdefault("perfil", {})["documento"] = DADOS_COMPRA["cpf"]
_banco_mod.get_banco().salvar_conta(_conta_leg)
_cart_leg = _cart_mod.garantir_carteira(_conta_leg)
_cart_leg["dados_compra"] = {"nome": "Legado Teste",
    "cpf_mascarado": "***.***.***-25", "telefone": "16999998888"}
_cart_mod._salvar(_cart_leg, _conta_leg)
_pub_leg = _cart_mod.carteira_publica(_conta_leg)["dados_compra"]
check("CPF inteiro em outro campo: mostrado sem máscara",
      _pub_leg["cpf_salvo"] and _pub_leg["cpf"] == DADOS_COMPRA["cpf"]
      and _pub_leg["cpf_mascarado"] == DADOS_COMPRA["cpf"])
_resp_leg = _leg_cli.post("/api/loja/comprar", json={
    "nome": "Legado Teste", "cpf": "",
    "telefone": "(16) 99999-8888", "valor_centavos": 1000,
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "legado@familia.com"}}})
check("CPF do banco: pagamento com campo vazio não pede CPF",
      _resp_leg.status_code == 200
      and bool(_resp_leg.get_json().get("pix")))
_loja_js = open("static/js/loja.js", encoding="utf-8").read()
check("CPF salvo: checkout só leitura, sem pedir edição",
      "campoCpf.readOnly = true" in _loja_js
      and "uma única vez" not in _loja_js
      and "só desta vez" not in _loja_js
      and "dados-salvos-aviso" not in _loja_js)
_base_css_checkout = open("static/css/base.css", encoding="utf-8").read()
check("checkout: Voltar e Pagar um debaixo do outro, largura total",
      ".checkout-botoes{position:sticky!important;bottom:0;z-index:3;"
      "display:grid!important;grid-template-columns:1fr;" in _base_css_checkout
      and ".checkout-botoes #modal-confirmar{order:3;width:100%;"
          "min-height:58px}" in _base_css_checkout
      and ".checkout-botoes #modal-cancelar{order:4;width:100%;"
          "min-height:58px}" in _base_css_checkout)
check("approved: tela 👍 com som, saldo novo e checkout desaparece",
      "👍" in html_mp and "Pagamento aprovado" in html_mp
      and 'id="modal-sucesso-saldo"' in html_mp
      and "function somPagamentoAprovado()" in _loja_js
      and "somPagamentoAprovado();" in _loja_js
      and "atualizarSaldoTopo(saldoAgora)" in _loja_js
      and 'classList.add("pagamento-aprovado")' in _loja_js
      and 'classList.add("desaparecendo")' in _loja_js
      and "fecharModal(true)" in _loja_js
      and ".checkout-caixa.pagamento-aprovado .checkout-botoes"
          in _base_css_checkout)
_admin_js_cpf = open("static/js/admin.js", encoding="utf-8").read()
check("admin CPF sem máscara",
      '["CPF", j.cpf' in _admin_js_cpf
      and "CPF (mascarado)" not in _admin_js_cpf)
# Configuração no admin + saldo em tempo real do jogador.
adm_cfg = app.test_client()
check("admin configuração: sem login retorna 401",
      adm_cfg.get("/api/admin/configuracao").status_code == 401)
adm_cfg.post("/api/admin/entrar", json={"senha": SENHA_ADMIN_FIXA})
cfg = adm_cfg.get("/api/admin/configuracao").get_json()["configuracao"]
mp_cfg = cfg["mercadopago"]
check("admin configuração: MP teste, variáveis e webhook sem valores",
      mp_cfg["modo"] == "teste" and mp_cfg["ativo"]
      and [v["nome"] for v in mp_cfg["variaveis"]]
          == ["MP_ACCESS_TOKEN_TESTE", "MP_PUBLIC_KEY_TESTE"]
      and all(v["configurada"] for v in mp_cfg["variaveis"])
      and mp_cfg["webhook_url"]
          == "https://wfsvp.onrender.com/checkout_trasparente/notificacoes"
      and "token-teste-local" not in str(cfg)
      and "public-key-teste-local" not in str(cfg))
check("admin jogadores já traz a configuração junto",
      adm_cfg.get("/api/admin/jogadores").get_json()
          ["configuracao"]["mercadopago"]["modo"] == "teste")
os.environ.pop("MP_ACCESS_TOKEN_TESTE", None)
os.environ.pop("MP_PUBLIC_KEY_TESTE", None)
mp_sim = adm_cfg.get("/api/admin/configuracao").get_json() \
    ["configuracao"]["mercadopago"]
check("admin configuração: sem variáveis mostra simulação",
      mp_sim["modo"] == "simulacao" and not mp_sim["ativo"]
      and not any(v["configurada"] for v in mp_sim["variaveis"]))

jog_tempo = app.test_client()
jog_tempo.post("/api/conta/registrar", json={
    "nome": "Tempo Real", "usuario": "tempo@familia.com",
    "senha": "segredo123"})
check("saldo tempo real: começa R$ 10,00",
      jog_tempo.get("/api/conta/saldo").get_json()
          ["saldo_centavos"] == 1000)
adm_cfg.post("/api/admin/ajustar", json={
    "usuario": "tempo@familia.com", "campo": "saldo",
    "operacao": "adicionar", "valor": 2500})
saldo_depois = jog_tempo.get("/api/conta/saldo").get_json()
check("saldo tempo real: admin adicionou, jogador vê sem recarregar",
      saldo_depois["saldo_centavos"] == 3500
      and saldo_depois["saldo_total_centavos"] == 3500
      and saldo_depois["saldo_formatado"] == "R$ 35,00")
check("saldo tempo real: sem login retorna 401",
      app.test_client().get("/api/conta/saldo").status_code == 401)
comum_js = open("static/js/comum.js", encoding="utf-8").read()
check("saldo tempo real: telas consultam a cada 2 segundos",
      "/api/conta/saldo" in comum_js
      and "setInterval(consultarSaldoTempoReal, 2000)" in comum_js)
admin_html = open("telas/admin.html", encoding="utf-8").read()
check("admin tem seção Configuração na tela",
      'id="admin-configuracao"' in admin_html
      and "Configuração" in admin_html)
# Credenciais MP pelo admin: colar texto ou upload de txt, salvo
# cifrado no banco (Mongo em produção; aqui o banco de teste),
# nunca devolvendo valores; ambiente tem prioridade.
import io as _io
_txt_mp = ('{"access_token": "TEST-1111111111111111-010100-'
           'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-111111111", '
           '"public_key": "TEST-bbbbbbbb-2222-3333-4444-'
           '555555555555", "token_type": "bearer"}')
check("MP txt admin: sem login não salva",
      app.test_client().post(
          "/api/admin/configuracao/mercadopago",
          json={"texto": _txt_mp}).status_code == 401)
resp_txt = adm_cfg.post("/api/admin/configuracao/mercadopago",
                        json={"texto": _txt_mp})
cfg_txt = resp_txt.get_json()["configuracao"]["mercadopago"]
check("MP txt admin: colar retorno salva e ativa sem mostrar valores",
      resp_txt.status_code == 200 and cfg_txt["modo"] == "teste"
      and cfg_txt["ativo"] and cfg_txt["salvas_no_banco"]
      and all(v["configurada"] and v["fonte"] == "salva no banco"
              for v in cfg_txt["variaveis"])
      and "aaaaaaaaaaaaaaaa" not in resp_txt.get_data(as_text=True)
      and "bbbbbbbb" not in resp_txt.get_data(as_text=True)
      and mp_mod.ativo())
from servidor import banco as _banco_mod
_doc_cfg = _banco_mod.get_banco().buscar_configuracao()
check("MP txt admin: no banco fica cifrado, nunca em claro",
      _doc_cfg and "aaaaaaaaaaaaaaaa" not in str(_doc_cfg)
      and "bbbbbbbb" not in str(_doc_cfg)
      and bool(_doc_cfg.get("access_token_cifrado")))
check("MP txt admin: texto sem credenciais é recusado",
      adm_cfg.post("/api/admin/configuracao/mercadopago",
                   json={"texto": "nada aqui"}).status_code == 400)
resp_up = adm_cfg.post(
    "/api/admin/configuracao/mercadopago",
    data={"arquivo": (_io.BytesIO(
        b"MP_ACCESS_TOKEN_TESTE=TEST-9999999999999999-020200-"
        b"cccccccccccccccccccccccccccccccc-999999999\n"
        b"MP_PUBLIC_KEY_TESTE=TEST-dddddddd-7777-8888-9999-"
        b"000000000000\n"), "credenciais.txt")},
    content_type="multipart/form-data")
check("MP txt admin: upload de txt salva e troca as salvas",
      resp_up.status_code == 200
      and resp_up.get_json()["configuracao"]["mercadopago"]["ativo"]
      and "cccccccc" not in resp_up.get_data(as_text=True)
      and mp_mod.access_token().startswith("TEST-9999"))
check("MP txt admin: upload que não é txt é recusado",
      adm_cfg.post(
          "/api/admin/configuracao/mercadopago",
          data={"arquivo": (_io.BytesIO(b"x"), "foto.png")},
          content_type="multipart/form-data").status_code == 400)
check("MP txt admin: txt gigante é recusado",
      adm_cfg.post(
          "/api/admin/configuracao/mercadopago",
          data={"arquivo": (_io.BytesIO(b"x" * 70000),
                             "grande.txt")},
          content_type="multipart/form-data").status_code == 400)
os.environ["MP_ACCESS_TOKEN_TESTE"] = "TEST-do-ambiente"
check("MP txt admin: ambiente tem prioridade sobre o salvo",
      mp_mod.access_token() == "TEST-do-ambiente")
os.environ.pop("MP_ACCESS_TOKEN_TESTE", None)
resp_apaga = adm_cfg.post(
    "/api/admin/configuracao/mercadopago/apagar", json={})
check("MP txt admin: apagar salvas volta pra simulação",
      resp_apaga.status_code == 200
      and resp_apaga.get_json()["configuracao"]["mercadopago"]
          ["modo"] == "simulacao"
      and not mp_mod.ativo())
_admin_js = open("static/js/admin.js", encoding="utf-8").read()
check("MP txt admin: tela tem colar, enviar txt e apagar salvas",
      "admin-mp-texto" in _admin_js
      and "admin-mp-arquivo" in _admin_js
      and "btn-admin-mp-apagar" in _admin_js)

# Live na mesa: presença + sinalização WebRTC só entre humanos
# da mesma mesa; vídeo nunca passa pelo servidor.
live_a = app.test_client()
live_b = app.test_client()
live_a.post("/api/conta/registrar", json={
    "nome": "Live Um", "usuario": "live1@teste.com",
    "senha": "senha-teste-1"})
live_b.post("/api/conta/registrar", json={
    "nome": "Live Dois", "usuario": "live2@teste.com",
    "senha": "senha-teste-2"})
_sala_live = live_a.post("/api/criar-sala", json={}).get_json()
_code_live = _sala_live["code"]
_id_a = _sala_live["player_id"]
_id_b = live_b.post("/api/entrar",
                    json={"code": _code_live}).get_json()["player_id"]
check("Live: sem login não anuncia presença",
      app.test_client().post("/api/live", json={
          "code": _code_live, "player_id": _id_a,
          "ativo": True}).status_code == 401)
check("Live: sinal com Live desligado é recusado",
      live_a.post("/api/live/sinal", json={
          "code": _code_live, "player_id": _id_a, "para": _id_b,
          "tipo": "offer", "dados": {"sdp": "x"}}).status_code == 409)
live_a.post("/api/live", json={"code": _code_live,
                               "player_id": _id_a, "ativo": True})
_pres = live_b.post("/api/live", json={
    "code": _code_live, "player_id": _id_b, "ativo": True}).get_json()
check("Live: presença mostra os dois da mesa",
      sorted(_pres["live"]) == sorted([_id_a, _id_b]))
check("Live: offer chega só pro destinatário e consome",
      live_a.post("/api/live/sinal", json={
          "code": _code_live, "player_id": _id_a, "para": _id_b,
          "tipo": "offer",
          "dados": {"type": "offer", "sdp": "sdp-teste"}}).status_code == 200
      and live_b.get(f"/api/live/sinais?code={_code_live}"
                     f"&player_id={_id_b}").get_json()["sinais"]
          == [{"de": _id_a, "tipo": "offer",
               "dados": {"type": "offer", "sdp": "sdp-teste"}}]
      and live_b.get(f"/api/live/sinais?code={_code_live}"
                     f"&player_id={_id_b}").get_json()["sinais"] == [])
check("Live: sinal pra fora da mesa/robô é recusado",
      live_a.post("/api/live/sinal", json={
          "code": _code_live, "player_id": _id_a, "para": "ninguem",
          "tipo": "ice", "dados": {}}).status_code == 404)
live_b.post("/api/live", json={"code": _code_live,
                               "player_id": _id_b, "ativo": False})
check("Live: desligar sai da presença",
      live_a.get(f"/api/live/sinais?code={_code_live}"
                 f"&player_id={_id_a}").get_json()["live"] == [_id_a])
_mesa_html = open("telas/mesa.html", encoding="utf-8").read()
_live_js = open("static/js/live.js", encoding="utf-8").read()
check("Live: botão flutuante, câmera e ampliar na tela da mesa",
      'id="btn-live-flutuante"' in _mesa_html
      and 'id="live-ampliado"' in _mesa_html
      and 'class="live-ampliado-assento"' in _mesa_html
      and 'class="live-ampliado-anel"' in _mesa_html
      and 'class="live-ampliado-placa"' in _mesa_html
      and 'id="live-ampliado-saldo"' in _mesa_html
      and 'draggable="false"' in _mesa_html
      and ".live-ampliado-anel{position:relative" in open(
          "static/css/base.css", encoding="utf-8").read()
      and "aspect-ratio:4/5" in open(
          "static/css/base.css", encoding="utf-8").read()
      and "live-ampliado-saldo" in _live_js
      and "getUserMedia" in _live_js
      and "RTCPeerConnection" in _live_js
      and "width: 320, height: 240" in _live_js
      and "frameRate: 15" in _live_js
      and "echoCancellation: true" in _live_js
      and "noiseSuppression: true" in _live_js
      and "autoGainControl: true" in _live_js
      and 'id="btn-live-mudo"' in _mesa_html
      and "microfoneMutado" in _live_js
      and "t.enabled = !microfoneMutado" in _live_js
      and "video.muted = video.dataset.liveVideo === String(meuId)" in _live_js
      and "pointer-events:auto" in open(
          "static/css/base.css", encoding="utf-8").read()
      and "overscroll-behavior-y:none" in open(
          "static/css/base.css", encoding="utf-8").read())


# Áudio do chat via Cloudinary (opcional) + pull-to-refresh fora
# de TODAS as telas.
import io as _io
from servidor import cloudinary_audio as _cloud
for _v in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_UPLOAD_PRESET",
           "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
    os.environ.pop(_v, None)
_cloud.apagar_credenciais_salvas()
check("Cloudinary: sem configurar fica sem áudio",
      not _cloud.ativo()
      and not _cloud.status_configuracao()["ativo"])
_resp_sem = live_a.post("/api/chat/audio", data={
    "code": _code_live, "player_id": _id_a, "duracao": "3",
    "audio": (_io.BytesIO(b"audio-falso"), "audio.webm",
              "audio/webm")}, content_type="multipart/form-data")
check("Cloudinary: sem configurar, áudio recusado discreto 409",
      _resp_sem.status_code == 409
      and "Cloudinary" in _resp_sem.get_json()["error"])
# admin salva credenciais (colar) cifradas, sem vazar valores
adm_cloud = app.test_client()
adm_cloud.post("/api/admin/entrar", json={"senha": _senha_admin_teste})     if False else None
_resp_cloud = adm_cfg.post("/api/admin/configuracao/cloudinary", json={
    "texto": "cloud_name=minha-nuvem upload_preset=preset-teste"})
check("Cloudinary admin: salvar colado liga o áudio sem vazar",
      _resp_cloud.status_code == 200
      and _cloud.ativo()
      and "minha-nuvem" not in _resp_cloud.get_data(as_text=True)
      and "preset-teste" not in _resp_cloud.get_data(as_text=True)
      and _resp_cloud.get_json()["configuracao"]["cloudinary"]["ativo"])
# upload mockado: áudio entra no chat com URL pra tocar
_cloud_original = _cloud.upload_audio
_cloud.upload_audio = lambda dados, nome="a.webm", mime="audio/webm": \
    "https://res.cloudinary.com/minha-nuvem/video/upload/audio.webm"
try:
    _resp_audio = live_a.post("/api/chat/audio", data={
        "code": _code_live, "player_id": _id_a, "duracao": "4",
        "audio": (_io.BytesIO(b"audio-falso"), "audio.webm",
                  "audio/webm")}, content_type="multipart/form-data")
finally:
    _cloud.upload_audio = _cloud_original
_chat_audio = (_resp_audio.get_json() or {}).get("chat") or []
check("Cloudinary: áudio enviado entra no chat pra tocar",
      _resp_audio.status_code == 200 and _chat_audio
      and _chat_audio[-1].get("audio_url", "").startswith(
          "https://res.cloudinary.com/")
      and _chat_audio[-1].get("duracao") == 4
      and _chat_audio[-1].get("id")
      and _chat_audio[-1].get("player_id") == _id_a)
_mesa_js_push = open("static/js/mesa.js", encoding="utf-8").read()
check("push áudio: novo de outro jogador notifica nome+foto, toque toca",
      "notificarAudioMesa" in _comum_js
      and "enviou um áudio" in _comum_js
      and "mensagem.foto" in _comum_js
      and "ouvir_audio=" in _comum_js
      and "audiosConhecidos" in _mesa_js_push
      and "m.player_id !== meuId" in _mesa_js_push
      and "audioParaTocar" in _mesa_js_push
      and "tocarAudioBotao" in _mesa_js_push
      and "dados.image" in _sw_js)
check("Cloudinary: arquivo que não é áudio é recusado",
      live_a.post("/api/chat/audio", data={
          "code": _code_live, "player_id": _id_a,
          "audio": (_io.BytesIO(b"x"), "x.txt", "text/plain")},
          content_type="multipart/form-data").status_code == 400)
# MP salvo não apaga Cloudinary e vice-versa
check("Cloudinary: apagar salvas desliga sem quebrar MP",
      adm_cfg.post("/api/admin/configuracao/cloudinary/apagar",
                   json={}).status_code == 200 and not _cloud.ativo())
# Caminho principal: cloud_name + API key + secret, SEM preset.
# Mesmo com preset preenchido errado, o assinado manda.
import hashlib as _hashlib
os.environ.update({
    "CLOUDINARY_CLOUD_NAME": "minha-nuvem",
    "CLOUDINARY_API_KEY": "chave-teste",
    "CLOUDINARY_API_SECRET": "segredo-teste",
    "CLOUDINARY_UPLOAD_PRESET": "valor-errado-no-preset"})
_status_assinado = _cloud.status_configuracao()
_captura_cloud = {}
class _RespCloud:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self):
        return (b'{"secure_url":"https://res.cloudinary.com/'
                b'minha-nuvem/video/upload/audio.webm"}')
def _urlopen_cloud(req, timeout=0):
    _captura_cloud["url"] = req.full_url
    _captura_cloud["corpo"] = req.data
    return _RespCloud()
_urlopen_original = _cloud.urllib.request.urlopen
_cloud.urllib.request.urlopen = _urlopen_cloud
try:
    _url_assinada = _cloud.upload_audio(b"audio-falso")
finally:
    _cloud.urllib.request.urlopen = _urlopen_original
_corpo_cloud = _captura_cloud.get("corpo", b"").decode(
    "utf-8", "replace")
import re as _re_cloud
_ts_cloud = _re_cloud.search(
    r'name="timestamp"\r\n\r\n(\d+)', _corpo_cloud)
_assinatura_esperada = _hashlib.sha1(
    (f"folder=poker-audios&timestamp={_ts_cloud.group(1)}"
     "segredo-teste").encode()).hexdigest() if _ts_cloud else ""
_admin_js_cloud = open("static/js/admin.js", encoding="utf-8").read()
check("Cloudinary assinado sem preset: key+secret mandam",
      _cloud.ativo() and _cloud.caminho() == "assinado"
      and _status_assinado["caminho"] == "assinado"
      and "sem preset" in _status_assinado["caminho_rotulo"]
      and any(v["nome"] == "CLOUDINARY_UPLOAD_PRESET"
              and v["opcional"]
              for v in _status_assinado["variaveis"])
      and _url_assinada.startswith("https://res.cloudinary.com/")
      and _captura_cloud.get("url") ==
          "https://api.cloudinary.com/v1_1/minha-nuvem/video/upload"
      and 'name="api_key"' in _corpo_cloud
      and "chave-teste" in _corpo_cloud
      and 'name="signature"' in _corpo_cloud
      and _assinatura_esperada in _corpo_cloud
      and 'name="upload_preset"' not in _corpo_cloud
      and "valor-errado-no-preset" not in _corpo_cloud
      and "segredo-teste" not in _corpo_cloud
      and "sem preset" in _admin_js_cloud
      and "não é API Key nem API Secret" in _admin_js_cloud)
for _v in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_UPLOAD_PRESET",
           "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
    os.environ.pop(_v, None)
check("Cloudinary: tirar key+secret volta sem áudio",
      not _cloud.ativo())
_css = open("static/css/base.css", encoding="utf-8").read()
_mesa_js = open("static/js/mesa.js", encoding="utf-8").read()
check("Pull-to-refresh fora de TODAS as telas, rolagem preservada",
      "html,body{overscroll-behavior-y:none}" in _css
      and "html:has(#mesa-wrap),body:has(#mesa-wrap)" not in _css)
check("Áudio dentro das mensagens/chat, Live sem botão de áudio do lado",
      'class="mesa-acoes-flutuantes"' in _mesa_html
      and _mesa_html.index('id="painel-chat"')
          < _mesa_html.index('id="btn-chat-audio"')
      and _mesa_html.index('id="chat-texto"')
          < _mesa_html.index('id="btn-chat-audio"')
      and "audio-flutuante" not in _mesa_html
      and "MediaRecorder" in _mesa_js
      and "/api/chat/audio" in _mesa_js
      and "chat-audio-ouvir" in _mesa_js
      and "data-audio-url" in _mesa_js
      and ".mesa-acoes-flutuantes" in _css
      and ".chat-audio-btn" in _css
      and ".audio-flutuante" not in _css)

check("Áudio igual WhatsApp: segurar grava, soltar envia, máx. 10s",
      "AUDIO_MAX_MS = 10000" in _mesa_js
      and 'addEventListener("pointerdown"' in _mesa_js
      and 'addEventListener("pointerup", soltarAudio)' in _mesa_js
      and "mostrarTimerAudio" in _mesa_js and "0:10" in _mesa_js
      and "setTimeout(pararGravacao, AUDIO_MAX_MS)" in _mesa_js
      and "60000" not in _mesa_js
      and "touch-action:none" in _css)

_live_js = open("static/js/live.js", encoding="utf-8").read()
check("Live arrastável; áudio no chat nunca move, timer no chat",
      "poker-live-posicao" in _live_js and "suprimirCliqueLive" in _live_js
      and "arrastouLive" in _live_js
      and 'localStorage.removeItem("poker-audio-posicao")' in _mesa_js
      and "colocarBotaoAudio" not in _mesa_js
      and "mostrarTimerAudio" in _mesa_js and "0:10" in _mesa_js
      and "Fixo sempre: mover o dedo não move o botão nem cancela" in _mesa_js
      and ".live-flutuante.posicionado" in _css
      and ".chat-audio-btn.posicionado" not in _css
      and ".chat-audio-btn.arrastando" not in _css
      and ".chat-audio-btn:active{transform:none}" in _css
      and ".audio-status-flutuante" not in _css)

check("Minhas cartas na frente do centro/pote em todas as ruas",
      "#assentos .assento.eu{z-index:10}" in _css
      and "#assentos .assento.eu .cartas-heroi{z-index:12" in _css)
check("Na minha vez minhas cartas crescem e brilham",
      "#assentos .assento.eu.minha-vez .cartas-heroi" in _css
      and "scale(1.24)" in _css)

check("Chat sobe acima do teclado (visualViewport), editor visível",
      "visualViewport" in _mesa_js
      and "teclado-aberto" in _mesa_js
      and "--vv-altura" in _mesa_js
      and "body.teclado-aberto .painel-chat-flutuante" in _css
      and "height:calc(var(--vv-altura) - 16px)" in _css)

# Salas salvas no banco: deploy/reinício não apaga a sala.
# Cria sala, inicia a mão, simula o reinício (memória zerada) e a
# sala tem que voltar com mesmo código, jogadores, pilha e mão.
_rein = app.test_client()
assert _rein.post("/api/conta/registrar", json={
    "nome": "Reinício", "usuario": "reinicio@familia.com",
    "senha": "segredo123", "avatar": "avatar-03"}).status_code == 201
_sala_rein = _rein.post("/api/criar-sala", json={}).get_json()
_code_rein, _id_rein = _sala_rein["code"], _sala_rein["player_id"]
_rein.post("/api/chat", json={"code": _code_rein,
                              "player_id": _id_rein,
                              "text": "não some, sala!"})
_estado_rein = _rein.post("/api/iniciar", json={
    "code": _code_rein, "player_id": _id_rein}).get_json()
_room_rein = jogo.ROOMS[_code_rein]
_eu_rein = jogo.find_player(_room_rein, _id_rein)
_foto_rein = {"hand_no": _room_rein["hand_no"],
              "street": _room_rein["street"],
              "cartas": list(_eu_rein["cards"]),
              "pilha": _eu_rein["chips"],
              "jogadores": [p["id"] for p in _room_rein["players"]]}
check("sala salva no banco a cada mudança (tempo real)",
      any(s.get("code") == _code_rein
          for s in banco.get_banco().listar_salas()))
jogo.ROOMS.clear()                      # servidor caiu/reiniciou
_voltaram = salas_salvas.restaurar(forcar=True)
_room_rein = jogo.ROOMS.get(_code_rein) or {}
_eu_rein = jogo.find_player(_room_rein, _id_rein) if _room_rein else None
check("reinício: sala volta com código, jogadores, pilha e mão",
      _voltaram >= 1 and _room_rein.get("code") == _code_rein
      and _room_rein.get("hand_no") == _foto_rein["hand_no"]
      and _room_rein.get("street") == _foto_rein["street"]
      and [p["id"] for p in _room_rein["players"]]
          == _foto_rein["jogadores"]
      and _eu_rein is not None
      and _eu_rein["cards"] == _foto_rein["cartas"]
      and _eu_rein["chips"] == _foto_rein["pilha"]
      and any(m.get("text") == "não some, sala!"
              for m in _room_rein.get("chat", [])))
_estado_rein = _rein.get(
    f"/api/estado?code={_code_rein}&player_id={_id_rein}").get_json()
check("reinício: jogador volta pra mesma mesa pelo estado",
      _estado_rein.get("code") == _code_rein
      and _estado_rein.get("hand_no") == _foto_rein["hand_no"])
# sala que acabou (dono monta outra sozinho, entre mãos) sai do
# banco também e não ressuscita no próximo reinício
_sai = app.test_client()
assert _sai.post("/api/conta/registrar", json={
    "nome": "Saiu", "usuario": "saiu@familia.com",
    "senha": "segredo123", "avatar": "avatar-04"}).status_code == 201
_code_sai = _sai.post("/api/criar-sala", json={}).get_json()["code"]
_sai.post("/api/criar-sala", json={})
check("sala encerrada é apagada do banco, não ressuscita",
      _code_sai not in jogo.ROOMS
      and not any(s.get("code") == _code_sai
                  for s in banco.get_banco().listar_salas()))


# modo computador entra em todas as telas, inclusive admin no celular
_base_html = pathlib.Path("telas/base.html").read_text(encoding="utf-8")
_comum_js = pathlib.Path("static/js/comum.js").read_text(encoding="utf-8")
_admin_css = pathlib.Path("static/css/admin.css").read_text(encoding="utf-8")
check("modo computador sem bloqueio: entra também no admin pelo celular",
      "adminPequeno" not in _base_html and "adminEmTelaPequena" not in _comum_js
      and "const largo = computador;" in _comum_js
      and "largo ? VIEWPORT_COMPUTADOR : VIEWPORT_CELULAR" in _comum_js
      and 'closest?.("[data-modo-tela]")' in _comum_js
      and "btn-voltar-celular-flutuante" in _base_html)
check("admin desktop usa largura toda, sem teto de 1600px",
      "max-width:1600px" not in _admin_css
      and "grid-template-columns:220px minmax(0,1fr) 300px" in _admin_css)
check("admin celular sem modo computador continua empilhado (1 coluna)",
      "@media (max-width:720px)" in _admin_css
      and ".adm-corpo{grid-template-columns:minmax(0,1fr)" in _admin_css)
check("admin abre em modo computador ativado, outras telas sem zoom",
      'localStorage.getItem("poker-admin-modo-tela") !== "celular"' in _base_html
      and 'location.pathname === "/admin"' in _base_html
      and "CHAVE_MODO_TELA_ADMIN" in _comum_js
      and "ehTelaAdmin()" in _comum_js)
check("admin celular sem corte: centro/tabela contidos, AO VIVO/Todas inteiros",
      ".adm-corpo>*,.adm-centro>*,.adm-sidebar>*{min-width:0;max-width:100%}"
      in _admin_css
      and ".adm-live-selo{flex:none;white-space:nowrap}" in _admin_css
      and ".adm-abas{flex:none;white-space:nowrap}" in _admin_css
      and ".adm-tabela-wrap{max-width:100%;min-width:0}" in _admin_css
      and "admin.css?v=20261231-admin-jogador-proprio" in
      pathlib.Path("telas/admin.html").read_text(encoding="utf-8"))

# computador por padrão + mesa inativa para de consultar/encerrar
check("mobile sem zoom por padrão (computador só se escolheu)",
      'localStorage.getItem("poker-modo-tela") === "computador"' in _base_html
      and 'localStorage.getItem(CHAVE_MODO_TELA) === "computador"' in _comum_js
      and "maximum-scale=1, user-scalable=no" in _base_html
      and 'updateViaCache: "none"' in _comum_js
      and "controllerchange" in _comum_js
      and "poker-sem-zoom-mobile-v53" in _base_html)
_mesa_js2 = pathlib.Path("static/js/mesa.js").read_text(encoding="utf-8")
_admin_js2 = pathlib.Path("static/js/admin.js").read_text(encoding="utf-8")
check("mesa inativa/fechada para polling (5s parada, escondida/fechada para)",
      "ativa ? 450 : 5000" in _mesa_js2 and "mesaFechada = true" in _mesa_js2
      and "document.hidden" in _mesa_js2
      and "ativa ? 2000 : 10000" in _admin_js2)
_room_inat, _host_inat = jogo.make_room("Parado", 1000, usuario="parado@x.com")
_room_inat["ultima_atividade"] -= jogo.MESA_INATIVA_SEGUNDOS + 1
_enc = jogo.limpar_mesas_inativas()
check("mesa inativa entre mãos é encerrada e sai da memória",
      _room_inat in _enc and _room_inat["code"] not in jogo.ROOMS
      and _room_inat["bot_due"] == 0)
_room_ativa, _ = jogo.make_room("Jogando", 1000, usuario="jogando@x.com")
_room_ativa["street"] = "flop"
_room_ativa["ultima_atividade"] -= jogo.MESA_INATIVA_SEGUNDOS + 1
jogo.limpar_mesas_inativas()
check("mão rolando nunca é cortada pela limpeza de inativas",
      _room_ativa["code"] in jogo.ROOMS)
jogo.ROOMS.pop(_room_ativa["code"], None)

_mesa_html = pathlib.Path("telas/mesa.html").read_text(encoding="utf-8")
check("mesa sem botões duplicados Com a casa/Só jogadores (só no início)",
      "mesa-modo-casa" not in _mesa_html and "mesa-modo-jogadores" not in _mesa_html
      and "mesa-modo-casa" not in _mesa_js2 and 'id="btn-iniciar"' in _mesa_html
      and 'id="card-convite"' in _mesa_html)

# admin: valores de depósito + limpar banco mantendo saldos
_admin_js3 = pathlib.Path("static/js/admin.js").read_text(encoding="utf-8")
check("admin tem valores de depósito e limpar banco com confirmação",
      "btn-admin-deposito-salvar" in _admin_js3
      and "btn-admin-limpar-banco" in _admin_js3
      and 'confirmacao: "LIMPAR"' in _admin_js3)
from servidor import configuracao as _cfg
_db_t = banco.get_banco()
_cfg.salvar_valores_deposito([50, 1500, 2500, 4000, 6000, 20000])
check("depósito R$ 0,50 salva e reflete nos pacotes do jogador",
      [f["preco_centavos"] for f in _cfg.pacotes_saldo()]
      == [50, 1500, 2500, 4000, 6000, 20000]
      and _cfg.pacotes_saldo()[0]["nome"] == "Saldo R$ 0,50"
      and "v < 50" in _admin_js3
      and r"/^\d+\.\d{3}(\.\d{3})*$/" in _admin_js3)
_cfg.salvar_valores_deposito([300, 1000, 2000, 3000, 5000, 10000])
_contas_antes = {c["usuario"]: (c["perfil"].get("saldo"),
                                 c["perfil"].get("guardado"))
                 for c in _db_t.listar_contas()}
_res_limpar = _db_t.limpar_dados()
_contas_depois = {c["usuario"]: (c["perfil"].get("saldo"),
                                  c["perfil"].get("guardado"))
                  for c in _db_t.listar_contas()}
check("limpar banco mantém contas e saldo de cada um intacto",
      _contas_antes == _contas_depois and bool(_contas_depois)
      and _db_t.listar_salas() == []
      and (_db_t.buscar_configuracao() or {}).get(
          "valores_deposito_centavos") == [300, 1000, 2000, 3000, 5000, 10000])


_admin_html_comp = pathlib.Path("telas/admin.html").read_text(encoding="utf-8")
_admin_js_comp = pathlib.Path("static/js/admin.js").read_text(encoding="utf-8")
_admin_css_comp = pathlib.Path("static/css/admin.css").read_text(encoding="utf-8")
check("admin compartilhar flutuante WhatsApp copiar",
       "btn-adm-compartilhar" in _admin_html_comp
       and "adm-compartilhar-whatsapp" in _admin_html_comp
       and "adm-compartilhar-copiar" in _admin_html_comp
       and "https://wa.me/?text=" in _admin_js_comp
       and "navigator.clipboard.writeText(linkJogo)" in _admin_js_comp
       and ".adm-compartilhar{position:fixed" in _admin_css_comp)

# Bitly: token só do ambiente BITLY, mock da API, fallback normal.
from servidor import bitly as bitly_mod
import urllib.request as _urlreq

_bitly_cli = app.test_client()
_bitly_cli.post("/api/conta/registrar", json={
    "nome": "Bitly Teste", "usuario": "bitly@teste.local",
    "senha": "senha123", "avatar": "avatar-01"})
_link_longo = "http://localhost/mesa/ABC123"
os.environ.pop("BITLY", None)
_r = _bitly_cli.post("/api/encurtar-link", json={"url": _link_longo})
check("bitly sem variável BITLY devolve link normal (fallback)",
      _r.status_code == 200 and _r.get_json() == {
          "link": _link_longo, "encurtado": False})
os.environ["BITLY"] = "token-falso-teste"
_cabecalhos = {}


class _RespBitly:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(
            {"link": "https://bit.ly/poker-teste"}).encode()


def _urlopen_bitly(req, timeout=None):
    _cabecalhos["auth"] = req.headers.get("Authorization")
    _cabecalhos["corpo"] = json.loads(req.data.decode())
    return _RespBitly()


_urlopen_original = _urlreq.urlopen
_urlreq.urlopen = _urlopen_bitly
try:
    _r = _bitly_cli.post("/api/encurtar-link", json={"url": _link_longo})
finally:
    _urlreq.urlopen = _urlopen_original
check("bitly encurta pelo servidor e token não volta na resposta",
      _r.status_code == 200
      and _r.get_json() == {"link": "https://bit.ly/poker-teste",
                            "encurtado": True}
      and _cabecalhos["auth"] == "Bearer token-falso-teste"
      and _cabecalhos["corpo"] == {"long_url": _link_longo}
      and b"token-falso-teste" not in _r.data)
_urlreq.urlopen = lambda req, timeout=None: (_ for _ in ()).throw(
    OSError("rede fora"))
try:
    _r = _bitly_cli.post(
        "/api/encurtar-link",
        json={"url": "http://localhost/mesa/XYZ789"})
finally:
    _urlreq.urlopen = _urlopen_original
check("bitly com erro da API cai pro link normal",
      _r.get_json() == {"link": "http://localhost/mesa/XYZ789",
                        "encurtado": False})
check("bitly recusa link de outro site e deslogado",
      _bitly_cli.post("/api/encurtar-link",
                      json={"url": "https://exemplo.com/x"}
                      ).status_code == 400
      and anon.post("/api/encurtar-link",
                    json={"url": _link_longo}).status_code == 401)
os.environ.pop("BITLY", None)
_lobby_js_bitly = pathlib.Path("static/js/lobby.js").read_text(
    encoding="utf-8")
_mesa_js_bitly = pathlib.Path("static/js/mesa.js").read_text(
    encoding="utf-8")
check("compartilhar admin/lobby/mesa usa encurtador do servidor",
      "/api/encurtar-link" in _admin_js_comp
      and "/api/encurtar-link" in _lobby_js_bitly
      and "/api/encurtar-link" in _mesa_js_bitly
      and "BITLY" in pathlib.Path("README.md").read_text(
          encoding="utf-8"))

# Bitly no admin Configuração: colar/.txt salvo cifrado no banco,
# ambiente manda, apagar, valor nunca volta pra tela.
os.environ.pop("BITLY", None)
bitly_mod.apagar_token_salvo()
_r = adm_cfg.post("/api/admin/configuracao/bitly", json={
    "texto": "BITLY=token-salvo-teste"})
_cfg_bitly = _r.get_json()["configuracao"]["bitly"]
check("bitly admin: salvar colado liga sem vazar valor",
      _r.status_code == 200 and _cfg_bitly["ativo"]
      and _cfg_bitly["salvas_no_banco"]
      and _cfg_bitly["variaveis"][0]["fonte"] == "salva no banco"
      and b"token-salvo-teste" not in _r.data
      and bitly_mod.configurado())
_cabecalhos.clear()
_urlreq.urlopen = _urlopen_bitly
try:
    _r = _bitly_cli.post(
        "/api/encurtar-link",
        json={"url": "http://localhost/mesa/SALVO1"})
finally:
    _urlreq.urlopen = _urlopen_original
check("bitly salvo no banco encurta o compartilhar",
      _r.get_json()["encurtado"]
      and _cabecalhos["auth"] == "Bearer token-salvo-teste")
os.environ["BITLY"] = "token-ambiente-teste"
check("bitly ambiente manda sobre o salvo",
      bitly_mod.status_configuracao()["variaveis"][0]["fonte"]
      == "ambiente" and bitly_mod._token() == "token-ambiente-teste")
os.environ.pop("BITLY", None)
_r = adm_cfg.post(
    "/api/admin/configuracao/bitly",
    data={"arquivo": (_io.BytesIO(b"token-upload-teste\n"),
                      "bitly.txt")},
    content_type="multipart/form-data")
check("bitly admin: upload .txt salva sem vazar valor",
      _r.status_code == 200
      and b"token-upload-teste" not in _r.data
      and bitly_mod._token() == "token-upload-teste")
_r = adm_cfg.post("/api/admin/configuracao/bitly/apagar", json={})
check("bitly admin: apagar salvo desliga sem quebrar",
      _r.status_code == 200
      and not _r.get_json()["configuracao"]["bitly"]["ativo"]
      and not bitly_mod.configurado())
check("bitly admin: tela Configuração tem colar/.txt/apagar",
      "admin-bitly-texto" in _admin_js_comp
      and "admin-bitly-arquivo" in _admin_js_comp
      and "btn-admin-bitly-apagar" in _admin_js_comp
      and "/api/admin/configuracao/bitly" in _admin_js_comp)



# Métodos MP no admin: Pix/cartão liga/desliga salvo no banco,
# pelo menos um ligado, checkout só mostra os ligados.
from servidor import mercadopago as _mp_met
_mp_met.salvar_metodos(True, True)
check("mp métodos: padrão Pix e cartão ligados",
      _mp_met.metodos() == {"pix": True, "cartao": True})
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/metodos",
                  json={"pix": True, "cartao": False})
check("mp métodos: admin desliga cartão e salva no banco",
      _r.status_code == 200
      and _r.get_json()["configuracao"]["mercadopago"]["metodos"]
      == {"pix": True, "cartao": False}
      and _mp_met.metodos() == {"pix": True, "cartao": False})
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/metodos",
                  json={"pix": False, "cartao": False})
check("mp métodos: os dois desligados é recusado (pelo menos um)",
      _r.status_code == 400
      and _mp_met.metodos() == {"pix": True, "cartao": False})
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/metodos",
                  json={"pix": False, "cartao": True})
_pag = _bitly_cli.get("/carteira").get_data(as_text=True)
check("mp métodos: checkout só cartão quando Pix desligado",
      _r.status_code == 200
      and 'data-metodo-simulado="cartao"' in _pag
      and 'data-metodo-simulado="pix"' not in _pag
      and 'data-metodo-mp="pix"' not in _pag)
_r = _bitly_cli.post("/api/loja/comprar", json={
    "nome": "Bitly Teste", "cpf": "529.982.247-25",
    "telefone": "(16) 99999-0000", "itens": {"saldo-3": 1},
    "metodo_pagamento": "pix", "chave_idempotencia": "met-pix-off"})
check("mp métodos: servidor recusa Pix desligado",
      _r.status_code == 400 and "Pix desligado" in str(_r.get_json()))
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/metodos",
                  json={"pix": True, "cartao": False})
_r = _bitly_cli.post("/api/loja/comprar", json={
    "nome": "Bitly Teste", "cpf": "529.982.247-25",
    "telefone": "(16) 99999-0000", "itens": {"saldo-3": 1},
    "metodo_pagamento": "cartao", "chave_idempotencia": "met-card-off"})
check("mp métodos: servidor recusa cartão desligado",
      _r.status_code == 400
      and "Cartão desligado" in str(_r.get_json()))
_mp_met.salvar_metodos(True, True)
check("mp métodos: admin tem interruptores Pix/cartão",
      "admin-mp-pix" in _admin_js_comp
      and "admin-mp-cartao" in _admin_js_comp
      and "/api/admin/configuracao/mercadopago/metodos"
      in _admin_js_comp)


# Contas MP extras: upload Conta 1/2 cifradas, checkout escolhe a
# conta e a venda faz split de 50% (application_fee) pra principal.
os.environ["MP_ACCESS_TOKEN_TESTE"] = "TEST-principal-token-local"
os.environ["MP_PUBLIC_KEY_TESTE"] = "TEST-principal-public-local"
_conta1 = ('{"access_token": "TEST-2222222222222222-010100-'
           'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee-222222222", '
           '"public_key": "TEST-ffffffff-2222-3333-4444-555555555555"}')
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/contas",
                  data={"arquivo": (_io.BytesIO(_conta1.encode()),
                                    "conta1.txt")},
                  content_type="multipart/form-data")
_cfg_contas = _r.get_json()["configuracao"]["mercadopago"]
check("contas MP: upload adiciona Conta 1 sem mostrar valores",
      _r.status_code == 200
      and [c["nome"] for c in _cfg_contas["contas"]]
          == ["Conta principal", "Conta 1"]
      and _cfg_contas["split_percentual"] == 50
      and "eeeeeeee" not in _r.get_data(as_text=True))
_conta2 = ('access_token=TEST-3333333333333333-010100-'
           'gggggggggggggggggggggggggggggggg-333333333\n'
           'public_key=TEST-hhhhhhhh-2222-3333-4444-555555555555')
_r = adm_cfg.post("/api/admin/configuracao/mercadopago/contas",
                  json={"texto": _conta2})
check("contas MP: colar adiciona Conta 2 na sequência",
      _r.status_code == 200
      and [c["nome"] for c in
           _r.get_json()["configuracao"]["mercadopago"]["contas"]]
          == ["Conta principal", "Conta 1", "Conta 2"])
check("contas MP: mesma conta de novo é recusada",
      adm_cfg.post("/api/admin/configuracao/mercadopago/contas",
                   json={"texto": _conta2}).status_code == 400)
_doc_cfg = _banco_mod.get_banco().buscar_configuracao()
check("contas MP: no banco ficam cifradas, nunca em claro",
      "eeeeeeee" not in str(_doc_cfg)
      and "gggggggg" not in str(_doc_cfg)
      and len(_doc_cfg.get("mp_contas") or []) == 2)
_pag = _bitly_cli.get("/carteira").get_data(as_text=True)
check("contas MP: checkout mostra contas pra escolher depositar",
      "Depositar em qual conta?" in _pag
      and "Conta principal" in _pag and "Conta 1" in _pag
      and "Conta 2" in _pag and "data-conta-mp=" in _pag
      and "Split de 50%" not in _pag)
_id_conta1 = _cfg_contas["contas"][1]["id"]
_capturado = {}
_criar_orig = _mp_met.criar_pagamento
def _criar_fake(corpo, idempotencia="", device_id="", token=""):
    _capturado.update(corpo=corpo, token=token)
    return {"id": 987654321, "status": "pending",
            "payment_method_id": "pix",
            "point_of_interaction": {"transaction_data": {
                "qr_code": "pix-teste", "qr_code_base64": "",
                "ticket_url": ""}}}
_mp_met.criar_pagamento = _criar_fake
try:
    _r = _bitly_cli.post("/api/loja/comprar", json={
        "nome": "Bitly Teste", "cpf": "529.982.247-25",
        "telefone": "(16) 99999-0000", "valor_centavos": 1000,
        "conta_mp": _id_conta1,
        "pagamento_mp": {"payment_method_id": "pix"}})
finally:
    _mp_met.criar_pagamento = _criar_orig
check("contas MP: venda na Conta 1 com split application_fee 50%",
      _r.status_code == 200
      and _capturado["corpo"]["transaction_amount"] == 10.0
      and _capturado["corpo"]["application_fee"] == 5.0
      and _capturado["token"].startswith("TEST-2222")
      and _r.get_json().get("conta_mp") == "Conta 1"
      and _r.get_json().get("split_percentual") == 50)
_capturado.clear()
_mp_met.criar_pagamento = _criar_fake
try:
    _r = _bitly_cli.post("/api/loja/comprar", json={
        "nome": "Bitly Teste", "cpf": "529.982.247-25",
        "telefone": "(16) 99999-0000", "valor_centavos": 1000,
        "conta_mp": "principal",
        "pagamento_mp": {"payment_method_id": "pix"}})
finally:
    _mp_met.criar_pagamento = _criar_orig
check("contas MP: conta principal sem split",
      _r.status_code == 200
      and "application_fee" not in _capturado["corpo"]
      and _capturado["token"] == "TEST-principal-token-local")
check("contas MP: conta inexistente é recusada",
      _bitly_cli.post("/api/loja/comprar", json={
          "nome": "Bitly Teste", "cpf": "529.982.247-25",
          "telefone": "(16) 99999-0000", "valor_centavos": 1000,
          "conta_mp": "conta-que-nao-existe",
          "pagamento_mp": {"payment_method_id": "pix"}}
      ).status_code == 400)
for _c in list(_mp_met.contas_publicas()):
    if not _c["principal"]:
        adm_cfg.post(
            "/api/admin/configuracao/mercadopago/contas/apagar",
            json={"id": _c["id"]})
check("contas MP: apagar extras volta só a principal",
      [c["nome"] for c in _mp_met.contas_publicas()]
      == ["Conta principal"])
os.environ.pop("MP_ACCESS_TOKEN_TESTE", None)
os.environ.pop("MP_PUBLIC_KEY_TESTE", None)
_admin_js_contas = open("static/js/admin.js", encoding="utf-8").read()
_loja_js_contas = open("static/js/loja.js", encoding="utf-8").read()
check("contas MP: admin adiciona/apaga e checkout envia a conta",
      "admin-mp-conta-arquivo" in _admin_js_contas
      and "btn-admin-mp-conta-adicionar" in _admin_js_contas
      and "data-admin-mp-conta-apagar" in _admin_js_contas
      and "conta_mp: contaMP" in _loja_js_contas)

# -------------------------------------- cache sessão/conta (30/12/2026)
# Polling 450ms não pode martelar o Mongo com sessão+conta, mas
# mesa/cartas/apostas/pote ficam fora do cache e saldo gravado
# aparece na hora (write-through), sem esperar TTL.
_cache_cli = app.test_client()
_cache_cli.post("/api/conta/registrar", json={
    "nome": "Cache Teste", "usuario": "cache@familia.com",
    "senha": "segredo123", "avatar": "avatar-01"})
_db_cache = banco.get_banco()
_idas_antes = _db_cache._cache_stats["idas_ao_banco"]
for _ in range(20):
    _cache_cli.get("/api/conta/saldo")
check("cache: saldo relê fresco (tempo real), sessão segue no cache",
      20 <= _db_cache._cache_stats["idas_ao_banco"] - _idas_antes <= 25)
_conta_cache = _db_cache.buscar_conta("cache@familia.com")
_conta_cache["perfil"]["saldo"] = 7777
_db_cache.salvar_conta(_conta_cache)
check("cache: saldo gravado (depósito/admin) aparece na hora",
      _cache_cli.get("/api/conta/saldo").get_json()["saldo_centavos"]
      == 7777)
_mutada = _db_cache.buscar_conta("cache@familia.com")
_mutada["perfil"]["saldo"] = 1  # mexeu sem salvar: não pode vazar
check("cache: mexer na cópia sem salvar não contamina o saldo",
      _db_cache.buscar_conta("cache@familia.com")["perfil"]["saldo"]
      == 7777)
_cache_cli.post("/api/conta/entrar", json={
    "usuario": "cache@familia.com", "senha": "segredo123"})
_token_cache = _cache_cli.get_cookie("poker_sessao").value
_cache_cli.post("/api/conta/sair", json={})
check("cache: sair apaga a sessão na hora (sem esperar TTL)",
      _cache_cli.get("/api/conta/saldo", headers={
          "Authorization": f"Bearer {_token_cache}"}).status_code == 401)
_mesa_js_cache = open("static/js/mesa.js", encoding="utf-8").read()
check("cache: polling da mesa continua 450ms (tempo real intacto)",
      "ativa ? 450 : 5000" in _mesa_js_cache)

# -------------------------------------- estorno no admin (30/12/2026)
# Cada pagamento aprovado tem botão Estornar; executar pede a senha
# do admin de novo, refund vai na conta que recebeu e saldo baixa
# uma vez só.
os.environ["MP_ACCESS_TOKEN_TESTE"] = "TEST-principal-token-local"
os.environ["MP_PUBLIC_KEY_TESTE"] = "TEST-principal-public-local"
_mp_met.adicionar_conta(
    '{"access_token": "TEST-4444444444444444-010100-'
    'iiiiiiiiiiiiiiiiiiiiiiiiiiiiiiii-444444444", '
    '"public_key": "TEST-iiiiiiii-2222-3333-4444-555555555555"}',
    "upload de txt", "Conta 1")
_id_est = _mp_met.contas_publicas()[1]["id"]
_est_cli = app.test_client()
_est_cli.post("/api/conta/registrar", json={
    "nome": "Estorno Teste", "usuario": "estorno@familia.com",
    "senha": "segredo123", "avatar": "avatar-01"})
_conta_est = banco.get_banco().buscar_conta("estorno@familia.com")
_dados_est = {"nome": "Estorno Teste", "cpf": "52998224725",
              "cpf_mascara": "529.982.247-25",
              "telefone": "16999990000"}
carteira.registrar_pedido_mp(
    _conta_est, "ref-estorno", [], 1000, 1000, _dados_est,
    metodo="pix", conta_mp_id=_id_est, conta_mp_nome="Conta 1",
    split_centavos=500)
carteira.atualizar_pedido_mp(_conta_est, "ref-estorno",
                             pagamento_id="555000111",
                             status="approved", creditado=True)
carteira.comprar_saldo_direto(
    _conta_est, [], 1000, 1000, "Estorno Teste", "529.982.247-25",
    "(16) 99999-0000", chave="mp-555000111",
    origem="mercadopago_teste", pagamento_id="555000111",
    metodo="pix", conta_mp_id=_id_est, conta_mp_nome="Conta 1")
_adm_est = app.test_client()
_adm_est.post("/api/admin/entrar", json={"senha": SENHA_ADMIN_FIXA})
_jog_est = [j for j in _adm_est.get("/api/admin/jogadores")
            .get_json()["jogadores"]
            if j["usuario"] == "estorno@familia.com"][0]
check("estorno: pagamento no admin vem estornável com a conta",
      any(h.get("estornavel") and h.get("pagamento_id") == "555000111"
          and h.get("conta_mp_nome") == "Conta 1"
          for h in _jog_est["historico"]))
_saldo_antes_est = banco.get_banco().buscar_conta(
    "estorno@familia.com")["perfil"]["saldo"]
check("estorno: senha errada não executa",
      _adm_est.post("/api/admin/estornar", json={
          "usuario": "estorno@familia.com",
          "pagamento_id": "555000111", "senha": "errada"}).status_code == 401
      and banco.get_banco().buscar_conta(
          "estorno@familia.com")["perfil"]["saldo"] == _saldo_antes_est)
_capt_est = {}
_est_orig = _mp_met.estornar_pagamento
def _est_fake(pagamento_id, token=""):
    _capt_est.update(pagamento_id=pagamento_id, token=token)
    _capt_est["vezes"] = _capt_est.get("vezes", 0) + 1
    return {"id": 777000111, "status": "approved", "amount": 10.0}
_mp_met.estornar_pagamento = _est_fake
try:
    _r_est = _adm_est.post("/api/admin/estornar", json={
        "usuario": "estorno@familia.com",
        "pagamento_id": "555000111", "senha": SENHA_ADMIN_FIXA})
    _r_est2 = _adm_est.post("/api/admin/estornar", json={
        "usuario": "estorno@familia.com",
        "pagamento_id": "555000111", "senha": SENHA_ADMIN_FIXA})
finally:
    _mp_met.estornar_pagamento = _est_orig
_conta_est = banco.get_banco().buscar_conta("estorno@familia.com")
_cart_est = carteira.garantir_carteira(_conta_est)
check("estorno: refund na Conta 1 (token dela), saldo baixou 1x",
      _r_est.status_code == 200
      and _capt_est["token"].startswith("TEST-4444")
      and _capt_est["vezes"] == 1
      and _conta_est["perfil"]["saldo"] == _saldo_antes_est - 1000
      and _r_est2.get_json().get("ja_estornado") is True)
check("estorno: histórico marca Estornado e registra a saída",
      any(h.get("tipo") == "compra_saldo"
          and h.get("status") == "refunded"
          for h in _cart_est["historico"])
      and sum(1 for h in _cart_est["historico"]
              if h.get("tipo") == "estorno") == 1
      and _cart_est["pagamentos_mp"][0].get("estornado") is True)
_admin_js_est = open("static/js/admin.js", encoding="utf-8").read()
_admin_html_est = open("telas/admin.html", encoding="utf-8").read()
check("estorno: botão por pagamento e campo de senha no admin",
      "admin-estornar" in _admin_js_est
      and "/api/admin/estornar" in _admin_js_est
      and "admin-confirmar-senha" in _admin_html_est)
for _c in list(_mp_met.contas_publicas()):
    if not _c["principal"]:
        _mp_met.apagar_conta(_c["id"])
os.environ.pop("MP_ACCESS_TOKEN_TESTE", None)
os.environ.pop("MP_PUBLIC_KEY_TESTE", None)



# adversários começam com o MESMO saldo do jogador (31/12/2026)
_room_adv, _host_adv = jogo.make_room(
    "Magnata", 3066, usuario="magnata@teste.com", com_casa=True,
    adversarios=["Zé do All-In", "Maria do Pote"])
check("adversário senta com o mesmo saldo do jogador (R$ 30,66)",
      all(p["chips"] == 3066 for p in _room_adv["players"] if p["is_bot"]))
_room_adv["players"][1]["chips"] = 50000  # mesa antiga, pilha maior
check("primeira mão iguala adversário antigo ao saldo do jogador",
      jogo.start_hand(_room_adv) is None
      and _room_adv["players"][1]["chips"] + _room_adv["players"][1]["bet"] == 3066)
_room_adv["street"] = "showdown"
_room_adv["players"][0]["chips"] = 1234
_room_adv["players"][1]["chips"] = 0
jogo.start_hand(_room_adv)
check("adversário quebrado recompra no saldo atual do jogador",
      _room_adv["players"][1]["chips"] + _room_adv["players"][1]["bet"] == 1234)
jogo.ROOMS.pop(_room_adv["code"], None)
# admin: mesa ativa com vaga tem botão entrar e jogar
_admin_js_adv = open("static/js/admin.js", encoding="utf-8").read()
_admin_html_adv = open("telas/admin.html", encoding="utf-8").read()
check("admin mesas ativas: botão entrar e jogar com jogador próprio",
      'id="adm-entrar-jogar"' in _admin_html_adv
      and "Entrar e jogar nesta mesa" in _admin_js_adv
      and "/api/admin/entrar-mesa" in _admin_js_adv
      and "pode_entrar_admin" in _admin_js_adv)

# saldo tempo real + jogador próprio do admin (31/12/2026)
# Mesmo aparelho: conta Magnata logada E painel admin aberto.
_cli_adm = app.test_client()
_cli_adm.post("/api/conta/registrar", json={
    "nome": "Magnata Tempo", "usuario": "magnata-tempo@familia.com",
    "senha": "segredo123", "avatar": "avatar-01"})
_d_mesa = _cli_adm.post("/api/jogar", json={
    "com_casa": True,
    "adversarios": ["Zé do All-In", "Maria do Pote", "Tio Beto",
                    "Ana Flush", "Carlos Blefe"]}).get_json()
_codigo_adm = _d_mesa["code"]
check("admin jogador: mesa cheia de adversários montada",
      len(_d_mesa["state"]["players"]) == 6)
_cli_adm.post("/api/admin/entrar", json={"senha": SENHA_ADMIN_FIXA})
_cli_adm.post("/api/admin/ajustar", json={
    "usuario": "magnata-tempo@familia.com", "campo": "saldo",
    "operacao": "adicionar", "valor": 4000})
check("saldo tempo real: ajuste do admin entra na consulta seguinte",
      _cli_adm.get("/api/conta/saldo").get_json()["saldo_centavos"] == 5000
      and _cli_adm.get(
          f"/api/estado?code={_codigo_adm}"
          f"&player_id={_d_mesa['player_id']}").get_json()["saldo_topo"]
      == 5000)
_comum_tempo = open("static/js/comum.js", encoding="utf-8").read()
_mesa_tempo = open("static/js/mesa.js", encoding="utf-8").read()
check("saldo tempo real: consulta com timeout e polling que não morre",
      "AbortController" in _comum_tempo
      and 'cache: "no-store"' in _comum_tempo
      and "agendarAtualizacao();" in _mesa_tempo)
_r_adm = _cli_adm.post("/api/admin/entrar-mesa", json={
    "codigo": _codigo_adm, "nome": "Ferrari Admin",
    "avatar": "avatar-07", "saldo_centavos": 7500})
_pid_adm = _r_adm.get_json()["player_id"]
check("admin jogador próprio: senta ocupando lugar de robô, saldo escolhido",
      _r_adm.status_code == 200
      and _r_adm.get_json()["saldo_centavos"] == 7500)
_e_adm = _cli_adm.get(
    f"/api/estado?code={_codigo_adm}&player_id={_pid_adm}").get_json()
_meu_adm = [p for p in _e_adm["players"] if p["mine"]]
check("admin jogador próprio: lugar é dele, não da conta do aparelho",
      len(_meu_adm) == 1 and _meu_adm[0]["name"] == "Ferrari Admin"
      and _meu_adm[0]["avatar"] == "avatar-07"
      and _meu_adm[0]["chips"] == 7500
      and len(_e_adm["players"]) == 6
      and _e_adm["saldo_topo"] == 7500)
check("admin jogador próprio: página da mesa abre como ele",
      _cli_adm.get(f"/mesa/{_codigo_adm}").status_code == 200)
_so_conta = app.test_client()
_so_conta.post("/api/conta/entrar", json={
    "usuario": "magnata-tempo@familia.com", "senha": "segredo123"})
check("admin jogador próprio: conta sozinha não vê nem age por ele",
      _so_conta.get(
          f"/api/estado?code={_codigo_adm}&player_id={_pid_adm}"
      ).status_code == 403
      and _so_conta.post("/api/admin/entrar-mesa", json={
          "codigo": _codigo_adm, "nome": "Invasor",
          "avatar": "avatar-01", "saldo_centavos": 1000}
      ).status_code == 401)
check("admin jogador próprio: não vira conta cadastrada",
      all(c["usuario"] != "__admin_jogador__"
          for c in banco.get_banco().listar_contas()))
check("admin jogador próprio: chat na mesa como ele",
      _cli_adm.post("/api/chat", json={
          "code": _codigo_adm, "player_id": _pid_adm,
          "text": "cheguei"}).status_code == 200)

# deploy/push não apaga mesa: Mongo obrigatório em produção,
# contra a casa volta pra mesma mesa e admin vai pra mesa do jogo
os.environ["RENDER"] = "true"
banco.reiniciar_banco()
try:
    banco.get_banco()
    _mongo_obrigatorio = False
except banco.ErroBancoIndisponivel as _exc:
    _mongo_obrigatorio = "MONGO_URI" in str(_exc)
finally:
    os.environ.pop("RENDER", None)
    banco.reiniciar_banco()
check("produção sem MONGO_URI falha fechado, sem JSON efêmero",
      _mongo_obrigatorio and banco.get_banco().modo == "demonstracao")
_so_conta.post("/api/iniciar", json={
    "code": _codigo_adm, "player_id": _d_mesa["player_id"]})
_mao_antes = jogo.ROOMS[_codigo_adm]["hand_no"]
_volta_casa = _so_conta.post("/api/jogar", json={
    "com_casa": True, "adversarios": ["Zé do All-In"]}).get_json()
check("contra a casa: atualizar/push volta pra mesma mesa e mão",
      _volta_casa["code"] == _codigo_adm
      and jogo.ROOMS[_codigo_adm]["hand_no"] == _mao_antes
      and _so_conta.get("/api/conta/eu").get_json()["mesa_atual"]["code"]
      == _codigo_adm)
check("admin entra e vai pra mesa do jogo, não joga pelo painel",
      'location.assign(dados.url || ("/mesa/" + mesaSel))'
      in _admin_js_adv
      and 'location.assign("/mesa/" + mesa.codigo)' in _admin_js_adv
      and "admin-vai-pra-mesa" in _admin_html_adv)


# vídeo 31/12/2026: all-in 15 contra 44 — pote não salta p/ 59,
# sem cobertura volta; cartas abrem antes da vez; histórico da mão
jogo.PAUSA_RUA_SEGUNDOS = 5
room = nova_mesa([1500, 4400]); room["com_casa"] = False
jogo.start_hand(room)
jogo.apply_action(room, room["players"][room["turn"]], "allin")
jogo.apply_action(room, room["players"][room["turn"]], "allin")
check("all-in sem cobertura: pote R$ 30, excesso volta pra pilha",
      jogo.pot(room) == 3000
      and sum(p["chips"] for p in room["players"]) == 2900
      and any("sem cobertura" in e["texto"] for e in room["eventos"]))
check("histórico marcado com o número da mão atual",
      all(e.get("mao_no") == room["hand_no"] for e in room["eventos"]))
room = nova_mesa([1000, 1000]); room["com_casa"] = False
jogo.start_hand(room)
jogo.apply_action(room, room["players"][0], "call")
jogo.apply_action(room, room["players"][1], "check")
check("flop aparece primeiro, vez só depois da pausa",
      room["street"] == "flop" and len(room["community"]) == 3
      and room["turn"] == -1 and room.get("pausa_rua_ate")
      and jogo.apply_action(room, room["players"][1], "check") is not None)
room["pausa_rua_ate"] = 1
jogo.processar_pausa_rua(room)
check("depois da pausa entra a vez de jogar", room["turn"] == 1)
jogo.PAUSA_RUA_SEGUNDOS = 0
_mesa_js = (pathlib.Path(__file__).parent / "static/js/mesa.js").read_text()
check("overlay é o card do meu resultado, sem perdeu duplicado depois",
      "resultado-perdeu" in _mesa_js and "Você perdeu esta mão" in _mesa_js
      and "perdeu-${codigo}" not in _mesa_js
      and "ev.mao_no === estado.hand_no" in _mesa_js)

# Google/vídeo 31/12/2026: blinds diferentes, mensagem/botões certos
# na opção do big blind e cartas do vencedor no showdown.
room = nova_mesa([1500, 4400]); room["com_casa"] = False
jogo.start_hand(room)
_sb, _bb = room["players"][0], room["players"][1]
check("blinds heads-up diferentes: SB R$ 0,50 e BB R$ 1,00",
      _sb["bet"] == 50 and _bb["bet"] == 100
      and jogo.public_state(room, _sb["id"])["to_call"] == 50)
jogo.apply_action(room, _sb, "call")
_st_bb = jogo.public_state(room, _bb["id"])
check("opção do BB: igualados R$ 1,00, nada a igualar, vez do BB",
      _sb["bet"] == _bb["bet"] == 100 and _st_bb["to_call"] == 0
      and _st_bb["current_bet"] == 100 and _st_bb["my_turn"])
check("mensagem do BB não diz 'ninguém apostou'; rodada zerada é Apostar",
      "Você é o big blind" in _mesa_js and "souBigBlind" in _mesa_js
      and "Apostas igualadas nesta rodada" in _mesa_js
      and "complete" in _mesa_js and "Apostar ${fmtBRL(raiseCentavos())}" in _mesa_js)
check("showdown mostra as cartas do vencedor no overlay",
      "vencedor-cartas" in _mesa_js
      and 'p.cards.filter((c) => c !== "back").map(cartaHtml)' in _mesa_js)

# Notebook 31/12/2026: mesa menor à esquerda, histórico ao vivo
# e chat fixos à direita em tela larga; celular intacto.
_css_desktop = open("static/css/base.css", encoding="utf-8").read()
check("desktop: mesa + histórico/chat do lado, sem modo computador",
      "@media(min-width:1024px)" in _css_desktop
      and '"mesa historico"' in _css_desktop
      and '"controles chat"' in _css_desktop
      and "html:not(.modo-computador) #mesa-wrap .painel-chat-flutuante"
      in _css_desktop
      and "poker-v125-iniciar-perto-mesa" in open(
          "static/sw.js", encoding="utf-8").read())

# Iniciar/ações logo abaixo da mesa (31/12/2026): nada de rolar
# pra baixo pra iniciar/jogar e pra cima pra ver a mesa.
_mesa_html_ordem = open("telas/mesa.html", encoding="utf-8").read()
check("iniciar e ações logo abaixo da mesa, saldo depois",
      _mesa_html_ordem.index('id="mesa"')
      < _mesa_html_ordem.index('id="btn-iniciar"')
      < _mesa_html_ordem.index('id="controles"')
      < _mesa_html_ordem.index('id="painel-fichas"')
      and '"iniciar historico"' in _css_desktop
      and '"mesa iniciar" "mesa controles" "mesa painel"' in _css_desktop)

# Rake 5% da casa (31/12/2026): só jogadores entre si.
room = nova_mesa([1000] * 6); room["com_casa"] = False
jogo.start_hand(room)
for _ in range(15):
    if room["street"] == "showdown":
        break
    if room.get("abrindo"):
        room["abrindo_em"] = 0
        jogo.processar_abertura(room)
        continue
    if room["turn"] < 0:
        break
    jogo.apply_action(room, room["players"][room["turn"]], "allin")
check("rake 5%: 6 jogadores x R$ 10, pote R$ 60, casa R$ 3, líquido R$ 57",
      room["street"] == "showdown" and room["rake_mao"] == 300
      and room["pote_bruto_mao"] == 6000
      and sum(p["chips"] for p in room["players"]) == 5700
      and sum(p["won"] for p in room["players"]) == 5700
      and room["resultado_detalhe"]["rake"] == 300
      and "Casa ficou com 5%" in room["resultado_detalhe"]["explicacao"]
      and room["history"][0]["rake"] == 300)
room = nova_mesa([1000, 1000])  # com_casa=True: contra a casa, sem rake
_liq, _rake_casa, _desc = jogo._descontar_rake(
    room, {room["players"][0]["id"]: 2000})
check("contra a casa não tem rake: pote inteiro vai pro vencedor",
      _rake_casa == 0 and sum(_liq.values()) == 2000 and not _desc)
_antes_casa = banco.get_banco().total_rake_casa()
_total_casa = banco.get_banco().registrar_rake_casa(
    300, {"quando": 0, "mesa": "TESTE", "mao": 1, "rake_centavos": 300})
check("total da casa acumula no banco p/ mostrar no admin",
      _total_casa == _antes_casa + 300
      and banco.get_banco().total_rake_casa() == _total_casa
      and "Casa · rake 5%" in open(
          "static/js/admin.js", encoding="utf-8").read()
      and "vencedor-rake" in _mesa_js)

# Erro 31/12/2026 noite: voltar pra mesa e criar outra deram
# "algo deu errado" depois do deploy do rake. Mesa antiga
# restaurada sem campos novos não pode derrubar estado/criar,
# rake falhando não trava a mesa e API nunca devolve HTML.
_sala_antiga = {
    "code": "VELHA1", "street": "showdown", "hand_no": 3,
    "host_id": "sumiu", "players": [
        {"id": "p1", "usuario": "velho@teste.com", "name": "Velho",
         "chips": "1500"},
        {"id": "p2", "usuario": "outro@teste.com", "name": "Outro"}],
    "community": ["As", "Kd", "Qh", "Jc", "Ts"],
    "winners": [{"id": "p1", "name": "Velho", "amount": 100}],
    "rake_mao": 50, "pote_bruto_mao": 1000}
_norm = salas_salvas._normalizar(dict(_sala_antiga))
check("mesa antiga restaurada completa campos e não derruba estado",
      _norm is not None and _norm["host_id"] == "p1"
      and _norm["players"][0]["rake_mao"] == 0
      and _norm["players"][0]["chips"] == 1500
      and jogo.public_state(_norm, "p1",
                            viewer_usuario="velho@teste.com")["code"]
      == "VELHA1")
_comum_js = open("static/js/comum.js", encoding="utf-8").read()
check("janela de deploy: entrar/criar/jogar tentam de novo sozinhos",
      "apiUmaVez" in _comum_js and "transitorio" in _comum_js
      and "/api/criar-sala" in _comum_js
      and "Servidor atualizando" in _comum_js)
_css = open("static/css/base.css", encoding="utf-8").read()
check("notebook: mesa em cima e apostar visível sem rolar",
      "max-height:920px" in _css and "position:sticky;bottom:6px" in _css)

print(f"\n{ok} verificações OK (com Mercado Pago de teste)")

