# -*- coding: utf-8 -*-
"""
banco.py — Onde as contas e sessões ficam guardadas.

Dois modos, escolhidos automaticamente:

1. MongoDB (produção): se a variável de ambiente MONGO_URI estiver
   definida, usa o MongoDB (Atlas ou local) nas coleções:
     - contas        (uma conta por documento, perfil embutido)
     - carteira_poker (saldo simulado da carteira, fichas, guardado
                       e histórico de compras/saques simulados)
     - sessoes       (só o HASH do token de login, nunca o token puro)
     - admin_poker   (só o HASH da senha do painel administrador)
     - sessoes_admin (só o HASH do token do administrador)
     - auditoria_admin (registro de cada ajuste feito no painel)
     - configuracao_poker (credenciais MP de teste CIFRADAS, salvas
       pelo admin colando texto ou enviando txt; nunca em claro)
     - salas_poker   (foto de cada mesa/sala: código, jogadores,
       pilhas, mão em andamento e chat — restaurada na subida do
       servidor, p/ deploy/reinício não apagar as salas)
   Variável opcional: MONGO_DB = nome do banco (padrão: poker_familia).

2. Local no aparelho: sem MONGO_URI, o servidor guarda num arquivo
   JSON temporário (data/contas.json) E o navegador guarda a foto
   da conta/saldo no localStorage do jogador; se a hospedagem
   apagar o disco no reinício, entrar com a senha restaura a conta
   do aparelho. Com MONGO_URI, o Mongo manda e aparelho não guarda
   cópia nenhuma.

Nenhuma credencial fica escrita no código nem no zip: a MONGO_URI vem
sempre do ambiente (veja o README).
"""
import json
import os
import threading
import time

_LOCK = threading.Lock()
_BANCO = None  # instância única, criada na primeira vez que alguém pede

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BancoDemonstracao:
    """Guarda contas/sessões num arquivo JSON local (modo demonstração)."""

    modo = "demonstracao"

    def __init__(self):
        self.arquivo = os.environ.get(
            "POKER_DATA_FILE", os.path.join(RAIZ, "data", "contas.json"))

    # -- leitura/escrita do arquivo inteiro (pequeno: só a família) --
    def _ler(self):
        try:
            with open(self.arquivo, encoding="utf-8") as fh:
                dados = json.load(fh)
            if isinstance(dados, dict) and isinstance(dados.get("contas"), dict):
                dados.setdefault("sessoes", {})
                # equivalente local da coleção carteira_poker do MongoDB
                dados.setdefault("carteira_poker", {})
                dados.setdefault("admin_poker", None)
                dados.setdefault("sessoes_admin", {})
                dados.setdefault("auditoria_admin", [])
                dados.setdefault("configuracao_poker", None)
                dados.setdefault("salas_poker", {})
                return dados
        except (OSError, ValueError):
            pass
        return {"contas": {}, "sessoes": {}, "carteira_poker": {},
                "admin_poker": None, "sessoes_admin": {},
                "auditoria_admin": [], "configuracao_poker": None,
                "salas_poker": {}}

    def _gravar(self, dados):
        pasta = os.path.dirname(self.arquivo)
        if pasta:
            os.makedirs(pasta, exist_ok=True)
        tmp = self.arquivo + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.arquivo)  # troca atômica: não corrompe no meio

    # -- interface comum (igual à do MongoDB) --
    def buscar_conta(self, usuario):
        with _LOCK:
            return self._ler()["contas"].get(usuario)

    def salvar_conta(self, conta):
        with _LOCK:
            dados = self._ler()
            dados["contas"][conta["usuario"]] = conta
            self._gravar(dados)

    def listar_contas(self):
        with _LOCK:
            return list(self._ler()["contas"].values())

    def buscar_carteira(self, usuario):
        with _LOCK:
            return self._ler().get("carteira_poker", {}).get(usuario)

    def salvar_carteira(self, carteira):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("carteira_poker", {})[carteira["usuario"]] = carteira
            self._gravar(dados)

    def criar_sessao(self, token_hash, sessao):
        with _LOCK:
            dados = self._ler()
            dados["sessoes"][token_hash] = sessao
            self._limpar_vencidas(dados)
            self._gravar(dados)

    def buscar_sessao(self, token_hash):
        with _LOCK:
            return self._ler()["sessoes"].get(token_hash)

    def apagar_sessao(self, token_hash):
        with _LOCK:
            dados = self._ler()
            dados["sessoes"].pop(token_hash, None)
            self._gravar(dados)

    def apagar_sessoes_usuario(self, usuario):
        """Encerra todas as sessões de um jogador (bloqueio/reset)."""
        with _LOCK:
            dados = self._ler()
            dados["sessoes"] = {k: v for k, v in dados["sessoes"].items()
                                if v.get("usuario") != usuario}
            self._gravar(dados)

    # -- painel administrador (equivalente local das coleções) --
    def buscar_admin(self):
        with _LOCK:
            return self._ler().get("admin_poker")

    def salvar_admin(self, admin):
        with _LOCK:
            dados = self._ler()
            dados["admin_poker"] = admin
            self._gravar(dados)

    def criar_sessao_admin(self, token_hash, sessao):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("sessoes_admin", {})[token_hash] = sessao
            dados["sessoes_admin"] = {
                k: v for k, v in dados["sessoes_admin"].items()
                if isinstance(v, dict) and v.get("expira", 0) > time.time()}
            self._gravar(dados)

    def buscar_sessao_admin(self, token_hash):
        with _LOCK:
            return self._ler().get("sessoes_admin", {}).get(token_hash)

    def apagar_sessao_admin(self, token_hash):
        with _LOCK:
            dados = self._ler()
            dados.get("sessoes_admin", {}).pop(token_hash, None)
            self._gravar(dados)

    def apagar_todas_sessoes_admin(self):
        with _LOCK:
            dados = self._ler()
            dados["sessoes_admin"] = {}
            self._gravar(dados)

    def registrar_auditoria(self, registro):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("auditoria_admin", []).append(registro)
            dados["auditoria_admin"] = dados["auditoria_admin"][-500:]
            self._gravar(dados)

    def listar_auditoria(self, limite=50):
        with _LOCK:
            return list(reversed(
                self._ler().get("auditoria_admin", [])))[:limite]

    def buscar_configuracao(self):
        with _LOCK:
            return self._ler().get("configuracao_poker")

    def salvar_configuracao(self, configuracao):
        with _LOCK:
            dados = self._ler()
            dados["configuracao_poker"] = configuracao
            self._gravar(dados)

    def apagar_configuracao(self):
        with _LOCK:
            dados = self._ler()
            dados["configuracao_poker"] = None
            self._gravar(dados)

    # -- salas/mesas salvas (não se perdem no reinício) --
    def salvar_sala(self, sala):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("salas_poker", {})[sala["code"]] = sala
            self._gravar(dados)

    def apagar_sala(self, code):
        with _LOCK:
            dados = self._ler()
            if dados.get("salas_poker", {}).pop(code, None) is not None:
                self._gravar(dados)

    def listar_salas(self):
        with _LOCK:
            return list(self._ler().get("salas_poker", {}).values())

    def limpar_dados(self):
        """Limpa salas/chat, históricos e auditoria.

        Contas, saldos (perfil.saldo/guardado e carteira), sessões e
        configuracao_poker (credenciais MP/Cloudinary/Bitly cifradas) ficam
        intactos — só o histórico dentro da conta/carteira sai.
        Devolve contagens do que foi apagado."""
        with _LOCK:
            dados = self._ler()
            salas = len(dados.get("salas_poker", {}))
            auditoria = len(dados.get("auditoria_admin", []))
            historicos = 0
            for conta in dados.get("contas", {}).values():
                perfil = conta.get("perfil", {}) if isinstance(conta, dict) else {}
                if perfil.get("saques"):
                    historicos += len(perfil["saques"])
                    perfil["saques"] = []
            for cart in dados.get("carteira_poker", {}).values():
                if isinstance(cart, dict):
                    historicos += len(cart.get("historico", []) or [])
                    historicos += len(cart.get("pagamentos_mp", []) or [])
                    cart["historico"] = []
                    cart["pagamentos_mp"] = []
            dados["salas_poker"] = {}
            dados["auditoria_admin"] = []
            self._gravar(dados)
            return {"salas": salas, "auditoria": auditoria,
                    "historicos": historicos}

    @staticmethod
    def _limpar_vencidas(dados):
        agora = time.time()
        dados["sessoes"] = {k: v for k, v in dados["sessoes"].items()
                            if isinstance(v, dict) and v.get("expira", 0) > agora}


class BancoMongo:
    """Guarda contas/sessões no MongoDB (Atlas ou local)."""

    modo = "mongodb"

    def __init__(self, uri):
        from pymongo import MongoClient  # import aqui: só exige se for usar
        cliente = MongoClient(uri, serverSelectionTimeoutMS=5000)
        cliente.admin.command("ping")  # falha rápido se a URI estiver errada
        banco = cliente[os.environ.get("MONGO_DB", "poker_familia")]
        self.contas = banco["contas"]
        self.carteira_poker = banco["carteira_poker"]
        self.sessoes = banco["sessoes"]
        self.admin_poker = banco["admin_poker"]
        self.sessoes_admin = banco["sessoes_admin"]
        self.auditoria_admin = banco["auditoria_admin"]
        self.configuracao_poker = banco["configuracao_poker"]
        self.salas_poker = banco["salas_poker"]
        self.contas.create_index("usuario", unique=True)
        self.carteira_poker.create_index("usuario", unique=True)
        self.sessoes.create_index("expira")
        self.sessoes_admin.create_index("expira")
        self.auditoria_admin.create_index("quando")
        self.salas_poker.create_index("code", unique=True)

    def buscar_conta(self, usuario):
        conta = self.contas.find_one({"usuario": usuario}, {"_id": 0})
        return conta

    def salvar_conta(self, conta):
        self.contas.replace_one({"usuario": conta["usuario"]},
                                dict(conta), upsert=True)

    def listar_contas(self):
        return list(self.contas.find({}, {"_id": 0}))

    def buscar_carteira(self, usuario):
        return self.carteira_poker.find_one({"usuario": usuario}, {"_id": 0})

    def salvar_carteira(self, carteira):
        self.carteira_poker.replace_one(
            {"usuario": carteira["usuario"]}, dict(carteira), upsert=True)

    def criar_sessao(self, token_hash, sessao):
        self.sessoes.replace_one({"_id": token_hash},
                                 {"_id": token_hash, **sessao}, upsert=True)
        self.sessoes.delete_many({"expira": {"$lte": time.time()}})

    def buscar_sessao(self, token_hash):
        sessao = self.sessoes.find_one({"_id": token_hash})
        if sessao:
            sessao.pop("_id", None)
        return sessao

    def apagar_sessao(self, token_hash):
        self.sessoes.delete_one({"_id": token_hash})

    def apagar_sessoes_usuario(self, usuario):
        self.sessoes.delete_many({"usuario": usuario})

    # -- painel administrador --
    def buscar_admin(self):
        return self.admin_poker.find_one({"_id": "admin"}, {"_id": 0})

    def salvar_admin(self, admin):
        self.admin_poker.replace_one({"_id": "admin"},
                                     {"_id": "admin", **admin}, upsert=True)

    def criar_sessao_admin(self, token_hash, sessao):
        self.sessoes_admin.replace_one(
            {"_id": token_hash}, {"_id": token_hash, **sessao}, upsert=True)
        self.sessoes_admin.delete_many({"expira": {"$lte": time.time()}})

    def buscar_sessao_admin(self, token_hash):
        sessao = self.sessoes_admin.find_one({"_id": token_hash})
        if sessao:
            sessao.pop("_id", None)
        return sessao

    def apagar_sessao_admin(self, token_hash):
        self.sessoes_admin.delete_one({"_id": token_hash})

    def apagar_todas_sessoes_admin(self):
        self.sessoes_admin.delete_many({})

    def registrar_auditoria(self, registro):
        self.auditoria_admin.insert_one(dict(registro))

    def listar_auditoria(self, limite=50):
        docs = self.auditoria_admin.find({}, {"_id": 0}) \
            .sort("quando", -1).limit(limite)
        return list(docs)

    def buscar_configuracao(self):
        return self.configuracao_poker.find_one(
            {"_id": "mercadopago"}, {"_id": 0})

    def salvar_configuracao(self, configuracao):
        self.configuracao_poker.replace_one(
            {"_id": "mercadopago"},
            {"_id": "mercadopago", **configuracao}, upsert=True)

    def apagar_configuracao(self):
        self.configuracao_poker.delete_one({"_id": "mercadopago"})

    # -- salas/mesas salvas (não se perdem no reinício) --
    def salvar_sala(self, sala):
        self.salas_poker.replace_one({"code": sala["code"]},
                                     dict(sala), upsert=True)

    def apagar_sala(self, code):
        self.salas_poker.delete_one({"code": code})

    def listar_salas(self):
        return list(self.salas_poker.find({}, {"_id": 0}))

    def limpar_dados(self):
        """Igual ao modo local: salas/chat, históricos e auditoria
        fora; contas, saldos, sessões e credenciais salvas intactos."""
        salas = self.salas_poker.delete_many({}).deleted_count
        auditoria = self.auditoria_admin.delete_many({}).deleted_count
        historicos = 0
        for conta in self.contas.find({}, {"_id": 0}):
            perfil = conta.get("perfil", {}) or {}
            if perfil.get("saques"):
                historicos += len(perfil["saques"])
                perfil["saques"] = []
                self.contas.replace_one(
                    {"usuario": conta["usuario"]}, conta)
        for cart in self.carteira_poker.find({}, {"_id": 0}):
            if cart.get("historico") or cart.get("pagamentos_mp"):
                historicos += len(cart.get("historico", []) or [])
                historicos += len(cart.get("pagamentos_mp", []) or [])
                cart["historico"] = []
                cart["pagamentos_mp"] = []
                self.carteira_poker.replace_one(
                    {"usuario": cart["usuario"]}, cart)
        return {"salas": salas, "auditoria": auditoria,
                "historicos": historicos}


def get_banco():
    """Devolve o banco em uso (MongoDB se houver MONGO_URI, senão demo).

    Se a MONGO_URI existir mas o MongoDB não responder, cai para o modo
    demonstração e guarda o erro em banco.erro_mongo, para a tela de
    saúde (/api/saude) mostrar o problema em vez de esconder.
    """
    global _BANCO
    if _BANCO is None:
        uri = os.environ.get("MONGO_URI", "").strip()
        if uri:
            try:
                _BANCO = BancoMongo(uri)
                _BANCO.erro_mongo = ""
                return _BANCO
            except Exception as exc:  # pymongo ausente, URI errada, rede...
                _BANCO = BancoDemonstracao()
                _BANCO.erro_mongo = f"MongoDB não conectou ({exc}); usando demonstração local."
                print("[Poker]", _BANCO.erro_mongo)
        else:
            _BANCO = BancoDemonstracao()
            _BANCO.erro_mongo = ""
    return _BANCO


def reiniciar_banco():
    """Esquece a instância atual (usado pelos testes para trocar o modo)."""
    global _BANCO
    _BANCO = None
