/* ============================================================
   carteira.js — Carteira completa: saldo, compra, saque e histórico.
   A tela já abre desenhada pelo servidor; aqui só conferimos o
   saldo uma única vez ao abrir (sem intervalo, sem recarregar
   sozinho) e atualizamos os números no lugar se algo mudou.
   ============================================================ */
"use strict";

function pintarCarteira(carteira) {
  if (!carteira) return;
  const por = (id, valor) => {
    const el = document.getElementById(id);
    if (el) el.textContent = valor;
  };
  por("carteira-saldo", carteira.saldo_carteira_formatado
    || fmtBRL(carteira.saldo_carteira_centavos));
  por("carteira-fichas", `${fmtBRL(carteira.saldo_fichas)}`);
  por("carteira-guardado", `${fmtBRL(carteira.guardado)}`);
  atualizarCarteiraTopo(carteira.saldo_carteira_centavos);
  // Acabou o dinheiro da carteira: card flutuante, 1x por sessão.
  if (Number(carteira.saldo_carteira_centavos || 0) < 100
      && !sessionStorage.getItem("poker-alerta-sem-dinheiro")) {
    sessionStorage.setItem("poker-alerta-sem-dinheiro", "1");
    alertaFlutuante({
      titulo: "Acabou seu saldo",
      texto: `Seu saldo está em ${fmtBRL(carteira.saldo_carteira_centavos)}. Compre saldo para voltar a jogar.`,
      acaoTexto: "Comprar saldo", acaoHref: "#comprar",
      fecharTexto: "Agora não",
    });
  }
  atualizarSaldoTopo(carteira.saldo_fichas);
  const lista = document.getElementById("carteira-historico");
  if (lista && Array.isArray(carteira.historico)) {
    lista.innerHTML = carteira.historico.length
      ? carteira.historico.map((item) => `<li>
          <span class="carteira-hist-icone">${icone("coin")}</span>
          <span class="carteira-hist-texto">
            <strong>${escapar(item.descricao)}</strong>
            <small>${escapar(item.quando_br || fmtDataHoraBR(item.quando))}${
              item.sala ? " • Sala " + escapar(item.sala) : ""}</small>
          </span></li>`).join("")
      : `<li class="texto">Nenhum movimento ainda.</li>`;
  }
}

function rolarParaSecaoInicial() {
  // Link antigo (/loja, /saque, ?aba=...) chega com #comprar ou
  // #saque: depois que os saldos pintam, para na seção certa.
  const id = location.hash.replace("#", "");
  if (!["saldo", "comprar", "saque"].includes(id)) return;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    document.getElementById(id)?.scrollIntoView({ behavior: "instant" });
  }));
}

document.addEventListener("DOMContentLoaded", async () => {
  try {
    const dados = await api("/api/carteira");   // uma vez só, sem polling
    window.CONTA = dados.conta;
    pintarCarteira(dados.carteira);
    pintarMeuAvatar();
  } catch (err) {
    const erro = document.getElementById("erro-carteira");
    if (erro) erro.textContent = err.message;
  } finally {
    rolarParaSecaoInicial();
  }
});
