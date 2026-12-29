/* ============================================================
   carteira.js — Carteira completa: um saldo só, compra, saque
   e histórico.
   A tela já abre desenhada pelo servidor; aqui só conferimos o
   saldo ao abrir e, se o admin ajustar com a tela aberta, o
   tempo real do comum.js avisa e recarregamos os números e o
   histórico no lugar, sem recarregar a página.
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
  // Link com #comprar/#saque: depois que o saldo pinta, para
  // na seção certa da Carteira.
  const id = location.hash.replace("#", "");
  if (!["saldo", "comprar", "saque"].includes(id)) return;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    document.getElementById(id)?.scrollIntoView({ behavior: "instant" });
  }));
}

let recarregandoCarteira = false;
async function recarregarCarteira() {
  if (recarregandoCarteira) return;
  recarregandoCarteira = true;
  try {
    const dados = await api("/api/carteira");
    window.CONTA = dados.conta;
    pintarCarteira(dados.carteira);
  } catch { /* mantém o que está na tela */ }
  finally { recarregandoCarteira = false; }
}
document.addEventListener("saldo-atualizado", recarregarCarteira);

document.addEventListener("DOMContentLoaded", async () => {
  try {
    const dados = await api("/api/carteira");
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
