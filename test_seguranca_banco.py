# -*- coding: utf-8 -*-
"""
test_seguranca_banco.py — Corrida de saldo, fallback do Mongo,
restauração local forjada, foto bomba/XSS e registro em corrida.

Cobre banco.py/contas.py/carteira.py:
- trava de versão otimista conta+carteira (local e Mongo mock):
  cópia velha não sobrescreve saldo; campo só de um lado mescla,
  saldo mexido pelos dois conflita sem gravar nada;
- saque duplo, depósito × saque e compras juntas não perdem nem
  duplicam crédito (retry idempotente por chave);
- MONGO_URI presente mas Mongo fora: falha fechado, nunca cai p/
  demonstração restaurável;
- restaurar-local: saldo forjado limitado, foto svg/html barrada,
  snapshot assinado restaura inteiro, adulterado volta ao teto;
- foto bomba barrada pelas dimensões antes de converter;
- registro em corrida com o mesmo e-mail: uma conta, uma sessão;
- afiliado do pedido MP não é descartado ao salvar.

Rode:  python test_seguranca_banco.py   (não precisa de MongoDB)
"""
import copy
import io
import json
import os
import struct
import tempfile
import threading
import zlib

os.environ.pop("MONGO_URI", None)
os.environ.pop("POKER_CHAVE_CONFIG", None)
os.environ.pop("POKER_SENHA_ADMIN", None)
_PASTA = tempfile.mkdtemp()
os.environ["POKER_DATA_FILE"] = os.path.join(_PASTA, "contas.json")

from servidor import banco, carteira, contas  # noqa: E402

ok = 0


def check(nome, condicao):
    global ok
    assert condicao, f"FALHOU: {nome}"
    ok += 1
    print(f"OK {ok:02d} - {nome}")


def banco_novo():
    """Banco local limpo em arquivo novo (simula servidor reiniciado)."""
    os.environ["POKER_DATA_FILE"] = os.path.join(
        tempfile.mkdtemp(), "contas.json")
    banco.reiniciar_banco()
    return banco.get_banco()


DADOS = {"nome": "Teste Silva", "cpf": "529.982.247-25",
         "telefone": "(16) 99999-8888"}
ITENS = [{"id": "saldo-10", "nome": "Saldo R$ 10,00", "cor_nome": "R$ 10,00",
          "quantidade": 1, "preco_unitario_centavos": 1000,
          "fichas_unitarias": 1000, "subtotal_centavos": 1000,
          "subtotal_fichas": 1000}]


def registrar(usuario="ana@familia.com", senha="segredo123"):
    conta, token, erro, status = contas.registrar(
        "Ana Teste", usuario, senha, avatar="avatar-01")
    assert status == 201 and token, (erro, status)
    return conta


# ---------------------------------------------------------- versão local
db = banco_novo()
conta = registrar()
check("registro nasce com _versao e carteira de R$ 10,00",
      conta.get("_versao") == 1
      and db.buscar_carteira(conta["usuario"])["saldo_carteira_centavos"]
      == 1000)

copia_nome = db.buscar_conta(conta["usuario"])
copia_atividade = db.buscar_conta(conta["usuario"])
copia_nome["nome"] = "Ana Novo Nome"
db.salvar_conta(copia_nome)
copia_atividade["ultima_atividade"] = 1234567890
db.salvar_conta(copia_atividade)  # cópia velha, campo só dela: mescla
atual = db.buscar_conta(conta["usuario"], fresco=True)
check("merge: nome novo e ultima_atividade coexistem, saldo intacto",
      atual["nome"] == "Ana Novo Nome"
      and atual["ultima_atividade"] == 1234567890
      and atual["perfil"]["saldo"] == 1000)

# Saque duplo do jeito da rota: as duas cópias leem R$ 10,00, as duas
# debitam tudo e anexam o registro; só a primeira pode gravar.
saque1 = db.buscar_conta(conta["usuario"])
saque2 = db.buscar_conta(conta["usuario"])
for copia, saque_id in ((saque1, "SQ-AAAA"), (saque2, "SQ-BBBB")):
    copia["perfil"]["saldo"] = 0
    copia["perfil"]["guardado"] = 0
    copia["perfil"].setdefault("saques", []).append(
        {"id": saque_id, "tipo": "saque_pix", "valor": 1000,
         "saldo_depois": 0, "quando": 1})
db.salvar_conta(saque1)
try:
    db.salvar_conta(saque2)
    conflito = False
except banco.ConflitoVersao:
    conflito = True
atual = db.buscar_conta(conta["usuario"], fresco=True)
check("saque duplo: segundo conflita, saldo sai uma vez só",
      conflito and atual["perfil"]["saldo"] == 0
      and len(atual["perfil"]["saques"]) == 1)

# Depósito × saque: saque com cópia anterior ao depósito não apaga
# o crédito; depósito com cópia anterior ao saque soma no saldo atual.
db = banco_novo()
conta = registrar("bia@familia.com")
copia_antes_deposito = db.buscar_conta(conta["usuario"])
carteira.comprar_saldo_direto(
    db.buscar_conta(conta["usuario"]), ITENS, 1000, 1000,
    DADOS["nome"], DADOS["cpf"], DADOS["telefone"], chave="dep-1")
check("depósito credita sobre o saldo atual",
      db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 2000)
copia_antes_deposito["perfil"]["saldo"] = 0  # saque calculado no velho
try:
    db.salvar_conta(copia_antes_deposito)
    conflito = False
except banco.ConflitoVersao:
    conflito = True
check("saque velho × depósito: conflita e crédito fica",
      conflito
      and db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 2000)

copia_antes_saque = db.buscar_conta(conta["usuario"])
saque = db.buscar_conta(conta["usuario"])
saque["perfil"]["saldo"] = 500
saque["perfil"].setdefault("saques", []).append(
    {"id": "SQ-CCCC", "tipo": "saque_pix", "valor": 1500,
     "saldo_depois": 500, "quando": 2})
db.salvar_conta(saque)
carteira.registrar_saque_pix(saque, 1500, "email", "a***@familia.com",
                             saque_id="SQ-CCCC")
carteira.comprar_saldo_direto(
    copia_antes_saque, ITENS, 1000, 1000,
    DADOS["nome"], DADOS["cpf"], DADOS["telefone"], chave="dep-2")
atual = db.buscar_conta(conta["usuario"], fresco=True)
check("depósito com cópia pré-saque soma no saldo pós-saque",
      atual["perfil"]["saldo"] == 1500
      and copia_antes_saque["perfil"]["saldo"] == 1500)
cart = carteira.garantir_carteira(atual, fresco=True)
check("histórico: saque e depósitos uma vez cada, espelho certo",
      [i["tipo"] for i in cart["historico"]].count("saque_pix") == 1
      and [i["tipo"] for i in cart["historico"]].count("compra_saldo") == 2
      and cart["saldo_carteira_centavos"] == 1500)

# Rota de saque segura conta["perfil"] ANTES de resolver a chave Pix
# e debita nele depois: sincronizar a conta não pode trocar o perfil.
conta_rota = db.buscar_conta(conta["usuario"])
perfil_rota = conta_rota["perfil"]
tipo, mascara, erro_pix = carteira.resolver_chave_pix(
    conta_rota, "529.982.247-25")
perfil_rota["saldo"] -= 400
perfil_rota.setdefault("saques", []).append(
    {"id": "SQ-ROTA", "tipo": "saque_pix", "valor": 400,
     "saldo_depois": perfil_rota["saldo"], "quando": 3})
db.salvar_conta(conta_rota)
carteira.registrar_saque_pix(conta_rota, 400, tipo, mascara,
                             saque_id="SQ-ROTA")
check("débito no perfil segurado pela rota persiste ao salvar",
      erro_pix is None
      and db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 1100)
# Volta o saldo p/ os próximos checks.
carteira.ajustar_saldo_carteira(
    db.buscar_conta(conta["usuario"]), 400, "volta p/ teste")

# Compra repetida (mesma chave, chamada nova) não credita de novo.
_, _, _, _, repetida = carteira.comprar_saldo_direto(
    db.buscar_conta(conta["usuario"]), ITENS, 1000, 1000,
    DADOS["nome"], DADOS["cpf"], DADOS["telefone"], chave="dep-2")
check("compra com mesma chave é repetida e não duplica",
      repetida
      and db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 1500)

# Retry interno: carteira conflita DEPOIS da conta creditada; a
# operação relê, vê a marca e só completa o histórico.
_original_salvar_cart = banco.BancoDemonstracao._salvar_carteira_banco
_falhas = {"restam": 1}


def _salvar_cart_falhando(self, doc, versao_esperada):
    if _falhas["restam"] and any(
            i.get("chave") == "dep-retry"
            for i in doc.get("historico", [])):
        _falhas["restam"] -= 1
        raise banco.ConflitoVersao("conflito simulado no teste")
    return _original_salvar_cart(self, doc, versao_esperada)


banco.BancoDemonstracao._salvar_carteira_banco = _salvar_cart_falhando
try:
    _, erro, status, _, repetida = carteira.comprar_saldo_direto(
        db.buscar_conta(conta["usuario"]), ITENS, 1000, 1000,
        DADOS["nome"], DADOS["cpf"], DADOS["telefone"], chave="dep-retry")
finally:
    banco.BancoDemonstracao._salvar_carteira_banco = _original_salvar_cart
atual = db.buscar_conta(conta["usuario"], fresco=True)
cart = carteira.garantir_carteira(atual, fresco=True)
check("retry após conflito na carteira: credita 1x, histórico 1x",
      erro is None and status == 200 and not repetida
      and atual["perfil"]["saldo"] == 2500
      and sum(1 for i in cart["historico"]
              if i.get("chave") == "dep-retry") == 1)

# Compras juntas em threads, todas com cópia velha do mesmo saldo.
db = banco_novo()
conta = registrar("caio@familia.com")
copias = [db.buscar_conta(conta["usuario"]) for _ in range(10)]
erros = []


def comprar(i):
    try:
        carteira.comprar_saldo_direto(
            copias[i], ITENS, 1000, 1000, DADOS["nome"], DADOS["cpf"],
            DADOS["telefone"], chave=f"thread-{i}")
    except Exception as exc:  # noqa: BLE001
        erros.append(exc)


threads = [threading.Thread(target=comprar, args=(i,)) for i in range(10)]
for t in threads:
    t.start()
for t in threads:
    t.join()
atual = db.buscar_conta(conta["usuario"], fresco=True)
cart = carteira.garantir_carteira(atual, fresco=True)
check("10 compras juntas: nenhum crédito se perde nem duplica",
      not erros and atual["perfil"]["saldo"] == 11000
      and sum(1 for i in cart["historico"]
              if i["tipo"] == "compra_saldo") == 10
      and cart["saldo_carteira_centavos"] == 11000)

# Bônus do dia em corrida e bônus afiliado repetido: uma vez só.
conta_bonus = db.buscar_conta(conta["usuario"])
conta_bonus["perfil"]["bonus_dia"] = "2026-12-30"
db.salvar_conta(conta_bonus)
copias_bonus = [db.buscar_conta(conta["usuario"]) for _ in range(4)]
threads = [threading.Thread(
    target=carteira.creditar_bonus_carteira, args=(c, 200))
    for c in copias_bonus]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("bônus do dia em corrida credita uma vez",
      db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 11200)
_, creditou1 = carteira.creditar_bonus_afiliado(
    db.buscar_conta(conta["usuario"]), 500, "afiliado-mp-1-dono", "bônus")
_, creditou2 = carteira.creditar_bonus_afiliado(
    db.buscar_conta(conta["usuario"]), 500, "afiliado-mp-1-dono", "bônus")
check("bônus afiliado idempotente por chave",
      creditou1 and not creditou2
      and db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 11700)

# Ajuste do admin sobre cópia velha usa o saldo atual.
copia_velha = db.buscar_conta(conta["usuario"])
carteira.ajustar_saldo_carteira(
    db.buscar_conta(conta["usuario"]), 300, "ajuste um")
_, antes, depois, erro = carteira.ajustar_saldo_carteira(
    copia_velha, -200, "ajuste dois")
check("ajuste admin relê saldo atual (antes/depois certos)",
      erro is None and antes == 12000 and depois == 11800)

# Afiliado do pedido MP sobrevive a salvar/atualizar/normalizar.
pedido = carteira.registrar_pedido_mp(
    db.buscar_conta(conta["usuario"]), "ref-afiliado", ITENS, 1000, 1000,
    {"nome": DADOS["nome"], "cpf": "52998224725",
     "cpf_mascara": "529.982.247-25", "telefone": "16999998888"},
    metodo="pix", afiliado_codigo="ABC12345",
    afiliado_usuario="dono@familia.com")
carteira.atualizar_pedido_mp(
    db.buscar_conta(conta["usuario"]), "ref-afiliado",
    pagamento_id="999", status="pending")
cart = carteira.garantir_carteira(
    db.buscar_conta(conta["usuario"]), fresco=True)
pedido_salvo = cart["pagamentos_mp"][-1]
check("afiliado do pedido MP não é descartado ao salvar",
      pedido["afiliado_usuario"] == "dono@familia.com"
      and pedido_salvo["afiliado_codigo"] == "ABC12345"
      and pedido_salvo["afiliado_usuario"] == "dono@familia.com"
      and pedido_salvo["afiliado_creditado"] is False
      and pedido_salvo["pagamento_id"] == "999")

# Outro processo (segunda instância, mesmo arquivo) grava; leitura
# fresca vê, cache não, e cópia velha mescla sem apagar o saldo novo.
outro = banco.BancoDemonstracao()
conta_outro = outro.buscar_conta(conta["usuario"], fresco=True)
conta_outro["perfil"]["saldo"] = 20000
outro.salvar_conta(conta_outro)
check("leitura fresca enxerga gravação de outro processo",
      db.buscar_conta(conta["usuario"], fresco=True)["perfil"]["saldo"]
      == 20000)

# Limpar dados sobe a versão: cópia velha não ressuscita histórico.
cart_velha = db.buscar_carteira(conta["usuario"], fresco=True)
db.limpar_dados()
cart_velha["historico"] = cart_velha["historico"] + [
    {"tipo": "movimento", "descricao": "velho", "chave": "velho"}]
try:
    db.salvar_carteira(cart_velha)
    conflito = False
except banco.ConflitoVersao:
    conflito = True
check("limpar dados: histórico apagado não ressuscita de cópia velha",
      conflito
      and db.buscar_carteira(conta["usuario"], fresco=True)["historico"]
      == [])

# ------------------------------------------------- Mongo (mock fiel)
class DuplicateKeyError(Exception):
    pass


class CursorFalso(list):
    def sort(self, campo, direcao=1):
        return CursorFalso(sorted(
            self, key=lambda d: d.get(campo, 0), reverse=direcao < 0))

    def limit(self, n):
        return CursorFalso(self[:n])


class ResultadoFalso:
    def __init__(self, matched):
        self.matched_count = matched


def _casa(doc, filtro):
    for chave, esperado in filtro.items():
        if isinstance(esperado, dict):
            if "$exists" in esperado:
                if (chave in doc) != esperado["$exists"]:
                    return False
            elif "$lte" in esperado:
                if not doc.get(chave, 0) <= esperado["$lte"]:
                    return False
            else:
                return False
        elif doc.get(chave) != esperado:
            return False
    return True


class ColecaoFalsa:
    """Mongo de mentirinha com filtro/upsert/índice único de verdade."""

    def __init__(self):
        self.docs = []

    def create_index(self, *a, **k):
        pass

    def find_one(self, filtro, projecao=None):
        for doc in self.docs:
            if _casa(doc, filtro):
                return {k: copy.deepcopy(v) for k, v in doc.items()
                        if k != "_id"} if projecao else copy.deepcopy(doc)
        return None

    def replace_one(self, filtro, doc, upsert=False):
        for i, atual in enumerate(self.docs):
            if _casa(atual, filtro):
                novo = copy.deepcopy(doc)
                if "_id" in atual and "_id" not in novo:
                    novo["_id"] = atual["_id"]
                self.docs[i] = novo
                return ResultadoFalso(1)
        if upsert:
            for campo in ("usuario", "code", "_id"):
                if campo in doc and any(
                        d.get(campo) == doc[campo] for d in self.docs):
                    raise DuplicateKeyError(campo)
            self.docs.append(copy.deepcopy(doc))
            return ResultadoFalso(0)
        return ResultadoFalso(0)

    def find(self, filtro, projecao=None):
        return CursorFalso([
            {k: copy.deepcopy(v) for k, v in d.items() if k != "_id"}
            for d in self.docs if _casa(d, filtro)])

    def delete_one(self, filtro):
        self.docs = [d for d in self.docs if not _casa(d, filtro)]

    def delete_many(self, filtro):
        antes = len(self.docs)
        self.docs = [d for d in self.docs if not _casa(d, filtro)]
        return ResultadoFalso(antes - len(self.docs))

    def insert_one(self, doc):
        self.docs.append(copy.deepcopy(doc))


def mongo_falso():
    mongo = banco.BancoMongo.__new__(banco.BancoMongo)
    mongo._iniciar_cache()
    mongo.contas, mongo.sessoes = ColecaoFalsa(), ColecaoFalsa()
    mongo.carteira_poker = ColecaoFalsa()
    mongo.admin_poker, mongo.sessoes_admin = ColecaoFalsa(), ColecaoFalsa()
    mongo.auditoria_admin = ColecaoFalsa()
    mongo.configuracao_poker = ColecaoFalsa()
    mongo.salas_poker = ColecaoFalsa()
    mongo.erro_mongo = ""
    banco._BANCO = mongo
    return mongo


mongo = mongo_falso()
conta_m = registrar("mongo@familia.com")
_, token2, erro2, status2 = contas.registrar(
    "Outro Nome", "mongo@familia.com", "outrasenha1")
check("Mongo: registro duplicado é 409, sem sessão e sem sobrescrever",
      status2 == 409 and token2 is None and len(mongo.contas.docs) == 1
      and len(mongo.sessoes.docs) == 1)
check("Mongo: criar_conta de existente devolve False (insert-only)",
      mongo.criar_conta({"usuario": "mongo@familia.com",
                         "senha_hash": "x"}) is False
      and len(mongo.contas.docs) == 1)

copia_a = mongo.buscar_conta("mongo@familia.com")
copia_b = mongo.buscar_conta("mongo@familia.com")
copia_a["perfil"]["saldo"] = 0
mongo.salvar_conta(copia_a)
copia_b["perfil"]["saldo"] = 0
copia_b["perfil"].setdefault("saques", []).append(
    {"id": "SQ-MONGO", "tipo": "saque_pix", "valor": 1000, "quando": 1})
try:
    mongo.salvar_conta(copia_b)
    conflito = False
except banco.ConflitoVersao:
    conflito = True
check("Mongo: replace condicionado à versão barra saque duplo",
      conflito
      and mongo.buscar_conta("mongo@familia.com", fresco=True)
      ["perfil"]["saldo"] == 0)
copia_nome = mongo.buscar_conta("mongo@familia.com")
mongo.buscar_conta("mongo@familia.com", fresco=True)
copia_nome["nome"] = "Mongo Novo"
mongo.salvar_conta(copia_nome)
check("Mongo: merge de campo único sobre versão atual",
      mongo.buscar_conta("mongo@familia.com", fresco=True)["nome"]
      == "Mongo Novo")

carteira.comprar_saldo_direto(
    mongo.buscar_conta("mongo@familia.com"), ITENS, 1000, 1000,
    DADOS["nome"], DADOS["cpf"], DADOS["telefone"], chave="mongo-dep")
carteira.registrar_pedido_mp(
    mongo.buscar_conta("mongo@familia.com"), "ref-mongo", ITENS, 1000, 1000,
    {"nome": DADOS["nome"], "cpf": "52998224725",
     "cpf_mascara": "529.982.247-25", "telefone": "16999998888"},
    metodo="pix", afiliado_codigo="XYZ98765",
    afiliado_usuario="dono@familia.com")
cart_m = carteira.garantir_carteira(
    mongo.buscar_conta("mongo@familia.com"), fresco=True)
check("Mongo: compra credita e afiliado do pedido fica salvo",
      mongo.buscar_conta("mongo@familia.com", fresco=True)
      ["perfil"]["saldo"] == 1000
      and cart_m["pagamentos_mp"][-1]["afiliado_usuario"]
      == "dono@familia.com")

# Legado sem _versao migra uma vez; depois a trava vale.
legado = {"usuario": "legado@familia.com", "nome": "Legado",
          "salt": "aa" * 16, "senha_hash": "bb" * 32,
          "perfil": {"saldo": 700, "guardado": 0, "saques": []}}
mongo.contas.docs.append(copy.deepcopy(legado))
copia_legado = mongo.buscar_conta("legado@familia.com", fresco=True)
copia_legado["nome"] = "Legado Novo"
mongo.salvar_conta(copia_legado)
check("Mongo: documento legado sem versão migra p/ _versao=1",
      mongo.buscar_conta("legado@familia.com", fresco=True)["_versao"] == 1
      and mongo.criar_conta(copy.deepcopy(legado)) is False)

# --------------------------------------- MONGO_URI fora: falha fechado
banco.reiniciar_banco()
os.environ["MONGO_URI"] = "mongodb://usuario:segredo@host.invalid/db"
_banco_mongo_original = banco.BancoMongo
_chamadas = {"n": 0}


def _mongo_quebrado(uri):
    _chamadas["n"] += 1
    raise RuntimeError(f"não conectou em {uri}")


banco.BancoMongo = _mongo_quebrado
try:
    try:
        banco.get_banco()
        falhou = False
    except banco.ErroBancoIndisponivel as exc:
        falhou = True
        mensagem = str(exc)
    try:
        contas.modo_local()
        modo_local_ok = True
    except banco.ErroBancoIndisponivel:
        modo_local_ok = False
    try:
        contas.restaurar_local({"conta": {}}, "segredo123")
        restaurou = True
    except banco.ErroBancoIndisponivel:
        restaurou = False
finally:
    banco.BancoMongo = _banco_mongo_original
    os.environ.pop("MONGO_URI", None)
check("MONGO_URI fora do ar: erro claro, sem cair p/ demonstração",
      falhou and "MONGO_URI" in mensagem and "segredo" not in mensagem
      and banco._BANCO is None and not modo_local_ok and not restaurou)
check("falha do Mongo não martela conexão a cada chamada",
      _chamadas["n"] == 1)
banco.reiniciar_banco()
check("sem MONGO_URI volta o modo demonstração local",
      banco_novo().modo == "demonstracao" and contas.modo_local())

# ------------------------------------------------- restaurar forjado
db = banco_novo()
dono = registrar("dono@familia.com")
dono["perfil"]["codigo_afiliado"] = "DONO1234"
db.salvar_conta(dono)

salt, digest = contas.hash_senha("segredo123")
forjado = {
    "versao": 1,
    "conta": {
        "usuario": "forjado@familia.com", "nome": "Forjado",
        "salt": salt, "senha_hash": digest,
        "perfil": {
            "saldo": 999_999_999, "guardado": 999_999_999,
            "xp": 999_999_999,
            "stats": {"maos": 999_999_999, "maiorPremio": 999_999_999},
            "avatar": "avatar-01",
            "foto": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
            "codigo_afiliado": "DONO1234",
            "saques": [{"id": "SQ-X", "tipo": "saque_pix",
                        "valor": 999_999_999, "saldo_depois": 999_999_999,
                        "quando": 1}],
        },
        "criada_em": 1,
    },
    "carteira": {
        "historico": [{"tipo": "compra_saldo", "descricao": "forjado",
                       "valor_carteira_centavos": 999_999_999,
                       "saldo_carteira_centavos_depois": 999_999_999,
                       "chave": "forjada", "quando": 1}],
        "pagamentos_mp": [{"referencia": "ref-forjada",
                           "pagamento_id": "123", "status": "pending",
                           "preco_centavos": 1000, "saldo_centavos": 1000}],
    },
}
conta_r, token_r, erro_r, status_r = contas.restaurar_local(
    copy.deepcopy(forjado), "segredo123")
cart_r = carteira.garantir_carteira(conta_r, fresco=True)
check("restaurar forjado: saldo limitado ao teto, guardado <= saldo",
      status_r == 200
      and conta_r["perfil"]["saldo"] == contas.RESTAURACAO_TETO_CENTAVOS
      and conta_r["perfil"]["guardado"] <= conta_r["perfil"]["saldo"]
      and cart_r["saldo_carteira_centavos"]
      == contas.RESTAURACAO_TETO_CENTAVOS)
check("restaurar forjado: foto svg, pedido MP e afiliado alheio fora",
      conta_r["perfil"]["foto"] == ""
      and cart_r["pagamentos_mp"] == []
      and conta_r["perfil"]["codigo_afiliado"] == ""
      and all(abs(i["valor_carteira_centavos"])
              <= contas.RESTAURACAO_TETO_CENTAVOS
              for i in cart_r["historico"]))

# Legítimo sem assinatura dentro do teto restaura como estava.
salt, digest = contas.hash_senha("segredo123")
legitimo = {"conta": {
    "usuario": "legitimo@familia.com", "nome": "Legítimo",
    "salt": salt, "senha_hash": digest,
    "perfil": {"saldo": 5000, "guardado": 2000, "avatar": "avatar-02",
               "foto": "", "saques": []},
    "criada_em": 1700000000}, "carteira": {"historico": []}}
conta_l, _, _, status_l = contas.restaurar_local(legitimo, "segredo123")
check("restaurar legítimo sem assinatura preserva saldo dentro do teto",
      status_l == 200 and conta_l["perfil"]["saldo"] == 5000
      and conta_l["perfil"]["guardado"] == 2000)

# Assinado pelo servidor restaura inteiro; adulterado volta ao teto.
os.environ["POKER_SENHA_ADMIN"] = "segredo-do-servidor-teste"
try:
    db = banco_novo()
    conta_s = registrar("assinado@familia.com")
    conta_s["perfil"]["saldo"] = 500_000
    db.salvar_conta(conta_s)
    snapshot = contas.snapshot_local(
        db.buscar_conta("assinado@familia.com", fresco=True))
    check("snapshot local sai assinado com segredo no ambiente",
          bool(snapshot.get("assinatura")))
    banco_novo()  # disco apagado no reinício
    conta_r, _, _, status_r = contas.restaurar_local(
        copy.deepcopy(snapshot), "segredo123")
    check("snapshot assinado restaura saldo inteiro acima do teto",
          status_r == 200 and conta_r["perfil"]["saldo"] == 500_000)
    banco_novo()
    adulterado = copy.deepcopy(snapshot)
    adulterado["conta"]["perfil"]["saldo"] = 999_999_999
    conta_r, _, _, status_r = contas.restaurar_local(
        adulterado, "segredo123")
    check("snapshot adulterado perde a assinatura e cai no teto",
          status_r == 200
          and conta_r["perfil"]["saldo"]
          == contas.RESTAURACAO_TETO_CENTAVOS)
finally:
    os.environ.pop("POKER_SENHA_ADMIN", None)

# ------------------------------------------------------------- foto
from PIL import Image  # noqa: E402


def foto_bytes(formato, tamanho=(600, 400)):
    buf = io.BytesIO()
    Image.new("RGB", tamanho, (30, 120, 60)).save(buf, formato)
    return buf.getvalue()


class ArquivoFalso:
    def __init__(self, bruto, nome="foto.png"):
        self._buf = io.BytesIO(bruto)
        self.filename = nome

    def read(self, n=-1):
        return self._buf.read(n)


uri, erro = contas.processar_foto(ArquivoFalso(foto_bytes("PNG")))
check("foto PNG legítima vira jpeg 256 embutido",
      erro is None and uri.startswith("data:image/jpeg;base64,")
      and contas._foto_valida(uri) == uri)
uri, erro = contas.processar_foto(ArquivoFalso(foto_bytes("GIF")))
check("foto GIF é recusada (só jpeg/png/webp)", uri is None and erro)


def png_bomba(largura, altura):
    """PNG mínimo com IHDR gigante: bomba pelo cabeçalho."""
    def pedaco(tipo, dados):
        return (struct.pack(">I", len(dados)) + tipo + dados
                + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", largura, altura, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 64)
    return (b"\x89PNG\r\n\x1a\n" + pedaco(b"IHDR", ihdr)
            + pedaco(b"IDAT", idat) + pedaco(b"IEND", b""))


uri, erro = contas.processar_foto(ArquivoFalso(png_bomba(20000, 20000)))
check("foto bomba barrada pelas dimensões antes de converter",
      uri is None and "dimensões" in erro)
uri, erro = contas.processar_foto(
    ArquivoFalso(b"x" * (contas.FOTO_MAX_BYTES + 1)))
check("foto acima de 1,5 MB é recusada", uri is None and erro)

import base64 as _b64  # noqa: E402

png_uri = "data:image/png;base64," + _b64.b64encode(
    foto_bytes("PNG", (64, 64))).decode()
webp_uri = "data:image/webp;base64," + _b64.b64encode(
    foto_bytes("WEBP", (64, 64))).decode()
check("foto guardada: png/webp reais passam",
      contas._foto_valida(png_uri) == png_uri
      and contas._foto_valida(webp_uri) == webp_uri)
for nome, foto_ruim in (
        ("svg", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="),
        ("html", "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg=="),
        ("gif", "data:image/gif;base64,R0lGODlhAQABAAAAADs="),
        ("jpeg falso", "data:image/jpeg;base64,"
         + _b64.b64encode(b"<svg onload=alert(1)>").decode()),
        ("base64 quebrado", "data:image/png;base64,!!!"),
        ("png bomba", "data:image/png;base64,"
         + _b64.b64encode(png_bomba(20000, 20000)).decode())):
    check(f"foto guardada {nome} é descartada",
          contas._foto_valida(foto_ruim) == ""
          and contas.perfil_limpo({"foto": foto_ruim})["foto"] == "")

# ---------------------------------------------- registro em corrida
db = banco_novo()
resultados = []


def registrar_corrida(i):
    resultados.append(contas.registrar(
        f"Corrida {i}", "corrida@familia.com", f"segredo{i}23"))


threads = [threading.Thread(target=registrar_corrida, args=(i,))
           for i in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
statuses = sorted(r[3] for r in resultados)
dados_arquivo = json.load(open(os.environ["POKER_DATA_FILE"],
                               encoding="utf-8"))
check("registro em corrida: uma conta, uma sessão, resto 409",
      statuses == [201] + [409] * 7
      and len(dados_arquivo["contas"]) == 1
      and len(dados_arquivo["sessoes"]) == 1
      and len(dados_arquivo["carteira_poker"]) == 1)

print(f"\n{ok} verificações de segurança passaram.")
