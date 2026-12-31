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

2. Local no aparelho (SÓ fora de produção): sem MONGO_URI, o
   servidor guarda num arquivo JSON temporário (data/contas.json)
   E o navegador guarda a foto da conta/saldo no localStorage do
   jogador. Em produção (Render ou POKER_PRODUCAO=1) o Mongo é
   OBRIGATÓRIO: sem MONGO_URI o servidor falha fechado com erro
   claro, nunca usa o JSON efêmero que o deploy apaga — era isso
   que fazia a mesa jogando sumir depois de cada push. MONGO_URI
   presente mas Mongo fora do ar também falha fechado.

Conta e carteira têm trava de versão otimista (_versao): salvar só
aceita a versão que foi lida (Mongo: replace condicionado à versão;
local: lock + conferência da versão no arquivo). Cópia velha não
sobrescreve saldo novo: campos que só um lado mexeu são mesclados
(ex.: ultima_atividade × depósito) e campo mexido pelos dois lados
(ex.: saldo em saque × depósito) levanta ConflitoVersao p/ quem
chama reler e tentar de novo sem duplicar nem perder crédito.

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

# Quantas bases (foto da versão lida) guardar p/ mesclar cópia velha.
_MAX_BASES = 400
# Tentativas de salvar mesclando antes de desistir com conflito.
_MAX_TENTATIVAS_SALVAR = 8


class ConflitoVersao(Exception):
    """Cópia velha tentou sobrescrever conta/carteira mais nova.

    Quem chama deve reler a versão atual e refazer a operação
    (as operações da carteira fazem isso sozinhas, com idempotência).
    Nunca é sinal de que algo foi gravado pela metade nesta chamada.
    """


class ErroBancoIndisponivel(RuntimeError):
    """MONGO_URI configurada mas o MongoDB não respondeu.

    Falha fechado: nada de cair p/ demonstração local restaurável
    em produção. A mensagem nunca leva a URI (pode ter credencial).
    """


def _versao_de(doc):
    """_versao inteira >= 0 do documento, ou None (legado/sem versão)."""
    if isinstance(doc, dict):
        versao = doc.get("_versao")
        if isinstance(versao, int) and not isinstance(versao, bool) \
                and versao >= 0:
            return versao
    return None


_AUSENTE = object()  # marca "campo não existia" no merge


def _atualizar_no_lugar(destino, origem):
    """Atualiza destino p/ origem sem trocar dicts aninhados.

    Quem chama costuma segurar referência p/ conta["perfil"] antes
    da operação (rota de saque debita nesse perfil depois de
    resolver a chave Pix): trocar o dict faria o débito cair num
    objeto órfão e sumir ao salvar. Dict dentro de dict é
    atualizado no lugar; o resto é substituído por cópia.
    """
    for chave in list(destino):
        if chave not in origem:
            del destino[chave]
    for chave, valor in origem.items():
        if isinstance(destino.get(chave), dict) \
                and isinstance(valor, dict):
            _atualizar_no_lugar(destino[chave], valor)
        else:
            destino[chave] = copy.deepcopy(valor)
    return destino


def _mesclar(base, meu, atual, caminho=""):
    """Merge de 3 vias: aplica em `atual` o que `meu` mudou da `base`.

    Devolve (mesclado, conflitos). Campo mudado só por mim entra;
    mudado só pelo outro fica; mudado pelos dois p/ o mesmo valor
    fica; mudado pelos dois p/ valores diferentes (saldo, histórico)
    é conflito — quem chama relê e refaz, nunca chuta um vencedor.
    Dicts mesclam campo a campo; lista é folha (append × append
    conflita, p/ saque/compra não se duplicarem nem se perderem).
    """
    if meu == base:
        return copy.deepcopy(atual), []
    if atual == base or meu == atual:
        return copy.deepcopy(meu), []
    if isinstance(base, dict) and isinstance(meu, dict) \
            and isinstance(atual, dict):
        # Campos ligados pelo dinheiro não mesclam separados: saldo
        # debitado p/ o mesmo valor final + registro de saque novo
        # pareceria compatível campo a campo, mas é saque duplo no
        # registro. Mexeu no grupo dos dois lados, conflita inteiro
        # e quem chama relê/refaz (carteira) ou falha fechado (rota).
        chaves = set(base) | set(meu) | set(atual)
        grupos = []
        if {"saldo", "saques"} <= chaves:
            grupos.append(("saldo", "guardado", "saques"))
        if {"historico", "pagamentos_mp"} <= chaves:
            grupos.append(("historico", "pagamentos_mp",
                           "saldo_carteira_centavos", "saldo_fichas",
                           "guardado"))
        for grupo in grupos:
            meu_mudou = any(meu.get(k, _AUSENTE) != base.get(k, _AUSENTE)
                            for k in grupo)
            atual_mudou = any(
                atual.get(k, _AUSENTE) != base.get(k, _AUSENTE)
                for k in grupo)
            if meu_mudou and atual_mudou and any(
                    meu.get(k, _AUSENTE) != atual.get(k, _AUSENTE)
                    for k in grupo):
                return copy.deepcopy(atual), [
                    f"{caminho}.saldo" if caminho else "saldo"]
        mesclado = {}
        conflitos = []
        for chave in set(base) | set(meu) | set(atual):
            if chave == "_versao":
                continue
            valor, sub = _mesclar(base.get(chave, _AUSENTE),
                                  meu.get(chave, _AUSENTE),
                                  atual.get(chave, _AUSENTE),
                                  f"{caminho}.{chave}" if caminho else chave)
            conflitos.extend(sub)
            if valor is not _AUSENTE:
                mesclado[chave] = valor
        return mesclado, conflitos
    return copy.deepcopy(atual), [caminho or "(documento)"]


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
        # Foto da versão lida de cada conta/carteira, p/ mesclar
        # cópia velha sem sobrescrever o que mudou no meio.
        self._bases = {}

    def _trava_cache(self):
        # Preguiçoso: mock de teste monta o banco sem __init__.
        if not hasattr(self, "_cache_lock"):
            self._iniciar_cache()
        if not hasattr(self, "_bases"):
            self._bases = {}
        return self._cache_lock

    def _registrar_base(self, tipo, doc):
        if tipo in ("conta", "carteira") and isinstance(doc, dict) \
                and doc.get("usuario"):
            chave = (tipo, doc["usuario"], _versao_de(doc))
            self._bases.pop(chave, None)
            self._bases[chave] = copy.deepcopy(doc)
            while len(self._bases) > _MAX_BASES:
                self._bases.pop(next(iter(self._bases)))

    def _cache_buscar(self, tipo, chave, buscar_banco, fresco=False):
        agora = time.monotonic()
        with self._trava_cache():
            item = self._cache[tipo].get(chave)
            if not fresco and item and item[0] > agora:
                self._cache_stats["acertos"] += 1
                self._registrar_base(tipo, item[1])
                return copy.deepcopy(item[1])
            # Miss (ou leitura fresca p/ retry de operação de saldo):
            # busca segurando a trava p/ uma gravação simultânea não
            # ser sobrescrita por leitura velha.
            valor = buscar_banco(chave)
            self._cache_stats["idas_ao_banco"] += 1
            ttl = (CACHE_TTL_SEGUNDOS if valor is not None
                   else CACHE_TTL_VAZIO_SEGUNDOS)
            self._cache[tipo][chave] = (agora + ttl, copy.deepcopy(valor))
            self._registrar_base(tipo, valor)
            return copy.deepcopy(valor)

    def _cache_guardar(self, tipo, chave, valor):
        with self._trava_cache():
            if tipo in ("conta", "carteira") and isinstance(valor, dict):
                # Listagem/leitura que começou antes de uma gravação
                # não pode fazer o cache andar p/ trás no saldo.
                item = self._cache[tipo].get(chave)
                versao_cache = _versao_de(item[1]) if item else None
                versao_nova = _versao_de(valor)
                if versao_cache is not None and (
                        versao_nova is None
                        or versao_cache > versao_nova):
                    return
            self._cache[tipo][chave] = (
                time.monotonic() + CACHE_TTL_SEGUNDOS,
                copy.deepcopy(valor))

    def _cache_apagar(self, tipo, chave=None):
        with self._trava_cache():
            if chave is None:
                self._cache[tipo].clear()
            else:
                self._cache[tipo].pop(chave, None)

    # -- conta/carteira com trava de versão otimista --
    def _salvar_com_versao(self, tipo, doc, buscar_banco, salvar_banco):
        """Salva só se a versão no banco for a que foi lida.

        Sucesso: _versao sobe 1 (no banco e no dict de quem chamou,
        p/ a próxima gravação encadear). Cópia velha: mescla os
        campos que só ela mexeu sobre a versão atual e tenta de
        novo; campo mexido pelos dois (saldo/histórico) levanta
        ConflitoVersao sem gravar nada — nada se perde nem duplica.
        Documento sem _versao é criação ou legado: só entra se ainda
        não existir ou se o guardado também não tiver versão.
        """
        usuario = doc["usuario"]
        with self._trava_cache():
            for _tentativa in range(_MAX_TENTATIVAS_SALVAR):
                esperada = _versao_de(doc)
                novo = copy.deepcopy(doc)
                novo["_versao"] = (esperada or 0) + 1
                try:
                    salvar_banco(novo, esperada)
                except ConflitoVersao:
                    atual = buscar_banco(usuario)
                    self._cache_guardar(tipo, usuario, atual)
                    self._registrar_base(tipo, atual)
                    base = self._bases.get((tipo, usuario, esperada))
                    if atual is None or base is None:
                        raise ConflitoVersao(
                            f"{tipo} de {usuario} mudou no meio da "
                            "operação; releia e tente de novo.")
                    mesclado, conflitos = _mesclar(base, doc, atual)
                    if conflitos:
                        raise ConflitoVersao(
                            f"{tipo} de {usuario} mudou no meio da "
                            f"operação ({', '.join(conflitos[:4])}); "
                            "releia e tente de novo.")
                    mesclado["_versao"] = _versao_de(atual)
                    # Quem chamou passa a enxergar o documento
                    # mesclado (saldo atual + a mudança dele), sem
                    # trocar dicts aninhados que ele já segura.
                    _atualizar_no_lugar(doc, mesclado)
                    continue
                doc["_versao"] = novo["_versao"]
                # Write-through: saldo/perfil novo vale já na próxima
                # consulta, sem esperar o TTL.
                self._cache_guardar(tipo, usuario, doc)
                self._registrar_base(tipo, doc)
                return doc
            raise ConflitoVersao(
                f"{tipo} de {usuario} está disputada; tente de novo.")

    def _criar_com_versao(self, tipo, doc, criar_banco):
        """Insert-only atômico: True se criou, False se já existia.

        É o que barra registro/restauração em corrida com o mesmo
        e-mail: um cria, o outro recebe False e não ganha sessão
        nem sobrescreve a conta do primeiro.
        """
        with self._trava_cache():
            novo = copy.deepcopy(doc)
            novo["_versao"] = 1
            if not criar_banco(novo):
                return False
            doc["_versao"] = 1
            self._cache_guardar(tipo, doc["usuario"], doc)
            self._registrar_base(tipo, doc)
            return True

    def buscar_conta(self, usuario, fresco=False):
        if not usuario:
            return None
        return self._cache_buscar("conta", usuario,
                                  self._buscar_conta_banco, fresco=fresco)

    def salvar_conta(self, conta):
        return self._salvar_com_versao(
            "conta", conta, self._buscar_conta_banco,
            self._salvar_conta_banco)

    def criar_conta(self, conta):
        return self._criar_com_versao(
            "conta", conta, self._criar_conta_banco)

    def listar_contas(self):
        contas = self._listar_contas_banco()
        for conta in contas:
            if isinstance(conta, dict) and conta.get("usuario"):
                self._cache_guardar("conta", conta["usuario"], conta)
                with self._trava_cache():
                    self._registrar_base("conta", conta)
        return copy.deepcopy(contas)

    # -- carteira (saldo) --
    def buscar_carteira(self, usuario, fresco=False):
        if not usuario:
            return None
        return self._cache_buscar("carteira", usuario,
                                  self._buscar_carteira_banco,
                                  fresco=fresco)

    def salvar_carteira(self, carteira):
        return self._salvar_com_versao(
            "carteira", carteira, self._buscar_carteira_banco,
            self._salvar_carteira_banco)

    def criar_carteira(self, carteira):
        return self._criar_com_versao(
            "carteira", carteira, self._criar_carteira_banco)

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
            self._bases = {k: v for k, v in self._bases.items()
                           if k[0] not in ("conta", "carteira")}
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

    @staticmethod
    def _confere_versao(atual, esperada):
        """Trava local: só grava sobre a versão que foi lida.

        esperada None = criação/legado: só entra se não existir ou
        se o guardado também não tiver _versao (migração 1x).
        """
        if atual is None:
            return esperada is None
        versao_atual = _versao_de(atual)
        if esperada is None:
            return versao_atual is None
        return versao_atual == esperada

    def _salvar_conta_banco(self, conta, versao_esperada):
        with _LOCK:
            dados = self._ler()
            atual = dados["contas"].get(conta["usuario"])
            if not self._confere_versao(atual, versao_esperada):
                raise ConflitoVersao(
                    f"conta de {conta['usuario']} mudou no meio da "
                    "operação; releia e tente de novo.")
            dados["contas"][conta["usuario"]] = conta
            self._gravar(dados)

    def _criar_conta_banco(self, conta):
        with _LOCK:
            dados = self._ler()
            if conta["usuario"] in dados["contas"]:
                return False
            dados["contas"][conta["usuario"]] = conta
            self._gravar(dados)
            return True

    def _listar_contas_banco(self):
        with _LOCK:
            return list(self._ler()["contas"].values())

    def _buscar_carteira_banco(self, usuario):
        with _LOCK:
            return self._ler().get("carteira_poker", {}).get(usuario)

    def _salvar_carteira_banco(self, carteira, versao_esperada):
        with _LOCK:
            dados = self._ler()
            carteiras = dados.setdefault("carteira_poker", {})
            atual = carteiras.get(carteira["usuario"])
            if not self._confere_versao(atual, versao_esperada):
                raise ConflitoVersao(
                    f"carteira de {carteira['usuario']} mudou no meio "
                    "da operação; releia e tente de novo.")
            carteiras[carteira["usuario"]] = carteira
            self._gravar(dados)

    def _criar_carteira_banco(self, carteira):
        with _LOCK:
            dados = self._ler()
            carteiras = dados.setdefault("carteira_poker", {})
            if carteira["usuario"] in carteiras:
                return False
            carteiras[carteira["usuario"]] = carteira
            self._gravar(dados)
            return True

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

    # -- rake da casa (5% do pote só de jogadores) --
    def registrar_rake_casa(self, valor, registro=None):
        """Soma o rake ao total da casa; devolve o total novo."""
        valor = max(0, int(valor or 0))
        with _LOCK:
            dados = self._ler()
            casa = dados.setdefault("casa_poker",
                                    {"total_centavos": 0, "historico": []})
            casa["total_centavos"] = int(casa.get("total_centavos", 0)) + valor
            if registro:
                casa.setdefault("historico", []).append(dict(registro))
                casa["historico"] = casa["historico"][-500:]
            self._gravar(dados)
            return casa["total_centavos"]

    def total_rake_casa(self):
        with _LOCK:
            casa = self._ler().get("casa_poker") or {}
            return int(casa.get("total_centavos", 0) or 0)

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
                    # Versão sobe: cópia velha não ressuscita o
                    # histórico apagado ao salvar por cima.
                    conta["_versao"] = (_versao_de(conta) or 0) + 1
            for cart in dados.get("carteira_poker", {}).values():
                if isinstance(cart, dict):
                    historicos += len(cart.get("historico", []) or [])
                    historicos += len(cart.get("pagamentos_mp", []) or [])
                    if cart.get("historico") or cart.get("pagamentos_mp"):
                        cart["_versao"] = (_versao_de(cart) or 0) + 1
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
        self.casa_poker = banco["casa_poker"]
        self.contas.create_index("usuario", unique=True)
        self.carteira_poker.create_index("usuario", unique=True)
        self.sessoes.create_index("expira")
        self.sessoes_admin.create_index("expira")
        self.auditoria_admin.create_index("quando")
        self.salas_poker.create_index("code", unique=True)

    def _buscar_conta_banco(self, usuario):
        conta = self.contas.find_one({"usuario": usuario}, {"_id": 0})
        return conta

    @staticmethod
    def _eh_duplicado(exc):
        return exc.__class__.__name__ == "DuplicateKeyError"

    def _salvar_doc_mongo(self, colecao, doc, versao_esperada, tipo):
        """Replace condicionado à versão lida (atômico no Mongo).

        Versão lida: filtro {usuario, _versao} sem upsert — se outro
        processo gravou no meio, matched_count 0 e nada é tocado.
        Sem versão (criação/legado): filtro só casa documento sem
        _versao, com upsert; se já existe documento versionado, o
        upsert tenta inserir e o índice único de usuario barra com
        DuplicateKeyError. Nos dois casos: ConflitoVersao, sem
        sobrescrever saldo novo com cópia velha.
        """
        if versao_esperada is None:
            filtro = {"usuario": doc["usuario"],
                      "_versao": {"$exists": False}}
            try:
                colecao.replace_one(filtro, dict(doc), upsert=True)
            except Exception as exc:
                if self._eh_duplicado(exc):
                    raise ConflitoVersao(
                        f"{tipo} de {doc['usuario']} mudou no meio da "
                        "operação; releia e tente de novo.") from None
                raise
            return
        resultado = colecao.replace_one(
            {"usuario": doc["usuario"], "_versao": versao_esperada},
            dict(doc), upsert=False)
        # Mock antigo de teste devolve None: só matched_count 0 é
        # conflito de verdade.
        if getattr(resultado, "matched_count", None) == 0:
            raise ConflitoVersao(
                f"{tipo} de {doc['usuario']} mudou no meio da "
                "operação; releia e tente de novo.")

    def _criar_doc_mongo(self, colecao, doc, campo_obrigatorio):
        """Insert-only atômico via upsert que nunca casa existente.

        O filtro exige ausência de um campo que todo documento
        guardado tem; se o usuario já existe (legado ou versionado),
        nada casa, o upsert tenta inserir e o índice único barra.
        """
        filtro = {"usuario": doc["usuario"],
                  campo_obrigatorio: {"$exists": False}}
        try:
            colecao.replace_one(filtro, dict(doc), upsert=True)
        except Exception as exc:
            if self._eh_duplicado(exc):
                return False
            raise
        return True

    def _salvar_conta_banco(self, conta, versao_esperada):
        self._salvar_doc_mongo(self.contas, conta, versao_esperada,
                               "conta")

    def _criar_conta_banco(self, conta):
        # Conta guardada sempre tem senha_hash (registro/restauração).
        return self._criar_doc_mongo(self.contas, conta, "senha_hash")

    def _listar_contas_banco(self):
        return list(self.contas.find({}, {"_id": 0}))

    def _buscar_carteira_banco(self, usuario):
        return self.carteira_poker.find_one({"usuario": usuario}, {"_id": 0})

    def _salvar_carteira_banco(self, carteira, versao_esperada):
        self._salvar_doc_mongo(self.carteira_poker, carteira,
                               versao_esperada, "carteira")

    def _criar_carteira_banco(self, carteira):
        # Carteira guardada sempre tem historico (garantir_carteira).
        return self._criar_doc_mongo(self.carteira_poker, carteira,
                                     "historico")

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

    # -- rake da casa (5% do pote só de jogadores) --
    def registrar_rake_casa(self, valor, registro=None):
        valor = max(0, int(valor or 0))
        atualizacao = {"$inc": {"total_centavos": valor}}
        if registro:
            atualizacao["$push"] = {
                "historico": {"$each": [dict(registro)], "$slice": -500}}
        doc = self.casa_poker.find_one_and_update(
            {"_id": "rake"}, atualizacao, upsert=True,
            return_document=1)  # ReturnDocument.AFTER
        # mock antigo pode devolver None: relê o total
        if not doc:
            doc = self.casa_poker.find_one({"_id": "rake"}) or {}
        return int(doc.get("total_centavos", 0) or 0)

    def total_rake_casa(self):
        doc = self.casa_poker.find_one({"_id": "rake"}) or {}
        return int(doc.get("total_centavos", 0) or 0)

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
        # Replace condicionado à versão lida (e _versao sobe): uma
        # operação de saldo no meio não é sobrescrita pela limpeza
        # nem ressuscita histórico apagado; conflitou, relê e limpa
        # a versão nova.
        for _volta in range(_MAX_TENTATIVAS_SALVAR):
            pendente = False
            for conta in self.contas.find({}, {"_id": 0}):
                perfil = conta.get("perfil", {}) or {}
                if perfil.get("saques"):
                    quantos = len(perfil["saques"])
                    perfil["saques"] = []
                    versao = _versao_de(conta)
                    conta["_versao"] = (versao or 0) + 1
                    try:
                        self._salvar_doc_mongo(self.contas, conta,
                                               versao, "conta")
                        historicos += quantos
                    except ConflitoVersao:
                        pendente = True
            if not pendente:
                break
        for _volta in range(_MAX_TENTATIVAS_SALVAR):
            pendente = False
            for cart in self.carteira_poker.find({}, {"_id": 0}):
                if cart.get("historico") or cart.get("pagamentos_mp"):
                    quantos = (len(cart.get("historico", []) or [])
                               + len(cart.get("pagamentos_mp", []) or []))
                    versao = _versao_de(cart)
                    cart["historico"] = []
                    cart["pagamentos_mp"] = []
                    cart["_versao"] = (versao or 0) + 1
                    try:
                        self._salvar_doc_mongo(self.carteira_poker, cart,
                                               versao, "carteira")
                        historicos += quantos
                    except ConflitoVersao:
                        pendente = True
            if not pendente:
                break
        return {"salas": salas, "auditoria": auditoria,
                "historicos": historicos}


# Falha recente do Mongo: não martela a conexão a cada requisição
# durante a queda, mas tenta de novo depois de poucos segundos.
_MONGO_FALHA = {"quando": 0.0, "mensagem": ""}
_MONGO_FALHA_ESPERA_SEGUNDOS = 10.0


def em_producao():
    """True no Render ou com POKER_PRODUCAO ligado no ambiente."""
    if os.environ.get("RENDER") or os.environ.get("RENDER_EXTERNAL_URL") \
            or os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
        return True
    return os.environ.get("POKER_PRODUCAO", "").strip().lower() \
        in ("1", "true", "sim", "yes")


def get_banco():
    """Devolve o banco em uso (MongoDB; demo só fora de produção).

    Em produção o Mongo é obrigatório: sem MONGO_URI, ou com
    MONGO_URI mas Mongo fora do ar, FALHA FECHADO com
    ErroBancoIndisponivel — nunca cai p/ demonstração local/JSON
    efêmero, que o deploy do Render apaga junto com a mesa em
    jogo, a mão e o saldo. A instância não fica guardada: quando
    o Mongo voltar, a próxima chamada conecta.
    """
    global _BANCO
    if _BANCO is None:
        uri = os.environ.get("MONGO_URI", "").strip()
        if not uri and em_producao():
            mensagem = (
                "MONGO_URI não configurada no servidor: em produção "
                "o MongoDB é obrigatório para a mesa, a mão e o "
                "saldo sobreviverem ao deploy. Configure a variável "
                "MONGO_URI no Render e faça um novo deploy.")
            print("[Poker]", mensagem)
            raise ErroBancoIndisponivel(mensagem)
        if uri:
            agora = time.monotonic()
            if _MONGO_FALHA["mensagem"] and agora - _MONGO_FALHA["quando"] \
                    < _MONGO_FALHA_ESPERA_SEGUNDOS:
                raise ErroBancoIndisponivel(_MONGO_FALHA["mensagem"])
            try:
                _BANCO = BancoMongo(uri)
            except Exception as exc:  # sem URI na mensagem: tem credencial
                mensagem = (
                    "MongoDB configurado (MONGO_URI) mas não conectou "
                    f"({exc.__class__.__name__}). O servidor NÃO caiu "
                    "para demonstração local: confira a MONGO_URI e o "
                    "MongoDB e tente de novo.")
                _MONGO_FALHA.update(quando=agora, mensagem=mensagem)
                print("[Poker]", mensagem)
                raise ErroBancoIndisponivel(mensagem) from None
            _MONGO_FALHA.update(quando=0.0, mensagem="")
            _BANCO.erro_mongo = ""
        else:
            _BANCO = BancoDemonstracao()
            _BANCO.erro_mongo = ""
    return _BANCO


def reiniciar_banco():
    """Esquece a instância atual (usado pelos testes para trocar o modo)."""
    global _BANCO
    _BANCO = None
    _MONGO_FALHA.update(quando=0.0, mensagem="")
