/* lobby.js — Tela inicial: jogar contra robôs, criar sala, entrar com
   código, bônus do dia e voltar à mesa em andamento. */
"use strict";
async function criarSalaEIr() {
  // Entrar para jogar: mesa aguardando com vaga ou próxima numerada.
  const dados = await apiPost("/api/jogar");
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
