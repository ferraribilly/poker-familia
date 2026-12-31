/* ============================================================
   comum.js — O que TODAS as telas usam:
   - avatar (foto ou desenho SVG pronto com as iniciais)
   - musiquinha de fundo discreta, ligável (sem voz falada!)
   - botão Versão para Computador / Voltar para Versão Celular
   - botão instalar app (PWA) com X para dispensar, sair, avisos
   - notificações do aparelho (ex.: saque Pix confirmado)
   - formatar números e chamar a API já tratando 401 (sem login)
   ============================================================ */
"use strict";

/* ---------- utilidades ---------- */
/* Ícone SVG profissional (sprite no base.html), no lugar de emoji. */
const icone = (nome, classe = "icone") =>
  `<svg class="${classe}" aria-hidden="true"><use href="#i-${nome}"></use></svg>`;
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
/* Números no modelo brasileiro: ponto de milhar (5.000) e vírgula
   decimal quando houver centavos (R$ 4,99). */
const fmt = (n) => Number(n || 0).toLocaleString("pt-BR");
/* Saldo em centavos -> R$ 10,00 (dinheiro brasileiro, um saldo só). */
const fmtBRL = (centavos) => {
  const v = Math.round(Number(centavos || 0));
  const sinal = v < 0 ? "-" : "";
  const reais = Math.floor(Math.abs(v) / 100);
  const cent = String(Math.abs(v) % 100).padStart(2, "0");
  return `${sinal}R$ ${reais.toLocaleString("pt-BR")},${cent}`;
};
/* Data e hora no modelo brasileiro: 13/12/2026 às 21:57. */
const fmtDataHoraBR = (epochSegundos) => {
  const data = new Date(Number(epochSegundos || 0) * 1000);
  if (isNaN(data)) return "";
  return data.toLocaleDateString("pt-BR") + " às " +
    data.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
};
const escapar = (s) => String(s ?? "").replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* Card flutuante de alerta bem visível (sem saldo, perdeu,
   acabou o dinheiro): flutua por cima da tela, com ação clara
   e X pra fechar. Um de cada vez; chave evita repetir o mesmo. */
let alertaFlutuanteChave = "";
/* Chaves já vistas neste aparelho: card com chave (ex.: perdeu a
   mão X) aparece UMA vez só. Fechar/Continuar não reabre no
   polling seguinte nem ao recarregar a mesma mão — antes o fechar
   limpava a chave e o polling de 1,5s recriava o card sem parar. */
const CHAVE_ALERTAS_VISTOS = "poker-alertas-vistos";
function alertasVistos() {
  try { return JSON.parse(localStorage.getItem(CHAVE_ALERTAS_VISTOS) || "[]"); }
  catch { return []; }
}
function marcarAlertaVisto(chave) {
  if (!chave) return;
  try {
    const vistos = alertasVistos().filter((c) => c !== chave);
    vistos.push(chave);
    localStorage.setItem(CHAVE_ALERTAS_VISTOS,
      JSON.stringify(vistos.slice(-50)));
  } catch { /* sem localStorage, vale a trava em memória */ }
}
function fecharAlertaFlutuante() {
  document.getElementById("alerta-flutuante")?.remove();
  alertaFlutuanteChave = "";
}
function alertaFlutuante({ chave = "", titulo, texto, acaoTexto = "",
                           acaoHref = "", fecharTexto = "Entendi" }) {
  if (chave && (chave === alertaFlutuanteChave
      || alertasVistos().includes(chave))) return;
  fecharAlertaFlutuante();
  alertaFlutuanteChave = chave;
  marcarAlertaVisto(chave);
  const card = document.createElement("div");
  card.id = "alerta-flutuante";
  card.className = "alerta-flutuante";
  card.setAttribute("role", "alertdialog");
  card.setAttribute("aria-label", titulo);
  card.innerHTML = `
    <button type="button" class="alerta-flutuante-x" aria-label="Fechar alerta">
      <svg class="icone" aria-hidden="true"><use href="#i-x"></use></svg></button>
    <span class="alerta-flutuante-icone" aria-hidden="true">
      <svg class="icone"><use href="#i-coin"></use></svg></span>
    <strong class="alerta-flutuante-titulo"></strong>
    <p class="alerta-flutuante-texto"></p>
    <div class="alerta-flutuante-acoes">
      ${acaoTexto ? `<a class="btn-grande dourado alerta-flutuante-acao"></a>` : ""}
      <button type="button" class="alerta-flutuante-fechar"></button>
    </div>`;
  card.querySelector(".alerta-flutuante-titulo").textContent = titulo;
  card.querySelector(".alerta-flutuante-texto").textContent = texto;
  const acao = card.querySelector(".alerta-flutuante-acao");
  if (acao) {
    acao.textContent = acaoTexto;
    acao.href = acaoHref || "#";
    // Comprar/ação fecha o card de verdade antes de seguir o link:
    // antes ele era só uma âncora (#comprar) e o card flutuante
    // ia junto pela tela, sem sumir (print do Ferrari).
    acao.addEventListener("click", fecharAlertaFlutuante);
  }
  card.querySelector(".alerta-flutuante-fechar").textContent = fecharTexto;
  card.querySelector(".alerta-flutuante-x")
    .addEventListener("click", fecharAlertaFlutuante);
  card.querySelector(".alerta-flutuante-fechar")
    .addEventListener("click", fecharAlertaFlutuante);
  document.body.appendChild(card);
  if (typeof somCurto === "function") somCurto(220);
}

function toast(texto) {
  const el = $("#toast");
  if (!el) return;
  el.textContent = texto;
  el.classList.remove("oculto");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("oculto"), 3600);
}

/* ---------- loading ao clicar (logo + barra, sem travar) ----------
   Aparece ao clicar em link/botão que navega (Mesas, menu etc.)
   e em ação que demora (entrar na mesa, iniciar, comprar...).
   Nunca trava: o overlay não pega toque (CSS), some quando a
   ação termina, ao voltar pra tela (pageshow) e, por segurança,
   sozinho depois de 15s mesmo se algo der errado. Consulta de
   polling (GET), Live, chat e backup local não mostram nada. */
let loadingContador = 0;
let loadingNavegacao = false;
let loadingTimer = null;
let loadingSeguranca = null;
function mostrarLoadingGlobal(atrasoMs = 0, navegacao = false) {
  loadingContador += 1;
  if (navegacao) loadingNavegacao = true;
  const mostrar = () => {
    if (loadingContador > 0)
      document.getElementById("loading-global")?.classList.remove("oculto");
  };
  clearTimeout(loadingTimer);
  if (atrasoMs > 0) loadingTimer = setTimeout(mostrar, atrasoMs);
  else mostrar();
  clearTimeout(loadingSeguranca);
  loadingSeguranca = setTimeout(esconderLoadingGlobal, 15000, true);
}
function esconderLoadingGlobal(forcar = false) {
  if (forcar) { loadingContador = 0; loadingNavegacao = false; }
  else loadingContador = Math.max(0, loadingContador - 1);
  /* Ação que terminou não apaga o loading de uma navegação em
     andamento (clicou em Mesas, outra consulta acabou no meio). */
  if (loadingContador > 0 || loadingNavegacao) return;
  clearTimeout(loadingTimer);
  clearTimeout(loadingSeguranca);
  document.getElementById("loading-global")?.classList.add("oculto");
}
window.mostrarLoadingGlobal = mostrarLoadingGlobal;
window.esconderLoadingGlobal = esconderLoadingGlobal;
document.addEventListener("click", (e) => {
  if (e.defaultPrevented || e.button !== 0
      || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  const link = e.target.closest?.("a[href]");
  if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
  let destino;
  try { destino = new URL(link.href, location.href); } catch { return; }
  if (destino.origin !== location.origin) return;
  if (destino.pathname === location.pathname
      && destino.search === location.search && destino.hash) return;
  mostrarLoadingGlobal(0, true);
});
document.addEventListener("submit", () => mostrarLoadingGlobal(0, true));
window.addEventListener("beforeunload", () => mostrarLoadingGlobal(0, true));
window.addEventListener("pageshow", () => esconderLoadingGlobal(true));

/* Chama a API; se a sessão caiu (401), manda para o login.
   Janela de deploy (31/12/2026): voltar pra mesa e criar outra
   deram "Algo deu errado" porque o servidor estava reiniciando
   (502/503/rede). Consulta e entrar/criar/jogar tentam de novo
   sozinhos por alguns segundos; ação de aposta NÃO repete. */
async function api(caminho, opcoes = {}) {
  const metodo = (opcoes.method || "GET").toUpperCase();
  const podeRepetir = metodo === "GET"
    || ["/api/criar-sala", "/api/jogar", "/api/entrar"]
      .some((rota) => caminho.startsWith(rota));
  let ultimoErro = null;
  const maxTentativas = !podeRepetir ? 1
    : caminho.startsWith("/api/estado") ? 3 : 6;
  for (let tentativa = 0; tentativa < maxTentativas; tentativa++) {
    if (tentativa) {
      await new Promise((r) => setTimeout(r, 700 * tentativa));
    }
    try {
      return await apiUmaVez(caminho, opcoes);
    } catch (err) {
      ultimoErro = err;
      const transitorio = err?.transitorio === true;
      if (!podeRepetir || !transitorio) throw err;
    }
  }
  throw ultimoErro;
}

async function apiUmaVez(caminho, opcoes = {}) {
  /* GET de consulta (estado da mesa, saldo) tem timeout: pedido
     travado não pode segurar o polling e congelar a tela. */
  const { timeoutMs, ...resto } = opcoes;
  const limiteMs = timeoutMs
    ?? ((resto.method || "GET") === "GET" ? 8000 : 0);
  let controle = null, limite = null;
  if (limiteMs && !resto.signal) {
    controle = new AbortController();
    limite = setTimeout(() => controle.abort(), limiteMs);
    resto.signal = controle.signal;
  }
  /* Ação (POST) que demora mostra o loading logo+barra; ação
     rápida nem pisca (atraso de 250ms). Live/chat/backup não. */
  const comLoading = (resto.method || "GET") !== "GET"
    && !caminho.includes("/api/live")
    && !caminho.includes("/api/chat")
    && !caminho.includes("/api/conta/backup-local");
  if (comLoading) mostrarLoadingGlobal(250);
  let resp;
  try {
    resp = await fetch(caminho, {
      headers: { "Content-Type": "application/json" },
      cache: "no-store",
      ...resto,
    });
  } catch (err) {
    // Rede caiu/servidor reiniciando no deploy: transitório.
    const erro = new Error(
      "Servidor atualizando. Tentando de novo…");
    erro.transitorio = true;
    throw erro;
  } finally {
    if (limite) clearTimeout(limite);
    if (comLoading) esconderLoadingGlobal();
  }
  const dados = await resp.json().catch(() => ({}));
  if (dados.redirect) {   // conta bloqueada: página de bloqueio c/ motivo
    location.href = dados.redirect;
    throw new Error(dados.error || "Conta bloqueada.");
  }
  if (resp.status === 401 && !caminho.includes("/api/conta/entrar")
      && !caminho.includes("/api/conta/registrar")) {
    location.href = "/login?proxima=" + encodeURIComponent(location.pathname);
    throw new Error(dados.error || "Entre na sua conta.");
  }
  if (dados.backup_local) salvarBackupLocal(dados.backup_local);
  if (!resp.ok) {
    const erro = new Error(dados.error
      || (resp.status >= 502
        ? "Servidor atualizando. Tentando de novo…"
        : "Algo deu errado. Tente de novo."));
    if (resp.status >= 502) erro.transitorio = true;
    if (dados.campo) erro.campo = dados.campo;   // erro no campo certo
    throw erro;
  }
  // Mudou algo no servidor (compra, perfil, mão): atualiza a foto
  // guardada no aparelho, sem travar a tela.
  if ((opcoes.method || "GET") === "POST"
      && !caminho.includes("/api/conta/backup-local")) {
    setTimeout(() => sincronizarBackupLocal(), 400);
  }
  return dados;
}
const apiPost = (caminho, corpo) =>
  api(caminho, { method: "POST", body: JSON.stringify(corpo || {}) });


/* ---------- conta guardada neste aparelho (sem Mongo) ----------
   Sem MONGO_URI o servidor perde o disco no reinício: a foto da
   conta (perfil, saldo, carteira) fica no localStorage deste
   aparelho e volta ao entrar com a senha. Com Mongo, o servidor
   não manda foto nenhuma e nada é guardado aqui. */
const CHAVE_CONTA_LOCAL = "poker-conta-local-v1";
function lerContasLocais() {
  try {
    const dados = JSON.parse(localStorage.getItem(CHAVE_CONTA_LOCAL) || "{}");
    return dados && typeof dados === "object" ? dados : {};
  } catch { return {}; }
}
function salvarBackupLocal(snapshot) {
  const usuario = snapshot?.conta?.usuario;
  if (!usuario) return;
  try {
    const dados = lerContasLocais();
    dados.contas = dados.contas || {};
    dados.contas[usuario] = snapshot;
    dados.ultimo = usuario;
    localStorage.setItem(CHAVE_CONTA_LOCAL, JSON.stringify(dados));
    mostrarAvisoModoLocal();
  } catch { /* storage cheio/indisponível: segue sem guardar */ }
}
function lerBackupLocal(usuario) {
  const dados = lerContasLocais();
  const chave = String(usuario || dados.ultimo || "").trim().toLowerCase();
  return dados.contas?.[chave] || null;
}
function mostrarAvisoModoLocal() {
  if (document.getElementById("aviso-modo-local")) return;
  const aviso = document.createElement("div");
  aviso.id = "aviso-modo-local";
  aviso.className = "aviso-modo-local";
  aviso.textContent = "Conta guardada neste aparelho";
  aviso.title = "Sem banco configurado, sua conta e seu saldo ficam "
    + "guardados neste aparelho e voltam ao entrar com a senha.";
  /* No fluxo da página (topo do conteúdo), nunca flutuando por
     cima de botão/campo ao rolar. */
  const main = document.querySelector("main");
  if (main) main.prepend(aviso); else document.body.prepend(aviso);
}
let sincronizandoBackup = false;
async function sincronizarBackupLocal() {
  if (sincronizandoBackup || !window.CONTA) return;
  sincronizandoBackup = true;
  try {
    const resp = await fetch("/api/conta/backup-local",
                             { headers: { "Content-Type": "application/json" } });
    if (!resp.ok) return;
    const dados = await resp.json().catch(() => ({}));
    if (dados.modo_local && dados.backup_local) {
      salvarBackupLocal(dados.backup_local);
    }
  } catch { /* offline: vale a foto já guardada */ }
  finally { sincronizandoBackup = false; }
}
window.salvarBackupLocal = salvarBackupLocal;
window.lerBackupLocal = lerBackupLocal;
window.sincronizarBackupLocal = sincronizarBackupLocal;

/* ---------- avatar: foto ou desenho pronto em SVG ---------- */
function iniciais(nome) {
  const partes = String(nome || "?").trim().split(/\s+/);
  return ((partes[0]?.[0] || "?") + (partes[1]?.[0] || "")).toUpperCase();
}

/* Avatar pronto: personagem sem fundo (static/img/avatares/). */
function avatarImg(avatarId) {
  const av = (window.AVATARES || []).find((a) => a.id === avatarId)
    || (window.AVATARES || [])[0] || { img: "/static/img/avatares/avatar-01.png", nome: "Avatar" };
  return `<img class="avatar-img avatar-personagem" src="${av.img}" alt="${escapar(av.nome)}" loading="lazy">`;
}
const avatarSvg = avatarImg;  // nome antigo usado na prévia do registro

/* HTML do avatar de uma pessoa: foto se tiver, senão o desenho pronto. */
function avatarHtml(pessoa) {
  if (pessoa?.foto) return `<img class="avatar-img" src="${pessoa.foto}" alt="Foto de ${escapar(pessoa.nome || pessoa.name || "")}">`;
  return avatarSvg(pessoa?.avatar, pessoa?.nome || pessoa?.name);
}

/* Preenche todos os espaços [data-meu-avatar] com a minha foto/avatar. */
function pintarMeuAvatar() {
  if (!window.CONTA) return;
  const eu = { nome: window.CONTA.nome, avatar: window.CONTA.perfil.avatar,
               foto: window.CONTA.perfil.foto };
  $$("[data-meu-avatar]").forEach((el) => { el.innerHTML = avatarHtml(eu); });
  ["saldo-topo", "saldo-lobby", "saldo-loja", "saldo-perfil"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.textContent = `${fmtBRL(window.CONTA.perfil.saldo)}`;
  });
  // Um saldo só em R$.
  const carteira = window.CONTA.carteira || {};
  ["carteira-topo", "carteira-lobby", "carteira-loja", "carteira-saldo",
     "carteira-perfil"]
    .forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = carteira.saldo_carteira_formatado
        || fmtBRL(carteira.saldo_carteira_centavos);
    });
}

/* Atualiza o saldo do topo na hora, piscando verde quando sobe e
   vermelho quando desce. É o saldo vivo disponível vindo do
   servidor (saldo disponível, SEM o apostado no pote): apostou
   desce, ganhou sobe, perdeu fica menor — nunca congelado. */
let ultimoSaldoTopo = null;
function atualizarSaldoTopo(total) {
  const el = document.getElementById("saldo-topo");
  if (!el || total == null) return;
  const valor = Number(total);
  if (window.CONTA?.perfil) window.CONTA.perfil.saldo = valor;
  if (ultimoSaldoTopo !== null && valor !== ultimoSaldoTopo) {
    const caixa = el.closest(".saldo-topo") || el;
    caixa.classList.remove("saldo-sobe", "saldo-desce");
    void caixa.offsetWidth;   // reinicia a animação
    caixa.classList.add(valor > ultimoSaldoTopo ? "saldo-sobe" : "saldo-desce");
  }
  ultimoSaldoTopo = valor;
  el.textContent = `${fmtBRL(valor)}`;
  ["saldo-lobby", "saldo-loja", "saldo-perfil"].forEach((id) => {
    const outro = document.getElementById(id);
    if (outro) outro.textContent = fmtBRL(valor);
  });
}

/* ---------- saldo em tempo real ----------
   Admin ajustou (ou compra/saque caiu em outro aparelho): o saldo
   muda na tela sem recarregar. Consulta leve a cada 2 segundos,
   só com a tela visível e fora da mesa (a mesa já consulta o
   estado da mão a cada 1,5s e mexe o topo por lá). */
let consultandoSaldo = false;
let ultimoSaldoTotal = null;
async function consultarSaldoTempoReal() {
  if (!window.CONTA || consultandoSaldo
      || document.visibilityState === "hidden"
      || location.pathname.startsWith("/mesa")) return;
  consultandoSaldo = true;
  try {
    /* Timeout + no-store: uma consulta travada (rede trocou,
       servidor acordando) não pode congelar o tempo real pra
       sempre — antes ela segurava a trava e o saldo nunca mais
       atualizava sem recarregar a página (31/12/2026). */
    const controle = new AbortController();
    const limite = setTimeout(() => controle.abort(), 4000);
    let resp;
    try {
      resp = await fetch("/api/conta/saldo", {
        headers: { "Content-Type": "application/json" },
        cache: "no-store", signal: controle.signal,
      });
    } finally { clearTimeout(limite); }
    if (!resp.ok) return;
    const dados = await resp.json().catch(() => ({}));
    if (dados.saldo_centavos == null) return;
    const antes = ultimoSaldoTopo
      ?? window.CONTA?.perfil?.saldo ?? null;
    const totalAntes = ultimoSaldoTotal;
    const total = Number(dados.saldo_total_centavos
      ?? dados.saldo_centavos);
    atualizarSaldoTopo(dados.saldo_centavos);
    atualizarCarteiraTopo(total);
    ultimoSaldoTotal = total;
    if ((antes !== null && Number(dados.saldo_centavos) !== antes)
        || (totalAntes !== null && total !== totalAntes)) {
      document.dispatchEvent(new CustomEvent("saldo-atualizado",
        { detail: dados }));
    }
  } catch { /* offline/timeout: tenta no próximo ciclo */ }
  finally { consultandoSaldo = false; }
}
window.consultarSaldoTempoReal = consultarSaldoTempoReal;

/* Atualiza o saldo do topo e da carteira (é o mesmo saldo). */
function atualizarCarteiraTopo(centavos) {
  if (centavos == null) return;
  const valor = Math.max(0, Math.round(Number(centavos) || 0));
  if (window.CONTA) {
    window.CONTA.carteira = window.CONTA.carteira || {};
    window.CONTA.carteira.saldo_carteira_centavos = valor;
    window.CONTA.carteira.saldo_carteira_formatado = fmtBRL(valor);
  }
  ["carteira-topo", "carteira-lobby", "carteira-loja", "carteira-saldo",
   "carteira-perfil"]
    .forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = fmtBRL(valor);
    });
}

/* Escolha de avatar: botão com o escolhido que abre um card (modal)
   com todos os avatares em grade rolável; escolheu, fecha. */
function montarEscolhaAvatar(container, campoOculto, nomeAtual, selecionado) {
  if (!container) return;
  const valido = (window.AVATARES || []).some((a) => a.id === selecionado);
  campoOculto.value = valido ? selecionado : (window.AVATARES[0]?.id || "");
  container.innerHTML = `
    <button type="button" class="avatar-abrir" aria-haspopup="dialog">
      <span class="mini">${avatarImg(campoOculto.value)}</span>
      <span class="avatar-abrir-texto"><strong>Escolher avatar</strong>
      <small>${(window.AVATARES || []).length} personagens pra escolher</small></span>
      <span class="avatar-abrir-seta" aria-hidden="true">›</span>
    </button>`;
  container.querySelector(".avatar-abrir").addEventListener("click", () => {
    document.querySelector(".avatar-modal-fundo")?.remove();
    const fundo = document.createElement("div");
    fundo.className = "avatar-modal-fundo";
    fundo.innerHTML = `
      <div class="avatar-modal" role="dialog" aria-modal="true" aria-label="Escolher avatar">
        <div class="avatar-modal-topo"><strong>Escolha seu avatar</strong>
          <button type="button" class="avatar-modal-fechar" aria-label="Fechar">✕</button></div>
        <div class="avatar-modal-grade" role="radiogroup" aria-label="Avatares prontos">
          ${(window.AVATARES || []).map((av) => `
            <button type="button" class="avatar-opcao ${av.id === campoOculto.value ? "selecionado" : ""}"
                    data-avatar="${av.id}" role="radio"
                    aria-checked="${av.id === campoOculto.value}" aria-label="${escapar(av.nome)}">
              <span class="mini">${avatarImg(av.id)}</span>
            </button>`).join("")}
        </div>
      </div>`;
    document.body.appendChild(fundo);
    const fechar = () => fundo.remove();
    fundo.addEventListener("click", (e) => { if (e.target === fundo) fechar(); });
    fundo.querySelector(".avatar-modal-fechar").addEventListener("click", fechar);
    fundo.querySelector(".avatar-modal-grade").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-avatar]");
      if (!btn) return;
      campoOculto.value = btn.dataset.avatar;
      container.querySelector(".avatar-abrir .mini").innerHTML = avatarImg(btn.dataset.avatar);
      fechar();
      container.dispatchEvent(new CustomEvent("avatar-escolhido",
        { detail: btn.dataset.avatar, bubbles: true }));
    });
  });
}

/* ---------- nível/XP (só enfeite fictício) ---------- */
function nivelDe(xp) {
  const nivel = Math.floor(Math.sqrt((xp || 0) / 100)) + 1;
  const titulos = ["Estreante", "Jogador do fim de semana",
    "Blefeiro oficial", "Tubarão da resenha", "Lenda do Poker"];
  return { nivel, titulo: titulos[Math.min(titulos.length - 1, nivel - 1)],
           progresso: Math.min(100, ((xp || 0) % 100)) };
}
function pintarNivel(prefixo) {
  if (!window.CONTA) return;
  const { nivel, titulo, progresso } = nivelDe(window.CONTA.perfil.xp);
  const selo = $("#nivel-" + prefixo), tit = $("#titulo-" + prefixo);
  const barra = prefixo === "lobby" ? $("#xp-preenchimento") : $("#xp-preenchimento-perfil");
  const texto = prefixo === "lobby" ? $("#xp-texto") : $("#xp-texto-perfil");
  if (selo) selo.innerHTML = `${icone("star")} Nível ${nivel}`;
  if (tit) tit.textContent = titulo;
  if (barra) barra.style.width = progresso + "%";
  if (texto) texto.textContent = `${fmt(window.CONTA.perfil.xp)} XP`;
}

/* ---------- preferências deste aparelho ---------- */
const Prefs = {
  ler() {
    /* Som ambiente inicia DESLIGADO (29/12/2026): padrão false e,
       uma vez, quem tinha o padrão antigo ligado também começa
       desligado; só liga no botão flutuante/Configurações. */
    try {
      const salvo = JSON.parse(localStorage.getItem("poker-prefs") || "{}");
      const prefs = { musica: false, volume: 35, som: true, animacao: true,
                      chat: true, ...salvo };
      if (!salvo.musicaPadraoDesligado) prefs.musica = false;
      return prefs;
    } catch { return { musica: false, volume: 35, som: true, animacao: true, chat: true }; }
  },
  salvar(p) { localStorage.setItem("poker-prefs", JSON.stringify(p)); },
};

/* ---------- som ambiente da mesa (MP3 do Ferrari, em loop baixo) ----------
   Toca ao entrar na mesa (mesa.js chama iniciarMusica) e respeita
   os interruptores de Configurações: música E som ligados.
   Navegador costuma bloquear som sem toque: se o play for barrado,
   fica armado para começar no primeiro toque/tecla na mesa. */
let audioCtx = null, musicaMesa = null, musicaArmada = false;
let musicaLigadaSessao = false; // sempre inicia desligado

function iniciarMusica() {
  const prefs = Prefs.ler();
  if (!musicaLigadaSessao || !prefs.som) { pararMusica(); return; }
  if (!musicaMesa) {
    musicaMesa = new Audio("/static/audio/poker-game-night.mp3");
    musicaMesa.loop = true;
    musicaMesa.preload = "auto";
  }
  // Volume das Configurações, sempre baixo pra não cobrir o jogo.
  musicaMesa.volume = Math.min(1, Math.max(0, prefs.volume / 100)) * 0.45;
  if (!musicaMesa.paused) return;
  const tentativa = musicaMesa.play();
  if (tentativa && tentativa.catch) {
    tentativa.catch(() => {
      if (musicaArmada) return;
      musicaArmada = true;
      const destravar = () => {
        musicaArmada = false;
        document.removeEventListener("pointerdown", destravar);
        document.removeEventListener("keydown", destravar);
        iniciarMusica();
      };
      document.addEventListener("pointerdown", destravar);
      document.addEventListener("keydown", destravar);
    });
  }
}
function pararMusica() {
  if (musicaMesa && !musicaMesa.paused) musicaMesa.pause();
}
/* Botão flutuante de som da mesa: toque liga/desliga o ambiente,
   arrastar com o dedo move (sem disparar o toque) e a posição
   fica guardada neste aparelho. */
const CHAVE_POS_SOM = "poker-som-posicao";
function pintarBotaoSom() {
  const btn = document.getElementById("btn-som-flutuante");
  if (!btn) return;
  const ligado = !!(musicaLigadaSessao && Prefs.ler().som);
  btn.classList.toggle("ativo", ligado);
  btn.setAttribute("aria-pressed", ligado ? "true" : "false");
  btn.setAttribute("aria-label", ligado
    ? "Desligar som ambiente" : "Ligar som ambiente");
  btn.title = ligado ? "Som ambiente ligado — toque para desligar, arraste para mover"
                     : "Som ambiente desligado — toque para ligar, arraste para mover";
}
function ligarMusicaAmbiente(ligar) {
  musicaLigadaSessao = !!ligar;
  if (musicaLigadaSessao) iniciarMusica(); else pararMusica();
  pintarBotaoSom();
}
function alternarSomAmbiente() {
  const prefs = Prefs.ler();
  const ligar = !(musicaLigadaSessao && prefs.som);
  /* Estado ligado NÃO fica guardado: ao abrir de novo, inicia
     desligado. Só a posição do botão fica no aparelho. */
  Prefs.salvar({ ...prefs, musica: false, som: ligar ? true : prefs.som,
                 musicaPadraoDesligado: true });
  ligarMusicaAmbiente(ligar);
}
function montarBotaoSom() {
  const btn = document.getElementById("btn-som-flutuante");
  if (!btn || btn.dataset.pronto) return;
  btn.dataset.pronto = "1";
  pintarBotaoSom();
  const limitar = (x, y) => ({
    x: Math.min(Math.max(4, x), Math.max(4, innerWidth - btn.offsetWidth - 4)),
    y: Math.min(Math.max(4, y), Math.max(4, innerHeight - btn.offsetHeight - 4)),
  });
  const colocar = (x, y) => {
    const p = limitar(x, y);
    btn.style.left = p.x + "px"; btn.style.top = p.y + "px";
    btn.style.right = "auto"; btn.style.bottom = "auto";
    return p;
  };
  try {
    const pos = JSON.parse(localStorage.getItem(CHAVE_POS_SOM) || "null");
    if (pos && isFinite(pos.x) && isFinite(pos.y)) colocar(pos.x, pos.y);
  } catch { /* posição padrão do CSS */ }
  let dedo = null, inicio = null, origem = null, arrastou = false, suprimirClique = 0;
  btn.addEventListener("pointerdown", (e) => {
    if (dedo !== null) return;
    dedo = e.pointerId; arrastou = false;
    inicio = { x: e.clientX, y: e.clientY };
    const r = btn.getBoundingClientRect();
    origem = { x: r.left, y: r.top };
    try { btn.setPointerCapture(e.pointerId); } catch {}
  });
  btn.addEventListener("pointermove", (e) => {
    if (e.pointerId !== dedo || !inicio) return;
    const dx = e.clientX - inicio.x, dy = e.clientY - inicio.y;
    if (!arrastou && Math.hypot(dx, dy) < 8) return;
    arrastou = true;
    btn.classList.add("arrastando");
    colocar(origem.x + dx, origem.y + dy);
    e.preventDefault();
  });
  const soltar = (e) => {
    if (e.pointerId !== dedo) return;
    dedo = null; inicio = null;
    btn.classList.remove("arrastando");
    if (arrastou) {
      suprimirClique = Date.now();
      const r = btn.getBoundingClientRect();
      try { localStorage.setItem(CHAVE_POS_SOM,
        JSON.stringify({ x: Math.round(r.left), y: Math.round(r.top) })); } catch {}
    }
    arrastou = false;
  };
  btn.addEventListener("pointerup", soltar);
  btn.addEventListener("pointercancel", soltar);
  btn.addEventListener("click", (e) => {
    if (Date.now() - suprimirClique < 350) { e.preventDefault(); return; }
    alternarSomAmbiente();
  });
  btn.addEventListener("contextmenu", (e) => e.preventDefault());
  addEventListener("resize", () => {
    if (!btn.style.left) return;
    const r = btn.getBoundingClientRect();
    colocar(r.left, r.top);
  });
}
/* Sons curtinhos do jogo (saldo/carta), também sem voz. */
function somCurto(freq = 880) {
  if (!Prefs.ler().som) return;
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    const osc = audioCtx.createOscillator(), g = audioCtx.createGain();
    osc.type = "triangle"; osc.frequency.value = freq;
    g.gain.setValueAtTime(0.08, audioCtx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.18);
    osc.connect(g).connect(audioCtx.destination);
    osc.start(); osc.stop(audioCtx.currentTime + 0.2);
  } catch { /* sem som, sem problema */ }
}


/* ---------- modo computador / modo celular ----------
   Igual ao exemplo que o William mandou: o botão troca a meta
   viewport entre width=1280 (layout de computador, com zoom e
   rolagem lateral no celular) e width=device-width (celular
   responsivo). A escolha fica guardada neste aparelho e vale
   para todas as telas; o script no <head> do base.html já
   reaplica antes de desenhar, aqui só sincronizamos os botões.
   Não mexe em login, mesa nem rolagem automática da vez: no
   modo computador a página só fica mais larga/alta em pixels
   de layout, e a rolagem da vez continua calculando normal. */
const CHAVE_MODO_TELA = "poker-modo-tela";
const CHAVE_MODO_TELA_ADMIN = "poker-admin-modo-tela";
const ehTelaAdmin = () => location.pathname === "/admin"
  || location.pathname.startsWith("/admin/");
const VIEWPORT_CELULAR = "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover";
const VIEWPORT_COMPUTADOR = "width=1280, user-scalable=yes";

function modoComputadorAtivo() {
  /* Padrão é celular SEM zoom; computador (com zoom) só se a
     pessoa escolheu no botão (correção 29/12/2026). */
  try {
    /* Admin abre em modo computador ativado por padrão; celular
       no admin só se ele escolheu Voltar no próprio admin. */
    if (ehTelaAdmin())
      return localStorage.getItem(CHAVE_MODO_TELA_ADMIN) !== "celular";
    return localStorage.getItem(CHAVE_MODO_TELA) === "computador";
  }
  catch { return document.documentElement.classList.contains("modo-computador"); }
}

/* Aplica o modo na meta viewport e atualiza o botão
   [data-modo-tela], que mora só em Configurações. */
/* Sem exceção: modo computador entra em todas as telas,
   inclusive no admin pelo celular (width=1280 + zoom). */

function aplicarModoTela(modo) {
  const computador = modo === "computador";
  const largo = computador;
  const meta = document.getElementById("viewport-meta");
  if (meta) meta.setAttribute("content",
    largo ? VIEWPORT_COMPUTADOR : VIEWPORT_CELULAR);
  document.documentElement.classList.toggle("modo-computador", largo);
  document.body?.classList.toggle("modo-computador", largo);
  $$("[data-modo-tela]").forEach((btn) => {
    btn.setAttribute("aria-pressed", computador);
    btn.innerHTML = computador
      ? `${icone("phone")} Voltar para Versão Celular`
      : `${icone("monitor")} Versão para Computador`;
  });
  return computador;
}

/* Clique do botão: alterna, guarda a escolha e avisa. */
function alternarModoComputador() {
  const novoModo = modoComputadorAtivo() ? "celular" : "computador";
  try {
    localStorage.setItem(
      ehTelaAdmin() ? CHAVE_MODO_TELA_ADMIN : CHAVE_MODO_TELA, novoModo);
  } catch { /* segue sem guardar */ }
  aplicarModoTela(novoModo);
  toast(novoModo === "computador"
    ? "Versão para computador ligada. Dê zoom com os dedos para aproximar."
    : "Versão celular de volta.");
  return novoModo;
}
window.alternarModoComputador = alternarModoComputador;
document.addEventListener("click", (e) => {
  if (e.target.closest?.("[data-modo-tela]")) alternarModoComputador();
});
window.aplicarModoTela = aplicarModoTela;

/* ---------- baixar/instalar app (PWA), com X para dispensar ---------- */
/* O manifest.json + service worker fazem o navegador reconhecer o
   Poker como app. O card flutuante "Baixar" tem um X discreto:
   fechou, some SÓ nesta sessão — na próxima visita, se o app
   continua instalável (não instalado), o card volta a aparecer.
   (Antes o fechamento era gravado pra sempre no aparelho e o
   botão nunca mais aparecia — reclamação do Ferrari 30/12/2026.)
   Já aberto como app instalado, nenhum dos dois aparece. */
const CHAVE_INSTALAR_DISPENSADO = "poker-instalar-dispensado";
let promptInstalar = null;
window.addEventListener("beforeinstallprompt", (e) => {
  // Guarda o convite do navegador para abrir só quando a pessoa tocar
  // em "Baixar" (o Chrome só deixa usar esse convite uma vez) e
  // garante o card visível: instalável de verdade, botão na tela.
  e.preventDefault(); promptInstalar = e;
  aplicarEstadoInstalar();
});
function jaInstalado() {
  return window.matchMedia("(display-mode: standalone)").matches
    || window.navigator.standalone === true;
}
function aplicarEstadoInstalar() {
  const instalado = jaInstalado();
  let dispensado = false;
  try {
    // Migração: apaga o "dispensado pra sempre" antigo, que
    // escondia o botão de baixar de vez neste aparelho.
    localStorage.removeItem(CHAVE_INSTALAR_DISPENSADO);
    dispensado = sessionStorage.getItem(CHAVE_INSTALAR_DISPENSADO) === "1";
  } catch { /* sem storage, mostra o botão */ }
  $("#instalar-wrap")?.classList.toggle("oculto", instalado || dispensado);
  // Em Configurações só aparece depois de dispensar o flutuante
  // (nunca os dois juntos); some quando já está instalado.
  $("#baixar-app-config")?.classList.toggle("oculto", instalado || !dispensado);
}
function dispensarInstalar() {
  // Fechar discreto: esconde só nesta sessão; na próxima visita
  // o card volta se o app ainda não estiver instalado.
  try { sessionStorage.setItem(CHAVE_INSTALAR_DISPENSADO, "1"); } catch { /* segue */ }
  aplicarEstadoInstalar();
  toast("Card escondido por agora. Para baixar: Perfil → Configurações.");
}
function abrirInstrucoesInstalar() {
  const modal = $("#dica-instalar");
  if (!modal) return;
  // Sem HTTPS (ex.: http://192.168... na rede local) o navegador
  // bloqueia instalar: avisa na cara, em vez de fingir que instala.
  $("#instalar-inseguro")?.classList.toggle("oculto", window.isSecureContext);
  modal.classList.remove("oculto");
  document.body.classList.add("sem-rolagem");
  $("#btn-entendi-instalar")?.focus();
}
function fecharInstrucoesInstalar() {
  $("#dica-instalar")?.classList.add("oculto");
  document.body.classList.remove("sem-rolagem");
}
window.addEventListener("appinstalled", () => {
  promptInstalar = null;
  fecharInstrucoesInstalar();
  aplicarEstadoInstalar();
  toast("Poker instalado. Abra pelo ícone do aparelho.");
});
async function instalarApp() {
  if (jaInstalado()) { aplicarEstadoInstalar(); return; }
  if (promptInstalar) {
    const convite = promptInstalar;
    promptInstalar = null;
    try {
      await convite.prompt();
      await convite.userChoice.catch(() => {});
    } catch { abrirInstrucoesInstalar(); }
    aplicarEstadoInstalar();
  } else {
    // iPhone/Safari e navegadores sem convite automático: passo a passo.
    abrirInstrucoesInstalar();
  }
}
window.instalarApp = instalarApp;
/* Registra já (sem esperar o load): o saque pode acontecer
   antes do SW ficar ativo e getRegistration voltava vazio,
   derrubando a notificação no celular. */
let registroSW = null;
if ("serviceWorker" in navigator && window.isSecureContext) {
  /* Força atualização: updateViaCache "none" faz o navegador
     buscar o sw.js novo na rede (sem cache HTTP), e quando um
     SW novo assume o controle a página recarrega UMA vez para
     sair do código velho (era isso que segurava a correção do
     áudio no aparelho). A trava no sessionStorage evita loop. */
  const jaControlado = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!jaControlado) return;
    /* Recarrega UMA vez por atualização (trava de 15s, não da
       sessão inteira: deploy seguinte também atualiza). */
    try {
      const ultima = +sessionStorage.getItem("poker-sw-recarregou-em") || 0;
      if (Date.now() - ultima < 15000) return;
      sessionStorage.setItem("poker-sw-recarregou-em", String(Date.now()));
    } catch { /* segue e recarrega */ }
    location.reload();
  });
  const conferirAtualizacao = () => registroSW?.then((reg) => {
    reg?.waiting?.postMessage({ type: "SKIP_WAITING" });
    return reg?.update().catch(() => {});
  }).catch(() => {});
  registroSW = navigator.serviceWorker.register("/sw.js",
      { scope: "/", updateViaCache: "none" })
    .then((reg) => {
      reg.addEventListener("updatefound", () => {
        const novo = reg.installing;
        novo?.addEventListener("statechange", () => {
          if (novo.state === "installed" && navigator.serviceWorker.controller)
            novo.postMessage({ type: "SKIP_WAITING" });
        });
      });
      reg.update().catch(() => {});
      return reg;
    })
    .catch(() => null);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) conferirAtualizacao();
  });
  window.addEventListener("focus", conferirAtualizacao);
  window.addEventListener("pageshow", conferirAtualizacao);
  window.addEventListener("online", conferirAtualizacao);
  setInterval(conferirAtualizacao, 60000);
}
async function swPronto() {
  if (!("serviceWorker" in navigator)) return null;
  try {
    const pronto = navigator.serviceWorker.ready;
    const limite = new Promise((r) => setTimeout(() => r(null), 4000));
    return (await Promise.race([pronto, limite]))
      || (registroSW ? await registroSW : null)
      || await navigator.serviceWorker.getRegistration("/");
  } catch { return null; }
}

/* ---------- notificações push do aparelho ----------
   Botão de ativar mora só em Configurações (sem duplicar).
   Com permissão concedida, o saque confirmado dispara uma
   notificação do sistema (service worker) só com o valor do
   saque e o ID do saque, mesmo com a tela em segundo plano. Permissão negada
   ou navegador sem suporte: nada quebra — o aviso continua na
   tela (mensagem de sucesso do saque). Nunca pede permissão
   sozinho: só no toque do botão em Configurações. */
function estadoNotificacoes() {
  if (!("Notification" in window)) return "sem-suporte";
  return Notification.permission; // granted | denied | default
}
async function ativarNotificacoes() {
  if (!("Notification" in window)) {
    toast("Este navegador não suporta notificações. O aviso do saque continua na tela.");
    return "sem-suporte";
  }
  let permissao = Notification.permission;
  if (permissao === "default") {
    try { permissao = await Notification.requestPermission(); }
    catch { permissao = Notification.permission; }
  }
  if (permissao === "granted") {
    const ok = await mostrarNotificacao("Notificações ativadas",
      "Pagamento aprovado e saque chegam aqui no aparelho.",
      "poker-notificacoes-teste");
    toast(ok ? "Notificações ativadas. Você será avisado quando sacar."
      : "Permissão dada, mas o aparelho não mostrou a notificação. Confira as notificações do navegador/app nas configurações do celular.");
  } else if (permissao === "denied") {
    toast("Notificações bloqueadas no navegador. O aviso do saque continua na tela.");
  }
  pintarBotaoNotificacoes();
  return permissao;
}
function pintarBotaoNotificacoes() {
  const btn = document.getElementById("btn-notificacoes-config");
  if (!btn) return;
  const estado = estadoNotificacoes();
  const rotulos = {
    granted: "Notificações ativadas",
    denied: "Notificações bloqueadas no navegador",
    default: "Ativar notificações",
    "sem-suporte": "Notificações não suportadas neste navegador",
  };
  btn.textContent = estado === "granted"
    ? "Notificações ativadas — testar" : (rotulos[estado] || rotulos.default);
  btn.disabled = estado === "denied" || estado === "sem-suporte";
  const ajuda = document.getElementById("notificacoes-config-ajuda");
  if (ajuda) {
    ajuda.textContent = estado === "granted"
      ? "Pagamento aprovado, saque (valor + ID) e áudio novo da mesa chegam aqui."
      : estado === "denied"
        ? "Para ativar, libere as notificações deste site nas configurações do navegador. Sem isso, o aviso do saque aparece só na tela."
        : "Ative para receber pagamento aprovado, saque e áudio novo da mesa.";
  }
}
/* Mostra notificação pelo service worker (no celular,
   new Notification() é proibido e falhava em silêncio).
   Espera o SW ficar ativo de verdade antes de desistir. */
async function mostrarNotificacao(titulo, corpo, tag, extras = {}) {
  const opcoes = {
    body: corpo,
    icon: extras.icon || "/static/icons/pix-192.png",
    badge: "/static/icons/pix-192.png",
    tag,
    renotify: extras.renotify !== false,
    vibrate: [120, 60, 120],
    data: { url: extras.url || "/carteira", audio_url: extras.audio_url || "" },
  };
  if (extras.image) opcoes.image = extras.image;
  try {
    const registro = await swPronto();
    if (registro && registro.showNotification) {
      await registro.showNotification(titulo, opcoes);
      return true;
    }
  } catch { /* tenta o caminho de computador abaixo */ }
  try { new Notification(titulo, opcoes); return true; }
  catch { return false; }
}
/* Dispara a notificação do saque: SÓ valor + ID, mais nada.
   Devolve true se notificou; false = permissão negada/sem
   suporte, e quem chamou mantém o aviso na tela. */
async function notificarSaque(valorCentavos, saqueId) {
  if (estadoNotificacoes() !== "granted" || !saqueId) return false;
  return mostrarNotificacao(fmtBRL(valorCentavos),
    `ID: ${saqueId}`, `poker-saque-${saqueId}`);
}
/* Pagamento aprovado: push no aparelho (era o que faltava —
   aprovado só mostrava na tela, nunca notificava). Permissão
   é pedida no toque do Pagar (prepararNotificacoesPagamento),
   porque depois do polling não há gesto p/ pedir. */
async function prepararNotificacoesPagamento() {
  if (!("Notification" in window) || Notification.permission !== "default") return;
  try { await Notification.requestPermission(); } catch { /* segue */ }
  pintarBotaoNotificacoes();
}
const pagamentosNotificados = new Set((() => {
  try {
    return JSON.parse(localStorage.getItem(
      "poker-pagamentos-notificados") || "[]");
  } catch { return []; }
})());
async function notificarPagamentoAprovado(valorCentavos, pagamentoId, metodo) {
  if (!("Notification" in window)) return false;
  const id = String(pagamentoId || "");
  /* UMA notificação por pagamento, pra sempre neste aparelho:
     ID repetido não notifica de novo (antes a tag levava
     Date.now() e cada chamada virava um push novo). */
  if (id && pagamentosNotificados.has(id)) return false;
  if (id) {
    pagamentosNotificados.add(id);
    try {
      localStorage.setItem("poker-pagamentos-notificados",
        JSON.stringify([...pagamentosNotificados].slice(-100)));
    } catch { /* memória da sessão já trava */ }
  }
  if (Notification.permission === "default") {
    try { await Notification.requestPermission(); } catch { /* segue */ }
  }
  if (Notification.permission !== "granted") return false;
  const pix = metodo !== "cartao";
  return mostrarNotificacao("Pagamento aprovado 👍",
    `+${fmtBRL(valorCentavos)} entrou no seu saldo`,
    `poker-pagamento-${id || valorCentavos}`,
    { icon: pix ? "/static/icons/pix-192.png" : "/static/icons/icon-192.png",
      url: "/carteira#comprar", renotify: false });
}
window.prepararNotificacoesPagamento = prepararNotificacoesPagamento;
window.notificarPagamentoAprovado = notificarPagamentoAprovado;
/* Áudio novo na mesa: push pra quem está na mesa, com nome e
   foto/avatar de quem enviou. Tocar abre a mesa já tocando o
   áudio (ouvir_audio na URL; a tela da mesa dá o play). */
async function notificarAudioMesa(mensagem, codigoMesa) {
  if (estadoNotificacoes() !== "granted" || !mensagem?.audio_url) return false;
  const nome = mensagem.name || "Jogador";
  const avatar = (window.AVATARES || []).find((a) => a.id === mensagem.avatar);
  const imagem = mensagem.foto || avatar?.img || "/static/icons/icon-192.png";
  const destino = `/mesa/${encodeURIComponent(codigoMesa)}`
    + `?ouvir_audio=${encodeURIComponent(mensagem.id || "")}`;
  return mostrarNotificacao(`${nome} enviou um áudio`,
    `Áudio de ${Number(mensagem.duracao) || 1}s · Toque para ouvir`,
    `poker-audio-${mensagem.id || mensagem.audio_url}`,
    { icon: imagem, image: imagem, url: destino,
      audio_url: mensagem.audio_url });
}
/* Ao entrar, já pede a permissão no começo: navegadores
   exigem gesto, então arma no primeiro toque/clique da
   sessão. Negado ou já concedido: nunca repete o pedido;
   o botão em Configurações continua sendo o caminho. */
function pedirNotificacoesAoEntrar() {
  if (estadoNotificacoes() !== "default") return;
  if (sessionStorage.getItem("poker-notif-pedida")) return;
  const pedir = () => {
    sessionStorage.setItem("poker-notif-pedida", "1");
    ativarNotificacoes();
  };
  window.addEventListener("pointerdown", pedir, { once: true });
  window.addEventListener("keydown", pedir, { once: true });
}
window.ativarNotificacoes = ativarNotificacoes;
window.notificarSaque = notificarSaque;
window.notificarAudioMesa = notificarAudioMesa;
window.estadoNotificacoes = estadoNotificacoes;
window.pedirNotificacoesAoEntrar = pedirNotificacoesAoEntrar;

/* ---------- sair da conta ---------- */
async function sairDaConta() {
  await apiPost("/api/conta/sair").catch(() => {});
  localStorage.removeItem("poker-mesa");
  location.href = "/login";
}

/* ---------- ligações comuns ao abrir qualquer tela ---------- */
document.addEventListener("DOMContentLoaded", () => {
  pintarMeuAvatar();
  aplicarModoTela(modoComputadorAtivo() ? "computador" : "celular");
  aplicarEstadoInstalar();
  $("#btn-instalar")?.addEventListener("click", instalarApp);
  $("#btn-baixar-app-config")?.addEventListener("click", instalarApp);
  $("#btn-fechar-instalar")?.addEventListener("click", dispensarInstalar);
  $("#btn-fechar-dica-instalar")?.addEventListener("click", fecharInstrucoesInstalar);
  $("#btn-entendi-instalar")?.addEventListener("click", fecharInstrucoesInstalar);
  $("#dica-instalar")?.addEventListener("click", (e) => {
    if (e.target.id === "dica-instalar") fecharInstrucoesInstalar();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") fecharInstrucoesInstalar();
  });
  $("#btn-sair-conta")?.addEventListener("click", sairDaConta);
  pintarBotaoNotificacoes();
  $("#btn-notificacoes-config")?.addEventListener("click", ativarNotificacoes);
  if (window.CONTA) pedirNotificacoesAoEntrar();
  if (!Prefs.ler().animacao) document.body.classList.add("sem-animacao");
  if (window.CONTA) {
    consultarSaldoTempoReal();
    setInterval(consultarSaldoTempoReal, 2000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        consultarSaldoTempoReal();
      }
    });
    // Voltou pra tela (trocou de aba/app, desbloqueou): confere já.
    window.addEventListener("focus", consultarSaldoTempoReal);
    window.addEventListener("pageshow", consultarSaldoTempoReal);
    window.addEventListener("online", consultarSaldoTempoReal);
    sincronizarBackupLocal();
    setInterval(sincronizarBackupLocal, 20000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") sincronizarBackupLocal();
    });
    window.addEventListener("pagehide", sincronizarBackupLocal);
  }
  montarBotaoSom();
  // Som ambiente é só da mesa e inicia desligado: mesa.js chama
  // iniciarMusica ao entrar, que só toca se o botão ligou.
});
