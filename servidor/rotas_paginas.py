# -*- coding: utf-8 -*-
"""
rotas_paginas.py — Uma rota (endereço) para CADA tela do sistema.

Telas públicas (sem login):  / (abertura), /login, /registro
Conta bloqueada:            /bloqueio (mostra o motivo real)
Telas que exigem login:      /lobby, /mesas, /mesa/<código>, /carteira,
                             /perfil, /ranking, /regras, /configuracoes
                             (/loja e /saque são links antigos que caem
                             nas seções da própria Carteira)
Quem está deslogado e tenta abrir uma tela protegida é mandado para
/login (guardando para onde queria ir). Não existe visitante.

Tela logada/admin sai com Cache-Control private/no-store (além do
header geral de servidor/__init__.py): HTML com conta, saldo ou
histórico não fica em cache de navegador, proxy nem service worker.
"""
from urllib.parse import quote

from flask import (Blueprint, make_response, redirect, render_template,
                   request, send_from_directory)

from . import admin, banco, carteira, configuracao, contas, mercadopago
from .configuracao import AVATARES, BOT_NAMES, FICHAS_LOJA

paginas = Blueprint("paginas", __name__)


def _contexto(tela, conta=None, **extra):
    """Dados que toda tela recebe: quem sou eu, modo do banco, etc."""
    db = banco.get_banco()
    ctx = {
        "tela": tela,
        "conta": contas.conta_publica(conta) if conta else None,
        "modo_banco": db.modo,          # "mongodb" ou "demonstracao"
        "avatares": AVATARES,
    }
    ctx.update(extra)
    return ctx


def _privado(html):
    """HTML autenticado/admin: nunca em cache compartilhado nem do SW."""
    resp = make_response(html)
    resp.headers["Cache-Control"] = \
        "private, no-store, no-cache, must-revalidate"
    resp.headers["Vary"] = "Cookie"
    return resp


def _protegida(tela, **extra):
    """Renderiza a tela só se estiver logado; senão manda para o login.

    Conta bloqueada (já logada ou tentando entrar) cai na página de
    bloqueio com o motivo real, sem lobby, mesa, carteira ou jogo.
    """
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    conta = contas.conta_atual()
    if not conta:
        return redirect("/login?proxima=" + request.path)
    return _privado(render_template(tela + ".html",
                                    **_contexto(tela, conta, **extra)))


# ---------------------------------------------------------- telas públicas
@paginas.route("/")
def abertura():
    """Tela de abertura (splash) animada; depois leva ao lobby ou login."""
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    conta = contas.conta_atual()
    destino = "/lobby" if conta else "/login"
    # Logado, a abertura carrega os dados da conta: privada também.
    return _privado(render_template("abertura.html",
                                    **_contexto("abertura", conta,
                                                destino=destino)))


@paginas.route("/login")
def login():
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    if contas.conta_atual():
        return redirect("/lobby")
    return render_template("login.html", **_contexto("login"))


@paginas.route("/registro")
def registro():
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    if contas.conta_atual():
        return redirect("/lobby")
    return render_template("registro.html", **_contexto("registro"))


# ---------------------------------------------------------- telas com login
@paginas.route("/lobby")
def lobby():
    adversarios = [{"nome": n,
                    "img": f"/static/img/avatares/avatar-{i % 60 + 1:02d}.png"}
                   for i, n in enumerate(BOT_NAMES)]
    return _protegida("lobby", adversarios=adversarios,
                      baralho_padrao=configuracao.baralho())


@paginas.route("/mesas")
def mesas():
    return _protegida("mesas")


@paginas.route("/mesa/<code>")
def mesa(code):
    # Jogador próprio do admin (painel) entra direto na mesa dele,
    # sem virar a conta de jogador logada no mesmo aparelho.
    room = admin.jogo.get_room(code)
    _sala, player = admin.jogador_admin_na_mesa(room)
    if player:
        ctx = _contexto("mesa", None, codigo=code.upper())
        ctx["conta"] = admin.conta_jogador_admin(player)
        return _privado(render_template("mesa.html", **ctx))
    return _protegida("mesa", codigo=code.upper())


@paginas.route("/sala/<code>")   # link antigo continua funcionando
def sala_antiga(code):
    return redirect("/mesa/" + code.upper())


def _fichas_para_comprar(conta):
    """Cards de cada cor já desenhados no servidor, com pode_comprar
    calculado pela carteira: a seção abre pronta, sem "carregando"
    repetido. Pacotes de saldo em R$."""
    saldo = carteira.garantir_carteira(conta)["saldo_carteira_centavos"]
    return [{
        **ficha,
        "preco_formatado": carteira.fmt_brl(int(ficha["preco_centavos"])),
        "pode_comprar": True,
    } for ficha in configuracao.pacotes_saldo()]


def _ir_para_secao_carteira(secao):
    """Link antigo cai na seção certa da Carteira, sem aba repetida.

    Deslogado vai ao login guardando a seção, para voltar direto
    ao comprar/sacar depois de entrar.
    """
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    sala = request.args.get("sala") or request.args.get("code")
    destino = "/carteira"
    if sala:
        destino += "?sala=" + quote(str(sala), safe="")
    destino += "#" + secao
    if not contas.conta_atual():
        return redirect("/login?proxima=" + quote(destino, safe=""))
    return redirect(destino)


@paginas.route("/carteira")
def carteira_pagina():
    """Carteira simulada completa, numa tela só e sem abas no topo.

    Um saldo só em R$: compra de saldo, saque da mesa e histórico
    no próprio conteúdo. Links antigos com ?aba= caem na seção
    certa da mesma Carteira.
    """
    aba = request.args.get("aba")
    if aba in ("comprar", "saldo", "saque"):
        return _ir_para_secao_carteira(aba)
    if contas.conta_bloqueada_atual():
        return redirect("/bloqueio")
    conta = contas.conta_atual()
    if not conta:
        return redirect("/login?proxima=/carteira")
    return _privado(render_template(
        "carteira.html",
        **_contexto("carteira", conta, fichas=_fichas_para_comprar(conta),
                    mp_ativo=mercadopago.ativo(),
                    mp_metodos=mercadopago.metodos(),
                    mp_contas=mercadopago.contas_publicas(),
                    mp_public_key=mercadopago.public_key()
                    if mercadopago.ativo() else "")))


@paginas.route("/loja")   # link antigo: seção Comprar saldo da Carteira
def loja():
    return _ir_para_secao_carteira("comprar")


@paginas.route("/saque")  # link antigo: seção Sacar da Carteira
def saque():
    return _ir_para_secao_carteira("saque")


@paginas.route("/perfil")
def perfil():
    return _protegida("perfil")


@paginas.route("/ranking")
def ranking():
    return _protegida("ranking")


@paginas.route("/regras")
def regras():
    return _protegida("regras")


@paginas.route("/configuracoes")
def configuracoes():
    return _protegida("configuracoes")


@paginas.route("/bloqueio")
def bloqueio():
    """Página de bloqueio: conta bloqueada vê o motivo real aqui.

    Só abre para quem tem sessão de conta bloqueada (tentou entrar
    com a senha certa ou já estava logado quando foi bloqueado).
    Quem está liberado volta ao lobby; deslogado vai ao login.
    """
    bloqueada = contas.conta_bloqueada_atual()
    if not bloqueada:
        if contas.conta_atual():
            return redirect("/lobby")
        return redirect("/login")
    return _privado(render_template(
        "bloqueio.html",
        **_contexto("bloqueio", None,
                    nome=bloqueada.get("nome", ""),
                    motivo=str(bloqueada.get("bloqueio_motivo") or ""),
                    bloqueado_em_br=str(
                        bloqueada.get("bloqueio_em_br") or ""))))


@paginas.route("/admin")
def painel_admin():
    """Painel administrador: login próprio, separado do jogador.

    Sem sessão de administrador mostra a tela de entrar com a senha
    fixa. Com sessão, mostra o painel.
    """
    if admin.admin_logado():
        return _privado(render_template("admin.html",
                                        **_contexto("admin")))
    return _privado(render_template("admin_login.html",
                                    **_contexto("admin")))


# ---------------------------------------------------------- PWA
@paginas.route("/manifest.json")
@paginas.route("/manifest.webmanifest")  # endereço antigo, compatibilidade
def manifest():
    """Manifesto do PWA (static/manifest.json): vira app instalável.

    O arquivo de verdade mora em static/manifest.json para o William
    achar fácil; aqui só servimos ele na raiz, que é onde o navegador
    procura, com o tipo certo de manifesto.
    """
    from flask import current_app
    resp = send_from_directory(current_app.static_folder, "manifest.json",
                               mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp


@paginas.route("/sw.js")
def service_worker():
    """Service worker do PWA (precisa ficar na raiz para valer no site todo)."""
    from flask import current_app
    resp = send_from_directory(current_app.static_folder, "sw.js",
                               mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp
