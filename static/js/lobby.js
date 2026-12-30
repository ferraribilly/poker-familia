/* lobby.js — Tela inicial: dois botões um debaixo do outro.
   Amarelo: jogar contra a casa selecionando os adversários
   (quantidade + quem entra). Azul: convidar jogador, monta mesa
   só de jogadores e compartilha link/código. */
"use strict";

document.addEventListener("DOMContentLoaded", () => {
  pintarNivel("lobby");
  const erro = document.getElementById("erro-lobby");
  const tentar = (fn) => async () => {
    erro.textContent = "";
    try { await fn(); } catch (err) { erro.textContent = err.message; }
  };
  const guardarMesa = (dados) => localStorage.setItem("poker-mesa",
    JSON.stringify({ code: dados.code, player_id: dados.player_id }));

  /* ---------- contra a casa: selecionar adversários ---------- */
  const painelAdv = document.getElementById("painel-adversarios");
  const btnCasa = document.getElementById("btn-contra-casa");
  const cards = [...document.querySelectorAll(".adv-card")];
  let quantidade = 5;
  // seleção guardada do aparelho; sem nada, os 5 primeiros
  let selecionados = [];
  try {
    const salvo = JSON.parse(localStorage.getItem("poker-adversarios") || "null");
    if (Array.isArray(salvo)) {
      selecionados = salvo.filter((n) => cards.some((c) => c.dataset.nome === n));
      if (selecionados.length) quantidade = Math.min(5, selecionados.length);
    }
  } catch { /* seleção nova */ }
  if (!selecionados.length) {
    selecionados = cards.slice(0, quantidade).map((c) => c.dataset.nome);
  }

  function pintarAdversarios() {
    document.querySelectorAll(".adv-qtd").forEach((b) => {
      const ativo = Number(b.dataset.qtd) === quantidade;
      b.classList.toggle("ativo", ativo);
      b.setAttribute("aria-pressed", String(ativo));
    });
    cards.forEach((c) => {
      const dentro = selecionados.includes(c.dataset.nome);
      c.classList.toggle("selecionado", dentro);
      c.setAttribute("aria-pressed", String(dentro));
    });
    document.getElementById("adv-dica").textContent =
      `${selecionados.length} de ${quantidade} adversário(s) na mesa. ` +
      "Toque para trocar quem entra.";
    document.getElementById("btn-jogar-casa-texto").textContent =
      `Jogar contra ${quantidade} adversário${quantidade > 1 ? "s" : ""}`;
    localStorage.setItem("poker-adversarios", JSON.stringify(selecionados));
  }
  document.querySelectorAll(".adv-qtd").forEach((b) =>
    b.addEventListener("click", () => {
      quantidade = Number(b.dataset.qtd);
      // ajusta a seleção pro tamanho novo mantendo quem já estava
      selecionados = selecionados.slice(0, quantidade);
      for (const c of cards) {
        if (selecionados.length >= quantidade) break;
        if (!selecionados.includes(c.dataset.nome)) {
          selecionados.push(c.dataset.nome);
        }
      }
      pintarAdversarios();
    }));
  cards.forEach((c) => c.addEventListener("click", () => {
    const nome = c.dataset.nome;
    if (selecionados.includes(nome)) {
      if (selecionados.length <= 1) return; // pelo menos 1 adversário
      selecionados = selecionados.filter((n) => n !== nome);
      quantidade = selecionados.length;
    } else if (selecionados.length < quantidade) {
      selecionados.push(nome);
    } else {
      // mesa cheia: troca o último selecionado por quem tocou
      selecionados = [...selecionados.slice(0, -1), nome];
    }
    pintarAdversarios();
  }));
  pintarAdversarios();

  btnCasa?.addEventListener("click", () => {
    const abrir = painelAdv.classList.contains("oculto");
    painelAdv.classList.toggle("oculto", !abrir);
    btnCasa.setAttribute("aria-expanded", String(abrir));
    if (abrir) painelAdv.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  document.getElementById("btn-jogar-casa")?.addEventListener("click",
    tentar(async () => {
      const dados = await apiPost("/api/jogar",
        { com_casa: true, adversarios: selecionados });
      guardarMesa(dados);
      location.href = "/mesa/" + dados.code;
    }));

  /* ---------- convidar jogador: link/código ---------- */
  const painelConvite = document.getElementById("painel-convite");
  const btnConvidar = document.getElementById("btn-convidar");
  let convite = null; // {code, player_id}
  btnConvidar?.addEventListener("click", tentar(async () => {
    if (!convite) {
      convite = await apiPost("/api/criar-sala", { com_casa: false });
      guardarMesa(convite);
    }
    const link = location.origin + "/mesa/" + convite.code;
    document.getElementById("convite-codigo-lobby").textContent = convite.code;
    document.getElementById("convite-whatsapp").href =
      "https://wa.me/?text=" + encodeURIComponent(
        `Vem jogar Poker comigo! Entra na minha mesa: ${link} ` +
        `(código ${convite.code})`);
    painelConvite.classList.remove("oculto");
    btnConvidar.setAttribute("aria-expanded", "true");
    painelConvite.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }));
  document.getElementById("convite-copiar")?.addEventListener("click",
    tentar(async () => {
      if (!convite) return;
      const link = location.origin + "/mesa/" + convite.code;
      try { await navigator.clipboard.writeText(link); }
      catch { prompt("Copie o link da mesa:", link); return; }
      toast("Link copiado! Mande pra quem você quer convidar.");
    }));
  document.getElementById("convite-entrar")?.addEventListener("click", () => {
    if (convite) location.href = "/mesa/" + convite.code;
  });

  /* ---------- entrar com código / bônus / voltar ---------- */
  document.getElementById("btn-entrar")?.addEventListener("click", tentar(async () => {
    const code = document.getElementById("codigo").value.trim().toUpperCase();
    if (code.length !== 6) throw new Error("Digite o código de 6 letras/números da sala.");
    const dados = await apiPost("/api/entrar", { code });
    guardarMesa(dados);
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
