/* ============================================================
   mesa.js — Tela do jogo em tempo real.
   - Entra na sala pelo código da URL (link compartilhável).
   - Pergunta o estado ao servidor a cada ~1,5s (polling): cartas,
     pote, vez de cada um, chat e histórico chegam sincronizados.
   - Destaque visual SUA VEZ piscando quando é a minha vez
     (sem voz falada, como o William pediu).
   - Rolagem automática só na mudança de vez: começou a minha,
     desce para o card de jogar; joguei, volta para a mesa. Nas
     atualizações seguintes a tela não rola sozinha.
   - Foto/avatar de cada jogador aparece no assento.
   ============================================================ */
"use strict";

const codigo = document.getElementById("mesa-wrap").dataset.codigo;
let meuId = null;
let estadoAtual = null;
let eraMinhaVez = false;
let rolagemDaVezPendente = false;
let chatAberto = false;
let totalChatConhecido = null;
let audiosConhecidos = null; // ids já vistos: push só de áudio NOVO
let audioParaTocar = null; // veio do toque na notificação
let minhasCartasAmpliadas = false;
let cartasAdversarioAmpliadasId = null; // id do adversário ampliado
let vencedorOverlayChave = null; // mão já celebrada (uma vez por mão)
let vencedorOverlayTimer = null;
let vencedorOverlayFechadoChave = null; // perdeu só depois do vencedor
let atualizandoEstado = false;
let mesaFechada = false;       // sala acabou: para de consultar na hora
let timerEstado = null;        // polling adaptativo (ver agendarAtualizacao)
let linkMesaCurto = null;      // Bitly (servidor); null = link normal
let linkMesaPedido = false;
function linkMesa() {
  const normal = location.origin + "/mesa/" + codigo;
  if (!linkMesaPedido) {
    linkMesaPedido = true;
    apiPost("/api/encurtar-link", { url: normal }).then((d) => {
      if (d && d.link && d.link !== normal) {
        linkMesaCurto = d.link;
        const zap = document.getElementById("btn-convite-whatsapp");
        if (zap) zap.href = "https://wa.me/?text=" + encodeURIComponent(
          `Bora jogar Poker comigo! Entra na minha mesa pelo link: ${linkMesaCurto} (código da mesa: ${codigo})`);
      }
    }).catch(() => {});
  }
  return linkMesaCurto || normal;
}
const htmlDesenhado = new Map();

/* Posições dos 6 assentos ao redor da mesa oval DEITADA (x%, y%):
   eu embaixo no centro (maior), um de cada lado, dois nos cantos
   de cima e um no topo. Medido em 390px para nenhum assento
   sobrepor outro, o centro nem as cartas comunitárias. */
const POSICOES = [
  [50, 82], [13, 62], [23, 22], [50, 15], [77, 22], [87, 62],
];
const NAIPES = { s: "♠", h: "♥", d: "♦", c: "♣" };
const FASES = { aguardando: "aguardando", preflop: "pré-flop", flop: "flop",
                turn: "turn", river: "river", showdown: "showdown" };

/* Hora curta (HH:MM:SS) para o terminal e o chat. */
function horaDe(epoch) {
  if (!epoch) return "--:--:--";
  return new Date(epoch * 1000).toLocaleTimeString("pt-BR", { hour12: false });
}

/* Saldo em R$ (centavos por dentro, reais na tela). */
function fmtCurto(n) { return fmtBRL(n); }
/* Campo de aposta digitado em reais (ex.: 2,50) -> centavos. */
function raiseCentavos() {
  const v = parseFloat(String(
    document.getElementById("raise-valor")?.value || "0")
    .replace(",", "."));
  return Number.isFinite(v) ? Math.round(v * 100) : 0;
}

/* Só redesenha um pedaço da tela quando o conteúdo realmente muda.
   Isso evita piscada, reinício de animação e pulo de rolagem a cada
   atualização de 1,5s do tempo real. */
function definirHtmlSeMudou(elemento, html) {
  if (!elemento || htmlDesenhado.get(elemento.id) === html) return false;
  htmlDesenhado.set(elemento.id, html);
  elemento.innerHTML = html;
  return true;
}

/* Redesenha chat/histórico sem arrancar a pessoa de onde ela estava
   lendo: se já estava no fim, acompanha a novidade; se estava lendo
   para cima, mantém a posição. */
function definirHtmlComRolagem(elemento, html) {
  if (!elemento || htmlDesenhado.get(elemento.id) === html) return;
  const estavaNoFim = elemento.scrollHeight - elemento.scrollTop
    - elemento.clientHeight < 56;
  const posicao = elemento.scrollTop;
  definirHtmlSeMudou(elemento, html);
  elemento.scrollTop = estavaNoFim ? elemento.scrollHeight : posicao;
}

function comportamentoDaRolagem() {
  const semAnimacao = document.body.classList.contains("sem-animacao")
    || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return semAnimacao ? "auto" : "smooth";
}

/* Rola a página uma única vez, já descontando o menu fixo do rodapé
   do celular para ele nunca cobrir os botões de ação. */
function rolarPaginaPara(destino) {
  const maximo = Math.max(0,
    document.documentElement.scrollHeight - window.innerHeight);
  window.scrollTo({
    top: Math.max(0, Math.min(destino, maximo)),
    behavior: comportamentoDaRolagem(),
  });
}

/* Quando começa a minha vez: se os botões já estão visíveis na
   tela (mesa deitada no celular cabe tudo sem rolar), não rola
   nada. Só desce quando algum botão ficou abaixo do rodapé. */
function rolarParaCardDeJogar() {
  if (document.hidden) { rolagemDaVezPendente = true; return; }
  rolagemDaVezPendente = false;
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const controles = document.getElementById("controles");
    if (!controles || controles.classList.contains("oculto")) return;
    const menuCelular = document.querySelector(".menu-celular");
    /* Notebook: mesa em cima e apostar embaixo já cabem — o
       rodapé do celular não pode empurrar a rolagem e cortar
       o topo da mesa (31/12/2026). */
    const alturaRodape = window.innerWidth > 1024 ? 0
      : menuCelular
        && getComputedStyle(menuCelular).display !== "none"
        ? menuCelular.offsetHeight : 0;
    const caixa = controles.getBoundingClientRect();
    if (window.innerWidth > 1024) {
      /* Notebook: mesa em cima, apostar embaixo, sem rolar.
         Se o clique em Iniciar rolou a página, volta pro topo. */
      const mesa = document.getElementById("mesa");
      if (mesa && window.scrollY > 0
          && mesa.getBoundingClientRect().top + window.scrollY >= 0
          && caixa.bottom + window.scrollY <= window.innerHeight) {
        rolarPaginaPara(0);
      }
      return;
    }
    if (caixa.top >= 0
        && caixa.bottom <= window.innerHeight - alturaRodape) return;
    const fimDosControles = caixa.bottom + window.scrollY;
    const destino = fimDosControles
      - (window.innerHeight - alturaRodape - 12);
    rolarPaginaPara(destino);
  }));
}

/* Depois que eu jogo e a vez passa: volta para a mesa só se ela
   não estiver visível; na mesa deitada ela já está na tela. */
function rolarParaMesa() {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const mesa = document.getElementById("mesa");
    if (!mesa) return;
    const caixa = mesa.getBoundingClientRect();
    if (caixa.top >= 0 && caixa.bottom <= window.innerHeight) return;
    rolarPaginaPara(caixa.top + window.scrollY - 10);
  }));
}

/* Carta bonita estilo profissional: valor+ naipe nos cantos e naipe
   grande no meio. Nas cartinhas dos outros o CSS esconde os cantos. */
let baralhoAtual = "atual"; // baralho da mesa (convite) ou padrão do admin
const WEBISSO_VALORES = { A: "ace", K: "king", Q: "queen", J: "jack", T: "10" };
const WEBISSO_NAIPES = { s: "spades", h: "hearts", d: "diamonds", c: "clubs" };
function cartaHtml(carta) {
  if (baralhoAtual === "webisso" && carta !== "back") {
    const nome = (WEBISSO_VALORES[carta[0]] || carta[0]) + "_of_"
      + (WEBISSO_NAIPES[carta[1]] || "spades");
    const valor = (carta[0] === "T" ? "10" : carta[0]) + " de "
      + (NAIPES[carta[1]] || "");
    return `<div class="carta carta-webisso" aria-label="Carta ${valor}"><img src="/static/cartas-webisso/${nome}.svg" alt="" loading="eager"></div>`;
  }
  if (baralhoAtual === "cardmeister") {
    const cid = carta === "back" ? "00" : carta;
    const valor = carta === "back" ? "virada"
      : (carta[0] === "T" ? "10" : carta[0]) + " de " + (NAIPES[carta[1]] || "");
    return `<div class="carta carta-cm" aria-label="Carta ${valor}"><playing-card cid="${cid}"></playing-card></div>`;
  }
  if (carta === "back") {
    return `<div class="carta verso" aria-label="Carta virada"><span class="verso-arte">♠</span></div>`;
  }
  const valor = carta[0] === "T" ? "10" : carta[0];
  const naipe = NAIPES[carta[1]] || "";
  const vermelha = carta[1] === "h" || carta[1] === "d";
  return `<div class="carta ${vermelha ? "vermelha" : ""}" aria-label="${valor} de ${naipe}">
    <span class="canto">${valor}<i>${naipe}</i></span>
    <span class="naipe">${naipe}</span>
    <span class="canto baixo">${valor}<i>${naipe}</i></span></div>`;
}

/* Painel "Meu saldo" + saldo do topo vivo.
   O topo mostra o saldo DISPONÍVEL (sem o apostado no pote):
   apostou, desce na hora; ganhou, sobe; perdeu, fica
   menor. O painel mantém o total com apostado separado.
   A variação mostra quanto a pilha mexeu desde a última atualização
   e, no fim da mão, o resultado líquido (+/-) fica em destaque. */
let pilhaAnterior = null;
let denominacoesAnteriores = "";
/* Saldo na mesa quebrado em valores de R$ para leitura rápida. */
const DENOMINACOES = [
  { valor: 5000, rotulo: "R$ 50", cor: "#7d3c98", borda: "#ffffff", texto: "#ffffff" },
  { valor: 1000, rotulo: "R$ 10", cor: "#171717", borda: "#f2c14e", texto: "#ffffff" },
  { valor: 500, rotulo: "R$ 5", cor: "#178a4c", borda: "#ffffff", texto: "#ffffff" },
  { valor: 200, rotulo: "R$ 2", cor: "#1d6fd1", borda: "#ffffff", texto: "#ffffff" },
  { valor: 100, rotulo: "R$ 1", cor: "#c0392b", borda: "#ffffff", texto: "#ffffff" },
  { valor: 50, rotulo: "R$ 0,50", cor: "#f8fafc", borda: "#c0392b", texto: "#1e293b" },
];
/* Cartas viradas do adversário ampliadas: camada no centro da
   tela (igual ao vídeo ampliado), toque em qualquer lugar volta. */
function fecharCartasAdversario() {
  document.getElementById("cartas-adversario-ampliadas")?.remove();
}
function abrirCartasAdversario(mini, nome) {
  fecharCartasAdversario();
  const camada = document.createElement("div");
  camada.id = "cartas-adversario-ampliadas";
  camada.setAttribute("role", "button");
  camada.setAttribute("aria-label",
    "Cartas de " + nome + " ampliadas, toque para voltar");
  camada.innerHTML = `<div class="cartas-ampliadas-caixa">${mini.innerHTML}</div>`
    + `<span>${escapar(nome)}</span><small>Toque para voltar</small>`;
  camada.addEventListener("click", () => {
    cartasAdversarioAmpliadasId = null;
    fecharCartasAdversario();
    document.querySelectorAll(".mini-cartas.viradas")
      .forEach((el) => el.setAttribute("aria-pressed", "false"));
  });
  document.body.appendChild(camada);
}

/* Vencedor do showdown (30/12/2026): overlay 🏆 com foto do
   jogador e valor ganho, igual ao ampliado das cartas; após
   10 segundos volta normal sozinho, toque fecha antes.
   Uma vez por mão — polling do showdown não repete. */
function fecharVencedorOverlay() {
  clearTimeout(vencedorOverlayTimer);
  if (vencedorOverlayChave) vencedorOverlayFechadoChave = vencedorOverlayChave;
  vencedorOverlayTimer = null;
  const tinhaOverlay = document.getElementById("vencedor-overlay");
  tinhaOverlay?.remove();
  // Convidado precisa responder continuar/sair: leva a tela até
  // o card, sem ele ter que procurar os botões embaixo.
  // Ordem: primeiro o vencedor, só depois o card "perdeu"
  if (tinhaOverlay && estadoAtual) desenharMinhasFichas(estadoAtual);
  const card = document.getElementById("card-continuar");
  if (tinhaOverlay && card && !card.classList.contains("oculto")) {
    card.scrollIntoView({ behavior: comportamentoDaRolagem(),
                          block: "center" });
  }
}
/* Compartilhar a vitória (30/12/2026): botãozinho no overlay
   quando EU ganho gera a imagem (print) com foto, valor e mão
   e abre o compartilhar do celular (WhatsApp etc.); sem Web
   Share, baixa a imagem. */
function fotoVencedorSrc(p) {
  if (p.foto) return p.foto;
  const av = (window.AVATARES || []).find((a) => a.id === p.avatar)
    || (window.AVATARES || [])[0];
  return av ? av.img : null;
}
function desenharCartaCanvas(ctx, carta, x, y, w, h) {
  const valor = carta[0] === "T" ? "10" : carta[0];
  const naipe = NAIPES[carta[1]] || "";
  const vermelha = carta[1] === "h" || carta[1] === "d";
  ctx.save();
  ctx.fillStyle = "#ffffff";
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, w * 0.12);
  ctx.fill();
  ctx.fillStyle = vermelha ? "#c0392b" : "#111827";
  ctx.textAlign = "center";
  ctx.font = `900 ${w * 0.34}px system-ui, sans-serif`;
  ctx.fillText(valor, x + w / 2, y + h * 0.42);
  ctx.font = `${w * 0.42}px system-ui, sans-serif`;
  ctx.fillText(naipe, x + w / 2, y + h * 0.82);
  ctx.restore();
}
async function gerarImagemVitoria(p, estado) {
  const W = 1080, H = 1580;
  const canvas = document.createElement("canvas");
  canvas.width = W; canvas.height = H;
  const ctx = canvas.getContext("2d");
  const fundo = ctx.createLinearGradient(0, 0, 0, H);
  fundo.addColorStop(0, "#0b1530");
  fundo.addColorStop(1, "#06281a");
  ctx.fillStyle = fundo;
  ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = "#f2c14e";
  ctx.lineWidth = 10;
  ctx.beginPath();
  ctx.roundRect(28, 28, W - 56, H - 56, 48);
  ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "190px system-ui, sans-serif";
  ctx.fillText("🏆", W / 2, 250);
  // Foto/avatar em círculo com aro dourado (falha = iniciais)
  const cx = W / 2, cy = 520, raio = 185;
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, raio, 0, Math.PI * 2);
  ctx.clip();
  ctx.fillStyle = "#0b1530";
  ctx.fillRect(cx - raio, cy - raio, raio * 2, raio * 2);
  const src = fotoVencedorSrc(p);
  let desenhouFoto = false;
  if (src) {
    try {
      const img = new Image();
      if (!src.startsWith("data:")) img.crossOrigin = "anonymous";
      await new Promise((ok, erro) => {
        img.onload = ok; img.onerror = erro; img.src = src;
      });
      const escala = Math.max((raio * 2) / img.width, (raio * 2) / img.height);
      const iw = img.width * escala, ih = img.height * escala;
      ctx.drawImage(img, cx - iw / 2, cy - ih / 2, iw, ih);
      desenhouFoto = true;
    } catch (e) { /* sem foto: iniciais abaixo */ }
  }
  if (!desenhouFoto) {
    ctx.fillStyle = "#f2c14e";
    ctx.font = "900 150px system-ui, sans-serif";
    ctx.fillText((p.name || "?").trim().slice(0, 1).toUpperCase(), cx, cy + 55);
  }
  ctx.restore();
  ctx.strokeStyle = "#f2c14e";
  ctx.lineWidth = 12;
  ctx.beginPath();
  ctx.arc(cx, cy, raio, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = "#ffffff";
  ctx.font = "900 72px system-ui, sans-serif";
  ctx.fillText(p.name || "", W / 2, 810, W - 140);
  ctx.fillStyle = "#f2c14e";
  ctx.font = "900 104px system-ui, sans-serif";
  ctx.fillText("+" + fmtBRL(p.won), W / 2, 935);
  if (p.hand_name) {
    ctx.fillStyle = "#ffffffd9";
    ctx.font = "800 54px system-ui, sans-serif";
    ctx.fillText(p.hand_name, W / 2, 1015, W - 140);
  }
  const minhas = (p.cards || []).filter((c) => c !== "back");
  const comunitarias = (estado.community || []).filter((c) => c !== "back");
  if (minhas.length) {
    const w = 150, h = 210, gap = 24;
    const total = minhas.length * w + (minhas.length - 1) * gap;
    minhas.forEach((c, i) =>
      desenharCartaCanvas(ctx, c, (W - total) / 2 + i * (w + gap), 1060, w, h));
  }
  if (comunitarias.length) {
    const w = 86, h = 120, gap = 14;
    const total = comunitarias.length * w + (comunitarias.length - 1) * gap;
    comunitarias.forEach((c, i) =>
      desenharCartaCanvas(ctx, c, (W - total) / 2 + i * (w + gap), 1300, w, h));
  }
  ctx.fillStyle = "#ffffffb3";
  ctx.font = "700 40px system-ui, sans-serif";
  ctx.fillText("Poker", W / 2, H - 62);
  return new Promise((ok) => canvas.toBlob(ok, "image/png"));
}
async function compartilharVitoria(p, estado, botao) {
  clearTimeout(vencedorOverlayTimer); // não fecha no meio do compartilhar
  botao.disabled = true;
  botao.textContent = "Gerando imagem…";
  try {
    const blob = await gerarImagemVitoria(p, estado);
    const arquivo = new File([blob], "vitoria-poker.png", { type: "image/png" });
    const texto = `🏆 Ganhei ${fmtBRL(p.won)} no Poker`
      + (p.hand_name ? ` com ${p.hand_name}` : "") + "!";
    if (navigator.canShare && navigator.canShare({ files: [arquivo] })) {
      await navigator.share({ files: [arquivo], text: texto, title: "Vitória no Poker" });
    } else {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "vitoria-poker.png";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      if (typeof toast === "function") toast("Imagem da vitória baixada 🏆");
    }
  } catch (e) {
    if (e && e.name !== "AbortError" && typeof toast === "function") {
      toast("Não consegui gerar a imagem agora.");
    }
  } finally {
    botao.disabled = false;
    botao.textContent = "📤 Compartilhar";
    vencedorOverlayTimer = setTimeout(fecharVencedorOverlay, 10000);
  }
}
function mostrarVencedorOverlay(estado) {
  if (estado.street !== "showdown") { fecharVencedorOverlay(); return; }
  const vencedores = estado.players.filter((p) => p.won > 0);
  if (!vencedores.length) return;
  const chave = `${codigo}-${estado.hand_no}-`
    + vencedores.map((p) => `${p.id}:${p.won}`).join(",");
  if (chave === vencedorOverlayChave) return;
  vencedorOverlayChave = chave;
  fecharVencedorOverlay();
  /* Resultado explicado (31/12/2026): um vencedor claro, empate
     dividido ou pote principal + lateral de all-in — nunca dois
     troféus iguais sem dizer por quê. As cartas da mesa ficam
     VISÍVEIS dentro do overlay (flop/turn/river), não somem
     atrás da tela escura. */
  const detalhe = estado.resultado_detalhe || {};
  /* Card do MEU resultado (31/12/2026): cada tela mostra o
     resultado de quem está olhando — vencedor vê "Você ganhou"
     com troféu, perdedor vê "Você perdeu" SEM troféu, nunca o
     mesmo card de vencedor pros dois (era o bug: o perdedor via
     o card do vencedor e depois o de perdeu, parecia que tinha
     ganhado e perdido). Espectador/quem não participou vê o
     resultado neutro da mesa. */
  const eu = estado.players.find((p) => p.mine);
  const participei = !!eu && ((eu.investido_mao || 0) > 0 || (eu.won || 0) > 0);
  const meuResultado = participei
    ? (eu.resultado_mao ?? ((eu.won || 0) - (eu.investido_mao || 0))) : 0;
  const ganhei = participei && meuResultado > 0;
  const perdi = participei && meuResultado < 0;
  const empatei = participei && meuResultado === 0 && (eu.won || 0) > 0;
  const titulo = ganhei ? "🏆 Você ganhou!"
    : perdi ? (eu.chips > 0 ? "Você perdeu esta mão" : "Você perdeu tudo")
    : empatei ? "🤝 Empate — pote dividido"
    : (detalhe.titulo
      || (vencedores.length === 1 ? "Vencedor da mão" : "Resultado da mão"));
  const meuResumo = ganhei
    ? `Você ganhou ${fmtBRL(meuResultado)} nesta mão`
      + ` (investiu ${fmtBRL(eu.investido_mao || 0)}, `
      + `levou ${fmtBRL(eu.won || 0)}).`
    : perdi
      ? `Você perdeu ${fmtBRL(Math.abs(meuResultado))} nesta mão`
        + ` (investiu ${fmtBRL(eu.investido_mao || 0)}`
        + ((eu.won || 0) > 0 ? `, levou ${fmtBRL(eu.won)}` : "")
        + `). Seu saldo na mesa agora é ${fmtBRL(eu.chips)}.`
      : empatei
        ? `Você investiu ${fmtBRL(eu.investido_mao || 0)} e levou `
          + `${fmtBRL(eu.won || 0)}: ninguém ganhou nem perdeu.`
        : "";
  const explicacao = detalhe.explicacao || "";
  const potes = Array.isArray(detalhe.potes) ? detalhe.potes : [];
  const rotuloDoJogador = (p) => {
    const meus = potes.filter((pote) =>
      (pote.vencedores || []).some((v) => v.id === p.id));
    if (!meus.length) return "";
    return meus.map((pote) => {
      const meu = pote.vencedores.find((v) => v.id === p.id);
      return `${pote.rotulo}: +${fmtBRL(meu.amount)}`;
    }).join(" · ");
  };
  const comunitarias = (estado.community || []).filter((c) => c !== "back");
  const camada = document.createElement("div");
  camada.id = "vencedor-overlay";
  camada.setAttribute("role", "button");
  camada.setAttribute("aria-label",
    titulo + ". " + explicacao + " Toque para voltar");
  camada.className = perdi ? "resultado-perdeu"
    : ganhei ? "resultado-ganhou" : empatei ? "resultado-empate" : "";
  camada.innerHTML = `<div class="vencedor-painel">`
    + (perdi
      ? `<div class="vencedor-trofeu" aria-hidden="true">😞</div>`
      : empatei
        ? `<div class="vencedor-trofeu" aria-hidden="true">🤝</div>`
        : `<div class="vencedor-trofeu" aria-hidden="true">🏆</div>`)
    + `<h2 class="vencedor-titulo">${escapar(titulo)}</h2>`
    + (meuResumo
      ? `<p class="vencedor-meu-resultado">${escapar(meuResumo)}</p>` : "")
    + (perdi
      ? `<span class="vencedor-mesa-rotulo">Quem levou o pote</span>` : "")
    + (comunitarias.length
      ? `<div class="vencedor-mesa-cartas">`
        + `<span class="vencedor-mesa-rotulo">Cartas da mesa</span>`
        + `<div class="vencedor-comunitarias">`
        + comunitarias.map(cartaHtml).join("")
        + `</div></div>`
      : "")
    + `<div class="vencedor-lista${vencedores.length > 1 ? " varios" : ""}">`
    + vencedores.map((p) => `<div class="vencedor-card">
        <div class="vencedor-foto">${avatarHtml({ nome: p.name, avatar: p.avatar, foto: p.foto })}</div>
        <span class="vencedor-nome">${escapar(p.name)}</span>
        <strong class="vencedor-valor">+${fmtBRL(p.won)}</strong>
        ${(p.cards || []).some((c) => c !== "back")
          ? `<span class="vencedor-cartas" aria-label="Cartas de ${escapar(p.name)}">`
            + p.cards.filter((c) => c !== "back").map(cartaHtml).join("")
            + `</span>` : ""}
        ${p.hand_name ? `<span class="vencedor-mao">${escapar(p.hand_name)}</span>` : ""}
        ${rotuloDoJogador(p) ? `<span class="vencedor-pote">${escapar(rotuloDoJogador(p))}</span>` : ""}
      </div>`).join("")
    + `</div>`
    + ((detalhe.rake || 0) > 0
      ? `<p class="vencedor-rake">Casa: ${detalhe.rake_percentual || 5}% do pote`
        + ` = ${fmtBRL(detalhe.rake)} · pote ${fmtBRL(detalhe.pote_bruto || 0)}`
        + ` · prêmio líquido ${fmtBRL((detalhe.pote_bruto || 0) - detalhe.rake)}</p>`
      : "")
    + (explicacao
      ? `<p class="vencedor-explicacao">${escapar(explicacao)}</p>` : "")
    + (ganhei
      ? `<button type="button" class="vencedor-compartilhar">📤 Compartilhar</button>`
      : "")
    + `<small>Toque para voltar</small>`
    + `<div class="vencedor-barra" aria-hidden="true"><i></i></div>`
    + `</div>`;
  const btnCompartilhar = camada.querySelector(".vencedor-compartilhar");
  if (btnCompartilhar) {
    btnCompartilhar.addEventListener("click", (ev) => {
      ev.stopPropagation(); // compartilhar não fecha o overlay
      compartilharVitoria(vencedores.find((p) => p.mine), estado, btnCompartilhar);
    });
  }
  camada.addEventListener("click", fecharVencedorOverlay);
  document.body.appendChild(camada);
  vencedorOverlayTimer = setTimeout(fecharVencedorOverlay, 10000);
}

function desenharDenominacoes(pilha) {
  const caixa = document.getElementById("pilha-denominacoes");
  if (!caixa) return;
  let resto = Math.max(0, Math.trunc(Number(pilha) || 0));
  const partes = [];
  for (const d of DENOMINACOES) {
    const qtd = Math.floor(resto / d.valor);
    if (qtd > 0) {
      partes.push({ ...d, qtd });
      resto -= qtd * d.valor;
    }
  }
  const chave = partes.map((d) => d.valor + "x" + d.qtd).join(",") + "|" + resto;
  if (chave === denominacoesAnteriores) return;
  denominacoesAnteriores = chave;
  caixa.innerHTML = partes.map((d) =>
    `<span class="denom" title="${d.qtd}× ${d.rotulo}">`
    + `<span class="denom-ficha" style="--ficha-cor:${d.cor};--ficha-borda:${d.borda};--ficha-texto:${d.texto}">${d.rotulo}</span>`
    + `${d.qtd}×</span>`).join("")
    + (resto > 0 ? `<span class="denom">+ ${fmtBRL(resto)}</span>` : "");
}
function desenharMinhasFichas(estado) {
  const eu = estado.players.find((p) => p.mine);
  const f = estado.minhas_fichas || (eu ? {
    pilha: eu.chips, apostado_na_mao: eu.total_bet || 0,
    total: eu.chips + (eu.total_bet || 0),
    disponivel: eu.chips,
    resultado_mao: eu.resultado_mao || 0,
    investido_mao: eu.investido_mao || 0, ganhou_mao: eu.won || 0,
  } : null);
  if (!f) return;
  const por = (id, valor) => {
    const el = document.getElementById(id);
    if (el) el.textContent = fmtBRL(valor);
  };
  por("fichas-pilha", f.pilha);
  por("fichas-apostado", f.apostado_na_mao);
  por("fichas-pote", estado.pot);
  por("fichas-total", f.total);
  desenharDenominacoes(f.pilha);
  atualizarSaldoTopo(estado.saldo_topo ?? f.disponivel
    ?? (f.pilha + (f.recompra_pendente || 0)));
  atualizarCarteiraTopo(estado.saldo_carteira_centavos
    ?? f.saldo_carteira_centavos);
  // Sem saldo: card de bloqueio por cima da mesa até comprar
  // saldo na Carteira. Um saldo só.
  const bloqueio = document.getElementById("aviso-sem-fichas");
  if (bloqueio) {
    const bloqueado = !!f.bloqueado_sem_fichas;
    bloqueio.classList.toggle("oculto", !bloqueado);
    document.body.classList.toggle("sem-fichas-bloqueado", bloqueado);
    if (bloqueado) {
      const texto = document.getElementById("sem-fichas-texto");
      const botao = document.getElementById("sem-fichas-ir-carteira");
      document.getElementById("sem-fichas-carteira").textContent =
        f.saldo_carteira_formatado || "R$ 0,00";
      const titulo = document.getElementById("sem-fichas-titulo");
      if (f.carteira_suficiente_para_comprar) {
        titulo.textContent = "Você está sem saldo";
        texto.textContent = `Compre saldo: escolha o pacote, preencha os dados, pagamento simulado aprovado e o saldo cai pra jogar.`;
        botao.textContent = "Comprar saldo";
        botao.href = "/carteira#comprar";
        botao.classList.add("destaque-carteira");
      } else {
        titulo.textContent = "Sem saldo";
        texto.textContent = "Você está sem saldo. Compre saldo: escolha o pacote, preencha os dados, pagamento simulado aprovado e o saldo cai pra jogar.";
        botao.textContent = "Comprar saldo";
        botao.href = "/carteira#comprar";
        botao.classList.remove("destaque-carteira");
      }
    }
  }
  const variacao = document.getElementById("fichas-variacao");
  if (variacao && pilhaAnterior !== null && f.pilha !== pilhaAnterior) {
    const delta = f.pilha - pilhaAnterior;
    variacao.textContent = `saldo na mesa ${delta > 0 ? "+" : "−"}${fmtBRL(Math.abs(delta))}`;
    variacao.className = "fichas-variacao " + (delta > 0 ? "sobe" : "desce");
  }
  pilhaAnterior = f.pilha;
  const resultado = document.getElementById("fichas-resultado");
  if (resultado) {
    const mostrar = estado.street === "showdown"
      && (f.investido_mao > 0 || f.ganhou_mao > 0);
    resultado.classList.toggle("oculto", !mostrar);
    if (mostrar) {
      const r = f.resultado_mao;
      resultado.className = "fichas-resultado " + (r > 0 ? "sobe" : r < 0 ? "desce" : "");
      resultado.textContent = r > 0
        ? `Você ganhou ${fmtBRL(r)} nesta mão (investiu ${fmtBRL(f.investido_mao)}, levou ${fmtBRL(f.ganhou_mao)}). Saldo na mesa agora: ${fmtBRL(f.pilha)}.`
        : r < 0
          ? `Você perdeu ${fmtBRL(Math.abs(r))} nesta mão (investiu ${fmtBRL(f.investido_mao)}). Saldo na mesa agora: ${fmtBRL(f.pilha)}.`
          : `Empate nesta mão: investiu ${fmtBRL(f.investido_mao)} e levou ${fmtBRL(f.ganhou_mao)}. Saldo na mesa agora: ${fmtBRL(f.pilha)}.`;
      // Sem card flutuante de "perdeu" depois do overlay: o
      // overlay já é o card do MEU resultado (ganhou/perdeu/
      // empate). Dois cards seguidos era o bug "ganhou e perdeu
      // também" na tela do perdedor (31/12/2026).
    }
  }
}


/* ===== Animações da mesa (só visual/som, nenhuma regra muda) =====
   Disparam só na MUDANÇA de estado entre atualizações: mão nova
   embaralha e distribui voando, carta comunitária nova vira em 3D,
   aposta maior manda saldo voando pro pote, all-in treme e brilha,
   ganhador recebe confete. Respeita o liga/desliga de
   animação e de som das preferências. */
function animacaoLigada() {
  return !document.body.classList.contains("sem-animacao")
    && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
function ruido(duracao, freqInicio, freqFim, volume, atraso = 0) {
  if (!Prefs.ler().som) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t = audioCtx.currentTime + atraso;
    const amostras = Math.max(1, Math.floor(audioCtx.sampleRate * duracao));
    const buffer = audioCtx.createBuffer(1, amostras, audioCtx.sampleRate);
    const dados = buffer.getChannelData(0);
    for (let i = 0; i < amostras; i++) dados[i] = Math.random() * 2 - 1;
    const fonte = audioCtx.createBufferSource(); fonte.buffer = buffer;
    const filtro = audioCtx.createBiquadFilter(); filtro.type = "bandpass";
    filtro.frequency.setValueAtTime(freqInicio, t);
    filtro.frequency.exponentialRampToValueAtTime(freqFim, t + duracao);
    const g = audioCtx.createGain();
    g.gain.setValueAtTime(volume, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + duracao);
    fonte.connect(filtro).connect(g).connect(audioCtx.destination);
    fonte.start(t);
  } catch { /* sem som, sem problema */ }
}
const somCarta = (atraso = 0) => ruido(0.16, 2600, 900, 0.10, atraso);
const somEmbaralhar = () => { for (let i = 0; i < 5; i++) ruido(0.09, 1800, 700, 0.09, i * 0.13); };
function somFicha(atraso = 0) {
  ruido(0.05, 5200, 3800, 0.12, atraso);
  ruido(0.05, 4600, 3200, 0.10, atraso + 0.07);
  ruido(0.06, 5800, 4200, 0.08, atraso + 0.15);
}
function voar(classe, de, para, atrasoMs, duracaoMs = 620) {
  const camada = document.getElementById("animacoes-mesa");
  const mesa = document.getElementById("mesa");
  if (!camada || !mesa) return;
  const el = document.createElement("div");
  el.className = "voando " + classe;
  camada.appendChild(el);
  const w = mesa.clientWidth, h = mesa.clientHeight;
  const x0 = de[0] / 100 * w, y0 = de[1] / 100 * h;
  const x1 = para[0] / 100 * w, y1 = para[1] / 100 * h;
  el.animate([
    { transform: `translate(${x0}px,${y0}px) translate(-50%,-50%) rotate(0deg) scale(.8)`, opacity: 0 },
    { opacity: 1, offset: 0.15 },
    { transform: `translate(${(x0 + x1) / 2}px,${(y0 + y1) / 2 - 34}px) translate(-50%,-50%) rotate(160deg) scale(1.05)`, opacity: 1, offset: 0.55 },
    { transform: `translate(${x1}px,${y1}px) translate(-50%,-50%) rotate(320deg) scale(.9)`, opacity: 0.9 },
  ], { duration: duracaoMs, delay: atrasoMs, easing: "cubic-bezier(.25,.7,.3,1)", fill: "backwards" })
    .onfinish = () => el.remove();
  setTimeout(() => el.remove(), atrasoMs + duracaoMs + 400);
}
function posicaoDoAssento(estado, indice) {
  const jogadores = estado.players;
  if (cartasAdversarioAmpliadasId
      && !jogadores.some((p) => p.id === cartasAdversarioAmpliadasId
        && !p.mine && p.cards.some((c) => c !== "back"))) {
    cartasAdversarioAmpliadasId = null;
    fecharCartasAdversario();
  }
  const meuIndice = Math.max(0, jogadores.findIndex((p) => p.mine));
  const slot = (indice - meuIndice + jogadores.length) % jogadores.length;
  return POSICOES[slot] || POSICOES[indice % POSICOES.length];
}
function animarMudancas(anterior, estado) {
  // Anel de tempo da vez: atualiza sem redesenhar os assentos.
  const assentoVez = document.querySelector(".assento.vez");
  if (assentoVez && estado.turn_seconds) {
    assentoVez.style.setProperty("--tempo",
      Math.max(0, Math.min(100, estado.turn_left / estado.turn_seconds * 100)));
  }
  if (!anterior || !animacaoLigada()) return;
  const camada = document.getElementById("animacoes-mesa");
  const maoNova = estado.hand_no && estado.hand_no !== anterior.hand_no
    && estado.players.some((p) => p.cards.length);
  if (maoNova) {
    if (camada) {
      const baralho = document.createElement("div");
      baralho.className = "baralho-embaralhando";
      camada.appendChild(baralho);
      setTimeout(() => baralho.remove(), 900);
    }
    somEmbaralhar();
    estado.players.forEach((p, i) => {
      if (!p.cards.length) return;
      for (let rodada = 0; rodada < 2; rodada++) {
        const atraso = 750 + rodada * estado.players.length * 130 + i * 130;
        voar("carta-voando", [50, 46], posicaoDoAssento(estado, i), atraso, 520);
        somCarta(atraso / 1000);
      }
    });
  }
  // Carta comunitária nova: vira em 3D, uma atrás da outra.
  const antes = (anterior.community || []).length;
  const agora = (estado.community || []).length;
  if (agora > antes) {
    document.querySelectorAll("#cartas-comunitarias .carta")
      .forEach((el, i) => {
        if (i >= antes && i < agora) {
          el.classList.add("virando");
          el.style.animationDelay = ((i - antes) * 180) + "ms";
          somCarta((i - antes) * 0.18);
        }
      });
  }
  // Aposta que cresceu: ficha voa do assento pro pote.
  estado.players.forEach((p, i) => {
    const antesP = anterior.players.find((q) => q.name === p.name);
    if (antesP && p.bet > antesP.bet && !maoNova) {
      voar("ficha-voando", posicaoDoAssento(estado, i), [50, 58], 0, 560);
      voar("ficha-voando", posicaoDoAssento(estado, i), [52, 60], 110, 560);
      somFicha();
    }
    const eraAllin = antesP && antesP.chips === 0 && (antesP.total_bet || 0) > 0;
    if (!eraAllin && p.chips === 0 && (p.total_bet || 0) > 0
        && estado.street !== "showdown") {
      const mesa = document.getElementById("mesa");
      mesa?.classList.remove("allin-treme"); void mesa?.offsetWidth;
      mesa?.classList.add("allin-treme");
      document.querySelectorAll(".assento")[i]?.classList.add("allin");
      somFicha(); somFicha(0.22);
    }
  });
  // Ganhador: confete de fichas caindo sobre a mesa.
  if (estado.street === "showdown" && anterior.street !== "showdown"
      && estado.players.some((p) => p.won > 0) && camada) {
    const cores = ["#c0392b", "#1d6fd1", "#178a4c", "#171717", "#7d3c98", "#f2c14e"];
    for (let i = 0; i < 36; i++) {
      const f = document.createElement("span");
      f.className = "confete-ficha";
      f.style.left = (Math.random() * 96) + "%";
      f.style.background = cores[i % cores.length];
      f.style.animationDuration = (1.6 + Math.random() * 1.4) + "s";
      f.style.animationDelay = (Math.random() * 0.7) + "s";
      camada.appendChild(f);
      setTimeout(() => f.remove(), 4200);
    }
    somFicha(); somFicha(0.3); somFicha(0.6);
  }
}

function desenhar(estado) {
  const anterior = estadoAtual;
  const poteAnterior = estadoAtual ? estadoAtual.pot : 0;
  estadoAtual = estado;
  if (estado.baralho) baralhoAtual = estado.baralho;
  document.getElementById("sala-codigo").textContent = estado.code;
  document.getElementById("mesa-nome").textContent = estado.nome_mesa || ("Mesa " + (estado.numero || ""));
  document.getElementById("mao-num").textContent = estado.hand_no || "-";
  document.getElementById("fase").textContent = estado.abrindo
    ? (FASES[estado.street] || estado.street) + " · abrindo cartas"
    : (FASES[estado.street] || estado.street);
  const comCasa = estado.com_casa !== false;
  document.getElementById("modo-mesa").textContent =
    comCasa ? "Com a casa" : "Só jogadores";
  document.getElementById("relogio-turno").textContent = estado.turn_left;
  const poteEl = document.getElementById("pote");
  if (estado.pot > poteAnterior) {
    poteEl.closest(".pote")?.classList.remove("cresceu");
    void poteEl.offsetWidth;  // reinicia a animação do pote
    poteEl.closest(".pote")?.classList.add("cresceu");
  }
  poteEl.textContent = `${fmtBRL(estado.pot)}`;
  desenharMinhasFichas(estado);
  const faixaMsg = document.getElementById("mensagem");
  faixaMsg.textContent = estado.message || "";
  faixaMsg.classList.toggle("oculto", !estado.message);
  faixaMsg.classList.toggle("vitoria", estado.street === "showdown");

  // Cartas comunitárias (com espaços vazios para o que ainda vai abrir)
  const comunitarias = [...estado.community];
  while (comunitarias.length < 5) comunitarias.push(null);
  definirHtmlSeMudou(document.getElementById("cartas-comunitarias"),
    comunitarias.map((c) => c ? cartaHtml(c) : `<div class="carta vazia"></div>`).join(""));

  // Assentos ao redor da mesa oval, estilo referência do William:
  // foto/avatar grande em anel neon, nome e saldo na placa embaixo,
  // aposta em selo losango ao lado e cartinhas ao lado do avatar.
  // Eu fico embaixo no centro, maior, com as cartas grandes na frente.
  const jogadores = estado.players;
  const meuIndice = Math.max(0, jogadores.findIndex((p) => p.mine));
  definirHtmlSeMudou(document.getElementById("assentos"),
    jogadores.map((p, i) => {
    const slot = (i - meuIndice + jogadores.length) % jogadores.length;
    const pos = POSICOES[slot] || POSICOES[i % POSICOES.length];
    const classes = ["assento", `slot-${slot}`,
      p.mine ? "eu" : "",
      p.is_turn ? "vez" : "",
      p.mine && p.is_turn ? "minha-vez" : "",
      p.folded && p.cards.length ? "desistiu" : "",
      p.won > 0 ? "vencedor" : ""].join(" ");
    const etiqueta = p.hand_name
      ? `<span class="acao mao">${escapar(p.hand_name)}${p.won ? ` +${fmtCurto(p.won)}` : ""}</span>`
      : p.last_action
        ? `<span class="acao">${escapar(p.last_action)}</span>` : "";
    // Losango da aposta da rodada, virado para o centro da mesa.
    const losango = p.bet > 0
      ? `<span class="aposta-losango" title="Apostou ${fmtBRL(p.bet)} nesta rodada">
           <span>${fmtCurto(p.bet)}</span></span>` : "";
    // Cartas do adversário VIRADAS pra cima (showdown): toque
    // amplia igual às minhas pra conferir; toque de novo volta.
    const viradas = !p.mine && p.cards.some((c) => c !== "back");
    const advAmpliadas = viradas && cartasAdversarioAmpliadasId === p.id;
    const cartas = p.cards.length
      ? `<div class="cartas ${p.mine ? "cartas-heroi" + (minhasCartasAmpliadas ? " ampliadas" : "") : "mini-cartas" + (viradas ? " viradas" : "")}"${p.mine ? ' role="button" tabindex="0" aria-pressed="' + minhasCartasAmpliadas + '" aria-label="Toque para ampliar ou diminuir suas cartas" title="Toque para ampliar suas cartas"' : viradas ? ' role="button" tabindex="0" aria-pressed="' + advAmpliadas + '" aria-label="Toque para ampliar ou diminuir as cartas de ' + escapar(p.name) + '" title="Toque para ampliar as cartas de ' + escapar(p.name) + '"' : ""}>`
        + p.cards.map(cartaHtml).join("") + "</div>" : "";
    return `<div class="${classes}" data-player-id="${escapar(p.id)}" style="left:${pos[0]}%;top:${pos[1]}%">
      ${p.is_turn ? `<span class="selo-vez">${p.mine ? "SUA VEZ" : "VEZ"}</span>` : ""}
      <div class="avatar-anel">
        <div class="avatar">${avatarHtml({ nome: p.name, avatar: p.avatar, foto: p.foto })}<video class="live-video oculto" data-live-video="${escapar(p.id)}" data-live-nome="${escapar(p.name)}" autoplay playsinline muted aria-label="Câmera ao vivo de ${escapar(p.name)}"></video><span class="selo-live oculto" data-live-selo="${escapar(p.id)}">LIVE</span></div>
        ${p.is_dealer ? `<span class="dealer" title="Dealer">D</span>` : ""}
      </div>
      ${cartas}
      ${losango}
      <div class="placa">
        <span class="nome" title="${escapar(p.name)}">${escapar(p.name)}</span>
        <span class="fichas" title="Saldo na mesa: ${fmtBRL(p.chips)}">${icone("coin")} ${fmtBRL(p.chips)}</span>
      </div>
      ${etiqueta}
    </div>`;
    }).join(""));

  // Destaque SUA VEZ + controles só aparecem na minha vez.
  // A rolagem automática acontece SÓ na mudança de vez: começou a
  // minha, desce para o card de jogar; joguei e a vez passou, volta
  // para a mesa. Nas atualizações seguintes nada rola sozinho, então
  // posso rolar manualmente para o histórico/chat sem ser puxado.
  const faixa = document.getElementById("faixa-sua-vez");
  const controles = document.getElementById("controles");
  const comecouMinhaVez = !!estado.my_turn && !eraMinhaVez;
  const terminouMinhaVez = !estado.my_turn && eraMinhaVez;
  faixa.classList.toggle("oculto", !estado.my_turn);
  controles.classList.toggle("oculto", !estado.my_turn);
  document.body.classList.toggle("minha-vez-ativa", !!estado.my_turn);
  if (comecouMinhaVez) somCurto(990);
  eraMinhaVez = estado.my_turn;
  if (estado.my_turn) {
    // Sem saldo para cobrir a aposta NÃO é "igualar" o valor cheio:
    // só dá all-in com o que tem (concorrendo à parte do pote que
    // cobriu) ou desistir. Nunca paga além do saldo.
    // Pilha zerada (all-in no blind): all-in de R$ 0,00 nunca
    // aparece; só desistir continua clicável.
    const semPilha = estado.my_chips <= 0;
    const curtoParaIgualar = !semPilha && estado.to_call > estado.my_chips;
    const igualarEhAllin = !semPilha && estado.to_call > 0
      && estado.to_call >= estado.my_chips;
    document.getElementById("btn-fold").disabled = false;
    // Mensagem certa por situação (31/12/2026, vídeo/Google):
    // blinds são diferentes (SB R$ 0,50 / BB R$ 1,00); depois que
    // o SB completa, os dois têm R$ 1,00 na frente e a vez é do
    // BB — NÃO é "ninguém apostou": ele pode passar (check) ou
    // aumentar. "Ninguém apostou" só quando a rodada está zerada.
    const euMsg = estado.players.find((p) => p.mine);
    const souBigBlind = estado.street === "preflop"
      && estado.current_bet === estado.big_blind
      && estado.my_bet === estado.big_blind
      && !(euMsg && euMsg.is_dealer
           && estado.players.filter((p) => !p.folded && p.cards.length).length === 2);
    document.getElementById("sua-vez").textContent =
      `Sua vez! ${semPilha
        ? "Você já está all-in nesta mão: pode desistir."
        : curtoParaIgualar
        ? `A aposta é ${fmtBRL(estado.to_call)} e você só tem `
          + `${fmtBRL(estado.my_chips)}: all-in de `
          + `${fmtBRL(estado.my_chips)} ou desistir.`
        : estado.to_call > 0
          ? (estado.street === "preflop" && estado.my_bet > 0
              && estado.my_bet < estado.current_bet
              ? `Você pôs o small blind de ${fmtBRL(estado.my_bet)}: `
                + `complete ${fmtBRL(estado.to_call)} para igualar o `
                + `big blind de ${fmtBRL(estado.current_bet)}, `
                + "aumente ou desista."
              : `Para continuar, iguale ${fmtBRL(estado.to_call)} `
                + `(aposta da rodada: ${fmtBRL(estado.current_bet)}), `
                + "aumente ou desista.")
          : souBigBlind
            ? `Você é o big blind (${fmtBRL(estado.big_blind)}) e `
              + "igualaram sua aposta: pode passar sem pôr mais "
              + "nada ou aumentar."
            : estado.current_bet > 0
              ? "Apostas igualadas nesta rodada: pode passar sem "
                + "pôr mais nada ou aumentar."
              : "Ninguém apostou nesta rodada: pode passar ou "
                + `apostar (mínimo ${fmtBRL(estado.big_blind)}).`}`;
    document.getElementById("btn-check").disabled = semPilha || estado.to_call > 0;
    const btnCall = document.getElementById("btn-call");
    btnCall.disabled = semPilha || estado.to_call === 0;
    btnCall.textContent = igualarEhAllin
      ? `ALL-IN ${fmtBRL(estado.my_chips)}`
      : estado.to_call > 0 ? `Igualar ${fmtBRL(estado.to_call)}` : "Igualar";
    const campo = document.getElementById("raise-valor");
    if (raiseCentavos() < estado.min_raise_to) {
      campo.value = (estado.min_raise_to / 100).toFixed(2);
    }
    campo.min = (estado.min_raise_to / 100).toFixed(2);
    // All-in incompleto não reabre a aposta para quem já agiu:
    // nesse caso só igualar ou desistir (regra do poker real).
    // E quem não cobre nem a aposta atual não tem como aumentar.
    const eu = estado.players.find((p) => p.mine);
    const meuTotalAllin = (eu ? eu.bet : 0) + estado.my_chips;
    const semAumentar = estado.pode_aumentar === false
      || meuTotalAllin <= estado.current_bet;
    document.getElementById("btn-raise").disabled = semAumentar;
    campo.disabled = semAumentar;
    // Igualar já sendo all-in: o botão ALL-IN separado seria o
    // mesmo valor repetido, então fica desligado.
    document.getElementById("btn-allin").disabled = semPilha || igualarEhAllin
      || (semAumentar && meuTotalAllin > estado.current_bet);
    if (estado.pode_aumentar === false && !curtoParaIgualar) {
      document.getElementById("sua-vez").textContent +=
        " O all-in incompleto não reabriu a aposta: só igualar ou desistir.";
    }
    // Rodada zerada é APOSTAR; com aposta na mesa é AUMENTAR.
    document.getElementById("btn-raise").textContent =
      estado.current_bet > 0
        ? `Aumentar para ${fmtBRL(raiseCentavos())}`
        : `Apostar ${fmtBRL(raiseCentavos())}`;
    const pct = Math.max(0, Math.min(100,
      (estado.turn_left / estado.turn_seconds) * 100));
    document.getElementById("timer-preenchimento").style.width = pct + "%";
  }

  // Botão iniciar: só o anfitrião, entre uma mão e outra
  const iniciar = document.getElementById("btn-iniciar");
  const podeIniciar = estado.is_host
    && !(estado.minhas_fichas && estado.minhas_fichas.bloqueado_sem_fichas)
    && ["aguardando", "showdown"].includes(estado.street);
  iniciar.classList.toggle("oculto", !podeIniciar);
  document.getElementById("btn-iniciar-texto").textContent =
    estado.hand_no ? "Iniciar próxima mão" : "Iniciar mão";
  // Nova mão com convidado: ele aceita continuar ou sai; sem o
  // aceite, o iniciar fica travado e o anfitrião vê quem falta.
  const pendentesContinuar = estado.continuar_pendente || [];
  iniciar.disabled = pendentesContinuar.length > 0;
  document.getElementById("card-continuar")?.classList.toggle(
    "oculto", !estado.eu_preciso_aceitar);
  const aguardandoContinuar =
    document.getElementById("aguardando-continuar");
  if (aguardandoContinuar) {
    const mostrar = pendentesContinuar.length > 0
      && !estado.eu_preciso_aceitar;
    aguardandoContinuar.classList.toggle("oculto", !mostrar);
    aguardandoContinuar.textContent = mostrar
      ? `Aguardando ${pendentesContinuar.join(", ")} aceitar `
        + "continuar para a próxima mão…"
      : "";
  }

  // Só jogadores aguardando gente: card de convite bonito com
  // WhatsApp + copiar link, no lugar do texto solto de erro.
  const humanosComSaldo = estado.players
    .filter((p) => !p.is_bot && p.chips > 0).length;
  const aguardandoJogadores = !comCasa
    && ["aguardando", "showdown"].includes(estado.street)
    && humanosComSaldo < 2;
  const cardConvite = document.getElementById("card-convite");
  cardConvite?.classList.toggle("oculto", !aguardandoJogadores);
  if (aguardandoJogadores) {
    const link = linkMesa();
    document.getElementById("convite-codigo").textContent = codigo;
    document.getElementById("btn-convite-whatsapp").href =
      "https://wa.me/?text=" + encodeURIComponent(
        `Bora jogar Poker comigo! Entra na minha mesa pelo link: ${link} (código da mesa: ${codigo})`);
    const erroEl = document.getElementById("erro-mesa");
    if (erroEl.textContent.includes("pelo menos 2")) erroEl.textContent = "";
  }

  // Chat flutuante: só mensagens escritas pela família, com
  // foto/avatar, nome e hora. Sem mensagens genéricas/modelo.
  const mensagensChat = estado.chat || [];
  // Push de áudio: chegou áudio novo de outro jogador, notifica
  // com nome + foto/avatar; tocar abre a mesa tocando o áudio.
  // Primeira carga só registra os que já existiam (sem push velho).
  const audiosChat = mensagensChat.filter((m) => m.audio_url);
  if (audiosConhecidos === null) {
    audiosConhecidos = new Set(audiosChat.map((m) => m.id || m.audio_url));
  } else {
    for (const m of audiosChat) {
      const chave = m.id || m.audio_url;
      if (audiosConhecidos.has(chave)) continue;
      audiosConhecidos.add(chave);
      if (m.player_id !== meuId) window.notificarAudioMesa?.(m, codigo);
    }
  }
  const ouvirId = new URLSearchParams(location.search).get("ouvir_audio");
  if (ouvirId && !audioParaTocar) {
    const alvo = audiosChat.find((m) => m.id === ouvirId);
    if (alvo) audioParaTocar = alvo;
  }
  definirHtmlComRolagem(document.getElementById("chat-mensagens"),
    mensagensChat.map((m) => `
    <div class="chat-msg">
      <span class="chat-avatar">${avatarHtml({ nome: m.name, avatar: m.avatar, foto: m.foto })}</span>
      <span class="chat-texto"><strong>${escapar(m.name)}</strong>
      <time>${horaDe(m.hora)}</time><br>${m.audio_url
        ? `<button type="button" class="chat-audio-ouvir" data-audio-url="${escapar(m.audio_url)}" data-audio-id="${escapar(m.id || "")}" aria-label="Ouvir áudio de ${escapar(m.name)}"><span class="chat-audio-play" aria-hidden="true">▶</span> Áudio ${Number(m.duracao) || 1}s</button>`
        : escapar(m.text)}</span>
    </div>`).join("")
    || `<p class="chat-vazio">Nenhuma mensagem ainda. Escreva sua mensagem.</p>`);
  const seloChat = document.getElementById("chat-nao-lidas");
  if (totalChatConhecido === null || chatAberto) {
    totalChatConhecido = mensagensChat.length;
  }
  const naoLidas = Math.max(0, mensagensChat.length - totalChatConhecido);
  if (seloChat) {
    seloChat.textContent = naoLidas > 9 ? "9+" : String(naoLidas);
    seloChat.classList.toggle("oculto", naoLidas === 0);
  }
  // Histórico em terminal colorido: foto do jogador, hora e ação colorida.
  const terminal = document.getElementById("log");
  // Histórico só da mão atual, em ordem (começo -> fim): evento
  // de mão antiga (ex.: "Mão #4" na mão #7) não mistura mais.
  const todosEventos = estado.eventos && estado.eventos.length
    ? estado.eventos
    : (estado.log || []).map((texto) => ({ texto, tipo: "sistema", nome: "Mesa" }));
  const daMao = todosEventos.filter((ev) =>
    !ev.mao_no || ev.mao_no === estado.hand_no);
  const eventos = [...(daMao.length ? daMao : todosEventos)].reverse();
  definirHtmlComRolagem(terminal, eventos.map((ev) => `
    <div class="terminal-linha tipo-${escapar(ev.tipo || "sistema")}">
      <span class="terminal-avatar">${avatarHtml({ nome: ev.nome, avatar: ev.avatar, foto: ev.foto })}</span>
      <time>${horaDe(ev.hora)}</time>
      <span class="terminal-texto">${escapar(ev.texto)}</span>
    </div>`).join("")
    || `<div class="terminal-vazio">Aguardando a primeira jogada…</div>`);
  const meuNome = estado.players.find((p) => p.mine)?.name;
  definirHtmlSeMudou(document.getElementById("historico"),
    estado.history.map((h) => {
      const meu = h.resultados && meuNome in h.resultados
        ? h.resultados[meuNome] : null;
      const meuTexto = meu === null ? ""
        : ` · <strong class="${meu > 0 ? "resultado-sobe" : meu < 0 ? "resultado-desce" : ""}">você ${meu > 0 ? "+" : meu < 0 ? "−" : ""}${fmtBRL(Math.abs(meu))}</strong>`;
      return `<li><strong>Mão #${h.hand_no}</strong> · pote ${fmtBRL(h.pot)} — ` +
        h.winners.map((w) => `${escapar(w.name)} (${escapar(w.hand)})`).join(", ") +
        meuTexto + `</li>`;
    }).join("") || "<li>Nenhuma mão terminou ainda.</li>");
  if (!Prefs.ler().chat) {
    document.getElementById("painel-chat").classList.add("oculto");
    document.getElementById("btn-chat-flutuante").classList.add("oculto");
  }

  // Rolagem automática só na virada da vez (ver comentário acima).
  animarMudancas(anterior, estado);
  mostrarVencedorOverlay(estado);
  agendarAtualizacao();
  if (comecouMinhaVez) rolarParaCardDeJogar();
  else if (terminouMinhaVez) rolarParaMesa();
}

/* Mesa inativa não fica martelando o servidor (demora relatada
   29/12/2026): mão rolando consulta a cada 450ms; aguardando/
   showdown (mesa parada/fechada entre mãos) só a cada 5s, só
   p/ ver quem entrou/iniciou; aba escondida para de vez e
   volta consultando na hora ao reaparecer; sala encerrada
   (404) para o polling de vez, sem ficar tentando. */
function agendarAtualizacao() {
  clearTimeout(timerEstado);
  if (mesaFechada || document.hidden || !meuId) return;
  const ativa = estadoAtual && (estadoAtual.abrindo
    || !["aguardando", "showdown"].includes(estadoAtual.street));
  timerEstado = setTimeout(atualizar, ativa ? 450 : 5000);
}
async function atualizar() {
  if (!meuId || atualizandoEstado || mesaFechada) return;
  if (document.hidden) return;  // volta no visibilitychange
  atualizandoEstado = true;
  try {
    desenhar(await api(`/api/estado?code=${codigo}&player_id=${meuId}`));
  } catch (err) {
    if (/não encontrada|nao encontrada/i.test(err.message || "")) {
      mesaFechada = true;
      clearTimeout(timerEstado);
      localStorage.removeItem("poker-mesa");
      document.getElementById("erro-mesa").textContent =
        "Esta mesa foi encerrada. Volte ao início para jogar em outra.";
    } else {
      document.getElementById("erro-mesa").textContent = err.message;
    }
  } finally {
    atualizandoEstado = false;
    /* Polling nunca morre: erro de rede/desenho reagenda igual —
       saldo e cartas continuam em tempo real sem recarregar. */
    agendarAtualizacao();
  }
}
/* Rua nova na hora: depois de qualquer ação, confere de novo em
   200ms e 550ms (robô fecha a rodada -> flop/turn/river já vêm
   nesse estado, sem esperar o próximo ciclo nem outros jogarem). */
function conferirRuaJa() {
  setTimeout(atualizar, 200);
  setTimeout(atualizar, 550);
}

async function agir(acao, amount) {
  const erro = document.getElementById("erro-mesa");
  erro.textContent = "";
  try {
    desenhar(await apiPost("/api/acao",
      { code: codigo, player_id: meuId, action: acao, amount: amount || 0 }));
    conferirRuaJa();
    somCurto(660);
  } catch (err) { erro.textContent = err.message; atualizar(); }
}

document.addEventListener("DOMContentLoaded", async () => {
  const erro = document.getElementById("erro-mesa");
  try {
    // Entra (ou volta) na sala: o servidor reconhece pela conta logada.
    const dados = await apiPost("/api/entrar", { code: codigo });
    meuId = dados.player_id;
    localStorage.setItem("poker-mesa",
      JSON.stringify({ code: codigo, player_id: meuId }));
    desenhar(dados.state);
    // Entrou na mesa: som ambiente do Ferrari (se ligado nas
    // Configurações; se o navegador barrar, começa no 1º toque).
    iniciarMusica();
  } catch (err) {
    erro.textContent = err.message + " Volte ao lobby e confira o código.";
    return;
  }
  /* Polling adaptativo: 450ms só com mão rolando; mesa
     inativa/fechada entre mãos, 5s; escondida/fechada, para. */
  agendarAtualizacao();
  // Toque nas MINHAS cartas: amplia pra ler, toque de novo volta.
  // Mesmo efeito nas cartas VIRADAS do adversário (showdown):
  // amplia no centro pra conferir, toque de novo volta.
  const alternarMinhasCartas = (alvo) => {
    if (alvo.closest(".cartas-heroi")) {
      minhasCartasAmpliadas = !minhasCartasAmpliadas;
      document.querySelector(".cartas-heroi")
        ?.classList.toggle("ampliadas", minhasCartasAmpliadas);
      document.querySelector(".cartas-heroi")
        ?.setAttribute("aria-pressed", String(minhasCartasAmpliadas));
      return;
    }
    const mini = alvo.closest(".mini-cartas.viradas");
    if (!mini) return;
    const assento = mini.closest(".assento");
    const id = assento?.dataset.playerId;
    const abrir = cartasAdversarioAmpliadasId !== id;
    cartasAdversarioAmpliadasId = abrir ? id : null;
    document.querySelectorAll(".mini-cartas.viradas").forEach((el) => {
      el.setAttribute("aria-pressed", String(abrir && el === mini));
    });
    if (abrir) {
      abrirCartasAdversario(mini,
        assento?.querySelector(".nome")?.textContent || "Adversário");
    } else fecharCartasAdversario();
  };
  document.getElementById("assentos")
    ?.addEventListener("click", (e) => alternarMinhasCartas(e.target));
  document.getElementById("assentos")
    ?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault(); alternarMinhasCartas(e.target);
      }
    });

  // Se a minha vez começou com a aba escondida, a rolagem para o
  // card de jogar acontece uma vez quando eu volto para a tela.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { clearTimeout(timerEstado); return; }
    atualizar();  // voltou pra tela: confere na hora e reagenda
    if (!document.hidden && rolagemDaVezPendente
        && estadoAtual && estadoAtual.my_turn) {
      rolarParaCardDeJogar();
    }
  });

  // Modo (com a casa / só jogadores) escolhe no início;
  // na mesa não tem botão duplicado.
  document.getElementById("btn-iniciar")?.addEventListener("click", async () => {
    try {
      desenhar(await apiPost("/api/iniciar", { code: codigo, player_id: meuId }));
      somCurto(780);
    } catch (err) {
      // Falta jogador na mesa só de jogadores: quem avisa é o
      // card de convite, sem texto solto de erro.
      if (estadoAtual?.com_casa === false && err.message.includes("pelo menos 2")) {
        erro.textContent = "";
        document.getElementById("card-convite")
          ?.classList.remove("oculto");
        document.getElementById("card-convite")
          ?.scrollIntoView({ behavior: comportamentoDaRolagem(),
                             block: "center" });
      } else erro.textContent = err.message;
    }
  });
  document.getElementById("btn-continuar-sim")
    ?.addEventListener("click", async () => {
      try {
        desenhar(await apiPost("/api/continuar",
          { code: codigo, player_id: meuId, continuar: true }));
      } catch (err) { erro.textContent = err.message; }
    });
  document.getElementById("btn-continuar-sair")
    ?.addEventListener("click", async () => {
      try {
        const resp = await apiPost("/api/continuar",
          { code: codigo, player_id: meuId, continuar: false });
        localStorage.removeItem("poker-mesa");
        location.href = resp.redirect || "/lobby";
      } catch (err) { erro.textContent = err.message; }
    });
  const copiarLinkMesa = async () => {
    const link = linkMesa();
    try { await navigator.clipboard.writeText(link); toast("Link da sala copiado: " + link); }
    catch { toast("Link da sala: " + link); }
  };
  document.getElementById("btn-copiar")
    ?.addEventListener("click", copiarLinkMesa);
  document.getElementById("btn-convite-copiar")
    ?.addEventListener("click", copiarLinkMesa);

  // Botões de ação e atalhos de aposta
  $$("#controles [data-acao]").forEach((btn) =>
    btn.addEventListener("click", () =>
      agir(btn.dataset.acao,
           btn.dataset.acao === "raise" ? raiseCentavos() : 0)));
  const campo = document.getElementById("raise-valor");
  const sincronizarRaise = () => {
    // Rodada zerada é APOSTAR; com aposta na mesa é AUMENTAR.
    document.getElementById("btn-raise").textContent =
      estado.current_bet > 0
        ? `Aumentar para ${fmtBRL(raiseCentavos())}`
        : `Apostar ${fmtBRL(raiseCentavos())}`;
  };
  campo.addEventListener("input", sincronizarRaise);
  document.getElementById("raise-menos")?.addEventListener("click", () => {
    campo.value = (Math.max(Number(campo.min || 1),
      (raiseCentavos() - 100) / 100)).toFixed(2);
    sincronizarRaise();
  });
  document.getElementById("raise-mais")?.addEventListener("click", () => {
    campo.value = ((raiseCentavos() + 100) / 100).toFixed(2); sincronizarRaise();
  });
  $$("#controles [data-aposta]").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (!estadoAtual) return;
      const v = btn.dataset.aposta;
      const centavos = v === "min" ? estadoAtual.min_raise_to
        : v === "pote" ? Math.max(estadoAtual.min_raise_to, estadoAtual.pot)
        : v === "2pote" ? Math.max(estadoAtual.min_raise_to, estadoAtual.pot * 2)
        : Math.max(estadoAtual.min_raise_to, Number(v) * 100);
      campo.value = (centavos / 100).toFixed(2);
      sincronizarRaise();
    }));

  // Chat flutuante: botão redondo abre/fecha o container por cima
  // da mesa, sem ocupar espaço fixo e sem mensagens prontas.
  const painelChat = document.getElementById("painel-chat");
  const botaoChat = document.getElementById("btn-chat-flutuante");
  const alternarChat = (abrir) => {
    chatAberto = abrir;
    painelChat.classList.toggle("oculto", !abrir);
    botaoChat.setAttribute("aria-expanded", String(abrir));
    botaoChat.setAttribute("aria-label",
      abrir ? "Fechar chat" : "Abrir chat");
    if (abrir) {
      totalChatConhecido = estadoAtual ? (estadoAtual.chat || []).length : 0;
      document.getElementById("chat-nao-lidas")?.classList.add("oculto");
      const lista = document.getElementById("chat-mensagens");
      lista.scrollTop = lista.scrollHeight;
      document.getElementById("chat-texto").focus({ preventScroll: true });
    }
  };
  // Teclado do celular: mede a área visível (visualViewport) e
  // sobe o chat pra cima do teclado — editor e mensagens sempre
  // visíveis, sem rolar a página na mão pra ver o que escreve.
  const ajustarTeclado = () => {
    const vv = window.visualViewport;
    const altura = vv ? vv.height : window.innerHeight;
    const topo = vv ? vv.offsetTop : 0;
    const teclado = Math.max(0, window.innerHeight - altura - topo);
    const raiz = document.documentElement.style;
    raiz.setProperty("--vv-topo", topo + "px");
    raiz.setProperty("--vv-altura", altura + "px");
    raiz.setProperty("--teclado", teclado + "px");
    document.body.classList.toggle("teclado-aberto", teclado > 80);
    if (chatAberto && teclado > 80) {
      const lista = document.getElementById("chat-mensagens");
      if (lista) lista.scrollTop = lista.scrollHeight;
    }
  };
  window.visualViewport?.addEventListener("resize", ajustarTeclado);
  window.visualViewport?.addEventListener("scroll", ajustarTeclado);
  window.addEventListener("resize", ajustarTeclado);
  document.getElementById("chat-texto")?.addEventListener("focus", () => {
    ajustarTeclado();
    setTimeout(ajustarTeclado, 250);
    setTimeout(ajustarTeclado, 600);
  });
  document.getElementById("chat-texto")?.addEventListener("blur",
    () => setTimeout(ajustarTeclado, 150));
  ajustarTeclado();
  botaoChat?.addEventListener("click", () => alternarChat(!chatAberto));
  document.getElementById("btn-fechar-chat")?.addEventListener("click",
    () => alternarChat(false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && chatAberto) alternarChat(false);
  });
  document.getElementById("chat-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const campoTexto = document.getElementById("chat-texto");
    if (!campoTexto.value.trim()) return;
    try {
      desenhar(await apiPost("/api/chat",
        { code: codigo, player_id: meuId, text: campoTexto.value }));
      campoTexto.value = "";
      const lista = document.getElementById("chat-mensagens");
      lista.scrollTop = lista.scrollHeight;
    } catch (err) { erro.textContent = err.message; }
  });

  // Áudio recebido: botãozinho no chat pra todo mundo; apertou,
  // escuta; apertou de novo, pausa. Um áudio por vez.
  let audioTocando = null, botaoTocando = null;
  const tocarAudioBotao = (botao) => {
    if (!botao) return;
    const marcar = (tocando) => {
      botao.classList.toggle("tocando", tocando);
      botao.querySelector(".chat-audio-play").textContent = tocando ? "⏸" : "▶";
    };
    if (audioTocando && botaoTocando === botao && !audioTocando.paused) {
      audioTocando.pause(); marcar(false); return;
    }
    if (audioTocando) {
      audioTocando.pause();
      botaoTocando?.classList.remove("tocando");
      const icone = botaoTocando?.querySelector(".chat-audio-play");
      if (icone) icone.textContent = "▶";
    }
    audioTocando = new Audio(botao.dataset.audioUrl);
    botaoTocando = botao;
    audioTocando.addEventListener("ended", () => marcar(false));
    audioTocando.play().then(() => marcar(true)).catch(() => {
      marcar(false);
      const status = document.getElementById("chat-audio-status");
      if (status) status.textContent = "Toque no botão do áudio para ouvir.";
    });
  };
  document.getElementById("chat-mensagens")?.addEventListener("click", (e) => {
    tocarAudioBotao(e.target.closest("[data-audio-url]"));
  });
  // Veio do toque na notificação: abre o chat e já toca o áudio.
  if (audioParaTocar) {
    const alvo = audioParaTocar; audioParaTocar = null;
    history.replaceState(null, "", location.pathname);
    alternarChat(true);
    document.getElementById("chat-texto")?.blur();
    tocarAudioBotao(document.querySelector(
      `[data-audio-id="${CSS.escape(alvo.id || "")}"]`));
  }

  // Áudio DENTRO do chat/mensagens, igual WhatsApp: SEGURAR grava,
  // SOLTAR envia. Botão nunca move: mover o dedo não move
  // nem cancela. Timer visível 0:00/0:10. Máx. 10s: atingiu,
  // envia sozinho mesmo com o dedo ainda no botão. Sobe pro
  // Cloudinary pelo servidor; sem Cloudinary, aviso discreto.
  const btnAudio = document.getElementById("btn-chat-audio");
  const statusAudio = document.getElementById("chat-audio-status");
  const AUDIO_MAX_MS = 10000;
  let gravador = null, pedacos = [], inicioGravacao = 0, timerAudio = null, relogioAudio = null;
  let dedoAudio = null, cancelandoAudio = false;
  let enviandoAudio = false;
  // Botão de áudio dentro do chat (31/12/2026): nunca move,
  // nem gravando nem arrastando. Apaga a posição guardada antiga pra
  // ele voltar pro lugar certo no aparelho.
  try { localStorage.removeItem("poker-audio-posicao"); } catch {}
  if (btnAudio) {
    btnAudio.classList.remove("posicionado", "arrastando");
    btnAudio.style.left = ""; btnAudio.style.top = "";
  }
  const limparBotaoAudio = () => {
    btnAudio.classList.remove("gravando", "cancelando");
    btnAudio.setAttribute("aria-pressed", "false");
    btnAudio.setAttribute("aria-label", "Segurar para gravar áudio");
  };
  const pararGravacao = () => {
    if (gravador && gravador.state !== "inactive") gravador.stop();
  };
  const comecarGravacao = async () => {
    if (gravador || enviandoAudio) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      statusAudio.textContent = "Este aparelho não grava áudio no navegador.";
      dedoAudio = null; return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (dedoAudio === null) { // soltou enquanto pedia permissão
        stream.getTracks().forEach((t) => t.stop()); return;
      }
      pedacos = []; inicioGravacao = Date.now(); cancelandoAudio = false;
      gravador = new MediaRecorder(stream);
      gravador.addEventListener("dataavailable", (e) => { if (e.data.size) pedacos.push(e.data); });
      gravador.addEventListener("stop", async () => {
        clearTimeout(timerAudio); clearInterval(relogioAudio); relogioAudio = null;
        stream.getTracks().forEach((t) => t.stop());
        const cancelar = cancelandoAudio;
        const duracaoMs = Date.now() - inicioGravacao;
        const tipo = gravador.mimeType || "audio/webm";
        const blob = new Blob(pedacos, { type: tipo });
        gravador = null; cancelandoAudio = false; dedoAudio = null;
        limparBotaoAudio();
        if (cancelar) { statusAudio.textContent = "Áudio cancelado."; return; }
        if (duracaoMs < 350 || !blob.size) {
          statusAudio.textContent = "Segure o microfone para gravar (máx. 10s).";
          return;
        }
        enviandoAudio = true;
        statusAudio.textContent = "Enviando áudio…";
        const form = new FormData();
        form.append("code", codigo); form.append("player_id", meuId);
        form.append("duracao", String(Math.min(10,
          Math.max(1, Math.round(duracaoMs / 1000)))));
        form.append("audio", blob, "audio." + (tipo.includes("mp4") ? "m4a" : "webm"));
        try {
          const resp = await fetch("/api/chat/audio", { method: "POST", body: form });
          const dados = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(dados.error || "Não consegui enviar o áudio.");
          desenhar(dados);
          statusAudio.textContent = "Áudio enviado pra mesa.";
          setTimeout(() => {
            if (statusAudio.textContent === "Áudio enviado pra mesa.")
              statusAudio.textContent = "";
          }, 3500);
        } catch (err) { statusAudio.textContent = err.message; }
        enviandoAudio = false;
      });
      gravador.start();
      btnAudio.classList.add("gravando");
      btnAudio.setAttribute("aria-pressed", "true");
      btnAudio.setAttribute("aria-label", "Gravando: solte para enviar");
      const mostrarTimerAudio = () => {
        const seg = Math.min(10, Math.floor((Date.now() - inicioGravacao) / 1000));
        statusAudio.textContent = "● Gravando 0:" + String(seg).padStart(2, "0") +
          " / 0:10 · solte para enviar";
      };
      mostrarTimerAudio();
      relogioAudio = setInterval(mostrarTimerAudio, 200);
      timerAudio = setTimeout(pararGravacao, AUDIO_MAX_MS);
    } catch {
      dedoAudio = null; limparBotaoAudio();
      statusAudio.textContent = "Microfone não liberado neste aparelho.";
    }
  };
  btnAudio?.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (dedoAudio !== null) return;
    dedoAudio = e.pointerId;
    try { btnAudio.setPointerCapture(e.pointerId); } catch {}
    comecarGravacao();
  });
  // Fixo sempre: mover o dedo não move o botão nem cancela.
  btnAudio?.addEventListener("pointermove", (e) => { e.preventDefault(); });
  const soltarAudio = (e) => {
    if (e.pointerId !== dedoAudio) return;
    e.preventDefault();
    dedoAudio = null;
    pararGravacao(); // soltar envia
  };
  btnAudio?.addEventListener("pointerup", soltarAudio);
  btnAudio?.addEventListener("pointercancel", (e) => {
    if (e.pointerId !== dedoAudio) return;
    cancelandoAudio = true; dedoAudio = null;
    pararGravacao();
  });
  btnAudio?.addEventListener("contextmenu", (e) => e.preventDefault());
  btnAudio?.addEventListener("click", (e) => e.preventDefault());
});
