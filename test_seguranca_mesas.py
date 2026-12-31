# -*- coding: utf-8 -*-
"""
test_seguranca_mesas.py — Segurança das mesas (pentest 30/12/2026).

Cobre: código da mesa só p/ quem está nela ou mesa pública
aguardando com vaga; player_id/host_id alheio não vê cartas, não
inicia, não troca modo, não age, não conversa (texto/áudio) e não
usa o Live; convite por código e contra a casa continuam; Bitly
não encurta URL externa com Host forjado; bônus de afiliado no
Mercado Pago aprovado mesmo com afiliado_* descartado ao salvar o
pedido na carteira.

Rode:  python test_seguranca_mesas.py   (sem MongoDB de verdade)
"""
import io
import os
import tempfile

os.environ.pop("MONGO_URI", None)
os.environ.pop("BITLY", None)
for _nome in ("RENDER_EXTERNAL_HOSTNAME", "RENDER_EXTERNAL_URL",
              "POKER_HOST", "POKER_HOSTS",
              "MP_ACCESS_TOKEN_TESTE", "MP_PUBLIC_KEY_TESTE"):
    os.environ.pop(_nome, None)
os.environ.setdefault("POKER_SENHA_ADMIN", "senha-teste-local-admin")
os.environ["POKER_DATA_FILE"] = os.path.join(
    tempfile.mkdtemp(), "contas.json")

from servidor import criar_app, jogo
from servidor import rotas_api

app = criar_app()
ok = 0
DADOS_COMPRA = {"nome": "Teste Silva", "cpf": "529.982.247-25",
                "telefone": "(16) 99999-8888"}


def check(nome, condicao):
    global ok
    assert condicao, f"FALHOU: {nome}"
    ok += 1
    print(f"OK {ok:02d} - {nome}")


def jogador(nome, usuario):
    cli = app.test_client()
    resp = cli.post("/api/conta/registrar", json={
        "nome": nome, "usuario": usuario, "senha": "segredo123",
        "avatar": "avatar-02"})
    assert resp.status_code == 201, resp.get_json()
    return cli


def saldo(cli):
    return cli.get("/api/conta/eu").get_json()["conta"]["perfil"]["saldo"]


# ------------------------------------------- mesa jogando: sem vazamento
jogo.ROOMS.clear()
host = jogador("Anfitrião", "host@familia.com")
convidado = jogador("Convidado", "convidado@familia.com")
invasor = jogador("Invasor", "invasor@familia.com")

sala = host.post("/api/criar-sala", json={"com_casa": False}).get_json()
code, host_id = sala["code"], sala["player_id"]

# Mesa pública aguardando com vaga: código na lista e entrar por ela
# é o fluxo atual (botão Entrar da tela Mesas).
lista = invasor.get("/api/mesas").get_json()["mesas"]
check("mesa pública aguardando mostra código e pode entrar",
      lista[0]["code"] == code and lista[0]["pode_entrar"] is True
      and lista[0]["estou_nela"] is False)

# Convite por código continua: convidado entra com o código do host.
entrada = convidado.post("/api/entrar", json={"code": code})
guest_id = entrada.get_json()["player_id"]
check("convite por código entra na mesa aguardando",
      entrada.status_code == 200 and guest_id != host_id)

# Host alheio não troca o modo nem inicia (nem sentado, nem de fora).
check("convidado com host_id alheio não troca o modo",
      convidado.post("/api/mesa/modo", json={
          "code": code, "player_id": host_id,
          "com_casa": True}).status_code == 403)
check("invasor com host_id alheio não troca o modo",
      invasor.post("/api/mesa/modo", json={
          "code": code, "player_id": host_id,
          "com_casa": True}).status_code == 403)
check("invasor com host_id alheio não inicia a mão",
      invasor.post("/api/iniciar", json={
          "code": code, "player_id": host_id}).status_code == 403)
check("modo da mesa não mudou nos ataques",
      jogo.ROOMS[code]["com_casa"] is False
      and jogo.ROOMS[code]["street"] == "aguardando")

# O próprio host troca o modo (e volta) e inicia.
check("host troca o próprio modo entre mãos",
      host.post("/api/mesa/modo", json={
          "code": code, "player_id": host_id,
          "com_casa": True}).status_code == 200
      and host.post("/api/mesa/modo", json={
          "code": code, "player_id": host_id,
          "com_casa": False}).status_code == 200)
inicio = host.post("/api/iniciar",
                   json={"code": code, "player_id": host_id})
check("host inicia a própria mão", inicio.status_code == 200
      and inicio.get_json()["is_host"] is True
      and inicio.get_json()["host_id"] == host_id)

# Mesa jogando alheia: lista não entrega mais o código.
lista = invasor.get("/api/mesas").get_json()["mesas"]
check("mesa jogando alheia não vaza código em /api/mesas",
      lista[0]["code"] == "" and lista[0]["pode_entrar"] is False
      and lista[0]["jogando"] is True)
lista_host = host.get("/api/mesas").get_json()["mesas"]
check("quem está na mesa continua vendo o próprio código",
      lista_host[0]["code"] == code and lista_host[0]["estou_nela"])

# player_id alheio não vê cartas nem saldo do outro.
check("invasor com player_id do host não vê o estado/cartas",
      invasor.get(f"/api/estado?code={code}&player_id={host_id}")
      .status_code == 403)
check("convidado com player_id do host não vê as cartas dele",
      convidado.get(f"/api/estado?code={code}&player_id={host_id}")
      .status_code == 403)
estado_host = host.get(
    f"/api/estado?code={code}&player_id={host_id}").get_json()
estado_guest = convidado.get(
    f"/api/estado?code={code}&player_id={guest_id}").get_json()
meu = next(p for p in estado_host["players"] if p["mine"])
dele = next(p for p in estado_guest["players"] if p["id"] == host_id)
check("dono vê as próprias cartas; outro só vê verso",
      "back" not in meu["cards"] and dele["cards"] == ["back", "back"])
check("convidado não recebe host_id nem is_host",
      estado_guest["host_id"] == "" and estado_guest["is_host"] is False)

# Ação/chat/Live com player_id alheio são barrados.
check("ação com player_id alheio barrada",
      invasor.post("/api/acao", json={
          "code": code, "player_id": host_id,
          "action": "fold"}).status_code == 404)
check("chat com player_id alheio barrado",
      invasor.post("/api/chat", json={
          "code": code, "player_id": host_id,
          "text": "sou o host"}).status_code == 404)
check("chat do próprio jogador funciona",
      convidado.post("/api/chat", json={
          "code": code, "player_id": guest_id,
          "text": "oi mesa"}).status_code == 200)
check("Live presença com player_id alheio barrada",
      invasor.post("/api/live", json={
          "code": code, "player_id": host_id,
          "ativo": True}).status_code == 404)
check("Live sinais com player_id alheio barrado",
      invasor.get(f"/api/live/sinais?code={code}&player_id={host_id}")
      .status_code == 404)
check("Live do próprio jogador funciona",
      host.post("/api/live", json={
          "code": code, "player_id": host_id,
          "ativo": True}).status_code == 200)
check("Live sinal com player_id alheio barrado",
      invasor.post("/api/live/sinal", json={
          "code": code, "player_id": host_id, "para": guest_id,
          "tipo": "offer", "dados": {}}).status_code == 404)

# Áudio do chat: player_id alheio nem chega a subir o arquivo.
subiu = []
rotas_api.cloudinary_audio.ativo = lambda: True
rotas_api.cloudinary_audio.upload_audio = (
    lambda dados, nome, mime: subiu.append(nome) or "https://audio.test/x")
resp_audio = invasor.post("/api/chat/audio", data={
    "code": code, "player_id": host_id, "duracao": "2",
    "audio": (io.BytesIO(b"audio-falso"), "a.webm", "audio/webm"),
}, content_type="multipart/form-data")
check("áudio com player_id alheio barrado sem upload",
      resp_audio.status_code == 404 and not subiu)
resp_audio = host.post("/api/chat/audio", data={
    "code": code, "player_id": host_id, "duracao": "2",
    "audio": (io.BytesIO(b"audio-falso"), "a.webm", "audio/webm"),
}, content_type="multipart/form-data")
check("áudio do próprio jogador funciona",
      resp_audio.status_code == 200 and len(subiu) == 1)

# Convite por código em mesa jogando com vaga continua (link do host).
terceiro = jogador("Terceiro", "terceiro@familia.com")
entrada3 = terceiro.post("/api/entrar", json={"code": code})
check("convite por código entra em mesa jogando com vaga",
      entrada3.status_code == 200
      and entrada3.get_json()["player_id"] not in (host_id, guest_id))

# ------------------------------------------- contra a casa não é pública
jogo.ROOMS.clear()
solo = jogador("Solo", "solo@familia.com")
outro = jogador("Outro", "outro@familia.com")
mesa_casa = solo.post("/api/jogar", json={
    "com_casa": True,
    "adversarios": ["Zé do All-In", "Maria do Pote"]}).get_json()
lista = outro.get("/api/mesas").get_json()["mesas"]
check("mesa contra a casa não vaza código nem entra pela lista",
      lista[0]["code"] == "" and lista[0]["pode_entrar"] is False)
entrada_outro = outro.post("/api/jogar", json={}).get_json()
check("jogar automático não cai na mesa contra a casa do outro",
      entrada_outro["code"] != mesa_casa["code"]
      and all(p.get("usuario") != "outro@familia.com"
              for p in jogo.ROOMS[mesa_casa["code"]]["players"]))
inicio_casa = solo.post("/api/iniciar", json={
    "code": mesa_casa["code"], "player_id": mesa_casa["player_id"]})
check("contra a casa continua jogando com os adversários escolhidos",
      inicio_casa.status_code == 200
      and sorted(p["name"] for p in inicio_casa.get_json()["players"]
                 if p["is_bot"]) == ["Maria do Pote", "Zé do All-In"])

# ------------------------------------------- Bitly / Host forjado
# Ataque real: cookie da própria sessão + Host forjado na mão
# (o test client não manda cookie p/ outro host sozinho).
host.post("/api/conta/entrar", json={
    "usuario": "host@familia.com", "senha": "segredo123"})
_token_host = host.get_cookie("poker_sessao").value
_forjado = {"Host": "evil.example",
            "Authorization": f"Bearer {_token_host}"}
check("encurtar URL externa com Host forjado barrado",
      host.post("/api/encurtar-link",
                json={"url": "https://evil.example/mesa/ABC123"},
                headers=_forjado).status_code == 400)
check("encurtar URL externa com Host normal barrado",
      host.post("/api/encurtar-link",
                json={"url": "https://evil.example/mesa/ABC123"})
      .status_code == 400)
check("encurtar com usuário/senha na URL barrado",
      host.post("/api/encurtar-link",
                json={"url": "http://localhost@evil.example/mesa/ABC123"})
      .status_code == 400)
check("encurtar caminho fora do compartilhar barrado",
      host.post("/api/encurtar-link",
                json={"url": "http://localhost/api/mesas"})
      .status_code == 400)
resp_curto = host.post("/api/encurtar-link",
                       json={"url": "http://localhost/mesa/ABC123"})
check("encurtar link do próprio site continua (sem BITLY, normal)",
      resp_curto.status_code == 200
      and resp_curto.get_json()["link"] == "http://localhost/mesa/ABC123"
      and resp_curto.get_json()["encurtado"] is False)
resp_af = host.post("/api/conta/afiliado", json={},
                    headers=_forjado)
check("link de afiliado não nasce com Host forjado",
      resp_af.status_code == 200
      and "evil.example" not in resp_af.get_json()["link"]
      and resp_af.get_json()["codigo"] in resp_af.get_json()["link"])

# ------------------------------------------- afiliado no MP aprovado
# A carteira descarta afiliado_* ao salvar/relêr o pedido
# (carteira._normalizar); o bônus tem que cair mesmo assim.
from servidor import mercadopago as mp_mod

os.environ["MP_ACCESS_TOKEN_TESTE"] = "TEST-token-de-teste"
os.environ["MP_PUBLIC_KEY_TESTE"] = "TEST-public-key"
criados = []
estado_mp = {"status": "pending"}


def criar_mock(corpo, idempotencia="", device_id="", token=""):
    criados.append(corpo)
    return {"id": 987654321, "status": estado_mp["status"],
            "external_reference": corpo["external_reference"],
            "transaction_amount": corpo["transaction_amount"],
            "point_of_interaction": {"transaction_data": {
                "qr_code": "pix-teste", "qr_code_base64": "",
                "ticket_url": ""}}}


def consultar_mock(pagamento_id, token=""):
    corpo = criados[-1]
    return {"id": int(pagamento_id), "status": estado_mp["status"],
            "external_reference": corpo["external_reference"],
            "transaction_amount": corpo["transaction_amount"]}


mp_mod.criar_pagamento = criar_mock
mp_mod.consultar_pagamento = consultar_mock
mp_mod.dados_recebedor = lambda *a, **k: {"nome": "", "cidade": "",
                                          "conta": ""}

dono_af = jogador("Dono Afiliado", "donoaf@familia.com")
pagador = jogador("Pagador", "pagador@familia.com")
codigo_af = dono_af.post("/api/conta/afiliado",
                         json={}).get_json()["codigo"]
saldo_dono_antes, saldo_pag_antes = saldo(dono_af), saldo(pagador)
resp_pix = pagador.post("/api/loja/comprar", json={
    **DADOS_COMPRA, "itens": {"saldo-10": 1},
    "codigo_afiliado": codigo_af,
    "pagamento_mp": {"payment_method_id": "pix",
                     "payer": {"email": "pagador@familia.com"}}})
check("MP afiliado: Pix pendente não credita bônus",
      resp_pix.status_code == 200
      and saldo(pagador) == saldo_pag_antes
      and saldo(dono_af) == saldo_dono_antes)
estado_mp["status"] = "approved"
resp_ok = pagador.get("/api/loja/pagamento/987654321").get_json()
check("MP afiliado: approved paga 50% pros dois",
      resp_ok["ok"] and resp_ok["bonus_afiliado_centavos"] == 500
      and saldo(pagador) == saldo_pag_antes + 1000 + 500
      and saldo(dono_af) == saldo_dono_antes + 500)
resp_rep = pagador.get("/api/loja/pagamento/987654321").get_json()
check("MP afiliado: polling repetido não paga bônus de novo",
      resp_rep["ja_processado"]
      and saldo(pagador) == saldo_pag_antes + 1500
      and saldo(dono_af) == saldo_dono_antes + 500)

print(f"\n{ok} verificações de segurança passaram.")
