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
      ? carteira.historico.map((item) => {
          const desc = String(item.descricao || "")
            .replace(/Mercado Pago de teste aprovado/gi, "Pagamento aprovado")
            .replace(/\(?simulad[oa]\)?/gi, "").replace(/\bde teste\b/gi, "")
            .replace(/\s{2,}/g, " ").trim();
          const classe = item.status_classe || (item.tipo === "saque_pix" ? "saque" : "aprovado");
          const rotulo = item.status_rotulo || (classe === "saque" ? "Saque" : "Aprovado");
          const ic = item.tipo === "saque_pix" ? "saque"
            : item.metodo === "pix" ? "pix"
            : item.metodo === "cartao" ? "cartao"
            : item.tipo === "bonus_dia" ? "gift" : "coin";
          return `<li class="hist-${escapar(classe)}">
          <span class="carteira-hist-icone">${icone(ic)}</span>
          <span class="carteira-hist-texto">
            <strong>${escapar(desc)}</strong>
            <small>${escapar(item.quando_br || fmtDataHoraBR(item.quando))}${
              item.sala ? " • Sala " + escapar(item.sala) : ""}</small>
          </span>
          <span class="carteira-hist-status">${escapar(rotulo)}</span></li>`;
        }).join("")
      : `<li class="texto">Nenhum movimento ainda.</li>`;
  }
}

function definirSaqueAberto(aberto) {
  const area = document.getElementById("area-saque");
  const botao = document.getElementById("btn-solicitacao-saque");
  if (!area || !botao) return;
  area.classList.toggle("oculto", !aberto);
  botao.setAttribute("aria-expanded", aberto ? "true" : "false");
  botao.querySelector("span")?.replaceChildren(aberto ? "⌃" : "⌄");
}

function rolarParaSecaoInicial() {
  // Link com #comprar/#saque: depois que a carteira pinta, para
  // na seção certa. #saque abre a área oculta antes de rolar.
  const id = location.hash.replace("#", "");
  if (!["comprar", "saque"].includes(id)) return;
  if (id === "saque") definirSaqueAberto(true);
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
  document.getElementById("btn-solicitacao-saque")
    ?.addEventListener("click", (evento) => {
      const aberto = evento.currentTarget.getAttribute("aria-expanded") !== "true";
      definirSaqueAberto(aberto);
      if (aberto) document.getElementById("saque")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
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
