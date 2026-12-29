/* ============================================================
   saque.js — Saque Pix dentro da Carteira.
   Sacou, saiu: o valor baixa do saldo total de verdade.
   Chave Pix cadastrada só mascarada e editável (trocar = digitar
   a nova inteira). Confirmação simulada, sem transferência real.
   ============================================================ */
"use strict";

let estadoSaque = null;
let saquePendente = null;    // {valor, tudo, chave_pix} aguardando confirmar
let chaveEditada = false;

const el = (id) => document.getElementById(id);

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
  pintarDepois();
}
function pintarDepois() {
  if (!estadoSaque) return;
  const valor = lerValorBR(el("saque-valor").value);
  const depois = Number.isFinite(valor) && valor > 0
    ? Math.max(0, estadoSaque.total - valor) : estadoSaque.total;
  el("saque-depois").textContent = fmtBRL(depois);
}
function mascararChaveLocal(chave) {
  const texto = String(chave || "").trim();
  if (!texto || texto.includes("*")) return texto;
  if (texto.includes("@")) {
    const [local, dominio] = texto.split("@");
    return `${(local || "").slice(0, 1)}***@${dominio || ""}`;
  }
  const digitos = texto.replace(/\D/g, "");
  if (digitos.length >= 4) return `***${digitos.slice(-4)}`;
  return `***${texto.slice(-4)}`;
}

function pintarHistorico(historico) {
  const lista = el("saque-historico");
  if (!historico || !historico.length) {
    lista.innerHTML = `<li class="texto">Nenhum saque ainda. ` +
      `Quando você sacar via Pix, aparece aqui com data e hora.</li>`;
    return;
  }
  lista.innerHTML = historico.map((item) => {
    const pix = item.tipo === "saque_pix";
    return `<li>
      <span class="saque-hist-icone">${icone("saque")}</span>
      <span class="saque-hist-texto">
        <strong>${pix ? "Saque via Pix (simulado)" : "Saque"}:
        -${fmtBRL(item.valor)}</strong>
        <small>${fmtDataHoraBR(item.quando)}${item.sala ? " • Sala " + escapar(item.sala) : ""}
        ${item.chave_pix_mascarada ? " • Chave " + escapar(item.chave_pix_mascarada) : ""}
        ${pix ? " • Saldo depois: " + fmtBRL(item.saldo_depois) : ""}</small>
      </span></li>`;
  }).join("");
}

function pintarEstado(estado) {
  estadoSaque = estado;
  el("saque-total").textContent = fmtBRL(estado.total);
  el("saque-disponivel").textContent = fmtBRL(estado.disponivel_saque);
  el("saque-sala").textContent = estado.sala
    ? "saldo que pode sair • sala " + estado.sala : "saldo que pode sair";
  const motivo = el("saque-motivo");
  motivo.textContent = estado.motivo || "";
  motivo.classList.toggle("oculto", !estado.motivo);
  el("btn-sacar").disabled = !estado.pode_sacar;
  el("btn-sacar-tudo").disabled = !estado.pode_sacar;
  el("saque-valor").disabled = !estado.pode_sacar;
  el("saque-chave-pix").disabled = !estado.pode_sacar;
  const salva = estado.chave_pix?.chave_pix_mascarada || "";
  if (salva && !chaveEditada) el("saque-chave-pix").value = salva;
  const voltar = el("saque-voltar-mesa");
  if (estado.sala) {
    voltar.href = "/mesa/" + estado.sala;
    voltar.classList.remove("oculto");
  } else {
    voltar.classList.add("oculto");
  }
  pintarHistorico(estado.historico);
  pintarDepois();
  if (estado.conta) {
    window.CONTA = estado.conta;
    pintarMeuAvatar();
  }
  if (estado.carteira) {
    atualizarCarteiraTopo(estado.carteira.saldo_carteira_centavos);
    if (typeof pintarCarteira === "function") pintarCarteira(estado.carteira);
  }
  if (typeof atualizarPainelCompra === "function") atualizarPainelCompra();
}

function codigoDaMesa() {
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

function pedirConfirmacao(pedido) {
  const chave = el("saque-chave-pix").value.trim();
  if (!chave) {
    el("erro-saque").textContent =
      "Cadastre sua chave Pix para receber o saque.";
    el("saque-chave-pix").focus();
    return;
  }
  saquePendente = { ...pedido, chave_pix: chave };
  const valor = pedido.tudo ? estadoSaque.disponivel_saque : pedido.valor;
  el("modal-saque-titulo").textContent = "Confirmar saque Pix";
  el("modal-saque-texto").textContent =
    `Você vai sacar ${fmtBRL(valor)} para a chave ` +
    `${mascararChaveLocal(chave)}. Sacou, saiu: seu saldo vai de ` +
    `${fmtBRL(estadoSaque.total)} para ${fmtBRL(estadoSaque.total - valor)}. ` +
    `Confirmação simulada, sem transferência real.`;
  el("modal-saque-confirmar").textContent = "Confirmar saque";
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
      chave_pix: saquePendente.chave_pix,
    });
    el("modal-saque").classList.add("oculto");
    chaveEditada = false;
    pintarEstado(estado);
    sucesso.textContent = estado.mensagem || "Saque Pix confirmado.";
    sucesso.classList.remove("oculto");
    el("saque-valor").value = "";
    pintarDepois();
    somCurto(1174);
  } catch (err) {
    el("modal-saque").classList.add("oculto");
    erro.textContent = err.message;
    carregarEstado().catch(() => {});
  } finally {
    saquePendente = null;
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  try { await carregarEstado(); }
  catch (err) { el("erro-saque").textContent = err.message; }

  el("saque-valor").addEventListener("blur", formatarCampo);
  el("saque-valor").addEventListener("input", pintarDepois);
  el("saque-chave-pix").addEventListener("input", () => { chaveEditada = true; });
  el("saque-chave-pix").addEventListener("focus", (e) => {
    if (e.target.value.includes("*")) e.target.select();
  });
  document.querySelectorAll("[data-saque-atalho]").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (!estadoSaque) return;
      const atalho = btn.dataset.saqueAtalho;
      const valor = atalho === "metade"
        ? Math.floor(estadoSaque.disponivel_saque / 2) : Number(atalho);
      el("saque-valor").value =
        fmtBRL(Math.min(valor, estadoSaque.disponivel_saque)).replace("R$ ", "");
      pintarDepois();
    }));

  el("btn-sacar").addEventListener("click", () => {
    const valor = lerValorBR(el("saque-valor").value);
    if (!Number.isFinite(valor) || valor <= 0) {
      el("erro-saque").textContent =
        "Digite um valor válido, por exemplo 10,00.";
      return;
    }
    if (valor > estadoSaque.disponivel_saque) {
      el("erro-saque").textContent =
        `Você só tem ${fmtBRL(estadoSaque.disponivel_saque)} de saldo para sacar.`;
      return;
    }
    el("erro-saque").textContent = "";
    pedirConfirmacao({ valor });
  });
  el("btn-sacar-tudo").addEventListener("click", () =>
    pedirConfirmacao({ tudo: true }));
  el("modal-saque-cancelar").addEventListener("click", () => {
    saquePendente = null;
    el("modal-saque").classList.add("oculto");
  });
  el("modal-saque-confirmar").addEventListener("click", confirmarSaque);
});
