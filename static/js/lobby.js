/* lobby.js — Tela inicial: jogar contra robôs, criar sala, entrar com
   código, bônus do dia e voltar à mesa em andamento. */
"use strict";
let comCasa = localStorage.getItem("poker-com-casa") !== "0";
function pintarModo() {
  document.getElementById("modo-casa")?.classList.toggle("ativo", comCasa);
  document.getElementById("modo-jogadores")?.classList.toggle("ativo", !comCasa);
  document.getElementById("modo-casa")?.setAttribute("aria-pressed", String(comCasa));
  document.getElementById("modo-jogadores")?.setAttribute("aria-pressed", String(!comCasa));
}
async function criarSalaEIr() {
  // Entrar para jogar no modo escolhido: com a casa ou só jogadores.
  const dados = await apiPost("/api/jogar", { com_casa: comCasa });
  localStorage.setItem("poker-mesa",
    JSON.stringify({ code: dados.code, player_id: dados.player_id }));
  location.href = "/mesa/" + dados.code;
}
document.addEventListener("DOMContentLoaded", () => {
  pintarNivel("lobby");
  const erro = document.getElementById("erro-lobby");
  const tentar = (fn) => async () => {
    erro.textContent = "";
    try { await fn(); } catch (err) { erro.textContent = err.message; }
  };
  pintarModo();
  document.getElementById("modo-casa")?.addEventListener("click", () => {
    comCasa = true; localStorage.setItem("poker-com-casa", "1"); pintarModo(); });
  document.getElementById("modo-jogadores")?.addEventListener("click", () => {
    comCasa = false; localStorage.setItem("poker-com-casa", "0"); pintarModo(); });
  document.getElementById("btn-solo")?.addEventListener("click", tentar(criarSalaEIr));
  document.getElementById("btn-entrar")?.addEventListener("click", tentar(async () => {
    const code = document.getElementById("codigo").value.trim().toUpperCase();
    if (code.length !== 6) throw new Error("Digite o código de 6 letras/números da sala.");
    const dados = await apiPost("/api/entrar", { code });
    localStorage.setItem("poker-mesa",
      JSON.stringify({ code: dados.code, player_id: dados.player_id }));
    location.href = "/mesa/" + dados.code;
  }));
  document.getElementById("btn-bonus")?.addEventListener("click", tentar(async () => {
    const dados = await apiPost("/api/conta/bonus-dia");
    window.CONTA = dados.conta;
    document.getElementById("saldo-lobby").textContent = fmtBRL(dados.conta.perfil.saldo);
    pintarMeuAvatar();
    toast(dados.mensagem || `Bônus do dia: +${dados.bonus_formatado} na carteira!`);
  }));
  try {
    const mesa = JSON.parse(localStorage.getItem("poker-mesa") || "null");
    if (mesa?.code) {
      const btn = document.getElementById("btn-voltar-mesa");
      btn.href = "/mesa/" + mesa.code;
      btn.classList.remove("oculto");
    }
  } catch { /* sem mesa anterior */ }
});
