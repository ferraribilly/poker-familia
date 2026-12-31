# -*- coding: utf-8 -*-
"""
carteira.py — Carteira simulada do Poker (coleção carteira_poker).

Modelo do William: SALDO em reais brasileiros, um saldo só.
- Ao cadastrar, a conta nasce com R$ 10,00 de saldo.
- Aposta, pote, pilha e compra são todos esse saldo em R$.
  Não existe ficha, crédito separado nem conversão.
- Compra uma só: comprar saldo direto (dados + pagamento
  simulado); aprovou, o saldo cai na conta e joga.
- Saque é retirar saldo via chave Pix cadastrada (confirmação
  simulada): sacou, saiu — o saldo total diminui de verdade.
  A chave inteira nunca fica guardada, só mascarada e editável.

Simulação de família, sem dinheiro real nem transferência Pix de
verdade. Valores guardados em centavos
(inteiro); saldo_carteira_centavos espelha o saldo total do perfil.

Corrida de saldo (saque duplo, depósito × saque, compras juntas):
toda operação que mexe em saldo relê conta+carteira frescas do
banco (nunca confia na cópia velha de quem chamou), aplica só o
delta sobre a versão atual e grava com a trava de versão do
banco.py. Conflitou no meio, relê e tenta de novo; a chave da
operação fica marcada na conta (_operacoes) e no histórico da
carteira, então o retry nunca credita/debita duas vezes.
"""
import copy
import random
import re
import secrets
import threading
import time

from . import banco
from .configuracao import (ABASTECER_MAXIMO_CENTAVOS,
                           ABASTECER_MINIMO_CENTAVOS,
                           CARTEIRA_INICIAL_CENTAVOS)

_LOCK = threading.RLock()

_MAX_TENTATIVAS = 12  # retry de operação de saldo em conflito de versão


def _com_retry(operacao):
    """Roda a operação; em ConflitoVersao relê tudo e tenta de novo.

    A operação tem que ser refeita do zero a cada tentativa (reler
    conta/carteira frescas e conferir a chave de idempotência), p/
    o retry não duplicar crédito/débito nem perder o do outro lado.
    """
    for tentativa in range(_MAX_TENTATIVAS):
        try:
            return operacao()
        except banco.ConflitoVersao:
            if tentativa == _MAX_TENTATIVAS - 1:
                raise
            time.sleep(min(0.005 * (2 ** tentativa), 0.2)
                       + random.uniform(0, 0.01))


def _conta_fresca(conta):
    """Conta atual do banco (sem cache), ou cópia da recebida.

    Quem chama pode estar com cópia velha (sessão lida antes de um
    depósito/saque simultâneo): saldo de operação sai daqui, nunca
    da cópia. Conta ainda não guardada (teste/montagem) usa a cópia.
    """
    fresca = banco.get_banco().buscar_conta(
        conta["usuario"], fresco=True)
    return fresca if fresca is not None else copy.deepcopy(conta)


def _sincronizar_chamador(destino, fresca):
    """Atualiza o dict de quem chamou p/ a versão atual da conta.

    No lugar, sem trocar dicts aninhados: a rota de saque segura
    conta["perfil"] antes de resolver a chave Pix e debita nele
    depois — trocar o perfil faria o débito sumir ao salvar.
    """
    if isinstance(destino, dict) and destino is not fresca:
        banco._atualizar_no_lugar(destino, fresca)
    return destino


def _operacao_marcada(conta, chave):
    """Registro da operação já aplicada na conta, ou None."""
    if not chave:
        return None
    for item in conta.get("_operacoes", []) or []:
        if isinstance(item, dict) and item.get("chave") == chave:
            return item
    return None


def _marcar_operacao(conta, chave, **extra):
    """Marca a operação na conta (mesma gravação do saldo).

    Se a carteira conflitar depois da conta gravada, o retry vê a
    marca e só completa o histórico — não credita de novo.
    """
    if not chave or _operacao_marcada(conta, chave):
        return
    operacoes = [i for i in (conta.get("_operacoes") or [])
                 if isinstance(i, dict) and i.get("chave")]
    operacoes.append({"chave": str(chave)[:80],
                      "quando": int(time.time()), **extra})
    conta["_operacoes"] = operacoes[-50:]


def _historico_tem_chave(carteira, chave):
    return bool(chave) and any(
        i.get("chave") == chave
        for i in carteira.get("historico", []) or [])


def fmt_brl(centavos):
    """Centavos -> 'R$ 10,00' no modelo brasileiro."""
    centavos = int(centavos or 0)
    sinal = "-" if centavos < 0 else ""
    reais, cent = divmod(abs(centavos), 100)
    return f"{sinal}R$ {reais:,}".replace(",", ".") + f",{cent:02d}"


def _data_hora_br(epoch):
    """Data e hora no modelo brasileiro: 13/12/2026 às 22:58."""
    return time.strftime("%d/%m/%Y às %H:%M", time.localtime(epoch))


def _inteiro(valor, padrao=0):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


def _limpar_descricao_historico(texto):
    """Histórico limpo: sem 'teste'/'simulado' sujando a tela."""
    t = str(texto or "")
    t = re.sub(r"(?:Pagamento )?Mercado Pago de teste aprovado", "Pagamento aprovado", t, flags=re.I)
    t = re.sub(r"pagamento simulado aprovado", "Pagamento aprovado", t, flags=re.I)
    t = re.sub(r"\bsimulado aprovado\b", "aprovado", t, flags=re.I)
    t = re.sub(r"\s*\(simulado\)", "", t, flags=re.I)
    t = re.sub(r"\bde teste\b", "", t, flags=re.I)
    t = re.sub(r"\bsimulad[oa]\b", "", t, flags=re.I)
    return re.sub(r"\s{2,}", " ", t).replace(" .", ".").strip()


def _metodo_limpo(metodo):
    m = str(metodo or "").strip().lower()
    if m == "pix":
        return "pix"
    if m in ("cartao", "cartão", "credit_card", "debit_card") or m:
        # payment_method_id do MP (visa/master/elo...) é cartão.
        return "cartao" if m not in ("bonus", "cadastro", "ajuste") else m
    return ""


def _status_historico(item):
    """(classe, rótulo) p/ cor do histórico."""
    tipo = str(item.get("tipo", ""))
    status = str(item.get("status", "")).strip().lower()
    if tipo == "saque_pix" or status == "saque":
        return "saque", "Saque"
    if status in ("pending", "in_process", "criado", "pendente"):
        return "pendente", "Pendente"
    if status in ("rejected", "cancelled", "canceled", "expired",
                  "erro", "refunded", "charged_back", "recusado"):
        return "recusado", ("Expirado" if status == "expired" else
                            "Estornado" if status in ("refunded", "charged_back")
                            else "Recusado")
    return "aprovado", "Aprovado"


def _fmt_fichas(numero):
    """70 / 5.000 no modelo brasileiro."""
    return f"{int(numero):,}".replace(",", ".")


def _itens_limpos(itens):
    """Detalhe da compra por cor, só com campos conhecidos."""
    limpos = []
    if isinstance(itens, list):
        for item in itens[:12]:
            if not isinstance(item, dict):
                continue
            limpos.append({
                "id": str(item.get("id", ""))[:20],
                "nome": str(item.get("nome", ""))[:40],
                "cor_nome": str(item.get("cor_nome", ""))[:20],
                "quantidade": max(0, _inteiro(item.get("quantidade"))),
                "preco_unitario_centavos": max(
                    0, _inteiro(item.get("preco_unitario_centavos"))),
                "fichas_unitarias": max(
                    0, _inteiro(item.get("fichas_unitarias"))),
                "subtotal_centavos": max(
                    0, _inteiro(item.get("subtotal_centavos"))),
                "subtotal_fichas": max(
                    0, _inteiro(item.get("subtotal_fichas"))),
            })
    return limpos


def _cpf_inteiro_em_qualquer_campo(*fontes):
    """Acha CPF inteiro válido já salvo em qualquer campo/coleção.

    Conta/carteira antigas podem ter cpf/documento/chave_pix em
    claro ou cpf_cifrado fora de dados_compra. Se existir, o
    pagamento usa esse CPF sem pedir de novo; só máscara antiga
    sem inteiro em lugar nenhum pede uma vez. Telefone não entra:
    só chave que fala de CPF/documento/chave Pix.
    """
    achados = []

    def visitar(valor, chave=""):
        if isinstance(valor, dict):
            for k, v in valor.items():
                visitar(v, str(k).lower())
        elif isinstance(valor, (list, tuple)):
            for item in valor:
                visitar(item, chave)
        elif isinstance(valor, (str, int)):
            texto = str(valor).strip()
            if "cpf" in chave and "cifrad" in chave:
                try:
                    from . import mercadopago
                    decifrado = mercadopago._decifrar(texto)
                except Exception:
                    decifrado = ""
                if cpf_valido(decifrado):
                    achados.append(_so_digitos(decifrado))
            elif any(t in chave for t in
                     ("cpf", "documento", "identification",
                      "chave_pix", "chavepix")) \
                    and "*" not in texto and cpf_valido(texto):
                achados.append(_so_digitos(texto))

    for fonte in fontes:
        visitar(fonte)
    return achados[0] if achados else ""


def _dados_compra_limpos(bruto, *fontes):
    """Dados da última compra p/ próxima vir preenchida.

    CPF salvo é mostrado como está no banco, sem máscara, e o
    checkout não pede edição. Se o banco já tiver o inteiro em
    qualquer campo/cifrado, ele é aproveitado sem pedir de novo.
    """
    bruto = bruto if isinstance(bruto, dict) else {}
    mascara = str(bruto.get("cpf_mascarado", ""))[:20]
    if not re.fullmatch(r"\*\*\*\.\*\*\*\.\*\*\*-\d{2}", mascara):
        mascara = ""
    telefone = re.sub(r"\D", "", str(bruto.get("telefone", "")))[:13]
    if len(telefone) in (12, 13) and telefone.startswith("55"):
        telefone = telefone[2:]
    if len(telefone) not in (10, 11):
        telefone = ""
    cifrado = str(bruto.get("cpf_cifrado", ""))[:300]
    if not re.fullmatch(r"[A-Za-z0-9+/=]+", cifrado or "x"):
        cifrado = ""
    inteiro = _cpf_inteiro_em_qualquer_campo(bruto, *fontes)
    if inteiro:
        # Máscara salva manda no sufixo: inteiro de outro CPF não
        # substitui silenciosamente o que a tela já mostrava.
        if not mascara or inteiro.endswith(mascara[-2:]):
            if not cifrado:
                cifrado = _cifrar_cpf(inteiro)
        else:
            inteiro = ""
    exibicao = formatar_cpf(inteiro) if inteiro else mascara
    return {
        "nome": " ".join(str(bruto.get("nome", "")).split())[:80],
        "cpf": inteiro,
        # chave antiga mantida p/ compatibilidade, valor sem máscara
        "cpf_mascarado": exibicao,
        "cpf_cifrado": cifrado if exibicao else "",
        "telefone": telefone,
    }


def _cifrar_cpf(cpf):
    """CPF inteiro cifrado p/ guardar no servidor; '' sem segredo."""
    try:
        from . import mercadopago
        return mercadopago._cifrar(_so_digitos(cpf))
    except Exception:
        return ""


def _cpf_salvo(salvos):
    """CPF inteiro salvo (decifrado, só servidor) ou ''."""
    try:
        from . import mercadopago
        cpf = mercadopago._decifrar(salvos.get("cpf_cifrado"))
    except Exception:
        return ""
    return cpf if cpf_valido(cpf) else ""


def cpf_salvo_exibicao(conta):
    """CPF salvo p/ tela/admin: inteiro formatado, sem máscara."""
    carteira = garantir_carteira(conta, fresco=True)
    dados = _dados_compra_limpos(
        carteira.get("dados_compra"), carteira, conta)
    return dados["cpf_mascarado"]


_TIPOS_CHAVE_PIX = ("cpf", "cnpj", "email", "telefone", "aleatoria")


def _dados_saque_limpos(bruto):
    """Chave Pix cadastrada p/ saque: só máscara + tipo, nunca inteira."""
    bruto = bruto if isinstance(bruto, dict) else {}
    mascara = " ".join(str(bruto.get("chave_pix_mascarada", "")).split())[:80]
    tipo = str(bruto.get("chave_pix_tipo", "")).strip().lower()
    if "*" not in mascara or tipo not in _TIPOS_CHAVE_PIX:
        return {"chave_pix_mascarada": "", "chave_pix_tipo": ""}
    return {"chave_pix_mascarada": mascara, "chave_pix_tipo": tipo}


def _normalizar(carteira, conta):
    """Deixa a carteira só com campos conhecidos e valores sãos."""
    perfil = conta.get("perfil", {}) if isinstance(conta, dict) else {}
    centavos = max(0, _inteiro(perfil.get("saldo")))
    historico = []
    bruto = carteira.get("historico", [])
    if isinstance(bruto, list):
        for item in bruto[-100:]:
            if not isinstance(item, dict):
                continue
            historico.append({
                "tipo": str(item.get("tipo", "movimento"))[:30],
                "descricao": str(item.get("descricao", ""))[:220],
                "valor_carteira_centavos": _inteiro(
                    item.get("valor_carteira_centavos")),
                "fichas": _inteiro(item.get("fichas")),
                "pacote": str(item.get("pacote", ""))[:40],
                "itens": _itens_limpos(item.get("itens")),
                "sala": str(item.get("sala", ""))[:12],
                "chave": str(item.get("chave", ""))[:80],
                # Abastecimento: só confirmação mascarada, nunca o
                # CPF ou o telefone inteiros.
                "cpf_mascarado": str(item.get("cpf_mascarado", ""))[:20],
                "telefone_mascarado": str(
                    item.get("telefone_mascarado", ""))[:20],
                "chave_pix_mascarada": str(
                    item.get("chave_pix_mascarada", ""))[:80],
                "saque_id": str(item.get("saque_id", ""))[:20],
                "pagamento_id": str(item.get("pagamento_id", ""))[:30],
                "estorno_id": str(item.get("estorno_id", ""))[:30],
                "conta_mp_id": str(item.get("conta_mp_id", ""))[:40],
                "conta_mp_nome": str(item.get("conta_mp_nome", ""))[:40],
                "status": str(item.get("status", ""))[:30],
                "metodo": _metodo_limpo(item.get("metodo")),
                # deviceId MP da compra (interno, antifraude)
                "device_id": "".join(
                    c for c in str(item.get("device_id") or "")
                    if c.isalnum() or c in "-_")[:128],
                "saldo_carteira_centavos_depois": max(
                    0, _inteiro(item.get("saldo_carteira_centavos_depois"))),
                "saldo_fichas_depois": max(
                    0, _inteiro(item.get("saldo_fichas_depois"))),
                "guardado_depois": max(
                    0, _inteiro(item.get("guardado_depois"))),
                "quando": max(0, _inteiro(item.get("quando"))),
                "quando_br": str(item.get("quando_br", ""))[:40],
            })
    pagamentos_mp = []
    bruto_mp = carteira.get("pagamentos_mp", [])
    if isinstance(bruto_mp, list):
        for item in bruto_mp[-30:]:
            if not isinstance(item, dict):
                continue
            pagamentos_mp.append({
                "referencia": str(item.get("referencia", ""))[:80],
                "pagamento_id": str(item.get("pagamento_id", ""))[:30],
                "estorno_id": str(item.get("estorno_id", ""))[:30],
                "conta_mp_id": str(item.get("conta_mp_id", ""))[:40],
                "conta_mp_nome": str(item.get("conta_mp_nome", ""))[:40],
                "status": str(item.get("status", ""))[:30],
                "preco_centavos": max(0, _inteiro(item.get("preco_centavos"))),
                "saldo_centavos": max(0, _inteiro(item.get("saldo_centavos"))),
                "itens": _itens_limpos(item.get("itens")),
                "nome": " ".join(str(item.get("nome", "")).split())[:80],
                "cpf_mascarado": str(item.get("cpf_mascarado", ""))[:20],
                "telefone": re.sub(r"\D", "", str(item.get("telefone", "")))[:13],
                "device_id": "".join(
                    c for c in str(item.get("device_id") or "")
                    if c.isalnum() or c in "-_")[:128],
                "creditado": bool(item.get("creditado")),
                "estornado": bool(item.get("estornado")),
                "metodo": _metodo_limpo(item.get("metodo")),
                "split_centavos": max(
                    0, _inteiro(item.get("split_centavos"))),
                # Afiliado do pedido: sem estes campos aqui, salvar
                # o pedido MP descartava o bônus de 50% no caminho.
                "afiliado_codigo": "".join(
                    c for c in str(item.get("afiliado_codigo", ""))
                    .upper() if c.isalnum())[:12],
                "afiliado_usuario": str(
                    item.get("afiliado_usuario", ""))[:120],
                "afiliado_creditado": bool(
                    item.get("afiliado_creditado")),
                "expira_em": max(0, _inteiro(item.get("expira_em"))),
                "quando": max(0, _inteiro(item.get("quando"))),
            })
    agora = int(time.time())
    criada = max(0, _inteiro(carteira.get("criada_em"), agora)) or agora
    normalizada = {
        "usuario": conta["usuario"],
        "nome": conta.get("nome", ""),
        "saldo_carteira": round(centavos / 100, 2),
        "saldo_carteira_centavos": centavos,
        "modelo": "saldo_reais",
        "saldo_fichas": centavos,
        "guardado": max(0, _inteiro(perfil.get("guardado"))),
        "dados_compra": _dados_compra_limpos(
            carteira.get("dados_compra"), carteira, conta),
        "dados_saque": _dados_saque_limpos(carteira.get("dados_saque")),
        "pagamentos_mp": pagamentos_mp,
        "historico": historico,
        "criada_em": criada,
        "criada_em_br": carteira.get("criada_em_br") or _data_hora_br(criada),
        "atualizada_em": max(0, _inteiro(carteira.get("atualizada_em"), agora)),
        "atualizada_em_br": carteira.get("atualizada_em_br")
        or _data_hora_br(agora),
    }
    # Trava de versão: normalizar não pode jogar fora a versão lida,
    # senão salvar viraria "criação" e conflitaria à toa.
    versao = carteira.get("_versao")
    if isinstance(versao, int) and not isinstance(versao, bool) \
            and versao >= 0:
        normalizada["_versao"] = versao
    return normalizada


def _espelhar(carteira, conta):
    """Espelha saldo total/guardado da conta na carteira (sem gravar)."""
    perfil = conta.get("perfil", {})
    carteira["nome"] = conta.get("nome", carteira.get("nome", ""))
    carteira["modelo"] = "saldo_reais"
    carteira["saldo_carteira_centavos"] = max(
        0, _inteiro(perfil.get("saldo")))
    carteira["saldo_carteira"] = round(
        carteira["saldo_carteira_centavos"] / 100, 2)
    carteira["saldo_fichas"] = max(0, _inteiro(perfil.get("saldo")))
    carteira["guardado"] = max(0, _inteiro(perfil.get("guardado")))
    agora = int(time.time())
    carteira["atualizada_em"] = agora
    carteira["atualizada_em_br"] = _data_hora_br(agora)
    return carteira


def _salvar(carteira, conta):
    """Espelha o saldo total (centavos) e o sacado; grava c/ versão."""
    _espelhar(carteira, conta)
    banco.get_banco().salvar_carteira(carteira)
    return carteira


def _conta_para_espelho(conta, fresco):
    """Conta cujo saldo espelha na carteira sem voltar no tempo.

    fresco=True (operação de saldo): relê a conta do banco e
    sincroniza quem chamou. Leitura comum (polling): usa a cópia
    recebida, mas se o cache já tem versão mais nova dela (depósito
    gravado depois da cópia), espelha a mais nova — cópia velha não
    faz o saldo da carteira andar para trás.
    """
    db = banco.get_banco()
    if fresco:
        fresca = _conta_fresca(conta)
        _sincronizar_chamador(conta, fresca)
        return fresca
    em_cache = db.buscar_conta(conta["usuario"])
    if em_cache is not None:
        versao_cache = em_cache.get("_versao")
        versao_copia = conta.get("_versao")
        if isinstance(versao_cache, int) and (
                not isinstance(versao_copia, int)
                or versao_cache > versao_copia):
            return em_cache
    return conta


def garantir_carteira(conta, registrar_cadastro=False, fresco=False):
    """Busca a carteira; conta nova nasce com R$ 10,00 de saldo.

    Conta do modelo antigo (ficha + carteira separados) migra uma
    vez só, sem perder valor: fichas viram centavos (1 ficha era
    R$ 0,10) e somam com o que tinha na carteira. Depois disso é
    um saldo só em R$, sem conversão nenhuma no jogo. A marca
    _migracao_saldo_reais vai na mesma gravação do saldo migrado:
    retry em conflito não multiplica o saldo de novo. Criação é
    insert-only atômica; quem perde a corrida relê a que nasceu.
    """
    def tentativa():
        db = banco.get_banco()
        espelho = _conta_para_espelho(conta, fresco)
        existente = db.buscar_carteira(conta["usuario"], fresco=fresco)
        if existente:
            if existente.get("modelo") != "saldo_reais":
                # Migração mexe em saldo: sempre sobre a conta atual.
                atual = _conta_fresca(conta)
                if not atual.get("_migracao_saldo_reais"):
                    perfil = atual.setdefault("perfil", {})
                    perfil["saldo"] = (
                        max(0, _inteiro(perfil.get("saldo"))) * 10
                        + max(0, _inteiro(
                            existente.get("saldo_carteira_centavos"))))
                    perfil["guardado"] = (
                        max(0, _inteiro(perfil.get("guardado"))) * 10)
                    atual["_migracao_saldo_reais"] = True
                    db.salvar_conta(atual)
                _sincronizar_chamador(conta, atual)
                espelho = atual
            carteira = _normalizar(existente, espelho)
            # Só grava de volta se fichas/guardado mudaram fora daqui
            # (fim de mão, saque etc.), para não escrever à toa.
            if (existente.get("modelo") != "saldo_reais"
                    or carteira["saldo_carteira_centavos"]
                    != existente.get("saldo_carteira_centavos")
                    or carteira["guardado"] != existente.get("guardado")
                    or carteira["dados_compra"]
                    != existente.get("dados_compra")
                    or carteira["dados_saque"]
                    != existente.get("dados_saque")
                    or carteira["nome"] != existente.get("nome")):
                return _salvar(carteira, espelho)
            return carteira
        agora = int(time.time())
        carteira = _normalizar({
            "saldo_carteira_centavos": CARTEIRA_INICIAL_CENTAVOS,
            "historico": [{
                "tipo": "cadastro",
                "descricao": "Saldo inicial de R$ 10,00 ao cadastrar.",
                "valor_carteira_centavos": CARTEIRA_INICIAL_CENTAVOS,
                "fichas": 0,
                "saldo_carteira_centavos_depois": CARTEIRA_INICIAL_CENTAVOS,
                "saldo_fichas_depois": max(
                    0, _inteiro(espelho.get("perfil", {}).get("saldo"))),
                "guardado_depois": max(
                    0, _inteiro(espelho.get("perfil", {}).get("guardado"))),
                "quando": agora,
                "quando_br": _data_hora_br(agora),
            }],
            "criada_em": agora,
            "criada_em_br": _data_hora_br(agora),
        }, espelho)
        _espelhar(carteira, espelho)
        if not db.criar_carteira(carteira):
            # Outra requisição criou no meio: relê a dela no retry,
            # sem sobrescrever histórico/saldo de ninguém.
            raise banco.ConflitoVersao(
                f"carteira de {conta['usuario']} nasceu em outra "
                "requisição; relendo.")
        return carteira

    with _LOCK:
        return _com_retry(tentativa)

def sincronizar(conta, movimento=None):
    """Espelha o saldo atual na carteira e registra movimento.

    Quem chama já gravou a conta (fim de mão, saque, ajuste): aqui
    o espelho sai da conta fresca do banco, não da cópia recebida,
    p/ depósito simultâneo não voltar no tempo. O movimento ganha
    chave própria: retry em conflito não duplica o histórico.
    """
    chave = ""
    if movimento:
        chave = str(movimento.get("chave") or "")[:80] \
            or "mov-" + secrets.token_hex(8)

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        if movimento and not _historico_tem_chave(carteira, chave):
            agora = int(time.time())
            saldo = max(0, _inteiro(fresca.get("perfil", {}).get("saldo")))
            registro = {
                "tipo": str(movimento.get("tipo", "movimento"))[:30],
                "descricao": str(movimento.get("descricao", ""))[:220],
                "valor_carteira_centavos": _inteiro(
                    movimento.get("valor_carteira_centavos")),
                "fichas": _inteiro(movimento.get("fichas")),
                "pacote": str(movimento.get("pacote", ""))[:40],
                "itens": _itens_limpos(movimento.get("itens")),
                "sala": str(movimento.get("sala", ""))[:12],
                "chave": chave,
                "cpf_mascarado": str(movimento.get("cpf_mascarado", ""))[:20],
                "telefone_mascarado": str(
                    movimento.get("telefone_mascarado", ""))[:20],
                "chave_pix_mascarada": str(
                    movimento.get("chave_pix_mascarada", ""))[:80],
                "saque_id": str(movimento.get("saque_id", ""))[:20],
                "pagamento_id": str(
                    movimento.get("pagamento_id", ""))[:30],
                "status": str(movimento.get("status", ""))[:30],
                "metodo": _metodo_limpo(movimento.get("metodo")),
                "saldo_carteira_centavos_depois": saldo,
                "saldo_fichas_depois": saldo,
                "guardado_depois": max(
                    0, _inteiro(fresca.get("perfil", {}).get("guardado"))),
                "quando": agora,
                "quando_br": _data_hora_br(agora),
            }
            carteira["historico"] = (carteira.get("historico", [])
                                     + [registro])[-100:]
        resultado = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return resultado

    with _LOCK:
        return _com_retry(tentativa)


def formatar_telefone(telefone):
    """16999998888 -> (16) 99999-8888; fixo -> (16) 3333-4444."""
    digitos = telefone_valido(telefone)
    if not digitos:
        return ""
    corte = 7 if len(digitos) == 11 else 6
    return f"({digitos[:2]}) {digitos[2:corte]}-{digitos[corte:]}"


def carteira_publica(conta):
    """O que pode ir para o navegador, já formatado em português."""
    carteira = garantir_carteira(conta)
    publica = dict(carteira)
    publica.pop("pagamentos_mp", None)  # pedidos MP: só servidor
    publica.pop("_versao", None)  # trava interna, não vai p/ tela
    publica["saldo_carteira_formatado"] = fmt_brl(
        carteira["saldo_carteira_centavos"])
    publica["saldo_formatado"] = publica["saldo_carteira_formatado"]
    publica["guardado_formatado"] = fmt_brl(carteira.get("guardado", 0))
    # device_id/chave são internos (antifraude/idempotência):
    # guardados no servidor, nunca voltam pro navegador.
    dados = _dados_compra_limpos(
        carteira.get("dados_compra"), carteira, conta)
    historico=[]
    ids_aprovados=set()
    for item in reversed(carteira.get("historico", [])):
        limpo={k: v for k, v in item.items()
               if k not in ("device_id", "chave")}
        if dados["cpf"] and limpo.get("cpf_mascarado"):
            antigo=str(limpo["cpf_mascarado"])
            limpo["cpf_mascarado"]=formatar_cpf(dados["cpf"])
            limpo["cpf"]=formatar_cpf(dados["cpf"])
            if antigo in str(limpo.get("descricao","")):
                limpo["descricao"]=str(limpo["descricao"]).replace(
                    antigo, formatar_cpf(dados["cpf"]))
        limpo["descricao"]=_limpar_descricao_historico(limpo.get("descricao"))
        if not limpo.get("metodo"):
            desc=limpo["descricao"].lower()
            limpo["metodo"]=("pix" if limpo.get("tipo")=="saque_pix" or "pix" in desc
                             else "cartao" if "cartão" in desc or "cartao" in desc
                             else "bonus" if limpo.get("tipo") in ("bonus_dia","bonus_afiliado") else "")
        classe,rotulo=_status_historico(limpo)
        limpo["status_classe"]=classe; limpo["status_rotulo"]=rotulo
        if limpo.get("pagamento_id"): ids_aprovados.add(str(limpo["pagamento_id"]))
        historico.append(limpo)
    # Pendente/recusado/expirado também aparece no histórico.
    for pedido in carteira.get("pagamentos_mp", []):
        status=str(pedido.get("status","")).lower()
        if pedido.get("creditado") or status=="approved": continue
        if str(pedido.get("pagamento_id","")) in ids_aprovados: continue
        metodo=_metodo_limpo(pedido.get("metodo")) or "pix"
        nome_metodo="Pix" if metodo=="pix" else "Cartão"
        item={"tipo":"pagamento","status":status or "pending","metodo":metodo,
              "descricao":f"Pagamento {nome_metodo} de {fmt_brl(pedido.get('preco_centavos',0))}.",
              "valor_carteira_centavos":int(pedido.get("preco_centavos",0) or 0),
              "pagamento_id":str(pedido.get("pagamento_id",""))[:30],
              "quando":int(pedido.get("quando",0) or 0),
              "quando_br":_data_hora_br(int(pedido.get("quando",0) or 0)) if pedido.get("quando") else "",
              "sala":""}
        classe,rotulo=_status_historico(item)
        item["status_classe"]=classe; item["status_rotulo"]=rotulo
        historico.append(item)
    historico.sort(key=lambda i:int(i.get("quando",0) or 0),reverse=True)
    publica["historico"] = historico[:30]
    publica["dados_compra"] = {
        "nome": dados["nome"],
        "cpf": formatar_cpf(dados["cpf"]) if dados["cpf"] else dados["cpf_mascarado"],
        "cpf_mascarado": dados["cpf_mascarado"],
        "telefone": formatar_telefone(dados["telefone"]),
        "telefone_mascarado": mascarar_telefone(dados["telefone"]),
        "salvo": bool(dados["nome"] and dados["cpf_mascarado"]
                      and dados["telefone"]),
        # Salvo no banco = checkout não pede CPF nem edição.
        "cpf_salvo": bool(dados["cpf_mascarado"]),
    }
    saque = _dados_saque_limpos(carteira.get("dados_saque"))
    publica["dados_saque"] = {
        **saque,
        "salva": bool(saque["chave_pix_mascarada"]),
    }
    return publica


def _creditar_delta(conta, centavos, chave, tipo, descricao, metodo="",
                    fichas=None, status="approved"):
    """Credita delta no saldo atual, 1x por chave. (carteira, creditou)

    Base do bônus do dia/afiliado: relê conta+carteira frescas,
    marca a chave na mesma gravação do saldo e só completa o
    histórico no retry — corrida/repetição não credita duas vezes
    nem apaga crédito simultâneo.
    """
    estado = {"creditou": False}

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        if _operacao_marcada(fresca, chave) \
                or _historico_tem_chave(carteira, chave):
            if not _historico_tem_chave(carteira, chave):
                # Conta já creditada numa tentativa anterior e a
                # carteira conflitou: só completa o histórico.
                _anexar_historico(carteira, fresca, tipo, descricao,
                                  centavos, chave, metodo, fichas, status)
                carteira = _salvar(carteira, fresca)
            else:
                carteira = _salvar(carteira, fresca)
            _sincronizar_chamador(conta, fresca)
            return carteira, estado["creditou"]
        perfil = fresca.setdefault("perfil", {})
        perfil["saldo"] = max(0, _inteiro(perfil.get("saldo"))) \
            + int(centavos)
        perfil["guardado"] = (max(0, _inteiro(perfil.get("guardado")))
                              + int(centavos))
        _marcar_operacao(fresca, chave)
        banco.get_banco().salvar_conta(fresca)
        estado["creditou"] = True
        _anexar_historico(carteira, fresca, tipo, descricao,
                          centavos, chave, metodo, fichas, status)
        carteira = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return carteira, True

    with _LOCK:
        return _com_retry(tentativa)


def _anexar_historico(carteira, conta, tipo, descricao, centavos,
                      chave, metodo="", fichas=None, status="approved"):
    agora = int(time.time())
    saldo = max(0, _inteiro(conta.get("perfil", {}).get("saldo")))
    carteira["historico"] = (carteira.get("historico", []) + [{
        "tipo": tipo,
        "status": status,
        "metodo": metodo,
        "descricao": str(descricao or "")[:220],
        "valor_carteira_centavos": int(centavos),
        "fichas": int(centavos) if fichas is None else fichas,
        "pacote": "", "itens": [], "sala": "",
        "chave": str(chave or "")[:80],
        "saldo_carteira_centavos_depois": saldo,
        "saldo_fichas_depois": saldo,
        "guardado_depois": max(
            0, _inteiro(conta.get("perfil", {}).get("guardado"))),
        "quando": agora,
        "quando_br": _data_hora_br(agora),
    }])[-100:]


def creditar_bonus_carteira(conta, centavos):
    """Bônus do dia entra direto no saldo, uma vez por dia.

    A chave é o dia do bônus: duas requisições juntas (as duas
    viram bonus_dia=hoje e salvam sem conflitar, mesmo valor) só
    creditam uma vez.
    """
    dia = str(conta.get("perfil", {}).get("bonus_dia") or "")[:10] \
        or time.strftime("%Y-%m-%d")
    carteira, _creditou = _creditar_delta(
        conta, centavos, f"bonus-dia-{dia}", "bonus_dia",
        f"Bônus do dia: +{fmt_brl(centavos)} de saldo .",
        fichas=0, status="")
    return carteira


def creditar_bonus_afiliado(conta, centavos, chave, descricao):
    """Bônus afiliado idempotente por pagamento (chave única)."""
    chave = str(chave or "")[:80] or "afiliado-" + secrets.token_hex(8)
    return _creditar_delta(conta, centavos, chave, "bonus_afiliado",
                           descricao, metodo="bonus")


def ajustar_saldo_carteira(conta, delta_centavos, descricao):
    """Ajuste do administrador no saldo da carteira, com registro.

    Devolve (carteira, antes, depois, erro). Nunca deixa negativo:
    retirar mais do que tem (no saldo atual, relido) devolve erro
    e não mexe em nada. Retry em conflito não ajusta duas vezes:
    a chave interna da chamada fica marcada na conta.
    """
    delta = _inteiro(delta_centavos)
    chave = "ajuste-" + secrets.token_hex(8)

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        marcada = _operacao_marcada(fresca, chave)
        if marcada or _historico_tem_chave(carteira, chave):
            antes = _inteiro((marcada or {}).get("antes"),
                             max(0, _inteiro(
                                 fresca["perfil"].get("saldo"))) - delta)
            depois = _inteiro((marcada or {}).get("depois"),
                              max(0, _inteiro(
                                  fresca["perfil"].get("saldo"))))
            if not _historico_tem_chave(carteira, chave):
                _anexar_historico(carteira, fresca, "ajuste_admin",
                                  descricao, delta, chave,
                                  fichas=0, status="")
            carteira = _salvar(carteira, fresca)
            _sincronizar_chamador(conta, fresca)
            return carteira, antes, depois, None
        antes = max(0, _inteiro(fresca["perfil"].get("saldo")))
        depois = antes + delta
        if depois < 0:
            _sincronizar_chamador(conta, fresca)
            return carteira, antes, antes, (
                f"O saldo é {fmt_brl(antes)}; não dá para retirar "
                f"{fmt_brl(abs(delta))} sem ficar negativo.")
        fresca["perfil"]["saldo"] = depois
        fresca["perfil"]["guardado"] = max(
            0, min(depois, _inteiro(fresca["perfil"].get("guardado"))
                   + delta))
        _marcar_operacao(fresca, chave, antes=antes, depois=depois)
        banco.get_banco().salvar_conta(fresca)
        _anexar_historico(carteira, fresca, "ajuste_admin",
                          descricao, delta, chave,
                          fichas=0, status="")
        carteira = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return carteira, antes, depois, None

    with _LOCK:
        return _com_retry(tentativa)

# ---------------------------------------------------------------- compra
# Comprar saldo: nome completo, CPF e telefone, pagamento simulado.
# Simulação da família, sem dinheiro real e sem cobrança: aprovou, o saldo cai na conta e joga. Nome/telefone
# ficam salvos na conta p/ próxima compra vir preenchida. O CPF
# inteiro NÃO é guardado nem mostrado depois: só mascarado.


def _so_digitos(texto):
    return re.sub(r"\D", "", str(texto or ""))


def cpf_valido(cpf):
    """Confere o CPF pelos dois dígitos verificadores."""
    digitos = _so_digitos(cpf)
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False
    for posicao in (9, 10):
        soma = sum(int(digitos[i]) * (posicao + 1 - i)
                   for i in range(posicao))
        resto = (soma * 10) % 11
        if resto == 10:
            resto = 0
        if resto != int(digitos[posicao]):
            return False
    return True


def telefone_valido(telefone):
    """Telefone brasileiro com DDD; devolve só os dígitos ou ''.

    Aceita com ou sem +55. Celular: DDD + 9 + 8 dígitos. Fixo:
    DDD + 8 dígitos começando de 2 a 5.
    """
    digitos = _so_digitos(telefone)
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        digitos = digitos[2:]
    if len(digitos) not in (10, 11):
        return ""
    ddd = int(digitos[:2])
    if ddd < 11 or digitos[0] == "0":
        return ""
    if len(digitos) == 11 and digitos[2] != "9":
        return ""
    if len(digitos) == 10 and digitos[2] not in "2345":
        return ""
    return digitos


def mascarar_cpf(cpf):
    """***.***.***-XX: só os dois últimos dígitos, para conferência."""
    digitos = _so_digitos(cpf)
    return f"***.***.***-{digitos[-2:]}" if len(digitos) == 11 else ""


def formatar_cpf(cpf):
    """CPF como está salvo, formatado, sem máscara."""
    d=_so_digitos(cpf)
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}" if len(d)==11 else str(cpf or "")


def mascarar_telefone(telefone):
    """(16) *****-6280: DDD e os quatro últimos dígitos."""
    digitos = telefone_valido(telefone)
    if not digitos:
        return ""
    return f"({digitos[:2]}) *****-{digitos[-4:]}"


def _cnpj_valido(cnpj):
    digitos = _so_digitos(cnpj)
    if len(digitos) != 14 or len(set(digitos)) == 1:
        return False
    for tamanho, pesos in ((12, [5,4,3,2,9,8,7,6,5,4,3,2]),
                           (13, [6,5,4,3,2,9,8,7,6,5,4,3,2])):
        soma = sum(int(digitos[i]) * pesos[i] for i in range(tamanho))
        resto = soma % 11
        esperado = 0 if resto < 2 else 11 - resto
        if esperado != int(digitos[tamanho]):
            return False
    return True


def chave_pix_valida(chave):
    """Valida chave Pix e devolve (tipo, máscara) ou (None, '').

    Aceita CPF, CNPJ, e-mail, telefone com DDD e chave aleatória
    (UUID). A chave inteira é usada só nesta conferência: o que
    fica salvo na conta é a máscara, editável trocando a chave.
    """
    texto = " ".join(str(chave or "").split()).strip()
    if not texto or "*" in texto:
        return None, ""
    if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", texto):
        return None, ""  # IP nunca é chave Pix (ex.: 127.0.0.1)
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", texto):
        return "aleatoria", f"****-****-{texto[-4:].lower()}"
    if "@" in texto:
        email = texto.lower()
        if len(email) <= 77 and re.fullmatch(
                r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
            local, dominio = email.split("@", 1)
            return "email", f"{local[:1]}***@{dominio}"
        return None, ""
    digitos = _so_digitos(texto)
    if len(digitos) == 11 and cpf_valido(digitos):
        return "cpf", mascarar_cpf(digitos)
    if len(digitos) == 14 and _cnpj_valido(digitos):
        return "cnpj", f"**.***.***/****-{digitos[-2:]}"
    telefone = telefone_valido(texto)
    if telefone:
        return "telefone", mascarar_telefone(telefone)
    return None, ""


def resolver_chave_pix(conta, chave):
    """Chave digitada ou a cadastrada (mascarada) -> (tipo, máscara, erro).

    Campo vazio ou com a máscara salva reaproveita a chave cadastrada.
    Digitou chave nova válida, ela vira a cadastrada. Máscara diferente
    da salva não vale: tem que digitar a chave nova inteira.
    """
    carteira = garantir_carteira(conta, fresco=True)
    salva = _dados_saque_limpos(carteira.get("dados_saque"))
    texto = " ".join(str(chave or "").split()).strip()
    if (not texto or texto == salva["chave_pix_mascarada"]) \
            and salva["chave_pix_mascarada"]:
        return salva["chave_pix_tipo"], salva["chave_pix_mascarada"], None
    tipo, mascara = chave_pix_valida(texto)
    if not tipo:
        return None, "", (
            "Cadastre uma chave Pix válida (CPF, CNPJ, e-mail, "
            "telefone com DDD ou chave aleatória) para sacar.")
    return tipo, mascara, None


def registrar_saque_pix(conta, valor_centavos, tipo, mascara, sala="",
                        saque_id=""):
    """Grava chave Pix mascarada + saída no histórico da carteira.

    Quem chama já baixou o saldo do perfil e gravou a conta com a
    trava de versão (saque em corrida conflita lá e não chega
    aqui): sacou, saiu. Aqui o movimento entra negativo uma vez
    só por saque_id e o saldo espelhado é o atual do banco, p/
    depósito simultâneo não ser apagado pelo espelho.
    """
    valor = max(0, _inteiro(valor_centavos))
    saque_id = str(saque_id or "")[:20]

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        carteira["dados_saque"] = {
            "chave_pix_mascarada": str(mascara or "")[:80],
            "chave_pix_tipo": str(tipo or "")[:20],
        }
        ja_registrado = bool(saque_id) and any(
            i.get("saque_id") == saque_id
            for i in carteira.get("historico", []) or [])
        if not ja_registrado:
            agora = int(time.time())
            saldo_depois = max(
                0, _inteiro(fresca["perfil"].get("saldo")))
            carteira["historico"] = (carteira.get("historico", []) + [{
                "tipo": "saque_pix", "status": "saque", "metodo": "pix",
                "descricao": (
                    f"Saque via Pix: -{fmt_brl(valor)} "
                    f"para a chave {mascara}. "
                    f"Saldo agora: {fmt_brl(saldo_depois)}."),
                "valor_carteira_centavos": -valor,
                "fichas": -valor,
                "pacote": "", "itens": [], "sala": str(sala or "")[:12],
                "chave": "", "cpf_mascarado": "",
                "telefone_mascarado": "",
                "chave_pix_mascarada": str(mascara or "")[:80],
                "saque_id": saque_id,
                "saldo_carteira_centavos_depois": saldo_depois,
                "saldo_fichas_depois": saldo_depois,
                "guardado_depois": max(
                    0, _inteiro(fresca["perfil"].get("guardado"))),
                "quando": agora, "quando_br": _data_hora_br(agora),
            }])[-100:]
        resultado = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return resultado

    with _LOCK:
        return _com_retry(tentativa)

def valor_para_centavos(valor):
    """Aceita centavos (inteiro), reais (número) ou texto '25,50'.

    Devolve centavos inteiros ou None se não der para entender.
    Quem chama manda valor_centavos; o texto é aceito por segurança.
    """
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        return int(round(valor * 100)) if valor >= 0 else None
    texto = str(valor or "").strip().replace("R$", "").strip()
    if not texto:
        return None
    if "," in texto:            # 1.234,56 -> 1234.56
        texto = texto.replace(".", "").replace(",", ".")
    try:
        numero = float(texto)
    except ValueError:
        return None
    return int(round(numero * 100)) if numero >= 0 else None


def validar_dados_compra(conta, nome, cpf, telefone):
    """Valida nome/CPF/telefone SEM creditar (compra MP teste).

    Devolve (dados, erro, campo): dados tem nome, cpf (só dígitos,
    p/ mandar ao MP nesta compra), cpf_mascara e telefone. Campo
    Salvo no banco (inteiro ou registro antigo) nunca pede edição:
    inteiro do banco manda; sem inteiro, modo teste usa documento
    de teste no servidor e preserva o CPF salvo como está.
    """
    carteira = garantir_carteira(conta, fresco=True)
    salvos = _dados_compra_limpos(
        carteira.get("dados_compra"), carteira, conta)
    nome_limpo = " ".join(str(nome or "").split())[:80] or salvos["nome"]
    if len(nome_limpo.split()) < 2:
        return None, "Preencha o nome completo.", "nome"
    preservar_salvo = False
    if salvos["cpf"]:
        cpf_inteiro = salvos["cpf"]
    elif salvos["cpf_mascarado"]:
        # Registro antigo só com máscara: não pedir edição. MP é
        # modo teste; documento de teste válido só no servidor.
        cpf_inteiro = "12345678909"
        preservar_salvo = True
    elif cpf_valido(cpf):
        cpf_inteiro = _so_digitos(cpf)
    else:
        return None, "Digite o CPF inteiro para o pagamento.", "cpf"
    tel = telefone_valido(telefone) or (
        salvos["telefone"] if not str(telefone or "").strip() else "")
    if not tel:
        return None, "Telefone inválido. Use DDD + número.", "telefone"
    return {"nome": nome_limpo, "cpf": cpf_inteiro,
            "cpf_mascara": (salvos["cpf_mascarado"] if preservar_salvo
                            else formatar_cpf(cpf_inteiro)),
            "preservar_cpf_salvo": preservar_salvo,
            "telefone": tel}, None, ""


def registrar_pedido_mp(conta, referencia, itens, preco, saldo,
                        dados, device_id="", expira_em=0, metodo="",
                        conta_mp_id="", conta_mp_nome="",
                        split_centavos=0, afiliado_codigo="",
                        afiliado_usuario=""):
    """Guarda o pedido MP pendente (sem creditar nada).

    Relê a carteira fresca e grava com versão: pedido simultâneo
    ou depósito no meio não apaga este pedido (nem o afiliado
    dele), e retry substitui a mesma referência, sem duplicar.
    """
    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        antigos = _dados_compra_limpos(
            carteira.get("dados_compra"), carteira, fresca)
        carteira["dados_compra"] = {
            "nome": dados["nome"],
            "cpf": antigos["cpf"] if dados.get("preservar_cpf_salvo")
            else dados["cpf"],
            "cpf_mascarado": dados["cpf_mascara"],
            "cpf_cifrado": (antigos.get("cpf_cifrado", "")
                            if dados.get("preservar_cpf_salvo")
                            else _cifrar_cpf(dados["cpf"])),
            "telefone": dados["telefone"]}
        pedido = {
            "referencia": str(referencia)[:80], "pagamento_id": "",
            "status": "criado", "preco_centavos": int(preco),
            "saldo_centavos": int(saldo), "itens": _itens_limpos(itens),
            "nome": dados["nome"], "cpf_mascarado": dados["cpf_mascara"],
            "telefone": dados["telefone"],
            "device_id": "".join(c for c in str(device_id or "")
                                 if c.isalnum() or c in "-_")[:128],
            "creditado": False, "metodo": _metodo_limpo(metodo),
            "conta_mp_id": str(conta_mp_id or "")[:40],
            "conta_mp_nome": str(conta_mp_nome or "")[:40],
            "split_centavos": int(split_centavos or 0),
            "afiliado_codigo": "".join(
                c for c in str(afiliado_codigo or "").upper()
                if c.isalnum())[:12],
            "afiliado_usuario": str(afiliado_usuario or "")[:120],
            "afiliado_creditado": False,
            "quando": int(time.time()),
            "expira_em": int(expira_em or 0)}
        carteira["pagamentos_mp"] = (
            [p for p in carteira.get("pagamentos_mp", [])
             if p.get("referencia") != pedido["referencia"]]
            + [pedido])[-30:]
        _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return copy.deepcopy(pedido)

    with _LOCK:
        return _com_retry(tentativa)


def atualizar_pedido_mp(conta, referencia, pagamento_id="", status="",
                        creditado=None, expira_em=None, metodo=None,
                        estornado=None, estorno_id=None,
                        afiliado_creditado=None):
    """Atualiza status/id do pedido MP; devolve o pedido ou None.

    Sobre a carteira fresca, com retry: atualizar o pedido nunca
    apaga afiliado nem crédito que entrou no meio.
    """
    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        achado = None
        for pedido in carteira.get("pagamentos_mp", []):
            if pedido.get("referencia") == referencia:
                if pagamento_id:
                    pedido["pagamento_id"] = str(pagamento_id)[:30]
                if status:
                    pedido["status"] = str(status)[:30]
                if creditado is not None:
                    pedido["creditado"] = bool(creditado)
                if expira_em is not None:
                    pedido["expira_em"] = int(expira_em or 0)
                if metodo:
                    pedido["metodo"] = _metodo_limpo(metodo)
                if estornado is not None:
                    pedido["estornado"] = bool(estornado)
                if afiliado_creditado is not None:
                    pedido["afiliado_creditado"] = bool(afiliado_creditado)
                if estorno_id is not None:
                    pedido["estorno_id"] = str(estorno_id)[:30]
                achado = pedido
        if achado:
            _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return copy.deepcopy(achado) if achado else None

    with _LOCK:
        return _com_retry(tentativa)


def pedido_mp_por_pagamento(conta, pagamento_id):
    carteira = garantir_carteira(conta, fresco=True)
    for pedido in carteira.get("pagamentos_mp", []):
        if pedido.get("pagamento_id") == str(pagamento_id):
            return copy.deepcopy(pedido)
    return None

def comprar_saldo_direto(conta, itens, preco_total_centavos, total_fichas,
                         nome, cpf, telefone, chave="", device_id="",
                         origem="simulado", pagamento_id="", metodo="",
                         conta_mp_id="", conta_mp_nome=""):
    """Comprar saldo direto: dados + pagamento simulado = saldo cai.

    Compra uma só, sem ficha nem crédito antes. Simulação, sem
    dinheiro real. CPF salvo mostrado sem máscara.
    Devolve (carteira, erro, status, campo, repetida).

    O crédito soma sobre o saldo ATUAL do banco (conta relida
    fresca), nunca sobre a cópia de quem chamou: compra simultânea
    ou saque no meio não apaga crédito. A chave fica marcada na
    conta na mesma gravação do saldo; se a carteira conflitar, o
    retry só completa o histórico, sem creditar de novo — e
    devolve repetida=False, porque quem creditou foi esta chamada
    (a mesa ainda precisa receber o saldo). Repetida de verdade é
    a mesma chave chegando numa chamada nova.
    """
    nome_digitado = " ".join(str(nome or "").split())[:80]
    preco = max(0, _inteiro(preco_total_centavos))
    total_fichas = max(0, _inteiro(total_fichas))
    itens = _itens_limpos(itens)
    chave_original = str(chave or "")[:80]
    chave = chave_original or "compra-" + secrets.token_hex(8)
    estado = {"creditou": False}

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira = garantir_carteira(fresca, fresco=True)
        salvos = _dados_compra_limpos(
            carteira.get("dados_compra"), carteira, fresca)
        # Próxima compra preenchida: campo vazio (ou CPF ainda na
        # máscara salva) reaproveita o que está na conta. Digitou
        # dado novo, vale o novo e ele passa a ser o salvo.
        nome_limpo = nome_digitado or salvos["nome"]
        if len(nome_limpo.split()) < 2:
            _sincronizar_chamador(conta, fresca)
            return carteira, "Preencha o nome completo.", 400, "nome", False
        if salvos["cpf_mascarado"]:
            cpf_mascara = salvos["cpf_mascarado"]
            cpf_inteiro_salvo = salvos["cpf"]
            cpf_cifrado = salvos.get("cpf_cifrado", "")
        elif cpf_valido(cpf):
            cpf_mascara = formatar_cpf(cpf)
            cpf_inteiro_salvo = _so_digitos(cpf)
            cpf_cifrado = _cifrar_cpf(cpf)
        else:
            _sincronizar_chamador(conta, fresca)
            return carteira, "CPF inválido. Confira os números.", 400, \
                "cpf", False
        tel = telefone_valido(telefone) or (
            salvos["telefone"] if not str(telefone or "").strip() else "")
        if not tel:
            _sincronizar_chamador(conta, fresca)
            return carteira, "Telefone inválido. Use DDD + número.", 400, \
                "telefone", False
        carteira["dados_compra"] = {
            "nome": nome_limpo, "cpf": cpf_inteiro_salvo,
            "cpf_mascarado": cpf_mascara,
            "cpf_cifrado": cpf_cifrado,
            "telefone": tel,
        }
        ja_feita = _operacao_marcada(fresca, chave) is not None \
            or _historico_tem_chave(carteira, chave)
        if not ja_feita:
            perfil = fresca.setdefault("perfil", {})
            perfil["saldo"] = max(0, _inteiro(perfil.get("saldo"))) \
                + total_fichas
            stats = perfil.setdefault("stats", {})
            stats["compras"] = _inteiro(stats.get("compras")) + 1
            _marcar_operacao(fresca, chave)
            banco.get_banco().salvar_conta(fresca)
            estado["creditou"] = True
        if not _historico_tem_chave(carteira, chave):
            agora = int(time.time())
            detalhe = ", ".join(
                f"{i['quantidade']}× {i['cor_nome']}" for i in itens)
            saldo_depois = max(
                0, _inteiro(fresca["perfil"].get("saldo")))
            carteira["historico"] = (carteira.get("historico", []) + [{
                "tipo": "compra_saldo",
                "status": "approved",
                "metodo": _metodo_limpo(metodo) or "pix",
                "descricao": (f"Compra de saldo: {detalhe}. Pagamento "
                              + ("Pix aprovado "
                                 if (_metodo_limpo(metodo) or "pix") == "pix"
                                 else "Cartão aprovado ")
                              + (f"(pagamento {pagamento_id}) "
                                 if pagamento_id else "")
                              + f"de {fmt_brl(preco)} "
                              f"({nome_limpo}, CPF {cpf_mascara}, "
                              f"tel. {mascarar_telefone(tel)}). "
                              f"Saldo agora: {fmt_brl(saldo_depois)}."),
                "valor_carteira_centavos": total_fichas,
                "fichas": total_fichas,
                "pacote": ",".join(i["id"] for i in itens)[:40],
                "itens": itens,
                "sala": "", "chave": chave,
                "pagamento_id": str(pagamento_id or "")[:30],
                "conta_mp_id": str(conta_mp_id or "")[:40],
                "conta_mp_nome": str(conta_mp_nome or "")[:40],
                # deviceId Mercado Pago (security.js): guardado p/
                # antifraude quando o pagamento for real; não aparece
                # na descrição nem na tela.
                "device_id": "".join(
                    c for c in str(device_id or "")
                    if c.isalnum() or c in "-_")[:128],
                "cpf": cpf_mascara, "cpf_mascarado": cpf_mascara,
                "telefone_mascarado": mascarar_telefone(tel),
                "saldo_carteira_centavos_depois": saldo_depois,
                "saldo_fichas_depois": saldo_depois,
                "guardado_depois": max(
                    0, _inteiro(fresca["perfil"].get("guardado"))),
                "quando": agora, "quando_br": _data_hora_br(agora),
            }])[-100:]
        carteira = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        repetida = bool(chave_original) and ja_feita \
            and not estado["creditou"]
        return carteira, None, 200, "", repetida

    with _LOCK:
        return _com_retry(tentativa)

def compra_para_estorno(conta, pagamento_id):
    """(carteira, historico_item, pedido) da compra aprovada ou Nones."""
    carteira = garantir_carteira(conta, fresco=True)
    pid = str(pagamento_id or "")
    item = next((i for i in carteira.get("historico", [])
                 if i.get("tipo") == "compra_saldo"
                 and str(i.get("pagamento_id") or "") == pid and pid), None)
    pedido = next((p for p in carteira.get("pagamentos_mp", [])
                   if str(p.get("pagamento_id") or "") == pid and pid), None)
    return carteira, item, pedido


def registrar_estorno(conta, pagamento_id, estorno_id, valor_centavos,
                      conta_mp_nome=""):
    """Marca compra/pedido estornados e registra saída no histórico.

    Saldo já foi baixado por quem chama. Idempotente: já estornado
    devolve (carteira, True) sem registrar de novo. Sobre a
    carteira fresca, com retry: estorno em corrida não duplica a
    saída nem apaga movimento simultâneo.
    """
    valor = max(0, _inteiro(valor_centavos))

    def tentativa():
        fresca = _conta_fresca(conta)
        carteira, item, pedido = compra_para_estorno(
            fresca, pagamento_id)
        if item is None:
            _sincronizar_chamador(conta, fresca)
            return carteira, False
        if item.get("status") == "refunded" \
                or (pedido and pedido.get("estornado")):
            _sincronizar_chamador(conta, fresca)
            return carteira, True
        item["status"] = "refunded"
        item["estorno_id"] = str(estorno_id or "")[:30]
        if pedido:
            pedido["status"] = "refunded"
            pedido["estornado"] = True
            pedido["estorno_id"] = str(estorno_id or "")[:30]
        agora = int(time.time())
        saldo_depois = max(0, _inteiro(fresca["perfil"].get("saldo")))
        carteira["historico"] = (carteira.get("historico", []) + [{
            "tipo": "estorno", "status": "refunded",
            "metodo": item.get("metodo", ""),
            "descricao": (f"Estorno de {fmt_brl(valor)} do pagamento "
                          f"{pagamento_id}"
                          + (f" ({conta_mp_nome})" if conta_mp_nome else "")
                          + f". Saldo agora: {fmt_brl(saldo_depois)}."),
            "valor_carteira_centavos": -valor, "fichas": -valor,
            "pacote": "", "itens": [], "sala": "", "chave": "",
            "pagamento_id": str(pagamento_id)[:30],
            "estorno_id": str(estorno_id or "")[:30],
            "conta_mp_id": item.get("conta_mp_id", ""),
            "conta_mp_nome": str(
                conta_mp_nome or item.get("conta_mp_nome", ""))[:40],
            "saldo_carteira_centavos_depois": saldo_depois,
            "saldo_fichas_depois": saldo_depois,
            "guardado_depois": max(
                0, _inteiro(fresca["perfil"].get("guardado"))),
            "quando": agora, "quando_br": _data_hora_br(agora),
        }])[-100:]
        carteira = _salvar(carteira, fresca)
        _sincronizar_chamador(conta, fresca)
        return carteira, False

    with _LOCK:
        return _com_retry(tentativa)

comprar_fichas_direto = comprar_saldo_direto
