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
import copy
import json
import os
import threading
import time

_LOCK = threading.Lock()
_BANCO = None  # instância única, criada na primeira vez que alguém pede

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Cache de sessão/conta/carteira (30/12/2026, ordem do Ferrari):
# o polling da mesa (450ms) + saldo (2s) fazia ~15 buscas por
# jogador/segundo no Mongo (sessão+conta repetidas a cada consulta).
# Agora sessão, conta e carteira ficam na memória por poucos
# segundos. O que NÃO muda: estado da mesa/cartas/apostas/pote
# nunca passa por cache — vem direto da sala em memória a cada
# polling de 450ms, igualzinho entre os jogadores.
# Saldo também não atrasa: toda gravação (aposta/fim de mão,
# depósito, saque, bônus, ajuste do admin) atualiza o cache na
# mesma hora (write-through) e a próxima consulta já vê o valor
# novo. O TTL curto só cobre mudança feita fora deste servidor
# (ex.: direto no Mongo), que aparece em até CACHE_TTL_SEGUNDOS.
CACHE_TTL_SEGUNDOS = 5.0
CACHE_TTL_VAZIO_SEGUNDOS = 2.0  # "não achou" dura menos


class _CacheSessaoConta:
    """Cache em memória de sessão/conta/carteira p/ os dois bancos.

    As classes concretas implementam os métodos *_banco (ida real
    ao Mongo/arquivo); aqui ficam os métodos públicos com cache.
    Devolve sempre cópia profunda: quem recebe pode mexer no dict
    sem contaminar o cache nem persistir sem salvar.
    """

    def _iniciar_cache(self):
        self._cache_lock = threading.RLock()
        self._cache = {"sessao": {}, "conta": {}, "carteira": {},
                       "sessao_admin": {}}
        self._cache_stats = {"acertos": 0, "idas_ao_banco": 0}

    def _trava_cache(self):
        # Preguiçoso: mock de teste monta o banco sem __init__.
        if not hasattr(self, "_cache_lock"):
            self._iniciar_cache()
        return self._cache_lock

    def _cache_buscar(self, tipo, chave, buscar_banco):
        agora = time.monotonic()
        with self._trava_cache():
            item = self._cache[tipo].get(chave)
            if item and item[0] > agora:
                self._cache_stats["acertos"] += 1
                return copy.deepcopy(item[1])
            # Miss: busca segurando a trava p/ uma gravação
            # simultânea não ser sobrescrita por leitura velha.
            valor = buscar_banco(chave)
            self._cache_stats["idas_ao_banco"] += 1
            ttl = (CACHE_TTL_SEGUNDOS if valor is not None
                   else CACHE_TTL_VAZIO_SEGUNDOS)
            self._cache[tipo][chave] = (agora + ttl, copy.deepcopy(valor))
            return copy.deepcopy(valor)

    def _cache_guardar(self, tipo, chave, valor):
        with self._trava_cache():
            self._cache[tipo][chave] = (
                time.monotonic() + CACHE_TTL_SEGUNDOS,
                copy.deepcopy(valor))

    def _cache_apagar(self, tipo, chave=None):
        with self._trava_cache():
            if chave is None:
                self._cache[tipo].clear()
            else:
                self._cache[tipo].pop(chave, None)

    # -- conta --
    def buscar_conta(self, usuario):
        if not usuario:
            return None
        return self._cache_buscar("conta", usuario,
                                  self._buscar_conta_banco)

    def salvar_conta(self, conta):
        with self._trava_cache():
            self._salvar_conta_banco(conta)
            # Write-through: saldo/perfil novo vale já na próxima
            # consulta, sem esperar o TTL.
            self._cache_guardar("conta", conta["usuario"], conta)

    def listar_contas(self):
        contas = self._listar_contas_banco()
        for conta in contas:
            if isinstance(conta, dict) and conta.get("usuario"):
                self._cache_guardar("conta", conta["usuario"], conta)
        return copy.deepcopy(contas)

    # -- carteira (saldo) --
    def buscar_carteira(self, usuario):
        if not usuario:
            return None
        return self._cache_buscar("carteira", usuario,
                                  self._buscar_carteira_banco)

    def salvar_carteira(self, carteira):
        with self._trava_cache():
            self._salvar_carteira_banco(carteira)
            self._cache_guardar("carteira", carteira["usuario"], carteira)

    # -- sessão do jogador --
    def criar_sessao(self, token_hash, sessao):
        with self._trava_cache():
            self._criar_sessao_banco(token_hash, sessao)
            self._cache_guardar("sessao", token_hash, sessao)

    def buscar_sessao(self, token_hash):
        if not token_hash:
            return None
        return self._cache_buscar("sessao", token_hash,
                                  self._buscar_sessao_banco)

    def apagar_sessao(self, token_hash):
        with self._trava_cache():
            self._apagar_sessao_banco(token_hash)
            self._cache_apagar("sessao", token_hash)

    def apagar_sessoes_usuario(self, usuario):
        with self._trava_cache():
            self._apagar_sessoes_usuario_banco(usuario)
            self._cache["sessao"] = {
                k: v for k, v in self._cache["sessao"].items()
                if not (isinstance(v[1], dict)
                        and v[1].get("usuario") == usuario)}

    # -- sessão do admin --
    def criar_sessao_admin(self, token_hash, sessao):
        with self._trava_cache():
            self._criar_sessao_admin_banco(token_hash, sessao)
            self._cache_guardar("sessao_admin", token_hash, sessao)

    def buscar_sessao_admin(self, token_hash):
        if not token_hash:
            return None
        return self._cache_buscar("sessao_admin", token_hash,
                                  self._buscar_sessao_admin_banco)

    def apagar_sessao_admin(self, token_hash):
        with self._trava_cache():
            self._apagar_sessao_admin_banco(token_hash)
            self._cache_apagar("sessao_admin", token_hash)

    def apagar_todas_sessoes_admin(self):
        with self._trava_cache():
            self._apagar_todas_sessoes_admin_banco()
            self._cache_apagar("sessao_admin")

    def limpar_dados(self):
        with self._trava_cache():
            resultado = self._limpar_dados_banco()
            # Históricos saíram das contas/carteiras: cache delas
            # fora p/ não ressuscitar histórico apagado. Sessões
            # ficam (limpar banco não desloga ninguém).
            self._cache_apagar("conta")
            self._cache_apagar("carteira")
            return resultado


class BancoDemonstracao(_CacheSessaoConta):
    """Guarda contas/sessões num arquivo JSON local (modo demonstração)."""

    modo = "demonstracao"

    def __init__(self):
        self._iniciar_cache()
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
    def _buscar_conta_banco(self, usuario):
        with _LOCK:
            return self._ler()["contas"].get(usuario)

    def _salvar_conta_banco(self, conta):
        with _LOCK:
            dados = self._ler()
            dados["contas"][conta["usuario"]] = conta
            self._gravar(dados)

    def _listar_contas_banco(self):
        with _LOCK:
            return list(self._ler()["contas"].values())

    def _buscar_carteira_banco(self, usuario):
        with _LOCK:
            return self._ler().get("carteira_poker", {}).get(usuario)

    def _salvar_carteira_banco(self, carteira):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("carteira_poker", {})[carteira["usuario"]] = carteira
            self._gravar(dados)

    def _criar_sessao_banco(self, token_hash, sessao):
        with _LOCK:
            dados = self._ler()
            dados["sessoes"][token_hash] = sessao
            self._limpar_vencidas(dados)
            self._gravar(dados)

    def _buscar_sessao_banco(self, token_hash):
        with _LOCK:
            return self._ler()["sessoes"].get(token_hash)

    def _apagar_sessao_banco(self, token_hash):
        with _LOCK:
            dados = self._ler()
            dados["sessoes"].pop(token_hash, None)
            self._gravar(dados)

    def _apagar_sessoes_usuario_banco(self, usuario):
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

    def _criar_sessao_admin_banco(self, token_hash, sessao):
        with _LOCK:
            dados = self._ler()
            dados.setdefault("sessoes_admin", {})[token_hash] = sessao
            dados["sessoes_admin"] = {
                k: v for k, v in dados["sessoes_admin"].items()
                if isinstance(v, dict) and v.get("expira", 0) > time.time()}
            self._gravar(dados)

    def _buscar_sessao_admin_banco(self, token_hash):
        with _LOCK:
            return self._ler().get("sessoes_admin", {}).get(token_hash)

    def _apagar_sessao_admin_banco(self, token_hash):
        with _LOCK:
            dados = self._ler()
            dados.get("sessoes_admin", {}).pop(token_hash, None)
            self._gravar(dados)

    def _apagar_todas_sessoes_admin_banco(self):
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

    def _limpar_dados_banco(self):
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


class BancoMongo(_CacheSessaoConta):
    """Guarda contas/sessões no MongoDB (Atlas ou local)."""

    modo = "mongodb"

    def __init__(self, uri):
        self._iniciar_cache()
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

    def _buscar_conta_banco(self, usuario):
        conta = self.contas.find_one({"usuario": usuario}, {"_id": 0})
        return conta

    def _salvar_conta_banco(self, conta):
        self.contas.replace_one({"usuario": conta["usuario"]},
                                dict(conta), upsert=True)

    def _listar_contas_banco(self):
        return list(self.contas.find({}, {"_id": 0}))

    def _buscar_carteira_banco(self, usuario):
        return self.carteira_poker.find_one({"usuario": usuario}, {"_id": 0})

    def _salvar_carteira_banco(self, carteira):
        self.carteira_poker.replace_one(
            {"usuario": carteira["usuario"]}, dict(carteira), upsert=True)

    def _criar_sessao_banco(self, token_hash, sessao):
        self.sessoes.replace_one({"_id": token_hash},
                                 {"_id": token_hash, **sessao}, upsert=True)
        self.sessoes.delete_many({"expira": {"$lte": time.time()}})

    def _buscar_sessao_banco(self, token_hash):
        sessao = self.sessoes.find_one({"_id": token_hash})
        if sessao:
            sessao.pop("_id", None)
        return sessao

    def _apagar_sessao_banco(self, token_hash):
        self.sessoes.delete_one({"_id": token_hash})

    def _apagar_sessoes_usuario_banco(self, usuario):
        self.sessoes.delete_many({"usuario": usuario})

    # -- painel administrador --
    def buscar_admin(self):
        return self.admin_poker.find_one({"_id": "admin"}, {"_id": 0})

    def salvar_admin(self, admin):
        self.admin_poker.replace_one({"_id": "admin"},
                                     {"_id": "admin", **admin}, upsert=True)

    def _criar_sessao_admin_banco(self, token_hash, sessao):
        self.sessoes_admin.replace_one(
            {"_id": token_hash}, {"_id": token_hash, **sessao}, upsert=True)
        self.sessoes_admin.delete_many({"expira": {"$lte": time.time()}})

    def _buscar_sessao_admin_banco(self, token_hash):
        sessao = self.sessoes_admin.find_one({"_id": token_hash})
        if sessao:
            sessao.pop("_id", None)
        return sessao

    def _apagar_sessao_admin_banco(self, token_hash):
        self.sessoes_admin.delete_one({"_id": token_hash})

    def _apagar_todas_sessoes_admin_banco(self):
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

    def _limpar_dados_banco(self):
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
