/* ============================================================
   saque.js — Sacar saldo da mesa dentro da Carteira.
   O saque tira saldo da mesa e deixa na Carteira, só entre uma
   mão e outra. Um saldo só: o total não muda. Sem Pix, sem banco e sem dinheiro real.
   Números e datas no modelo brasileiro (1.000 / 13/12/2026).
   ============================================================ */
"use strict";

let estadoSaque = null;      // última foto vinda do servidor
let saquePendente = null;    // {valor, tudo, voltar} aguardando confirmar

const el = (id) => document.getElementById(id);

/* Valor digitado em reais: "10", "10,50" ou "1.000,00" -> centavos. */
function lerValorBR(texto) {
  const limpo = String(texto || "").trim().replace(/R\$/g, "")
    .replace(/\./g, "").replace(",", ".");
  const numero = Number(limpo);
  return Number.isFinite(numero) ? Math.round(numero * 100) : NaN;
}
function formatarCampo() {
  const campo = el("saque-valor");
  const valor = lerValorBR(campo.value);
  if (campo.value.trim() && Number.isFinite(valor) && valor > 0) {
    campo.value = fmtBRL(valor).replace("R$ ", "");
  }
}

function pintarHistorico(historico) {
  const lista = el("saque-historico");
  if (!historico || !historico.length) {
    lista.innerHTML = `<li class="texto">Nenhum saque ainda. ` +
      `Quando você sacar da mesa, aparece aqui com data e hora.</li>`;
    return;
  }
  lista.innerHTML = historico.map((item) => {
    const volta = item.tipo === "volta";
    return `<li>
      <span class="saque-hist-icone">${icone(volta ? "cards" : "saque")}</span>
      <span class="saque-hist-texto">
        <strong>${volta ? "Levou de volta para a mesa" : "Sacou da mesa para a conta"}:
        ${fmtBRL(item.valor)} de saldo</strong>
        <small>${fmtDataHoraBR(item.quando)}${item.sala ? " • Sala " + escapar(item.sala) : ""}
        • Na mesa depois: ${fmtBRL(item.mesa_depois)}
        • Sacado depois: ${fmtBRL(item.guardado_depois)}</small>
      </span></li>`;
  }).join("");
}

function pintarEstado(estado) {
  estadoSaque = estado;
  el("saque-na-mesa").textContent = `${fmtBRL(estado.na_mesa)}`;
  el("saque-guardado").textContent = `${fmtBRL(estado.guardado_na_conta)}`;
  el("saque-total").textContent = `${fmtBRL(estado.total)}`;
  el("saque-sala").textContent = estado.sala ? "(sala " + estado.sala + ")" : "";
  const motivo = el("saque-motivo");
  motivo.textContent = estado.motivo || "";
  motivo.classList.toggle("oculto", !estado.motivo);
  el("btn-sacar").disabled = !estado.pode_sacar;
  el("btn-sacar-tudo").disabled = !estado.pode_sacar;
  el("saque-valor").disabled = !estado.pode_sacar;
  el("btn-levar-volta").classList.toggle("oculto", !estado.pode_levar_de_volta);
  const voltar = el("saque-voltar-mesa");
  if (estado.sala) {
    voltar.href = "/mesa/" + estado.sala;
    voltar.classList.remove("oculto");
  } else {
    voltar.classList.add("oculto");
  }
  pintarHistorico(estado.historico);
  if (estado.conta) {
    window.CONTA = estado.conta;
    pintarMeuAvatar();   // saldo do topo continua conferindo
  }
  if (estado.carteira) {
    atualizarCarteiraTopo(estado.carteira.saldo_carteira_centavos);
    if (typeof pintarCarteira === "function") {
      pintarCarteira(estado.carteira);  // saldo/guardado/histórico
    }
  }
  if (typeof atualizarPainelCompra === "function") {
    atualizarPainelCompra();            // seção de compra conferindo
  }
}

function codigoDaMesa() {
  // Link antigo /saque?sala=ABC ou /carteira?sala=ABC#saque manda;
  // sem ele, vale a mesa guardada neste aparelho.
  const daUrl = new URLSearchParams(location.search).get("sala")
    || new URLSearchParams(location.search).get("code");
  if (daUrl) return daUrl;
  try { return JSON.parse(localStorage.getItem("poker-mesa") || "{}").code; }
  catch { return ""; }
}

async function carregarEstado() {
  const code = codigoDaMesa();
  const query = code ? "?code=" + encodeURIComponent(code) : "";
  pintarEstado(await api("/api/saque/estado" + query));
}

/* Abre a janela de confirmação antes de mexer em qualquer moeda. */
function pedirConfirmacao(pedido) {
  saquePendente = pedido;
  const valor = pedido.tudo
    ? (pedido.voltar ? estadoSaque.guardado_na_conta : estadoSaque.na_mesa)
    : pedido.valor;
  el("modal-saque-titulo").textContent = pedido.voltar
    ? "Levar de volta para a mesa?" : "Confirmar saque";
  el("modal-saque-texto").textContent = pedido.voltar
    ? `Você vai levar ${fmtBRL(valor)} de saldo de volta ` +
      `para a mesa. Seu saldo continua ${fmtBRL(estadoSaque.total)}.`
    : `Você vai sacar ${fmtBRL(valor)} de saldo da mesa e deixar ` +
      `na sua Carteira. Na mesa ficam ` +
      `${fmtBRL(estadoSaque.na_mesa - valor)} e seu saldo continua ` +
      `${fmtBRL(estadoSaque.total)}.`;
  el("modal-saque-confirmar").textContent = pedido.voltar
    ? "Confirmar e levar para a mesa" : "Confirmar saque";
  el("modal-saque").classList.remove("oculto");
}

async function confirmarSaque() {
  if (!saquePendente) return;
  const erro = el("erro-saque"), sucesso = el("sucesso-saque");
  erro.textContent = "";
  try {
    const estado = await apiPost("/api/saque", {
      code: codigoDaMesa(), valor: saquePendente.valor,
      tudo: !!saquePendente.tudo,
      levar_de_volta: !!saquePendente.voltar,
    });
    el("modal-saque").classList.add("oculto");
    pintarEstado(estado);
    sucesso.textContent = estado.mensagem || "Saque concluído.";
    sucesso.classList.remove("oculto");
    el("saque-valor").value = "";
    somCurto(1174);
  } catch (err) {
    el("modal-saque").classList.add("oculto");
    erro.textContent = err.message;
    carregarEstado().catch(() => {});   // mostra o motivo atualizado
  } finally {
    saquePendente = null;
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  try { await carregarEstado(); }
  catch (err) { el("erro-saque").textContent = err.message; }

  el("saque-valor").addEventListener("blur", formatarCampo);
  document.querySelectorAll("[data-saque-atalho]").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (!estadoSaque) return;
      const atalho = btn.dataset.saqueAtalho;
      const valor = atalho === "metade"
        ? Math.floor(estadoSaque.na_mesa / 2) : Number(atalho);
      el("saque-valor").value = fmtBRL(Math.min(valor, estadoSaque.na_mesa)).replace("R$ ", "");
    }));

  el("btn-sacar").addEventListener("click", () => {
    const valor = lerValorBR(el("saque-valor").value);
    if (!Number.isFinite(valor) || valor <= 0) {
      el("erro-saque").textContent =
        "Digite um valor válido, por exemplo 10,00.";
      return;
    }
    if (valor > estadoSaque.na_mesa) {
      el("erro-saque").textContent =
        `Você só tem ${fmtBRL(estadoSaque.na_mesa)} de saldo na mesa.`;
      return;
    }
    el("erro-saque").textContent = "";
    pedirConfirmacao({ valor });
  });
  el("btn-sacar-tudo").addEventListener("click", () =>
    pedirConfirmacao({ tudo: true }));
  el("btn-levar-volta").addEventListener("click", () =>
    pedirConfirmacao({ tudo: true, voltar: true }));
  el("modal-saque-cancelar").addEventListener("click", () => {
    saquePendente = null;
    el("modal-saque").classList.add("oculto");
  });
  el("modal-saque-confirmar").addEventListener("click", confirmarSaque);
});
