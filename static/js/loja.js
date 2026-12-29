/* ============================================================
   loja.js — Comprar SALDO dentro da Carteira, painel ESTÁVEL.
   6 botões compactos: R$ 3, R$ 10, R$ 20, R$ 30, R$ 50 e
   R$ 100, mais valor digitado (mínimo R$ 3,00).
   Tocou no valor, abre dados/pagamento simulado compacto.
   Os cards já vêm desenhados do servidor: este arquivo NÃO
   busca catálogo, NÃO usa intervalo e NÃO redesenha a grade —
   só soma as quantidades e atualiza saldos no lugar, sem
   recarregar sozinho, sem piscar e sem voltar ao topo.
   Compra uma só: dados + pagamento simulado, saldo cai e joga.
   ============================================================ */
"use strict";

let compraPendente = null;
let chaveConfirmacao = "";
let comprando = false;
/* Estado da tela antes de abrir o card de confirmação, para
   restaurar exatamente ao fechar (ver preparar/restaurar). */
let telaAntesDoModal = null;

function saldoCarteiraCentavos() {
  return Number(window.CONTA?.carteira?.saldo_carteira_centavos || 0);
}

function chuvaDeMoedas() {
  const caixa = document.getElementById("chuva-moedas");
  if (!caixa || !Prefs.ler().animacao) return;
  caixa.innerHTML = "";               // uma chuva só, nunca acumulando
  for (let i = 0; i < 22; i++) {
    const moeda = document.createElement("span");
    moeda.className = "moeda-caindo";
    moeda.innerHTML = icone("coin", "icone moeda-icone");
    moeda.style.left = Math.random() * 92 + "vw";
    moeda.style.animationDelay = (Math.random() * 0.6) + "s";
    moeda.style.fontSize = (20 + Math.random() * 20) + "px";
    caixa.appendChild(moeda);
    setTimeout(() => moeda.remove(), 3000);
  }
}

/* Botão tocado vira a compra: um valor só, sem quantidade. */
function escolhaDoBotao(btn) {
  const preco = Number(btn.dataset.precoCentavos || 0);
  return { itens: [{ id: btn.dataset.comprarValor, nome: btn.dataset.nome,
                     quantidade: 1, precoCentavos: preco, fichasUnitarias: preco }],
           totalCentavos: preco, totalFichas: preco };
}
/* Valor digitado: aceita 35, 35,50, 35.50 e 1.234,56.
   Abaixo de R$ 3,00 recusa com aviso, sem abrir pagamento. */
function centavosDoValorDigitado(texto) {
  let t = String(texto || "").trim().replace(/R\$/gi, "").replace(/\s/g, "");
  if (!t || !/^[\d.,]+$/.test(t)) return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  const valor = Number(t);
  if (!Number.isFinite(valor)) return null;
  return Math.round(valor * 100);
}
function escolhaDoValorLivre() {
  const campo = document.getElementById("valor-livre");
  const erro = document.getElementById("erro-loja");
  const centavos = centavosDoValorDigitado(campo?.value);
  if (centavos === null) {
    if (erro) erro.textContent = "Digite um valor válido. Exemplo: 35,00.";
    campo?.focus();
    return null;
  }
  if (centavos < 300) {
    if (erro) erro.textContent = "Valor mínimo de compra: R$ 3,00.";
    campo?.focus();
    campo?.select?.();
    return null;
  }
  if (centavos > 10000000) {
    if (erro) erro.textContent = "Valor máximo de compra: R$ 100.000,00.";
    campo?.focus();
    return null;
  }
  return { itens: [{ id: "saldo-livre", nome: `Saldo ${fmtBRL(centavos)}`,
                     quantidade: 1, precoCentavos: centavos,
                     fichasUnitarias: centavos }],
           totalCentavos: centavos, totalFichas: centavos,
           valorCentavos: centavos };
}
/* Dados da última compra salvos na conta: próxima já vem
   preenchida (CPF só mascarado). Editável: digitou por cima,
   vale o novo. Só preenche campo vazio, sem apagar edição. */
function preencherDadosCompraSalvos(forcar = false) {
  const dados = window.CONTA?.carteira?.dados_compra;
  if (!dados?.salvo) return;
  const campos = [["pag-nome", dados.nome],
                  ["pag-cpf", dados.cpf_mascarado],
                  ["pag-telefone", dados.telefone]];
  campos.forEach(([id, valor]) => {
    const campo = document.getElementById(id);
    if (campo && valor && (forcar || !campo.value.trim())) {
      campo.value = valor;
    }
  });
  const aviso = document.getElementById("dados-salvos-aviso");
  if (aviso) aviso.classList.remove("oculto");
}

function atualizarPainelCompra() {
  const saldo = saldoCarteiraCentavos();
  atualizarCarteiraTopo(saldo);
  atualizarSaldoTopo(window.CONTA?.perfil?.saldo);
}

/* ------------------------------------------------------------
   Tela do card de confirmação sem zoom interferindo.
   No celular em modo computador (width=1280 guardado no
   aparelho) a loja fica miúda e, para comprar, a pessoa
   aproxima com toque duplo/pinça: a tela fica ampliada e
   deslocada e o card abre fora do pedaço visível (print do
   William). Então, só enquanto o card está aberto num
   aparelho de tela pequena, a viewport volta para o tamanho
   de celular (escala 1, card inteiro na tela, botões
   grandes) e, ao fechar, o modo computador e a posição de
   rolagem voltam exatamente como estavam — a escolha
   guardada no aparelho não muda. No modo celular, se a
   pessoa tinha aproximado com dois dedos, o card abre em
   escala normal (initial-scale 1.01 força o navegador a
   recalcular a escala; sem maximum-scale, a pinça continua
   livre dentro do card) e fechar não deixa a tela ampliada.
   Em tela grande (computador/tablet) nada muda.
   ------------------------------------------------------------ */
function prepararTelaParaConfirmacao() {
  telaAntesDoModal = null;
  try {
    const telaPequena = Math.min(window.screen.width, window.screen.height) <= 760;
    if (!telaPequena) return;
    const computador = typeof modoComputadorAtivo === "function"
      && modoComputadorAtivo();
    const escala = window.visualViewport?.scale || 1;
    if (!computador && escala <= 1.05) return;   // já está normal
    telaAntesDoModal = {
      computador,
      rolagemX: window.scrollX,
      rolagemY: window.scrollY,
    };
    if (computador && typeof aplicarModoTela === "function") {
      aplicarModoTela("celular");   // só a viewport/classe, sem guardar
    } else {
      document.getElementById("viewport-meta")?.setAttribute("content",
        "width=device-width, initial-scale=1.01");
    }
  } catch { telaAntesDoModal = null; }
}

function restaurarTelaDepoisDaConfirmacao() {
  if (!telaAntesDoModal) return;
  const antes = telaAntesDoModal;
  telaAntesDoModal = null;
  try {
    if (antes.computador && typeof aplicarModoTela === "function") {
      aplicarModoTela("computador");
    } else if (typeof VIEWPORT_CELULAR !== "undefined") {
      document.getElementById("viewport-meta")
        ?.setAttribute("content", VIEWPORT_CELULAR);
    }
    // Volta à posição de antes, sem animação de rolagem.
    requestAnimationFrame(() => requestAnimationFrame(() => {
      window.scrollTo({ left: antes.rolagemX, top: antes.rolagemY,
                        behavior: "instant" });
    }));
  } catch { /* se algo falhar, a tela fica como está */ }
}

function fecharModal() {
  if (comprando) return;             // não fecha no meio da confirmação
  document.getElementById("modal-compra")?.classList.add("oculto");
  // Destrava a rolagem do fundo: a página volta exatamente
  // onde estava, sem pulo e sem zoom.
  document.body.classList.remove("modal-aberto");
  restaurarTelaDepoisDaConfirmacao();
  compraPendente = null;
}

function abrirConfirmacao(escolha) {
  const saldo = saldoCarteiraCentavos();
  const erro = document.getElementById("erro-loja");
  if (escolha.totalFichas <= 0) {
    if (erro) erro.textContent = "Toque num valor ou digite outro, a partir de R$ 3,00.";
    return;
  }
  if (erro) erro.textContent = "";
  compraPendente = escolha;
  // Chave única desta confirmação: clique duplo ou reenvio não
  // credita o saldo duas vezes.
  chaveConfirmacao = "compra-" + Date.now().toString(36) + "-"
    + Math.random().toString(36).slice(2, 10);
  document.getElementById("modal-titulo").textContent =
    "Comprar saldo";
  const linhas = escolha.itens.map((i) =>
    `<div><small>${i.nome}</small>`
    + `<strong>${fmtBRL(i.quantidade * i.precoCentavos)}</strong>`
    + `<span>saldo que entra</span></div>`).join("");
  document.getElementById("modal-resumo").innerHTML = linhas + `
    <div><small>Saldo que entra</small><strong>${fmtBRL(escolha.totalFichas)}</strong></div>
    <div><small>Pagamento simulado</small><strong>${fmtBRL(escolha.totalCentavos)}</strong></div>
    <div><small>Seu saldo depois</small>
      <strong>${fmtBRL(Number(window.CONTA?.perfil?.saldo || 0) + escolha.totalFichas)}</strong></div>`;
  document.getElementById("modal-sucesso").classList.add("oculto");
  document.getElementById("modal-erro").textContent = "";
  const confirmar = document.getElementById("modal-confirmar");
  confirmar.disabled = false;
  confirmar.textContent = "Gerar pagamento e comprar";
  document.getElementById("modal-cancelar").textContent = "Cancelar";
  preencherDadosCompraSalvos();   // próxima compra já preenchida
  // Tira o foco do campo/botão antes de abrir: sem foco, o
  // navegador não dá zoom nem rola a tela sozinho. O card abre
  // parado, sem animação de escala, e o fundo fica travado.
  document.activeElement?.blur?.();
  prepararTelaParaConfirmacao();
  document.body.classList.add("modal-aberto");
  document.getElementById("modal-compra").classList.remove("oculto");
}

async function confirmarCompra() {
  if (!compraPendente || comprando) return;   // clique duplo não compra 2x
  comprando = true;
  const confirmar = document.getElementById("modal-confirmar");
  const cancelar = document.getElementById("modal-cancelar");
  const erroModal = document.getElementById("modal-erro");
  confirmar.disabled = true;
  cancelar.disabled = true;
  confirmar.textContent = "Gerando pagamento…";
  erroModal.textContent = "";
  try {
    let mesa = {};
    try { mesa = JSON.parse(localStorage.getItem("poker-mesa") || "{}"); } catch {}
    const itens = {};
    compraPendente.itens.forEach((i) => { itens[i.id] = i.quantidade; });
    const nome = document.getElementById("pag-nome")?.value.trim() || "";
    const cpf = document.getElementById("pag-cpf")?.value.trim() || "";
    const telefone = document.getElementById("pag-telefone")?.value.trim() || "";
    const cpfSalvoMascarado = cpf.includes("*")
      && window.CONTA?.carteira?.dados_compra?.cpf_mascarado;
    if (nome.split(/\s+/).filter(Boolean).length < 2
        || (!cpfSalvoMascarado && cpf.replace(/\D/g, "").length !== 11)
        || telefone.replace(/\D/g, "").length < 10) {
      throw new Error("Preencha nome completo, CPF e telefone com DDD pra gerar o pagamento.");
    }
    const dados = await apiPost("/api/loja/comprar", {
      ...(compraPendente.valorCentavos
        ? { valor_centavos: compraPendente.valorCentavos } : { itens }),
      nome, cpf, telefone,
      // deviceId do Mercado Pago (security.js v2 na página):
      // vai junto na criação do pagamento, antifraude MP.
      device_id: window.MP_DEVICE_SESSION_ID || "",
      code: mesa.code,
      player_id: mesa.player_id,
      chave_idempotencia: chaveConfirmacao,
    });
    window.CONTA = dados.conta;
    preencherDadosCompraSalvos(true);  // fica salvo p/ próxima
    const sucesso = document.getElementById("modal-sucesso");
    sucesso.textContent = dados.mensagem;
    sucesso.classList.remove("oculto");
    const sucessoLoja = document.getElementById("sucesso-loja");
    if (sucessoLoja) {
      sucessoLoja.textContent = dados.mensagem;
      sucessoLoja.classList.remove("oculto");
    }
    document.getElementById("erro-loja").textContent = "";
    confirmar.textContent = "Compra concluída";
    cancelar.textContent = "Fechar";
    pintarMeuAvatar();
    if (dados.carteira && typeof pintarCarteira === "function") {
      pintarCarteira(dados.carteira);   // saldo e histórico da Carteira
    }
    if (typeof carregarEstado === "function") {
      carregarEstado().catch(() => {}); // seção de saque conferindo
    }
    chuvaDeMoedas();
    somCurto(1320);
  } catch (err) {
    // Saldo insuficiente ou outro erro: modal continua aberto, a
    // escolha não se perde e nenhum saldo foi creditado.
    erroModal.textContent = err.message;
    confirmar.disabled = false;
    confirmar.textContent = "Gerar pagamento e comprar";
  } finally {
    comprando = false;
    cancelar.disabled = false;
    atualizarPainelCompra();
  }
}

document.addEventListener("DOMContentLoaded", () => {
  atualizarPainelCompra();
  preencherDadosCompraSalvos();
  // CPF mascarado: tocou p/ trocar, seleciona tudo e digita o novo.
  document.getElementById("pag-cpf")?.addEventListener("focus", (e) => {
    if (e.target.value.includes("*")) e.target.select();
  });
  document.querySelectorAll("[data-comprar-valor]").forEach((btn) =>
    btn.addEventListener("click", () => abrirConfirmacao(escolhaDoBotao(btn))));
  const comprarLivre = () => {
    const escolha = escolhaDoValorLivre();
    if (escolha) abrirConfirmacao(escolha);
  };
  document.getElementById("comprar-valor-livre")
    ?.addEventListener("click", comprarLivre);
  document.getElementById("valor-livre")
    ?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); comprarLivre(); }
    });
  document.getElementById("modal-cancelar")
    ?.addEventListener("click", fecharModal);
  document.getElementById("modal-confirmar")
    ?.addEventListener("click", confirmarCompra);
  document.getElementById("modal-compra")?.addEventListener("click", (e) => {
    if (e.target.id === "modal-compra") fecharModal();
  });
});
