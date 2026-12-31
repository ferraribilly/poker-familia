/* ============================================================
   loja.js — Comprar SALDO dentro da Carteira, painel ESTÁVEL.
   6 botões compactos: R$ 3, R$ 10, R$ 20, R$ 30, R$ 50 e
   R$ 100, mais valor digitado (mínimo R$ 0,50).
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
/* Mercado Pago modo teste (Payment Brick Pix/cartão). Sem
   MP_ATIVO, a compra segue simulada como antes. */
let mpBrick = null;
let mpPolling = null;
let metodoMP = "pix";
let contaMP = "";
let contaMPPublicKey = "";
let mpBrickPronto = false;
let mpBrickTimer = null;
let pagamentoGerado = false;
let pagamentoExpirado = false;
let mpExpiracaoTimer = null;
let mpExpiraEm = 0;
let pagamentoAprovado = false;
let sucessoTimer = null;
let sucessoFechamentoTimer = null;
/* Approved UMA vez por pagamento: ID já celebrado fica guardado
   no aparelho; polling/resposta repetida não repete animação,
   som, chuva de moedas nem push. */
let mpPollingGeracao = 0;
const pagamentosAprovadosVistos = new Set((() => {
  try {
    return JSON.parse(localStorage.getItem(
      "poker-pagamentos-aprovados-vistos") || "[]");
  } catch { return []; }
})());
function marcarPagamentoAprovadoVisto(id) {
  if (!id || pagamentosAprovadosVistos.has(id)) return false;
  pagamentosAprovadosVistos.add(id);
  try {
    localStorage.setItem("poker-pagamentos-aprovados-vistos",
      JSON.stringify([...pagamentosAprovadosVistos].slice(-100)));
  } catch { /* memória da sessão já trava o loop */ }
  return true;
}
function pararPollingMP() {
  mpPollingGeracao += 1;   // invalida resposta ainda em voo
  if (mpPolling) { clearTimeout(mpPolling); mpPolling = null; }
}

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
   Abaixo de R$ 0,50 recusa com aviso, sem abrir pagamento. */
function centavosDoValorDigitado(texto) {
  let t = String(texto || "").trim().replace(/R\$/gi, "").replace(/\s/g, "");
  if (!t || !/^[\d.,]+$/.test(t)) return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  else if (/^\d+\.\d{3}(\.\d{3})*$/.test(t)) t = t.replace(/\./g, "");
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
  if (centavos < 50) {
    if (erro) erro.textContent = "Valor mínimo de compra: R$ 0,50.";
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
   preenchida com CPF salvo sem máscara, só leitura. */
function preencherDadosCompraSalvos(forcar = false) {
  const dados = window.CONTA?.carteira?.dados_compra;
  if (!dados?.salvo) return;
  const campos = [["pag-nome", dados.nome],
                  ["pag-telefone", dados.telefone]];
  campos.forEach(([id, valor]) => {
    const campo = document.getElementById(id);
    if (campo && valor && (forcar || !campo.value.trim())) {
      campo.value = valor;
    }
  });
  const campoCpf = document.getElementById("pag-cpf");
  if (campoCpf && dados.cpf_mascarado) {
    campoCpf.value = dados.cpf || dados.cpf_mascarado;
    campoCpf.readOnly = true;
    campoCpf.setAttribute("aria-readonly", "true");
  }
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
        "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover");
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

/* Som curto de sucesso do pagamento aprovado: três notas
   subindo, sem voz e sem depender do som ambiente da mesa. */
function somPagamentoAprovado() {
  if (typeof Prefs !== "undefined" && !Prefs.ler().som) return;
  try {
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) return;
    audioCtx = audioCtx || new Audio();
    audioCtx.resume?.();
    const inicio = audioCtx.currentTime + 0.02;
    [880, 1174.66, 1567.98].forEach((freq, i) => {
      const osc = audioCtx.createOscillator();
      const ganho = audioCtx.createGain();
      const quando = inicio + i * 0.13;
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, quando);
      ganho.gain.setValueAtTime(0.0001, quando);
      ganho.gain.exponentialRampToValueAtTime(0.14, quando + 0.025);
      ganho.gain.exponentialRampToValueAtTime(0.0001, quando + 0.24);
      osc.connect(ganho).connect(audioCtx.destination);
      osc.start(quando);
      osc.stop(quando + 0.26);
    });
  } catch { /* navegador sem áudio: sucesso visual continua */ }
}

function cancelarTimersSucesso() {
  if (sucessoTimer) clearTimeout(sucessoTimer);
  if (sucessoFechamentoTimer) clearTimeout(sucessoFechamentoTimer);
  sucessoTimer = null;
  sucessoFechamentoTimer = null;
}

function fecharModal(forcar = false) {
  if (comprando && !forcar && !pagamentoAprovado) return;
  cancelarTimersSucesso();
  comprando = false;
  pagamentoAprovado = false;
  pagamentoGerado = false;
  pararPollingMP();
  pararContadorExpiracaoMP();
  if (mpBrickTimer) { clearTimeout(mpBrickTimer); mpBrickTimer = null; }
  mpBrickPronto = false;
  if (mpBrick) { try { mpBrick.unmount(); } catch {} mpBrick = null; }
  const modalCompra = document.getElementById("modal-compra");
  modalCompra?.classList.add("oculto");
  modalCompra?.classList.remove("desaparecendo");
  document.querySelector(".checkout-caixa")
    ?.classList.remove("pagamento-aprovado", "pix-gerado");
  document.getElementById("modal-sucesso")?.classList.add("oculto");
  document.getElementById("sucesso-loja")?.classList.add("oculto");
  // Destrava a rolagem do fundo: a página volta exatamente
  // onde estava, sem pulo e sem zoom.
  document.body.classList.remove("modal-aberto");
  restaurarTelaDepoisDaConfirmacao();
  compraPendente = null;
}


function mostrarBotaoPagar() {
  const confirmar = document.getElementById("modal-confirmar");
  if (!confirmar) return;
  confirmar.classList.remove("oculto");
  confirmar.removeAttribute("hidden");
  confirmar.style.display = "";
  if (!document.getElementById("modal-sucesso")?.classList.contains("oculto")
      && document.getElementById("modal-sucesso")?.textContent) {
    confirmar.disabled = true;
    confirmar.textContent = "Pagamento aprovado";
    return;
  }
  if (pagamentoExpirado && compraPendente && !comprando) {
    confirmar.disabled = false;
    confirmar.textContent = "Gerar novo pagamento";
    return;
  }
  if (pagamentoGerado) {
    confirmar.disabled = true;
    confirmar.textContent = "Aguardando pagamento…";
    return;
  }
  if (compraPendente && !comprando) {
    confirmar.disabled = false;
    confirmar.textContent = window.MP_ATIVO && metodoMP === "pix"
      ? `Pagar ${fmtBRL(compraPendente.totalCentavos)} no Pix`
      : `Pagar ${fmtBRL(compraPendente.totalCentavos)}`;
  }
}
function erroRealMP(erro) {
  const partes = [erro?.message, erro?.cause, erro?.code, erro?.type]
    .filter(Boolean).map(String);
  return [...new Set(partes)].join(" · ")
    || "erro desconhecido ao carregar o formulário do Mercado Pago";
}
function pararContadorExpiracaoMP() {
  if (mpExpiracaoTimer) clearInterval(mpExpiracaoTimer);
  mpExpiracaoTimer = null;
  mpExpiraEm = 0;
  document.getElementById("mp-expiracao")?.classList.add("oculto");
}
function expirarPagamentoMP(mensagem = "") {
  pararContadorExpiracaoMP();
  pararPollingMP();
  pagamentoGerado = false;
  pagamentoExpirado = true;
  document.getElementById("mp-pix")?.classList.add("oculto");
  document.querySelector(".checkout-caixa")
    ?.classList.remove("pix-gerado");
  const aviso = document.getElementById("mp-expiracao");
  if (aviso) {
    aviso.textContent = mensagem
      || "Pagamento expirado após 15 minutos; nenhum saldo foi creditado. Gere um novo pagamento.";
    aviso.classList.remove("oculto");
  }
  mostrarBotaoPagar();
}
function iniciarContadorExpiracaoMP(dados) {
  pararContadorExpiracaoMP();
  pagamentoExpirado = false;
  mpExpiraEm = Number(dados?.expira_em || 0)
    || Math.floor(Date.now() / 1000)
      + Number(dados?.expiracao_segundos || 900);
  const aviso = document.getElementById("mp-expiracao");
  const pintar = () => {
    const resta = Math.max(0, mpExpiraEm - Math.floor(Date.now() / 1000));
    const mm = String(Math.floor(resta / 60)).padStart(2, "0");
    const ss = String(resta % 60).padStart(2, "0");
    if (aviso) {
      aviso.textContent = `⏳ Este pagamento expira em ${mm}:${ss}`;
      aviso.classList.remove("oculto");
    }
    if (resta <= 0) expirarPagamentoMP();
  };
  pintar();
  if (!pagamentoExpirado) mpExpiracaoTimer = setInterval(pintar, 1000);
}
function selecionarContaMP(btn) {
  contaMP = btn?.dataset.contaMp || "";
  contaMPPublicKey = btn?.dataset.publicKey || "";
  document.querySelectorAll("[data-conta-mp]").forEach((b) => {
    const ativo = b === btn;
    b.classList.toggle("ativo", ativo);
    b.setAttribute("aria-checked", ativo ? "true" : "false");
  });
  // Trocou a conta com cartão aberto: remonta o Brick com a
  // public key da conta escolhida.
  if (metodoMP === "cartao" && compraPendente
      && !document.getElementById("modal-compra")
        ?.classList.contains("oculto")) {
    montarBrickMP(compraPendente);
  }
}
/* Cartão de crédito só acima de R$ 10,00: até R$ 10,00 o
   botão Cartão fica desabilitado, o Pix fica escolhido e o
   aviso aparece. O servidor barra igual. */
const CARTAO_MINIMO_CENTAVOS = 1000;
function cartaoLiberado() {
  return (compraPendente?.totalCentavos || 0) > CARTAO_MINIMO_CENTAVOS;
}
function aplicarMinimoCartao() {
  const liberado = cartaoLiberado();
  document.querySelectorAll(
    '[data-metodo-mp="cartao"], [data-metodo-simulado="cartao"]'
  ).forEach((btn) => {
    btn.disabled = !liberado;
    btn.style.opacity = liberado ? "" : ".45";
    btn.style.cursor = liberado ? "" : "not-allowed";
    btn.setAttribute("aria-disabled", liberado ? "false" : "true");
  });
  document.getElementById("checkout-cartao-minimo")
    ?.classList.toggle("oculto", liberado);
  if (!liberado && metodoMP === "cartao") metodoMP = "pix";
}
function selecionarMetodoMP(metodo) {
  if (metodo === "cartao" && !cartaoLiberado()) {
    metodo = "pix";
    document.getElementById("modal-erro").textContent =
      "Cartão de crédito só acima de R$ 10,00. Até R$ 10,00, pague no Pix.";
  }
  metodoMP = metodo === "cartao" ? "cartao" : "pix";
  document.querySelectorAll("[data-metodo-mp]").forEach((btn) => {
    const ativo = btn.dataset.metodoMp === metodoMP;
    btn.classList.toggle("ativo", ativo);
    btn.setAttribute("aria-checked", ativo ? "true" : "false");
  });
  const caixa = document.getElementById("mp-brick");
  if (metodoMP === "cartao") {
    caixa?.classList.remove("oculto");
    if (compraPendente) montarBrickMP(compraPendente);
  } else {
    caixa?.classList.add("oculto");
    if (mpBrick) { try { mpBrick.unmount(); } catch {} mpBrick = null; }
    mpBrickPronto = false;
    document.getElementById("modal-erro").textContent = "";
  }
  mostrarBotaoPagar();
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
  document.getElementById("modal-titulo").textContent = "Finalizar compra";
  const saldoAtual = Number(window.CONTA?.perfil?.saldo || 0);
  document.getElementById("modal-resumo").innerHTML = `
    <div class="checkout-linha checkout-total"><span>Saldo que entra</span><strong>${fmtBRL(escolha.totalCentavos)}</strong></div>
    <div class="checkout-linha"><span>Saldo atual</span><strong>${fmtBRL(saldoAtual)}</strong></div>
    <div class="checkout-linha checkout-depois"><span>Saldo após pagamento</span><strong>${fmtBRL(saldoAtual + escolha.totalCentavos)}</strong></div>`;
  cancelarTimersSucesso();
  pagamentoAprovado = false;
  document.getElementById("modal-compra")
    ?.classList.remove("desaparecendo");
  document.querySelector(".checkout-caixa")
    ?.classList.remove("pagamento-aprovado");
  document.getElementById("modal-sucesso").classList.add("oculto");
  document.getElementById("modal-erro").textContent = "";
  metodoMP = window.MP_METODOS?.pix === false ? "cartao" : "pix";
  aplicarMinimoCartao();
  selecionarContaMP(document.querySelector("[data-conta-mp]"));
  pagamentoGerado = false;
  pagamentoExpirado = false;
  pararContadorExpiracaoMP();
  document.getElementById("mp-pix")?.classList.add("oculto");
  document.querySelector(".checkout-caixa")
    ?.classList.remove("pix-gerado");
  mostrarBotaoPagar();
  document.getElementById("mp-pix-copiar")
    ?.addEventListener("click", async () => {
      const campo = document.getElementById("mp-pix-copia");
      try { await navigator.clipboard.writeText(campo.value); }
      catch { campo.select(); document.execCommand("copy"); }
      document.getElementById("mp-pix-status").textContent =
        "Código Pix copiado. Pague e aguarde aprovar.";
      const btnCopiar = document.getElementById("mp-pix-copiar");
      if (btnCopiar) {
        btnCopiar.textContent = "Copiado ✓";
        setTimeout(() => { btnCopiar.textContent = "Copiar código Pix"; }, 2500);
      }
    });
  document.querySelectorAll("[data-metodo-simulado]").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (btn.dataset.metodoSimulado === "cartao" && !cartaoLiberado()) {
        document.getElementById("modal-erro").textContent =
          "Cartão de crédito só acima de R$ 10,00. Até R$ 10,00, pague no Pix.";
        return;
      }
      metodoMP = btn.dataset.metodoSimulado === "cartao" ? "cartao" : "pix";
      document.querySelectorAll("[data-metodo-simulado]").forEach((b) => {
        b.classList.toggle("ativo", b === btn);
        b.setAttribute("aria-checked", b === btn ? "true" : "false");
      });
    }));
  document.getElementById("modal-cancelar").textContent = "Voltar";
  preencherDadosCompraSalvos();   // próxima compra já preenchida
  // Tira o foco do campo/botão antes de abrir: sem foco, o
  // navegador não dá zoom nem rola a tela sozinho. O card abre
  // parado, sem animação de escala, e o fundo fica travado.
  document.activeElement?.blur?.();
  prepararTelaParaConfirmacao();
  document.body.classList.add("modal-aberto");
  document.getElementById("modal-compra").classList.remove("oculto");
  if (window.MP_ATIVO) selecionarMetodoMP(metodoMP);
  mostrarBotaoPagar();
}

/* Payment Brick: Pix e cartão de teste na mesma tela. O Brick
   tokeniza o cartão; o servidor cria o pagamento e só credita
   saldo depois de consultar o MP e ver approved. */
async function montarBrickMP(escolha) {
  // Botão nosso NUNCA some: se o Brick falhar, Pix pelo botão
  // continua disponível e o erro real aparece na tela.
  mostrarBotaoPagar();
  document.getElementById("mp-pix")?.classList.add("oculto");
  const caixa = document.getElementById("mp-brick");
  if (!caixa) return;
  caixa.classList.remove("oculto");
  caixa.innerHTML = "<p class=\"checkout-aviso\">Carregando formulário seguro do Mercado Pago…</p>";
  mpBrickPronto = false;
  if (mpBrick) { try { mpBrick.unmount(); } catch {} mpBrick = null; }
  if (mpBrickTimer) clearTimeout(mpBrickTimer);
  mpBrickTimer = setTimeout(() => {
    if (!mpBrickPronto && metodoMP === "cartao") {
      document.getElementById("modal-erro").textContent =
        "Mercado Pago não terminou de carregar o cartão. "
        + "Confira a public key ou pague no Pix pelo botão abaixo.";
      mostrarBotaoPagar();
    }
  }, 12000);
  try {
    if (typeof MercadoPago === "undefined") {
      throw new Error("SDK do Mercado Pago não carregou (sdk.mercadopago.com/js/v2).");
    }
    const mp = new MercadoPago(contaMPPublicKey
                               || window.MP_PUBLIC_KEY_TESTE,
                               { locale: "pt-BR" });
    mpBrick = await mp.bricks().create("payment", "mp-brick", {
      initialization: { amount: escolha.totalCentavos / 100 },
      customization: {
        paymentMethods: {
          creditCard: "all", debitCard: "all",
          maxInstallments: 12,
        },
      },
      callbacks: {
        onReady: () => {
          mpBrickPronto = true;
          if (mpBrickTimer) { clearTimeout(mpBrickTimer); mpBrickTimer = null; }
          document.getElementById("modal-erro").textContent = "";
          mostrarBotaoPagar();
        },
        onSubmit: ({ formData }) => new Promise((resolve, reject) => {
          confirmarCompra(formData)
            .then((dados) => {
              if (dados && (dados.ok || dados.pix)) resolve();
              else reject(new Error(document.getElementById("modal-erro").textContent
                || "Pagamento não aprovado."));
            })
            .catch(reject);
        }),
        onError: (erro) => {
          mpBrickPronto = false;
          document.getElementById("modal-erro").textContent =
            "Erro do Mercado Pago: " + erroRealMP(erro)
            + ". O botão Pagar continua abaixo; no Pix ele gera o QR Code.";
          mostrarBotaoPagar();
        },
      },
    });
  } catch (err) {
    mpBrickPronto = false;
    caixa.innerHTML = "";
    document.getElementById("modal-erro").textContent =
      "Erro do Mercado Pago: " + erroRealMP(err)
      + ". Confira a public key ou pague no Pix pelo botão abaixo.";
    mostrarBotaoPagar();
  }
}

function mostrarPixMP(dados) {
  pagamentoGerado = true;
  iniciarContadorExpiracaoMP(dados);
  mostrarBotaoPagar();
  const caixa = document.getElementById("mp-pix");
  if (!caixa || !dados.pix) return;
  caixa.classList.remove("oculto");
  // QR no centro da tela: dados do pagador, forma de pagamento e
  // resumo saem da frente; fica recebedor, QR, copia e cola.
  const modal = document.querySelector(".checkout-caixa");
  modal?.classList.add("pix-gerado");
  const recebedor = dados.pix.recebedor || {};
  const bloco = document.getElementById("mp-pix-recebedor");
  if (bloco) {
    bloco.classList.toggle("oculto", !recebedor.nome);
    document.getElementById("mp-pix-recebedor-nome").textContent =
      recebedor.nome || "";
    document.getElementById("mp-pix-recebedor-detalhe").textContent =
      [recebedor.cidade, recebedor.conta
        ? "conta Mercado Pago " + recebedor.conta : ""]
        .filter(Boolean).join(" · ");
  }
  if (modal) modal.scrollTop = 0;
  const qr = document.getElementById("mp-pix-qr");
  if (dados.pix.qr_code_base64) {
    qr.src = "data:image/png;base64," + dados.pix.qr_code_base64;
    qr.classList.remove("oculto");
  } else qr.classList.add("oculto");
  document.getElementById("mp-pix-copia").value =
    dados.pix.qr_code || "";
  const status = document.getElementById("mp-pix-status");
  status.textContent = dados.mensagem || "";
  iniciarPollingMP(dados, status);
}
function iniciarPollingMP(dados, status) {
  /* Polling SEM sobreposição: só agenda a próxima consulta
     depois que a anterior respondeu (intervalo fixo disparava
     várias em voo e cada approved repetia sucesso/push).
     Para de vez ao aprovar/expirar/fechar/recusar. */
  pararPollingMP();
  const geracao = mpPollingGeracao;
  const consultar = async () => {
    if (geracao !== mpPollingGeracao) return;
    if (mpExpiraEm && Date.now() / 1000 > mpExpiraEm) {
      expirarPagamentoMP();
      return;
    }
    try {
      const conf = await api("/api/loja/pagamento/"
                             + dados.pagamento_id);
      if (geracao !== mpPollingGeracao) return;  // já parou
      if (conf.ok) {
        pararPollingMP();
        pararContadorExpiracaoMP();
        compraConcluida(conf);
        return;
      } else if (conf.expirado
                 || conf.status_pagamento === "expired") {
        expirarPagamentoMP(conf.mensagem);
        return;
      } else if (conf.status_pagamento
                 && !["pending", "in_process"]
                   .includes(conf.status_pagamento)) {
        pararPollingMP();
        pararContadorExpiracaoMP();
        pagamentoGerado = false;
        mostrarBotaoPagar();
        if (status) status.textContent = conf.mensagem || "";
        else document.getElementById("modal-erro").textContent =
          conf.mensagem || "";
        return;
      }
    } catch { /* rede piscou: tenta de novo no próximo giro */ }
    if (geracao === mpPollingGeracao)
      mpPolling = setTimeout(consultar, 4000);
  };
  mpPolling = setTimeout(consultar, 4000);
}

function compraConcluida(dados) {
  pararPollingMP();
  pararContadorExpiracaoMP();
  const pagamentoId = String(dados.pagamento_id
    || dados.referencia || chaveConfirmacao || "");
  if (pagamentoId && !marcarPagamentoAprovadoVisto(pagamentoId)) {
    /* Approved repetido do mesmo pagamento: só sincroniza o
       saldo em silêncio — sem animação, som, moedas nem push. */
    if (dados.conta) window.CONTA = dados.conta;
    const saldo = Number(dados.saldo
      ?? dados.conta?.perfil?.saldo ?? 0);
    atualizarSaldoTopo(saldo);
    return;
  }
  cancelarTimersSucesso();
  pagamentoAprovado = true;
  pagamentoGerado = false;
  pagamentoExpirado = false;

  window.CONTA = dados.conta;
  preencherDadosCompraSalvos(true);
  pintarMeuAvatar();
  if (dados.carteira && typeof pintarCarteira === "function") {
    pintarCarteira(dados.carteira);
  }
  atualizarPainelCompra();
  const saldoAgora = Number(dados.saldo
    ?? dados.conta?.perfil?.saldo
    ?? dados.carteira?.saldo_carteira_centavos ?? 0);
  atualizarSaldoTopo(saldoAgora);
  atualizarCarteiraTopo(
    dados.carteira?.saldo_carteira_centavos ?? saldoAgora);
  document.dispatchEvent(new CustomEvent("saldo-atualizado", {
    detail: { saldo_centavos: saldoAgora },
  }));
  if (typeof carregarEstado === "function") {
    carregarEstado().catch(() => {});
  }

  const entrou = Number(dados.preco_centavos
    || compraPendente?.totalCentavos || 0);
  const mensagem = entrou > 0
    ? `+${fmtBRL(entrou)} entrou no seu saldo`
    : "Saldo creditado na sua conta";
  const sucesso = document.getElementById("modal-sucesso");
  document.getElementById("modal-sucesso-mensagem").textContent = mensagem;
  document.getElementById("modal-sucesso-saldo").textContent =
    `Saldo agora: ${fmtBRL(saldoAgora)}`;
  sucesso.classList.remove("oculto");
  const sucessoLoja = document.getElementById("sucesso-loja");
  if (sucessoLoja) {
    sucessoLoja.textContent = `👍 Pagamento aprovado. ${mensagem}.`;
    sucessoLoja.classList.remove("oculto");
  }
  document.getElementById("erro-loja").textContent = "";
  document.getElementById("modal-erro").textContent = "";
  const checkout = document.querySelector(".checkout-caixa");
  checkout?.classList.remove("pix-gerado");
  checkout?.classList.add("pagamento-aprovado");
  if (checkout) checkout.scrollTop = 0;
  const btnConcluida = document.getElementById("modal-confirmar");
  btnConcluida.disabled = true;
  btnConcluida.textContent = "Pagamento aprovado";
  document.getElementById("modal-cancelar").disabled = true;

  chuvaDeMoedas();
  somPagamentoAprovado();
  if (typeof notificarPagamentoAprovado === "function")
    notificarPagamentoAprovado(entrou, pagamentoId,
                               dados.metodo || metodoMP);
  if (navigator.vibrate) navigator.vibrate([80, 40, 120]);

  /* Mostra o 👍, depois sucesso e checkout desaparecem juntos;
     a Carteira fica aberta já com o saldo novo no header. */
  sucessoTimer = setTimeout(() => {
    document.getElementById("modal-compra")
      ?.classList.add("desaparecendo");
    sucessoFechamentoTimer = setTimeout(() => fecharModal(true), 380);
  }, 2300);
}

async function confirmarCompra(formDataMP = null) {
  if (!compraPendente || comprando) return;
  // Toque do Pagar é o gesto p/ pedir permissão do push.
  if (typeof prepararNotificacoesPagamento === "function")
    prepararNotificacoesPagamento();   // clique duplo não compra 2x
  pagamentoExpirado = false;
  comprando = true;
  const confirmar = document.getElementById("modal-confirmar");
  const cancelar = document.getElementById("modal-cancelar");
  const erroModal = document.getElementById("modal-erro");
  confirmar.disabled = true;
  cancelar.disabled = true;
  confirmar.textContent = "Processando pagamento…";
  erroModal.textContent = "";
  try {
    let mesa = {};
    try { mesa = JSON.parse(localStorage.getItem("poker-mesa") || "{}"); } catch {}
    const itens = {};
    compraPendente.itens.forEach((i) => { itens[i.id] = i.quantidade; });
    const nome = document.getElementById("pag-nome")?.value.trim() || "";
    const cpf = document.getElementById("pag-cpf")?.value.trim() || "";
    const telefone = document.getElementById("pag-telefone")?.value.trim() || "";
    const dadosSalvos = window.CONTA?.carteira?.dados_compra;
    const cpfDoBanco = Boolean(dadosSalvos?.cpf_salvo
      || dadosSalvos?.cpf_mascarado);
    if (nome.split(/\s+/).filter(Boolean).length < 2
        || (!cpfDoBanco && cpf.replace(/\D/g, "").length !== 11)
        || telefone.replace(/\D/g, "").length < 10) {
      throw new Error("Preencha nome completo, CPF e telefone com DDD pra gerar o pagamento.");
    }
    const dados = await apiPost("/api/loja/comprar", {
      ...(compraPendente.valorCentavos
        ? { valor_centavos: compraPendente.valorCentavos } : { itens }),
      ...(formDataMP ? { pagamento_mp: formDataMP } : {}),
      nome, cpf, telefone, metodo_pagamento: metodoMP,
      codigo_afiliado: document.getElementById("pag-afiliado")?.value.trim().toUpperCase() || "",
      conta_mp: contaMP,
      // deviceId do Mercado Pago (security.js v2 na página):
      // vai junto na criação do pagamento, antifraude MP.
      device_id: window.MP_DEVICE_SESSION_ID || "",
      code: mesa.code,
      player_id: mesa.player_id,
      chave_idempotencia: chaveConfirmacao,
    });
    if (!dados.ok) {
      /* Pix pendente ou recusado: nenhum saldo creditado. */
      if (dados.conta) window.CONTA = dados.conta;
      if (dados.pix) mostrarPixMP(dados);
      else if (["pending", "in_process"]
                 .includes(dados.status_pagamento)
               && dados.pagamento_id) {
        pagamentoGerado = true;
        iniciarContadorExpiracaoMP(dados);
        erroModal.textContent = dados.mensagem
          || "Pagamento aguardando aprovação.";
        iniciarPollingMP(dados, null);
      } else erroModal.textContent = dados.mensagem
        || "Pagamento não aprovado.";
      mostrarBotaoPagar();
      return dados;
    }
    compraConcluida(dados);
    return dados;
  } catch (err) {
    // Saldo insuficiente ou outro erro: modal continua aberto, a
    // escolha não se perde e nenhum saldo foi creditado.
    erroModal.textContent = err.message;
    mostrarBotaoPagar();
  } finally {
    comprando = false;
    cancelar.disabled = false;
    mostrarBotaoPagar();
    atualizarPainelCompra();
  }
}

document.addEventListener("DOMContentLoaded", () => {
  atualizarPainelCompra();
  preencherDadosCompraSalvos();
  const campoCpf = document.getElementById("pag-cpf");
  campoCpf?.addEventListener("input", (e) => {
    if (e.target.readOnly) return;
    const digitos = e.target.value.replace(/\D/g, "").slice(0, 11);
    e.target.value = digitos
      .replace(/(\d{3})(\d)/, "$1.$2")
      .replace(/(\d{3})(\d)/, "$1.$2")
      .replace(/(\d{3})(\d{1,2})$/, "$1-$2");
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
  document.getElementById("mp-pix-copiar")
    ?.addEventListener("click", async () => {
      const campo = document.getElementById("mp-pix-copia");
      try { await navigator.clipboard.writeText(campo.value); }
      catch { campo.select(); document.execCommand("copy"); }
      document.getElementById("mp-pix-status").textContent =
        "Código Pix copiado. Pague e aguarde aprovar.";
      const btnCopiar = document.getElementById("mp-pix-copiar");
      if (btnCopiar) {
        btnCopiar.textContent = "Copiado ✓";
        setTimeout(() => { btnCopiar.textContent = "Copiar código Pix"; }, 2500);
      }
    });
  document.getElementById("modal-cancelar")
    ?.addEventListener("click", fecharModal);
  document.querySelectorAll("[data-metodo-mp]").forEach((btn) =>
    btn.addEventListener("click", () => selecionarMetodoMP(btn.dataset.metodoMp)));
  document.querySelectorAll("[data-conta-mp]").forEach((btn) =>
    btn.addEventListener("click", () => selecionarContaMP(btn)));
  document.getElementById("modal-confirmar")
    ?.addEventListener("click", () => {
      mostrarBotaoPagar();
      if (!window.MP_ATIVO) return confirmarCompra();
      if (metodoMP === "pix") {
        return confirmarCompra({ payment_method_id: "pix" });
      }
      const caixa = document.getElementById("mp-brick");
      caixa?.scrollIntoView({ behavior: "smooth", block: "center" });
      document.getElementById("modal-erro").textContent = mpBrickPronto
        ? "Preencha o cartão no formulário do Mercado Pago acima e toque em Pagar dentro dele — ou volte para Pix e use este botão."
        : "Formulário de cartão do Mercado Pago ainda não carregou. Veja o erro acima ou volte para Pix e use este botão.";
    });
  document.getElementById("modal-compra")?.addEventListener("click", (e) => {
    if (e.target.id === "modal-compra") fecharModal();
  });
});

/* Afiliado: link ?afiliado=CODIGO preenche o checkout; botão gera código/link. */
(() => {
  const params = new URLSearchParams(location.search);
  const doLink = (params.get("afiliado") || "").toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
  if (doLink) localStorage.setItem("poker-afiliado", doLink);
  const salvo = doLink || localStorage.getItem("poker-afiliado") || "";
  const campo = document.getElementById("pag-afiliado");
  if (campo && salvo) campo.value = salvo;
  const btn = document.getElementById("btn-afiliado");
  if (!btn) return;
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const dados = await apiPost("/api/conta/afiliado", {});
      document.getElementById("afiliado-codigo").textContent = dados.codigo;
      document.getElementById("afiliado-link").value = dados.link;
      document.getElementById("afiliado-whatsapp").href =
        "https://wa.me/?text=" + encodeURIComponent(
          "Joga Poker comigo! Deposita com meu código de afiliado " +
          dados.codigo + " que nós dois ganhamos 50% do valor: " + dados.link);
      document.getElementById("afiliado-area").classList.remove("oculto");
    } catch (err) {
      document.getElementById("afiliado-feedback").textContent = err.message;
      document.getElementById("afiliado-area").classList.remove("oculto");
    } finally { btn.disabled = false; }
  });
  document.getElementById("afiliado-copiar")?.addEventListener("click", async () => {
    const link = document.getElementById("afiliado-link").value;
    try { await navigator.clipboard.writeText(link); }
    catch { document.getElementById("afiliado-link").select(); document.execCommand("copy"); }
    document.getElementById("afiliado-feedback").textContent = "Link copiado ✓";
  });
})();
