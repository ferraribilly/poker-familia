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
  // Máximo 5; começa sempre sem ninguém marcado. Seleção antiga
  // do aparelho é apagada pra não abrir com adversário marcado.
  const MAX_ADVERSARIOS = 5;
  let selecionados = [];
  localStorage.removeItem("poker-adversarios");

  function pintarAdversarios() {
    cards.forEach((c) => {
      const dentro = selecionados.includes(c.dataset.nome);
      c.classList.toggle("selecionado", dentro);
      c.setAttribute("aria-pressed", String(dentro));
    });
    const vagas = document.getElementById("adv-selecionados");
    vagas.replaceChildren();
    for (let i = 0; i < MAX_ADVERSARIOS; i++) {
      const nome = selecionados[i];
      if (!nome) {
        const vaga = document.createElement("span");
        vaga.className = "adv-vaga";
        vaga.setAttribute("aria-hidden", "true");
        vagas.append(vaga);
        continue;
      }
      const card = cards.find((c) => c.dataset.nome === nome);
      const foto = document.createElement("button");
      foto.type = "button";
      foto.className = "adv-foto-selecionada";
      foto.title = nome;
      foto.setAttribute("aria-label", `Remover ${nome}`);
      const img = document.createElement("img");
      img.src = card?.dataset.img || "";
      img.alt = nome;
      foto.append(img);
      foto.addEventListener("click", () => {
        selecionados = selecionados.filter((n) => n !== nome);
        pintarAdversarios();
      });
      vagas.append(foto);
    }
    document.getElementById("adv-dica").textContent = selecionados.length
      ? `${selecionados.length} de ${MAX_ADVERSARIOS} selecionado(s). ` +
        "Toque de novo pra desmarcar."
      : `Toque em até ${MAX_ADVERSARIOS} adversários pra escolher quem entra.`;
    const btnJogar = document.getElementById("btn-jogar-casa");
    btnJogar.disabled = !selecionados.length;
    btnJogar.style.opacity = selecionados.length ? "" : ".55";
    document.getElementById("btn-jogar-casa-texto").textContent =
      selecionados.length
        ? `Jogar contra ${selecionados.length} adversário${selecionados.length > 1 ? "s" : ""}`
        : "Selecione os adversários";
  }
  cards.forEach((c) => c.addEventListener("click", () => {
    const nome = c.dataset.nome;
    if (selecionados.includes(nome)) {
      selecionados = selecionados.filter((n) => n !== nome);
    } else if (selecionados.length < MAX_ADVERSARIOS) {
      selecionados.push(nome);
    } else {
      pintarAdversarios();
      document.getElementById("adv-dica").textContent =
        `Já tem ${MAX_ADVERSARIOS} selecionados. Desmarque um pra colocar ${nome}.`;
      return;
    }
    pintarAdversarios();
  }));
  pintarAdversarios();

  const fecharAdversarios = () => {
    painelAdv.classList.add("oculto");
    painelAdv.hidden = true;
    btnCasa?.setAttribute("aria-expanded", "false");
  };
  fecharAdversarios();
  btnCasa?.addEventListener("click", () => {
    const abrir = painelAdv.classList.contains("oculto");
    painelAdv.classList.toggle("oculto", !abrir);
    painelAdv.hidden = !abrir;
    btnCasa.setAttribute("aria-expanded", String(abrir));
    if (abrir) {
      document.getElementById("painel-convite")?.classList.add("oculto");
      document.getElementById("btn-convidar")?.setAttribute("aria-expanded", "false");
      painelAdv.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
  document.getElementById("btn-jogar-casa")?.addEventListener("click",
    tentar(async () => {
      const dados = await apiPost("/api/jogar",
        { com_casa: true, adversarios: selecionados });
      guardarMesa(dados);
      location.href = "/mesa/" + dados.code;
    }));

  /* ---------- convidar jogador: baralho + link/código ---------- */
  const painelConvite = document.getElementById("painel-convite");
  const btnConvidar = document.getElementById("btn-convidar");
  let convite = null; // {code, player_id, baralho, link}
  const mostrarConvitePronto = () => {
    document.getElementById("convite-escolha-baralho").classList.add("oculto");
    document.getElementById("convite-pronto").classList.remove("oculto");
    document.getElementById("convite-baralho-nome").textContent =
      ({ cardmeister: "CardMeister", webisso: "Webisso" })[convite.baralho] || "Atual";
    let link = location.origin + "/mesa/" + convite.code;
    convite.link = link;
    document.getElementById("convite-codigo-lobby").textContent = convite.code;
    const aplicarConvite = () => {
      document.getElementById("convite-whatsapp").href =
        "https://wa.me/?text=" + encodeURIComponent(
          `Vem jogar Poker comigo! Entra na minha mesa: ${link} ` +
          `(código ${convite.code})`);
    };
    aplicarConvite();
    // Bitly no servidor: troca pelo curto; erro/sem BITLY = normal.
    apiPost("/api/encurtar-link", { url: link }).then((d) => {
      if (d && d.link) { link = d.link; convite.link = link; aplicarConvite(); }
    }).catch(() => {});
  };
  btnConvidar?.addEventListener("click", () => {
    fecharAdversarios();
    const abrir = painelConvite.classList.contains("oculto");
    painelConvite.classList.toggle("oculto", !abrir);
    btnConvidar.setAttribute("aria-expanded", String(abrir));
    if (abrir) painelConvite.scrollIntoView({ behavior: "smooth", block: "nearest" });
  });
  // Escolha ÚNICA do baralho: cria a mesa já com ele, vale pra
  // todos; depois de criada não troca aqui — só mesa nova.
  document.getElementById("convite-criar")?.addEventListener("click",
    tentar(async () => {
      if (!convite) {
        const baralho = document.querySelector(
          'input[name="convite-baralho"]:checked')?.value || "atual";
        convite = await apiPost("/api/criar-sala",
          { com_casa: false, baralho });
        guardarMesa(convite);
      }
      mostrarConvitePronto();
    }));
  document.getElementById("convite-copiar")?.addEventListener("click",
    tentar(async () => {
      if (!convite) return;
      const link = convite.link || location.origin + "/mesa/" + convite.code;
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
  const mostrarVoltarMesa = (mesa) => {
    if (!mesa?.code) return;
    const btn = document.getElementById("btn-voltar-mesa");
    btn.href = "/mesa/" + mesa.code;
    btn.classList.remove("oculto");
    guardarMesa(mesa);
  };
  try {
    mostrarVoltarMesa(JSON.parse(
      localStorage.getItem("poker-mesa") || "null"));
  } catch { /* sem mesa anterior no aparelho */ }
  /* Depois de deploy a mesa volta do Mongo no servidor: mesmo sem
     nada guardado no aparelho, o botão de voltar aparece. */
  api("/api/conta/eu").then((dados) => {
    if (dados.mesa_atual) mostrarVoltarMesa(dados.mesa_atual);
  }).catch(() => {});
});
