/* mesas.js — Mesas numeradas (Mesa 1, 2, 3...) em ordem.
   Aguardando com vaga: botão Entrar naquela mesa.
   Jogando: continua sem parar, sem botão de entrar por aqui e
   sem robô ceder lugar; convite só por código/link com vaga. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const lista = document.getElementById("lista-mesas");
  const erro = document.getElementById("erro-mesas");
  async function carregar() {
    try {
      const { mesas } = await api("/api/mesas");
      lista.innerHTML = mesas.length ? mesas.map((m) => {
        const status = m.jogando ? "Jogando" : "Aguardando";
        const vagas = m.vagas === 1 ? "1 vaga" : `${m.vagas} vagas`;
        const botao = m.estou_nela
          ? `<button type="button" class="btn-mini dourado" data-entrar="${escapar(m.code)}">Voltar à mesa</button>`
          : m.pode_entrar
            ? `<button type="button" class="btn-mini dourado" data-entrar="${escapar(m.code)}">Entrar nesta mesa</button>`
            : `<button type="button" class="btn-mini" disabled>${m.jogando ? "Jogando" : "Lotada"}</button>`;
        return `
        <article class="mesa-card">
          <div><strong class="mesa-nome">${escapar(m.nome)}</strong>
            <span class="selo-fase${m.jogando ? " jogando" : ""}">${status}</span>
            <small>${m.humanos} pessoa(s)${m.robos ? ` + ${m.robos} robôs` : ""} • ${vagas} •
            anfitrião: ${escapar(m.host)} • código ${escapar(m.code)} •
            mão #${m.hand_no} • pote ${fmtBRL(m.pot)}</small></div>
          ${botao}
        </article>`;
      }).join("")
        : `<p class="texto">Nenhuma mesa aberta agora. Toque em Jogar agora no Início e a Mesa 1 é montada para você!</p>`;
    } catch (err) { erro.textContent = err.message; }
  }
  lista.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-entrar]");
    if (!btn) return;
    erro.textContent = "";
    try {
      const dados = await apiPost("/api/entrar", { code: btn.dataset.entrar });
      localStorage.setItem("poker-mesa",
        JSON.stringify({ code: dados.code, player_id: dados.player_id }));
      location.href = "/mesa/" + dados.code;
    } catch (err) { erro.textContent = err.message; carregar(); }
  });
  document.getElementById("btn-atualizar-mesas")?.addEventListener("click", carregar);
  carregar();
  setInterval(carregar, 8000);
});
