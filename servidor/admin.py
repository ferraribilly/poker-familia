# -*- coding: utf-8 -*-
"""
admin.py — Painel administrador do Poker (/admin).

O administrador (quem organiza o jogo) entra com uma senha própria,
separada da conta de jogador, e controla fichas, saldo da carteira,
guardado e estado das contas da família.

Segurança:
- A senha do administrador vem só da variável de ambiente
  POKER_SENHA_ADMIN (Render). Sem ela, /admin não abre para
  ninguém. Não há criação de senha no primeiro acesso nem
  troca de senha pelo painel.
- Sessão do admin é separada (cookie poker_admin_sessao), guarda só
  o hash do token e dura 12 horas. Cookie HttpOnly + SameSite=Lax e
  Secure sempre que a conexão é HTTPS (atrás do proxy do Render o
  protocolo real vem do ProxyFix em servidor/__init__.py; no Render
  o Secure é forçado, pois lá só existe HTTPS).
- Senha errada repetida bloqueia novas tentativas por 10 minutos
  (5 erros, contando login e confirmação de senha do estorno), para
  ninguém ficar chutando a senha. A contagem é pelo IP real
  (ip_real): X-Forwarded-For forjado não muda a contagem — só o IP
  que o proxy confiável do Render acrescentou vale.
- Toda alteração de saldo/conta gera registro na coleção
  auditoria_admin, com data e hora no modelo brasileiro. Nenhuma
  ficha é criada ou retirada sem registro.

Continua sendo jogo de família sem dinheiro real: ajustar saldo aqui
mexe só nos números internos do jogo. Sem Pix, cartão, depósito,
saque para banco nem prêmio.
"""
import hmac
import os
import secrets
import threading
import time

from flask import Blueprint, jsonify, make_response, request

from . import (banco, bitly, carteira, cloudinary_audio,
               configuracao, contas, ip_real, jogo, mercadopago)

admin_api = Blueprint("admin_api", __name__)

SESSAO_ADMIN_HORAS = 12
MAX_ERROS = 5                 # erros de senha antes de bloquear
BLOQUEIO_SEGUNDOS = 600       # 10 minutos de bloqueio
_LOCK = threading.RLock()
_ERROS = {}                   # ip -> {"vezes": n, "bloqueado_ate": epoch}


def _erro(mensagem, status):
    return jsonify({"error": mensagem}), status


def _agora_br(epoch=None):
    return time.strftime("%d/%m/%Y às %H:%M:%S",
                         time.localtime(epoch or time.time()))


def _fmt(numero):
    return f"{int(numero):,}".replace(",", ".")


# ------------------------------------------------------------------ senha
# A senha do administrador vem SÓ da variável de ambiente
# POKER_SENHA_ADMIN (definida no Render, nunca no código/Git).
# Sem ela, ninguém entra no /admin: não existe senha padrão.
def _senha_admin_ambiente():
    return os.environ.get("POKER_SENHA_ADMIN", "")


def senha_configurada():
    return bool(_senha_admin_ambiente())


def _confere_senha_admin(senha):
    esperada = _senha_admin_ambiente()
    return bool(esperada) and hmac.compare_digest(
        str(senha or ""), esperada)


# ------------------------------------------------------------------ sessão
def _token_admin():
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("poker_admin_sessao", "")


def admin_logado():
    token = _token_admin()
    if not token:
        return False
    sessao = banco.get_banco().buscar_sessao_admin(contas.hash_token(token))
    return bool(sessao and sessao.get("expira", 0) > time.time())


def _iniciar_sessao_admin():
    token = secrets.token_urlsafe(32)
    banco.get_banco().criar_sessao_admin(contas.hash_token(token), {
        "expira": time.time() + SESSAO_ADMIN_HORAS * 3600,
        "criada_em": int(time.time()),
    })
    return token


def _cookie_seguro():
    """Secure no cookie do admin sempre que houver HTTPS de verdade.

    request.is_secure já enxerga o HTTPS atrás do Render (ProxyFix
    x_proto em servidor/__init__.py). No Render força Secure mesmo se
    o proxy não estiver configurado, porque lá o acesso é só HTTPS.
    POKER_COOKIE_SECURE=1/0 força ligado/desligado (0 só p/ teste
    local em http). O cookie do jogador fica em rotas_api.py.
    """
    forcado = os.environ.get("POKER_COOKIE_SECURE", "").strip().lower()
    if forcado in ("1", "true", "sim"):
        return True
    if forcado in ("0", "false", "nao", "não"):
        return False
    return bool(request.is_secure
                or os.environ.get("RENDER")
                or os.environ.get("RENDER_EXTERNAL_URL"))


def _resposta_admin(token=None, dados=None, status=200):
    resp = make_response(jsonify(dados or {"ok": True}), status)
    if token:
        resp.set_cookie("poker_admin_sessao", token,
                        max_age=SESSAO_ADMIN_HORAS * 3600, httponly=True,
                        samesite="Lax", secure=_cookie_seguro(), path="/")
    return resp


def _exigir_admin():
    return admin_logado()


# ------------------------------------------------------- bloqueio por erro
def _ip():
    # IP real já resolvido pelo ProxyFix (servidor/__init__.py): no
    # Render é o último IP do X-Forwarded-For, o que o proxy
    # confiável acrescentou. Ler o primeiro IP do cabeçalho aqui
    # deixaria qualquer visitante forjar X-Forwarded-For e escapar
    # do bloqueio trocando o valor a cada tentativa.
    return ip_real()


def _segundos_bloqueado():
    with _LOCK:
        registro = _ERROS.get(_ip(), {})
        restante = int(registro.get("bloqueado_ate", 0) - time.time())
    return max(0, restante)


def _registrar_erro():
    with _LOCK:
        agora = time.time()
        if len(_ERROS) > 10000:   # limpa registros vencidos, mapa finito
            for ip in [i for i, r in _ERROS.items()
                       if r.get("bloqueado_ate", 0) <= agora
                       and agora - r.get("ultimo", 0) > BLOQUEIO_SEGUNDOS]:
                _ERROS.pop(ip, None)
        registro = _ERROS.setdefault(_ip(), {"vezes": 0, "bloqueado_ate": 0})
        # Erro velho (fora da janela) não conta mais: são 5 erros
        # dentro de 10 minutos que bloqueiam, não 5 erros para sempre.
        if agora - registro.get("ultimo", 0) > BLOQUEIO_SEGUNDOS \
                and registro.get("bloqueado_ate", 0) <= agora:
            registro["vezes"] = 0
        registro["ultimo"] = agora
        registro["vezes"] += 1
        if registro["vezes"] >= MAX_ERROS:
            registro["bloqueado_ate"] = agora + BLOQUEIO_SEGUNDOS
            registro["vezes"] = 0


def _limpar_erros():
    with _LOCK:
        _ERROS.pop(_ip(), None)


# ------------------------------------------------------------------ auditoria
def auditar(acao, conta_alvo, descricao, antes=None, depois=None,
            motivo=""):
    """Registra a alteração na coleção auditoria_admin."""
    agora = int(time.time())
    banco.get_banco().registrar_auditoria({
        "acao": acao,
        "usuario": conta_alvo.get("usuario", "") if conta_alvo else "",
        "nome": conta_alvo.get("nome", "") if conta_alvo else "",
        "descricao": descricao[:300],
        "antes": antes, "depois": depois,
        "motivo": str(motivo or "")[:160],
        "quando": agora, "quando_br": _agora_br(agora),
    })


# ------------------------------------------------------------------ jogadores
def _mesa_do_jogador(usuario):
    """Mesa mais recente do jogador — a MESMA que a tela dele lê.

    Antes o admin pegava a primeira mesa da lista e o saldo do
    jogador lia a mais recente: ajuste caía numa mesa e a tela
    olhava outra, saldo não mexia em tempo real (31/12/2026).
    """
    candidatos = []
    for room in jogo.ROOMS.values():
        for p in room["players"]:
            if not p["is_bot"] and p.get("usuario") == usuario:
                candidatos.append((room, p))
    if not candidatos:
        return None, None
    candidatos.sort(key=lambda rp: rp[0].get("created_at", 0),
                    reverse=True)
    return candidatos[0]


# ------------------------------------------------- jogador próprio do admin
# Entrar na mesa pelo painel NÃO usa a conta de jogador do mesmo
# aparelho (ordem 31/12/2026): o admin cria um jogador próprio,
# escolhendo nome, avatar e saldo, e ocupa uma vaga — ou o lugar
# de um robô entre mãos, se a mesa estiver cheia de adversários.
# Esse jogador não é conta cadastrada: não tem carteira, compra,
# saque nem CPF; a pilha vive só na mesa. Quem prova que o lugar
# é do admin é a sessão do painel + um token próprio do lugar
# (cookie poker_admin_jogador, só o hash fica guardado na sala).
USUARIO_ADMIN_JOGADOR = "__admin_jogador__"
COOKIE_ADMIN_JOGADOR = "poker_admin_jogador"
SALDO_ADMIN_JOGADOR_MAX = 100_000_00  # teto de sanidade: R$ 100 mil


def jogador_admin_na_mesa(room=None):
    """(sala, jogador) do admin nesta requisição, ou (None, None).

    Exige sessão do painel válida E o token do lugar: player_id
    sozinho, conta de jogador do aparelho ou token sem painel
    não entram no lugar do admin.
    """
    if not admin_logado():
        return None, None
    token = request.cookies.get(COOKIE_ADMIN_JOGADOR, "")
    if not token:
        return None, None
    salas = [room] if room else list(jogo.ROOMS.values())
    for sala in salas:
        if not sala:
            continue
        for p in sala["players"]:
            if p.get("admin_jogador") and hmac.compare_digest(
                    str(p.get("admin_token_hash") or ""),
                    contas.hash_token(token)):
                return sala, p
    return None, None


def conta_jogador_admin(player):
    """Conta sintética do jogador do admin p/ as telas da mesa.

    Mesmo formato da conta de jogador (topo, avatar, saldo), sem
    tocar no banco: saldo é a pilha na mesa + recompra pendente.
    """
    saldo = max(0, int(player.get("chips", 0) or 0)
                + int(player.get("recompra_pendente", 0) or 0))
    return {
        "usuario": USUARIO_ADMIN_JOGADOR,
        "nome": player.get("name", "Admin"),
        "admin_jogador": True,
        "perfil": {
            "saldo": saldo, "guardado": 0, "xp": 0,
            "stats": {"maos": 0, "vitorias": 0, "maiorPremio": 0,
                      "compras": 0},
            "avatar": configuracao.avatar_valido(player.get("avatar")),
            "foto": "", "bonus_dia": "", "codigo_afiliado": "",
            "saques": [],
        },
        "carteira": {
            "saldo_carteira_centavos": saldo,
            "saldo_carteira_formatado": carteira.fmt_brl(saldo),
            "saldo_fichas": saldo, "guardado": 0,
        },
        "criada_em": None,
    }


def jogador_admin(conta):
    """Foto completa do jogador para o painel (só o admin vê)."""
    perfil = conta.get("perfil", {})
    cart = carteira.garantir_carteira(conta)
    room, player = _mesa_do_jogador(conta["usuario"])
    guardado = max(0, int(perfil.get("guardado", 0) or 0))
    fichas = max(0, int(perfil.get("saldo", 0) or 0))
    if player:  # total ao vivo, igual ao que o jogador vê no topo
        fichas = (guardado + player["chips"]
                  + player.get("total_bet", 0)
                  + player.get("recompra_pendente", 0))
    ultima = int(conta.get("ultima_atividade", 0) or 0)
    criada = int(conta.get("criada_em", 0) or 0)
    cpf_exibicao = carteira.cpf_salvo_exibicao(conta)
    # Histórico p/ o clique no jogador: CPF salvo sem máscara.
    historico = []
    for item in reversed(cart.get("historico", [])):
        if item.get("tipo") not in ("compra_saldo", "saque_pix", "estorno"):
            continue
        historico.append({
            "tipo": item.get("tipo", ""),
            "status": item.get("status", ""), "metodo": item.get("metodo", ""),
            "descricao": carteira._limpar_descricao_historico(str(item.get("descricao", ""))[:220]).replace(
                str(item.get("cpf_mascarado", "")), cpf_exibicao)
                if item.get("cpf_mascarado") and cpf_exibicao else
                str(item.get("descricao", ""))[:220],
            "valor_centavos": int(item.get("fichas", 0) or 0),
            "quando_br": str(item.get("quando_br", ""))[:40],
            "saque_id": str(item.get("saque_id", ""))[:20],
            "pagamento_id": str(item.get("pagamento_id", ""))[:30],
            "estorno_id": str(item.get("estorno_id", ""))[:30],
            "conta_mp_nome": str(item.get("conta_mp_nome", "") or next(
                (p.get("conta_mp_nome", "") for p in cart.get("pagamentos_mp", [])
                 if str(p.get("pagamento_id") or "") == str(item.get("pagamento_id") or "")), ""))[:40],
            "estornado": item.get("status") == "refunded" or item.get("tipo") == "estorno",
            "estornavel": bool(item.get("tipo") == "compra_saldo"
                               and item.get("pagamento_id")
                               and item.get("status") == "approved"),
            "chave_pix_mascarada": str(
                item.get("chave_pix_mascarada", ""))[:80],
            "cpf": cpf_exibicao,
            "cpf_mascarado": cpf_exibicao,
            "telefone_mascarado": str(
                item.get("telefone_mascarado", ""))[:20],
        })
        if len(historico) >= 20:
            break
    dados_compra = cart.get("dados_compra", {}) or {}
    dados_saque = cart.get("dados_saque", {}) or {}
    return {
        "usuario": conta["usuario"],
        "nome": conta.get("nome", ""),
        "avatar": perfil.get("avatar", ""),
        "foto": perfil.get("foto", ""),
        "carteira_centavos": cart["saldo_carteira_centavos"],
        "carteira_formatada": carteira.fmt_brl(
            cart["saldo_carteira_centavos"]),
        "fichas": fichas,
        "guardado": guardado,
        "total_fichas": fichas,
        "bloqueada": bool(conta.get("bloqueada")),
        "bloqueio_motivo": str(conta.get("bloqueio_motivo") or ""),
        "bloqueio_em_br": str(conta.get("bloqueio_em_br") or ""),
        "criada_em": criada,
        "criada_em_br": _agora_br(criada) if criada else "",
        "ultima_atividade": ultima,
        "ultima_atividade_br": _agora_br(ultima) if ultima else "—",
        "sala": room["code"] if room else "",
        "fase": room["street"] if room else "",
        "pilha_na_mesa": player["chips"] if player else 0,
        "cpf": cpf_exibicao,
        "cpf_mascarado": cpf_exibicao,
        "telefone_mascarado": carteira.mascarar_telefone(
            dados_compra.get("telefone", "")),
        "chave_pix_mascarada": str(
            dados_saque.get("chave_pix_mascarada", ""))[:80],
        "chave_pix_tipo": str(dados_saque.get("chave_pix_tipo", ""))[:20],
        "historico": historico,
    }


def _listar_jogadores():
    jogadores = [jogador_admin(c)
                 for c in banco.get_banco().listar_contas()]
    jogadores.sort(key=lambda j: (j["nome"].lower(), j["usuario"]))
    return jogadores


# ------------------------------------------------------------------ rotas
@admin_api.route("/api/admin/estado")
def api_admin_estado():
    """O painel chama isto ao abrir: já entrou? tentativas bloqueadas?"""
    return jsonify({
        "ok": True,
        "senha_configurada": senha_configurada(),
        "senha_fixa": False,
        "logado": admin_logado(),
        "bloqueado_segundos": _segundos_bloqueado(),
    })


@admin_api.route("/api/admin/entrar", methods=["POST"])
def api_admin_entrar():
    restante = _segundos_bloqueado()
    if restante:
        return _erro(f"Muitas tentativas erradas. Aguarde "
                     f"{restante // 60 + 1} minuto(s) e tente de novo.",
                     429)
    dados = request.get_json(force=True, silent=True) or {}
    if not _confere_senha_admin(dados.get("senha")):
        _registrar_erro()
        return _erro("Senha do administrador não confere.", 401)
    _limpar_erros()
    return _resposta_admin(_iniciar_sessao_admin(),
                           {"ok": True, "mensagem": "Bem-vindo ao "
                            "painel administrador."})


@admin_api.route("/api/admin/sair", methods=["POST"])
def api_admin_sair():
    token = _token_admin()
    if token:
        banco.get_banco().apagar_sessao_admin(contas.hash_token(token))
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("poker_admin_sessao", path="/", httponly=True,
                       samesite="Lax", secure=_cookie_seguro())
    return resp


def configuracao_admin():
    """Configuração p/ o painel: MP teste/simulação, sem valores."""
    return {"mercadopago": mercadopago.status_configuracao(),
            "cloudinary": cloudinary_audio.status_configuracao(),
            "bitly": bitly.status_configuracao(),
            "valores_deposito_centavos":
                configuracao.valores_deposito(),
            "baralho": configuracao.baralho()}


@admin_api.route("/api/admin/configuracao/valores-deposito",
                 methods=["POST"])
def api_admin_valores_deposito():
    """Altera os valores dos botões de depósito/compra da Carteira.

    Corpo: {valores_centavos: [6 valores]}. Salva na configuração
    do banco e o jogador já vê os botões novos na Carteira."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    valores = dados.get("valores_centavos")
    esperado = len(configuracao.PACOTES_SALDO)
    if not isinstance(valores, list) or len(valores) != esperado:
        return _erro(f"Informe os {esperado} valores dos botões.", 400)
    for valor in valores:
        if isinstance(valor, bool) or not isinstance(valor, int) \
                or valor < configuracao.COMPRA_MINIMA_CENTAVOS \
                or valor > configuracao.COMPRA_MAXIMA_CENTAVOS:
            return _erro("Cada valor precisa ser de R$ 0,50 a "
                         "R$ 100.000,00.", 400)
    salvos = configuracao.salvar_valores_deposito(valores)
    auditar("valores_deposito", None,
            "Valores dos botões de depósito alterados para "
            + ", ".join(carteira.fmt_brl(v) for v in salvos) + ".")
    return jsonify({
        "ok": True,
        "mensagem": "Valores de depósito salvos. O jogador já vê "
                    "os botões novos na Carteira.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/baralho", methods=["POST"])
def api_admin_baralho():
    """Escolhe o baralho do jogo: {baralho: "atual"|"cardmeister"|"webisso"}."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    escolhido = dados.get("baralho")
    if escolhido not in configuracao.BARALHOS:
        return _erro("Escolha o baralho atual, o CardMeister ou o Webisso.", 400)
    salvo = configuracao.salvar_baralho(escolhido)
    auditar("baralho", None,
            "Baralho do jogo alterado para "
            + ({"cardmeister": "CardMeister.", "webisso": "Webisso."}
               .get(salvo, "o atual.")))
    return jsonify({
        "ok": True,
        "mensagem": "Baralho salvo: "
                    + ({"cardmeister": "CardMeister",
                        "webisso": "Webisso"}.get(salvo, "atual"))
                    + ". O jogo já usa o escolhido.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/limpar-banco", methods=["POST"])
def api_admin_limpar_banco():
    """Limpa salas/chat, históricos e auditoria do banco.

    Contas, saldo de cada jogador, sessões e credenciais salvas
    (MP/Cloudinary/Bitly) ficam intactos. Exige confirmação expressa
    no corpo: {confirmacao: "LIMPAR"}."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    if str(dados.get("confirmacao") or "") != "LIMPAR":
        return _erro("Confirmação necessária para limpar o banco.", 400)
    with jogo.LOCK:
        jogo.ROOMS.clear()  # mesas/chat da memória também saem
        resultado = banco.get_banco().limpar_dados()
    # Registro novo da limpeza (a auditoria antiga foi apagada).
    auditar("limpar_banco", None,
            "Banco limpo pelo administrador: salas/chat, históricos "
            "e auditoria apagados; contas, saldos e credenciais "
            "salvas mantidos.")
    return jsonify({
        "ok": True,
        "mensagem": "Banco limpo: salas, chat, históricos e "
                    "auditoria apagados. Contas, saldo de cada "
                    "jogador e credenciais salvas ficaram intactos.",
        "apagados": resultado,
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao")
def api_admin_configuracao():
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    return jsonify({"ok": True, "configuracao": configuracao_admin()})


@admin_api.route("/api/admin/configuracao/mercadopago",
                 methods=["POST"])
def api_admin_salvar_mp():
    """Colar texto ou enviar .txt com as credenciais MP de teste.

    Salva CIFRADO no banco (Mongo); a resposta nunca traz valores,
    só o estado Configurada/Faltando. Upload: só .txt, até 64 KB.
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    texto, origem = "", "texto colado"
    arquivo = request.files.get("arquivo")
    if arquivo and arquivo.filename:
        if not arquivo.filename.lower().endswith(".txt"):
            return _erro("Envie um arquivo .txt com as credenciais "
                         "do Mercado Pago.", 400)
        bruto = arquivo.read(mercadopago.TXT_MAX_BYTES + 1)
        if len(bruto) > mercadopago.TXT_MAX_BYTES:
            return _erro("Arquivo grande demais (máximo 64 KB). "
                         "Envie só o .txt das credenciais.", 400)
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            return _erro("Não consegui ler o .txt (precisa ser texto "
                         "UTF-8).", 400)
        origem = "upload de txt"
    else:
        dados = request.get_json(force=True, silent=True) or {}
        texto = str(dados.get("texto") or "")
    if not texto.strip():
        return _erro("Cole o retorno do Mercado Pago ou envie o "
                     ".txt das credenciais.", 400)
    try:
        status = mercadopago.salvar_credenciais(texto, origem)
    except mercadopago.ErroMercadoPago as exc:
        return _erro(str(exc), 400)
    auditar("configuracao_mercadopago", None,
            "Credenciais de teste do Mercado Pago salvas pelo "
            f"administrador ({origem}), cifradas no banco.")
    return jsonify({
        "ok": True,
        "mensagem": "Credenciais de teste do Mercado Pago salvas "
                    "cifradas no banco. Os valores não aparecem "
                    "aqui; a compra já usa elas se o ambiente "
                    "não tiver as variáveis.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/mercadopago/apagar",
                 methods=["POST"])
def api_admin_apagar_mp():
    """Apaga as credenciais salvas (as do ambiente não são tocadas)."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    status = mercadopago.apagar_credenciais_salvas()
    auditar("configuracao_mercadopago", None,
            "Credenciais de teste do Mercado Pago salvas no banco "
            "apagadas pelo administrador.")
    return jsonify({
        "ok": True,
        "mensagem": "Credenciais salvas no banco apagadas. "
                    "Variáveis do ambiente, se existirem, continuam.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})



@admin_api.route("/api/admin/configuracao/mercadopago/metodos",
                 methods=["POST"])
def api_admin_mp_metodos():
    """Liga/desliga Pix e cartão do checkout (salvo no Mongo).

    Corpo: {pix: bool, cartao: bool}. Pelo menos um ligado;
    checkout só mostra os métodos ligados."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    if not isinstance(dados.get("pix"), bool) \
            or not isinstance(dados.get("cartao"), bool):
        return _erro("Informe Pix e cartão ligados ou desligados.",
                     400)
    try:
        metodos = mercadopago.salvar_metodos(
            dados["pix"], dados["cartao"])
    except mercadopago.ErroMercadoPago as exc:
        return _erro(str(exc), 400)
    ligados = [nome for nome, ligado in
               (("Pix", metodos["pix"]),
                ("cartão", metodos["cartao"])) if ligado]
    auditar("configuracao_mercadopago_metodos", None,
            "Métodos de pagamento do checkout alterados pelo "
            "administrador: " + " e ".join(ligados) + " ligado(s).")
    return jsonify({
        "ok": True,
        "mensagem": "Métodos salvos: " + " e ".join(ligados)
                    + " no checkout.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/mercadopago/contas",
                 methods=["POST"])
def api_admin_mp_adicionar_conta():
    """Adiciona mais uma conta Mercado Pago (Conta 1, Conta 2...).

    Upload de .txt ou colar credenciais; salva CIFRADO no Mongo.
    No checkout o jogador escolhe em qual conta depositar e a
    venda faz split de 50% (application_fee pra conta principal).
    Nome opcional no campo nome; sem nome, Conta N automático."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    texto, origem, nome = "", "texto colado", ""
    arquivo = request.files.get("arquivo")
    if arquivo and arquivo.filename:
        if not arquivo.filename.lower().endswith(".txt"):
            return _erro("Envie um arquivo .txt com as credenciais "
                         "da conta Mercado Pago.", 400)
        bruto = arquivo.read(mercadopago.TXT_MAX_BYTES + 1)
        if len(bruto) > mercadopago.TXT_MAX_BYTES:
            return _erro("Arquivo grande demais (máximo 64 KB).", 400)
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            return _erro("Não consegui ler o .txt (UTF-8).", 400)
        origem = "upload de txt"
        nome = str(request.form.get("nome") or "")
    else:
        dados = request.get_json(force=True, silent=True) or {}
        texto = str(dados.get("texto") or "")
        nome = str(dados.get("nome") or "")
    if not texto.strip():
        return _erro("Envie o .txt ou cole as credenciais da conta "
                     "Mercado Pago.", 400)
    try:
        status = mercadopago.adicionar_conta(texto, origem, nome)
    except mercadopago.ErroMercadoPago as exc:
        return _erro(str(exc), 400)
    nova = status["contas"][-1] if status["contas"] else {}
    auditar("configuracao_mercadopago_conta", None,
            f"Conta Mercado Pago {nova.get('nome', '')} adicionada "
            f"pelo administrador ({origem}), cifrada no banco; "
            "split de 50% na venda.")
    return jsonify({
        "ok": True,
        "mensagem": f"{nova.get('nome', 'Conta')} adicionada. No "
                    "checkout o jogador escolhe a conta e a venda "
                    "faz split de 50% pra conta principal.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/mercadopago/contas/apagar",
                 methods=["POST"])
def api_admin_mp_apagar_conta():
    """Apaga uma conta extra pelo id (credenciais saem do banco)."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    conta_id = str(dados.get("id") or "")
    nome = next((c["nome"] for c in mercadopago.contas_publicas()
                 if c["id"] == conta_id), "")
    try:
        mercadopago.apagar_conta(conta_id)
    except mercadopago.ErroMercadoPago as exc:
        return _erro(str(exc), 400)
    auditar("configuracao_mercadopago_conta", None,
            f"Conta Mercado Pago {nome} apagada pelo administrador.")
    return jsonify({
        "ok": True, "mensagem": f"{nome or 'Conta'} apagada.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/cloudinary", methods=["POST"])
def api_admin_salvar_cloudinary():
    """Colar texto ou enviar .txt com credenciais do Cloudinary.

    Salva CIFRADO no banco; resposta nunca traz valores.
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    texto, origem = "", "texto colado"
    arquivo = request.files.get("arquivo")
    if arquivo and arquivo.filename:
        if not arquivo.filename.lower().endswith(".txt"):
            return _erro("Envie um arquivo .txt com as credenciais "
                         "do Cloudinary.", 400)
        bruto = arquivo.read(cloudinary_audio.TXT_MAX_BYTES + 1)
        if len(bruto) > cloudinary_audio.TXT_MAX_BYTES:
            return _erro("Arquivo grande demais (máximo 64 KB).", 400)
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            return _erro("Não consegui ler o .txt (UTF-8).", 400)
        origem = "upload de txt"
    else:
        dados = request.get_json(force=True, silent=True) or {}
        texto = str(dados.get("texto") or "")
    if not texto.strip():
        return _erro("Cole as credenciais do Cloudinary ou envie "
                     "o .txt.", 400)
    try:
        cloudinary_audio.salvar_credenciais(texto, origem)
    except cloudinary_audio.ErroCloudinary as exc:
        return _erro(str(exc), 400)
    auditar("configuracao_cloudinary", None,
            "Credenciais do Cloudinary salvas pelo administrador "
            f"({origem}), cifradas no banco.")
    return jsonify({
        "ok": True,
        "mensagem": "Credenciais do Cloudinary salvas cifradas no "
                    "banco. Áudio das mensagens ligado.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/cloudinary/apagar",
                 methods=["POST"])
def api_admin_apagar_cloudinary():
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    cloudinary_audio.apagar_credenciais_salvas()
    auditar("configuracao_cloudinary", None,
            "Credenciais do Cloudinary salvas no banco apagadas "
            "pelo administrador.")
    return jsonify({
        "ok": True,
        "mensagem": "Credenciais do Cloudinary salvas apagadas. "
                    "Variáveis do ambiente, se existirem, continuam.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/bitly", methods=["POST"])
def api_admin_salvar_bitly():
    """Colar texto ou enviar .txt com o token do Bitly.

    Salva CIFRADO no banco (Mongo), igual MP/Cloudinary; a
    resposta nunca traz o valor, só Configurada/Faltando.
    Ambiente (BITLY) manda se tiver.
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    texto, origem = "", "texto colado"
    arquivo = request.files.get("arquivo")
    if arquivo and arquivo.filename:
        if not arquivo.filename.lower().endswith(".txt"):
            return _erro("Envie um arquivo .txt com o token "
                         "do Bitly.", 400)
        bruto = arquivo.read(bitly.TXT_MAX_BYTES + 1)
        if len(bruto) > bitly.TXT_MAX_BYTES:
            return _erro("Arquivo grande demais (máximo 64 KB).", 400)
        try:
            texto = bruto.decode("utf-8")
        except UnicodeDecodeError:
            return _erro("Não consegui ler o .txt (UTF-8).", 400)
        origem = "upload de txt"
    else:
        dados = request.get_json(force=True, silent=True) or {}
        texto = str(dados.get("texto") or "")
    if not texto.strip():
        return _erro("Cole o token do Bitly ou envie o .txt.", 400)
    try:
        bitly.salvar_token(texto, origem)
    except bitly.ErroBitly as exc:
        return _erro(str(exc), 400)
    auditar("configuracao_bitly", None,
            "Token do Bitly salvo pelo administrador "
            f"({origem}), cifrado no banco.")
    return jsonify({
        "ok": True,
        "mensagem": "Token do Bitly salvo cifrado no banco. "
                    "Link de compartilhar encurtado.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/configuracao/bitly/apagar",
                 methods=["POST"])
def api_admin_apagar_bitly():
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    bitly.apagar_token_salvo()
    auditar("configuracao_bitly", None,
            "Token do Bitly salvo no banco apagado "
            "pelo administrador.")
    return jsonify({
        "ok": True,
        "mensagem": "Token do Bitly salvo apagado. Variável "
                    "BITLY do ambiente, se existir, continua.",
        "configuracao": configuracao_admin(),
        "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/jogadores")
def api_admin_jogadores():
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    with jogo.LOCK:
        jogadores = _listar_jogadores()
    return jsonify({
        "ok": True, "jogadores": jogadores,
        "totais": {
            "jogadores": len(jogadores),
            "carteira_centavos": sum(j["carteira_centavos"]
                                     for j in jogadores),
            "fichas": sum(j["fichas"] for j in jogadores),
            "guardado": sum(j["guardado"] for j in jogadores),
            "bloqueados": sum(1 for j in jogadores if j["bloqueada"]),
            # lucro da casa: rake de 5% dos potes só de jogadores
            "casa_centavos": banco.get_banco().total_rake_casa(),
        },
        "auditoria": banco.get_banco().listar_auditoria(50),
        "configuracao": configuracao_admin(),
    })


def _inteiro_positivo(valor):
    if isinstance(valor, bool):
        return None
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


@admin_api.route("/api/admin/ajustar", methods=["POST"])
def api_admin_ajustar():
    """Adiciona/retira saldo ou saldo sacado, com auditoria.

    Corpo: {usuario, campo: saldo|guardado, operacao, valor, motivo}
    Valor em centavos de saldo em R$. Saldo nunca fica negativo.
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    campo = dados.get("campo")
    operacao = dados.get("operacao")
    motivo = str(dados.get("motivo") or "")[:160]
    if campo in ("carteira", "fichas"):
        campo = "saldo"
    if campo not in ("saldo", "guardado"):
        return _erro("Escolha o que ajustar: saldo ou saldo sacado.", 400)
    if operacao not in ("adicionar", "retirar", "zerar"):
        return _erro("Escolha adicionar, retirar ou zerar.", 400)
    if operacao == "zerar" and campo != "guardado":
        return _erro("Zerar é só para o saldo sacado. Para o "
                     "saldo, use retirar com o valor.", 400)
    valor = _inteiro_positivo(dados.get("valor")) \
        if operacao != "zerar" else 0
    if operacao != "zerar" and valor is None:
        return _erro("Digite um valor válido, maior que zero.", 400)

    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        perfil = conta["perfil"]
        room, player = _mesa_do_jogador(usuario)
        entre_maos = (not room) or room["street"] in ("aguardando",
                                                       "showdown")
        cart = carteira.garantir_carteira(conta)

        if campo == "saldo" and not player:
            delta = valor if operacao == "adicionar" else -valor
            descricao = (f"Administrador "
                         f"{'adicionou' if delta > 0 else 'retirou'} "
                         f"{carteira.fmt_brl(abs(delta))} "
                         f"{'no' if delta > 0 else 'do'} saldo.")
            cart, antes, depois, erro_ajuste = \
                carteira.ajustar_saldo_carteira(
                    conta, delta,
                    descricao + (f" Motivo: {motivo}" if motivo else ""))
            if erro_ajuste:
                return _erro(erro_ajuste, 409)
        elif campo == "guardado":
            antes = max(0, int(perfil.get("guardado", 0) or 0))
            if operacao == "zerar":
                delta = -antes
            else:
                delta = valor if operacao == "adicionar" else -valor
            depois = antes + delta
            if depois < 0:
                return _erro(
                    f"O saldo sacado de {conta['nome']} é "
                    f"{carteira.fmt_brl(antes)}; não dá para retirar "
                    f"{carteira.fmt_brl(valor)}.", 409)
            perfil["guardado"] = depois
            perfil["saldo"] = max(0, int(perfil.get("saldo", 0) or 0)
                                  + delta)
            db.salvar_conta(conta)
            descricao = (f"Administrador zerou o saldo sacado "
                         f"({carteira.fmt_brl(antes)} saíram da conta)."
                         if operacao == "zerar" else
                         f"Administrador "
                         f"{'sacou mais' if delta > 0 else 'retirou do saldo sacado'} "
                         f"{carteira.fmt_brl(abs(delta))} de saldo.")
            carteira.sincronizar(conta, {
                "tipo": "ajuste_admin",
                "descricao": descricao + (f" Motivo: {motivo}"
                                          if motivo else ""),
                "valor_carteira_centavos": 0, "fichas": delta})
        else:  # saldo (na mesa: pilha/recompra)
            guardado = max(0, int(perfil.get("guardado", 0) or 0))
            if player:
                antes = (guardado + player["chips"]
                         + player.get("total_bet", 0)
                         + player.get("recompra_pendente", 0))
            else:
                antes = max(0, int(perfil.get("saldo", 0) or 0))
            delta = valor if operacao == "adicionar" else -valor
            depois = antes + delta
            if depois < 0:
                return _erro(
                    f"{conta['nome']} tem {carteira.fmt_brl(antes)} "
                    f"de saldo; não dá para retirar "
                    f"{carteira.fmt_brl(valor)} sem ficar negativo.", 409)
            if player and delta > 0:
                if entre_maos:
                    player["chips"] += delta
                else:
                    player["recompra_pendente"] = \
                        player.get("recompra_pendente", 0) + delta
            elif player and delta < 0:
                falta = -delta
                # Nunca tira saldo do pote nem da pilha em mão
                # andamento: sai da recompra pendente e do guardado;
                # entre mãos, também pode sair da pilha.
                fontes = ["recompra_pendente"]
                if entre_maos:
                    fontes.append("chips")
                for fonte in fontes:
                    tirar = min(falta, int(player.get(fonte, 0) or 0))
                    player[fonte] = int(player.get(fonte, 0) or 0) - tirar
                    falta -= tirar
                if falta:
                    tirar = min(falta, guardado)
                    guardado -= tirar
                    falta -= tirar
                if falta:
                    return _erro(
                        "No meio da mão só dá para retirar da recompra "
                        "pendente e do guardado, sem quebrar a mão. "
                        "Aguarde a mão terminar para retirar o resto.",
                        409)
                perfil["guardado"] = guardado
            perfil["saldo"] = depois
            db.salvar_conta(conta)
            descricao = (f"Administrador "
                         f"{'adicionou' if delta > 0 else 'retirou'} "
                         f"{carteira.fmt_brl(abs(delta))} de saldo "
                         f"{'para' if delta > 0 else 'de'} "
                         f"{conta['nome']}.")
            carteira.sincronizar(conta, {
                "tipo": "ajuste_admin",
                "descricao": descricao + (f" Motivo: {motivo}"
                                          if motivo else ""),
                "valor_carteira_centavos": 0, "fichas": delta})

        auditar(f"ajustar_{campo}", conta, descricao, antes, depois,
                motivo)
        jogador = jogador_admin(db.buscar_conta(usuario))
    return jsonify({"ok": True, "mensagem": descricao + " "
                    "O jogador já vê o saldo novo na carteira.",
                    "jogador": jogador,
                    "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/estornar", methods=["POST"])
def api_admin_estornar():
    """Estorna um pagamento aprovado no Mercado Pago.

    Corpo: {usuario, pagamento_id, senha}. Senha é a MESMA do admin,
    pedida de novo pra executar (sessão aberta não basta). Refund
    vai na conta que recebeu (principal ou Conta 1/2 do pedido),
    saldo creditado sai da conta e histórico marca Estornado.
    Repetir não estorna nem baixa saldo duas vezes."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    restante = _segundos_bloqueado()
    if restante:
        return _erro(f"Muitas tentativas erradas. Aguarde "
                     f"{restante // 60 + 1} minuto(s).", 429)
    dados = request.get_json(force=True, silent=True) or {}
    if not _confere_senha_admin(dados.get("senha")):
        _registrar_erro()
        return _erro("Senha do administrador não confere. "
                     "Estorno não executado.", 401)
    _limpar_erros()
    usuario = str(dados.get("usuario") or "").strip().lower()
    pagamento_id = "".join(c for c in str(dados.get("pagamento_id") or "")
                           if c.isdigit())
    if not pagamento_id:
        return _erro("Pagamento não encontrado.", 404)
    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        cart, item, pedido = carteira.compra_para_estorno(conta, pagamento_id)
        if not item:
            return _erro("Pagamento não encontrado nesta conta.", 404)
        if item.get("status") == "refunded" or (pedido and pedido.get("estornado")):
            return jsonify({"ok": True, "ja_estornado": True,
                            "mensagem": "Esse pagamento já estava estornado. "
                                        "Nada foi estornado de novo.",
                            "jogador": jogador_admin(conta),
                            "auditoria": db.listar_auditoria(50)})
        if item.get("status") != "approved":
            return _erro("Só pagamento aprovado pode ser estornado.", 409)
        valor = int(item.get("fichas") or item.get("valor_carteira_centavos") or 0)
        if valor <= 0:
            return _erro("Valor do pagamento não encontrado.", 409)
        room, player = _mesa_do_jogador(usuario)
        if room and room["street"] not in ("aguardando", "showdown"):
            return _erro("Jogador no meio de uma mão. Aguarde a mão "
                         "terminar para estornar sem quebrar a mesa.", 409)
        perfil = conta["perfil"]
        guardado = max(0, int(perfil.get("guardado", 0) or 0))
        if player:
            disponivel = (guardado + player["chips"]
                          + player.get("recompra_pendente", 0))
        else:
            disponivel = max(0, int(perfil.get("saldo", 0) or 0))
        if disponivel < valor:
            return _erro(
                f"Saldo atual {carteira.fmt_brl(disponivel)} menor que o "
                f"pagamento {carteira.fmt_brl(valor)}: o jogador já usou "
                "parte do saldo. Estorno não executado.", 409)
        conta_mp_id = (item.get("conta_mp_id")
                       or (pedido or {}).get("conta_mp_id") or "principal")
        conta_mp = mercadopago.conta_por_id(conta_mp_id)
        if not conta_mp:
            return _erro("Conta Mercado Pago que recebeu esse pagamento "
                         "não está mais cadastrada. Cadastre ela de novo "
                         "para estornar.", 409)
        nome_mp = (item.get("conta_mp_nome")
                   or (pedido or {}).get("conta_mp_nome")
                   or conta_mp.get("nome") or "Conta principal")
        try:
            refund = mercadopago.estornar_pagamento(
                pagamento_id, token=conta_mp["access_token"])
        except mercadopago.ErroMercadoPago as exc:
            return _erro(str(exc), 502)
        estorno_id = str(refund.get("id") or "")
        # Baixa o saldo creditado (pilha/recompra/guardado ou perfil).
        if player:
            falta = valor
            for fonte in ("recompra_pendente", "chips"):
                tirar = min(falta, int(player.get(fonte, 0) or 0))
                player[fonte] = int(player.get(fonte, 0) or 0) - tirar
                falta -= tirar
            if falta:
                guardado -= falta
                perfil["guardado"] = guardado
            perfil["saldo"] = max(0, int(perfil.get("saldo", 0) or 0) - valor)
        else:
            perfil["saldo"] = disponivel - valor
            perfil["guardado"] = max(0, min(perfil["saldo"], guardado - valor))
        db.salvar_conta(conta)
        carteira.registrar_estorno(conta, pagamento_id, estorno_id,
                                   valor, nome_mp)
        descricao = (f"Estorno de {carteira.fmt_brl(valor)} do pagamento "
                     f"{pagamento_id} ({nome_mp}) para {conta['nome']}; "
                     "saldo baixado da conta.")
        auditar("estorno_pagamento", conta, descricao,
                disponivel, disponivel - valor)
        jogador = jogador_admin(db.buscar_conta(usuario))
    return jsonify({"ok": True, "mensagem": descricao,
                    "estorno_id": estorno_id, "jogador": jogador,
                    "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/bloquear", methods=["POST"])
def api_admin_bloquear():
    """Bloqueia (motivo obrigatório) ou desbloqueia, com auditoria."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    bloquear = bool(dados.get("bloquear"))
    motivo = str(dados.get("motivo") or "").strip()[:300]
    if bloquear and not motivo:
        return _erro("Escreva o motivo real do bloqueio. Ele aparece "
                     "na página de bloqueio do jogador.", 400)
    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        antes = bool(conta.get("bloqueada"))
        conta["bloqueada"] = bloquear
        if bloquear:
            agora = int(time.time())
            conta["bloqueio_motivo"] = motivo
            conta["bloqueio_em"] = agora
            conta["bloqueio_em_br"] = _agora_br(agora)
            # A sessão NÃO é apagada: é ela que leva o jogador já
            # logado para a página de bloqueio com o motivo. Sem
            # acesso a lobby, mesa, carteira ou jogo (conta_atual
            # barra conta bloqueada em todas as rotas).
        else:
            conta["bloqueio_motivo"] = ""
            conta.pop("bloqueio_em", None)
            conta.pop("bloqueio_em_br", None)
        db.salvar_conta(conta)
        descricao = (f"Conta de {conta['nome']} "
                     f"{'bloqueada' if bloquear else 'desbloqueada'} "
                     "pelo administrador.")
        auditar("bloquear_conta" if bloquear else "desbloquear_conta",
                conta, descricao, antes, bloquear, motivo)
        jogador = jogador_admin(db.buscar_conta(usuario))
    return jsonify({"ok": True, "mensagem": descricao,
                    "jogador": jogador,
                    "auditoria": banco.get_banco().listar_auditoria(50)})


@admin_api.route("/api/admin/redefinir-senha", methods=["POST"])
def api_admin_redefinir_senha():
    """Gera senha temporária do jogador, mostrada uma única vez."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    usuario = str(dados.get("usuario") or "").strip().lower()
    motivo = str(dados.get("motivo") or "")[:160]
    with jogo.LOCK:
        db = banco.get_banco()
        conta = db.buscar_conta(usuario)
        if not conta:
            return _erro("Jogador não encontrado.", 404)
        temporaria = secrets.token_urlsafe(9)
        salt, digest = contas.hash_senha(temporaria)
        conta["salt"], conta["senha_hash"] = salt, digest
        db.salvar_conta(conta)
        db.apagar_sessoes_usuario(usuario)
        # A senha temporária NÃO entra na auditoria.
        auditar("redefinir_senha", conta,
                f"Senha de {conta['nome']} redefinida pelo "
                "administrador (temporária mostrada uma vez).",
                None, None, motivo)
    return jsonify({
        "ok": True,
        "senha_temporaria": temporaria,
        "mensagem": f"Senha temporária de {conta['nome']} criada. "
                    "Anote e passe para a pessoa: ela só aparece "
                    "agora, uma única vez.",
        "auditoria": banco.get_banco().listar_auditoria(50)})


# ------------------------------------------------------- acompanhar ao vivo
def _mesa_ao_vivo(room):
    """Mesa inteira p/ o admin acompanhar: jogadores, cartas, pote,
    chat e eventos. Dados reais da sala em memória, nada inventado."""
    jogo.process_bot(room)
    jogadores = []
    for i, p in enumerate(room["players"]):
        jogadores.append({
            "nome": p["name"], "is_bot": p["is_bot"],
            "admin_jogador": bool(p.get("admin_jogador")),
            "usuario": p.get("usuario", ""),
            "avatar": p.get("avatar", ""), "foto": p.get("foto", ""),
            "pilha": p["chips"], "aposta": p["bet"],
            "total_apostado": p["total_bet"],
            "cartas": list(p["cards"]), "folded": p["folded"],
            "sentado_fora": p["sitting_out"],
            "allin": p["chips"] == 0 and not p["folded"] and bool(p["cards"]),
            "dealer": i == room["dealer"], "vez": i == room["turn"],
            "ultima_acao": p["last_action"],
            "mao": p.get("hand_name", ""), "ganhou": p.get("won", 0),
        })
    return {
        "codigo": room["code"], "numero": room.get("numero", 1),
        "nome": room.get("nome", ""), "com_casa": bool(room.get("com_casa", True)),
        "rua": room["street"], "mao_no": room["hand_no"],
        "pote": jogo.pot(room), "aposta_atual": room["current_bet"],
        "comunitarias": list(room["community"]),
        "mensagem": room["message"], "vencedores": room["winners"],
        "jogadores": jogadores,
        "vagas": max(0, configuracao.MAX_PLAYERS - len(room["players"])),
        # Admin entra com jogador próprio: vaga livre, ou lugar de
        # robô entre mãos. Mão rolando e mesa cheia: não entra.
        "pode_entrar_admin": (
            len(room["players"]) < configuracao.MAX_PLAYERS
            or (room["street"] in ("aguardando", "showdown")
                and any(p["is_bot"] for p in room["players"]))),
        "maximo": configuracao.MAX_PLAYERS,
        "chat": room.get("chat", [])[-30:],
        "eventos": room.get("eventos", [])[:20],
        "criada_em": room.get("created_at", 0),
    }


@admin_api.route("/api/admin/ao-vivo")
def api_admin_ao_vivo():
    """Mesas ao vivo + apostas recentes (eventos reais das mesas)."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    with jogo.LOCK:
        mesas = [_mesa_ao_vivo(r) for r in jogo.ROOMS.values()]
    mesas.sort(key=lambda m: m["numero"])
    apostas = []
    for mesa in mesas:
        for ev in mesa["eventos"]:
            apostas.append({
                "mesa": mesa["nome"], "codigo": mesa["codigo"],
                "jogador": ev.get("nome", ""), "tipo": ev.get("tipo", ""),
                "texto": ev.get("texto", ""), "hora": ev.get("hora", 0),
                "avatar": ev.get("avatar", ""), "foto": ev.get("foto", ""),
            })
    apostas.sort(key=lambda a: -a["hora"])
    return jsonify({"ok": True, "mesas": mesas,
                    "apostas": apostas[:30],
                    "online": sum(1 for m in mesas for j in m["jogadores"]
                                  if not j["is_bot"])})


@admin_api.route("/api/admin/chat", methods=["POST"])
def api_admin_chat():
    """Admin fala no chat da mesa como Administrador."""
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    texto = str(dados.get("texto") or "").strip()[:200]
    if not texto:
        return _erro("Escreva a mensagem.", 400)
    with jogo.LOCK:
        room = jogo.get_room(str(dados.get("codigo") or ""))
        if not room:
            return _erro("Mesa não encontrada.", 404)
        jogo.tocar_atividade(room)
        room.setdefault("chat", []).append({
            "name": "Administrador", "text": texto,
            "hora": time.time(), "avatar": "", "foto": ""})
        room["chat"] = room["chat"][-30:]
    return jsonify({"ok": True})


@admin_api.route("/api/admin/entrar-mesa", methods=["POST"])
def api_admin_entrar_mesa():
    """Admin senta na mesa com jogador PRÓPRIO (nome/avatar/saldo).

    Não usa a conta de jogador do mesmo aparelho. Ocupa uma vaga
    livre; mesa cheia de robôs entre mãos: ocupa o lugar de um
    robô (o robô sai, a mão seguinte já é com o admin no lugar).
    Mão em andamento com mesa cheia: espera a mão terminar.
    Já sentado nesta mesa: volta pro mesmo lugar (nome/avatar
    atualizam; a pilha que está na mesa fica como está).
    Corpo: {codigo, nome, avatar, saldo_centavos}
    """
    if not _exigir_admin():
        return _erro("Entre no painel administrador.", 401)
    dados = request.get_json(force=True, silent=True) or {}
    nome = str(dados.get("nome") or "").strip()[:24]
    if len(nome) < 2:
        return _erro("Escreva o nome do seu jogador (mínimo 2 letras).",
                     400)
    avatar = configuracao.avatar_valido(dados.get("avatar"))
    saldo = dados.get("saldo_centavos")
    if isinstance(saldo, bool) or not isinstance(saldo, (int, float)) \
            or int(saldo) != saldo:
        return _erro("Digite o saldo do seu jogador, por exemplo 50,00.",
                     400)
    saldo = int(saldo)
    if saldo < jogo.BIG_BLIND:
        return _erro(
            f"Saldo mínimo para sentar é "
            f"{carteira.fmt_brl(jogo.BIG_BLIND)} (o big blind).", 400)
    if saldo > SALDO_ADMIN_JOGADOR_MAX:
        return _erro(
            f"Saldo máximo do jogador do admin é "
            f"{carteira.fmt_brl(SALDO_ADMIN_JOGADOR_MAX)}.", 400)
    with jogo.LOCK:
        room = jogo.get_room(str(dados.get("codigo") or ""))
        if not room:
            return _erro("Mesa não encontrada.", 404)
        _sala, player = jogador_admin_na_mesa(room)
        if player is None:
            # Um jogador do admin por vez: sai das outras mesas
            # entre mãos; no meio de uma mão, termina aquela antes.
            for outra in list(jogo.ROOMS.values()):
                if outra is room:
                    continue
                antigo = next((p for p in outra["players"]
                               if p.get("admin_jogador")), None)
                if not antigo:
                    continue
                if outra["street"] not in ("aguardando", "showdown"):
                    return _erro(
                        f"Seu jogador já está numa mão na "
                        f"{outra.get('nome', 'outra mesa')}. Termine "
                        "aquela mão antes de sentar em outra.", 409)
                dealer_id = (outra["players"][outra["dealer"]]["id"]
                             if 0 <= outra["dealer"]
                             < len(outra["players"]) else None)
                outra["players"].remove(antigo)
                if dealer_id:
                    outra["dealer"] = next(
                        (i for i, p in enumerate(outra["players"])
                         if p["id"] == dealer_id), -1)
                if outra["host_id"] == antigo["id"]:
                    humanos = jogo.humanos(outra)
                    if humanos:
                        outra["host_id"] = humanos[0]["id"]
            if len(room["players"]) >= configuracao.MAX_PLAYERS:
                entre_maos = room["street"] in ("aguardando",
                                                 "showdown")
                robos = [p for p in room["players"] if p["is_bot"]]
                if not entre_maos or not robos:
                    return _erro(
                        "Mesa cheia agora. Entre mãos você ocupa o "
                        "lugar de um robô; no meio da mão, espera "
                        "ela terminar.", 409)
                # Ocupa o lugar do robô: sai o de menor pilha.
                robo = min(robos, key=lambda p: p["chips"])
                dealer_id = (room["players"][room["dealer"]]["id"]
                             if 0 <= room["dealer"]
                             < len(room["players"]) else None)
                room["players"].remove(robo)
                if dealer_id:
                    room["dealer"] = next(
                        (i for i, p in enumerate(room["players"])
                         if p["id"] == dealer_id), -1)
                jogo.log(room, f"{robo['name']} cedeu o lugar para "
                               f"{nome}.")
            player = jogo.make_player(
                nome, chips=saldo, usuario=USUARIO_ADMIN_JOGADOR,
                avatar=avatar)
            player["admin_jogador"] = True
            # Igual ao convidado: só espera o blind se entrou no
            # meio da mão; entre mãos entra na próxima.
            player["esperando_blind"] = (
                room["hand_no"] > 0
                and room["street"] not in ("aguardando", "showdown"))
            room["players"].append(player)
            jogo.log(room, f"{nome} entrou na "
                           f"{room.get('nome', 'mesa')}.")
            if player["esperando_blind"]:
                room["message"] = (f"{nome} entrou e espera a vez "
                                   "do big blind para jogar.")
        else:
            player["name"] = nome
            player["avatar"] = avatar
        token = secrets.token_urlsafe(32)
        player["admin_token_hash"] = contas.hash_token(token)
        jogo.tocar_atividade(room)
        resp = make_response(jsonify({
            "ok": True, "codigo": room["code"],
            "player_id": player["id"],
            "nome": player["name"], "avatar": player["avatar"],
            "saldo_centavos": player["chips"]
            + player.get("recompra_pendente", 0),
            "url": "/mesa/" + room["code"],
            "mensagem": f"{player['name']} sentado na "
                        f"{room.get('nome', 'mesa')} com "
                        f"{carteira.fmt_brl(player['chips'])}.",
        }))
        resp.set_cookie(COOKIE_ADMIN_JOGADOR, token,
                        max_age=SESSAO_ADMIN_HORAS * 3600,
                        httponly=True, samesite="Lax",
                        secure=_cookie_seguro(), path="/")
        auditar("admin_entrar_mesa", None,
                f"Admin sentou como {player['name']} na "
                f"{room.get('nome', 'mesa')} ({room['code']}) com "
                f"{carteira.fmt_brl(player['chips'])} de saldo.",
                None, player["chips"])
        return resp
