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
let mpBrickPronto = false;
let mpBrickTimer = null;
let pagamentoGerado = false;
let pagamentoExpirado = false;
let mpExpiracaoTimer = null;
let mpExpiraEm = 0;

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
   preenchida (CPF só mascarado). Editável: digitou por cima,
   vale o novo. Só preenche campo vazio, sem apagar edição. */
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
  /* CPF: inteiro salvo no banco = tela mostra só a máscara e o
     pagamento usa o banco, sem pedir. Só máscara antiga sem
     inteiro em lugar nenhum = campo VAZIO editável p/ digitar o
     inteiro uma vez (máscara ocupando o campo travava a digitação
     no celular, maxlength cheio). */
  const campoCpf = document.getElementById("pag-cpf");
  if (campoCpf) {
    campoCpf.inputMode = "numeric";
    campoCpf.autocomplete = "off";
    if (dados.cpf_salvo) {
      if (forcar || !campoCpf.value.trim()
          || campoCpf.value.includes("*")) {
        campoCpf.value = dados.cpf_mascarado || "";
      }
      campoCpf.placeholder = "000.000.000-00";
    } else if (dados.cpf_mascarado) {
      if (campoCpf.value.includes("*")) campoCpf.value = "";
      campoCpf.placeholder =
        "Digite seu CPF inteiro (só desta vez)";
    }
  }
  const aviso = document.getElementById("dados-salvos-aviso");
  if (aviso) {
    aviso.textContent = dados.cpf_salvo
      ? "✓ Dados salvos na sua conta — pode editar."
      : "Digite o CPF inteiro uma única vez para ficar salvo; "
        + "nas próximas compras não precisa digitar de novo.";
    aviso.classList.remove("oculto");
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

function fecharModal() {
  if (comprando) return;             // não fecha no meio da confirmação
  if (mpPolling) { clearInterval(mpPolling); mpPolling = null; }
  pararContadorExpiracaoMP();
  if (mpBrickTimer) { clearTimeout(mpBrickTimer); mpBrickTimer = null; }
  mpBrickPronto = false;
  if (mpBrick) { try { mpBrick.unmount(); } catch {} mpBrick = null; }
  document.getElementById("modal-compra")?.classList.add("oculto");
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
    confirmar.textContent = "Compra concluída";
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
  if (mpPolling) { clearInterval(mpPolling); mpPolling = null; }
  pagamentoGerado = false;
  pagamentoExpirado = true;
  document.getElementById("mp-pix")?.classList.add("oculto");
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
function selecionarMetodoMP(metodo) {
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
  document.getElementById("modal-sucesso").classList.add("oculto");
  document.getElementById("modal-erro").textContent = "";
  metodoMP = "pix";
  pagamentoGerado = false;
  pagamentoExpirado = false;
  pararContadorExpiracaoMP();
  document.getElementById("mp-pix")?.classList.add("oculto");
  mostrarBotaoPagar();
  document.getElementById("mp-pix-copiar")
    ?.addEventListener("click", async () => {
      const campo = document.getElementById("mp-pix-copia");
      try { await navigator.clipboard.writeText(campo.value); }
      catch { campo.select(); document.execCommand("copy"); }
      document.getElementById("mp-pix-status").textContent =
        "Código Pix de teste copiado. Pague e aguarde aprovar.";
    });
  document.querySelectorAll("[data-metodo-simulado]").forEach((btn) =>
    btn.addEventListener("click", () => {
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
  if (window.MP_ATIVO) selecionarMetodoMP("pix");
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
        + "Confira a public key de teste ou pague no Pix pelo botão abaixo.";
      mostrarBotaoPagar();
    }
  }, 12000);
  try {
    if (typeof MercadoPago === "undefined") {
      throw new Error("SDK do Mercado Pago não carregou (sdk.mercadopago.com/js/v2).");
    }
    const mp = new MercadoPago(window.MP_PUBLIC_KEY_TESTE,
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
      + ". Confira a public key de teste ou pague no Pix pelo botão abaixo.";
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
  /* Polling: consulta o servidor, que consulta o MP; saldo só
     cai no approved. Para sozinho ao aprovar/expirar/fechar. */
  if (mpPolling) clearInterval(mpPolling);
  mpPolling = setInterval(async () => {
    if (mpExpiraEm && Date.now() / 1000 > mpExpiraEm) {
      expirarPagamentoMP();
      return;
    }
    try {
      const conf = await api("/api/loja/pagamento/"
                             + dados.pagamento_id);
      if (conf.ok) {
        clearInterval(mpPolling); mpPolling = null;
        pararContadorExpiracaoMP();
        compraConcluida(conf);
      } else if (conf.expirado
                 || conf.status_pagamento === "expired") {
        expirarPagamentoMP(conf.mensagem);
      } else if (conf.status_pagamento
                 && !["pending", "in_process"]
                   .includes(conf.status_pagamento)) {
        clearInterval(mpPolling); mpPolling = null;
        pararContadorExpiracaoMP();
        pagamentoGerado = false;
        mostrarBotaoPagar();
        if (status) status.textContent = conf.mensagem || "";
        else document.getElementById("modal-erro").textContent =
          conf.mensagem || "";
      }
    } catch { /* rede piscou: tenta de novo no próximo giro */ }
  }, 4000);
}

function compraConcluida(dados) {
  window.CONTA = dados.conta;
  preencherDadosCompraSalvos(true);
  const sucesso = document.getElementById("modal-sucesso");
  sucesso.textContent = dados.mensagem;
  sucesso.classList.remove("oculto");
  const sucessoLoja = document.getElementById("sucesso-loja");
  if (sucessoLoja) {
    sucessoLoja.textContent = dados.mensagem;
    sucessoLoja.classList.remove("oculto");
  }
  document.getElementById("erro-loja").textContent = "";
  const btnConcluida = document.getElementById("modal-confirmar");
  btnConcluida.classList.remove("oculto");
  btnConcluida.disabled = true;
  btnConcluida.textContent = "Compra concluída";
  document.getElementById("mp-pix-copiar")
    ?.addEventListener("click", async () => {
      const campo = document.getElementById("mp-pix-copia");
      try { await navigator.clipboard.writeText(campo.value); }
      catch { campo.select(); document.execCommand("copy"); }
      document.getElementById("mp-pix-status").textContent =
        "Código Pix de teste copiado. Pague e aguarde aprovar.";
    });
  document.getElementById("modal-cancelar").textContent = "Fechar";
  pintarMeuAvatar();
  if (dados.carteira && typeof pintarCarteira === "function") {
    pintarCarteira(dados.carteira);
  }
  if (typeof carregarEstado === "function") {
    carregarEstado().catch(() => {});
  }
  chuvaDeMoedas();
  somCurto(1320);
  atualizarPainelCompra();
}

async function confirmarCompra(formDataMP = null) {
  if (!compraPendente || comprando) return;   // clique duplo não compra 2x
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
    const cpfDoBanco = Boolean(dadosSalvos?.cpf_salvo)
      && (!cpf || cpf.includes("*"));
    if (nome.split(/\s+/).filter(Boolean).length < 2
        || (!cpfDoBanco && cpf.replace(/\D/g, "").length !== 11)
        || telefone.replace(/\D/g, "").length < 10) {
      if (!cpfDoBanco && cpf.replace(/\D/g, "").length !== 11) {
        const campoCpf = document.getElementById("pag-cpf");
        if (campoCpf?.value.includes("*")) campoCpf.value = "";
        campoCpf?.focus();
      }
      throw new Error(dadosSalvos?.cpf_mascarado && !dadosSalvos?.cpf_salvo
        ? "Digite o CPF inteiro uma única vez para ficar salvo; nas próximas compras não precisa digitar de novo."
        : "Preencha nome completo, CPF e telefone com DDD pra gerar o pagamento.");
    }
    const dados = await apiPost("/api/loja/comprar", {
      ...(compraPendente.valorCentavos
        ? { valor_centavos: compraPendente.valorCentavos } : { itens }),
      ...(formDataMP ? { pagamento_mp: formDataMP } : {}),
      nome, cpf, telefone,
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
        || "Pagamento de teste não aprovado.";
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
  // CPF: máscara antiga sem inteiro no banco limpa ao tocar e
  // digita livre (teclado numérico, formata 000.000.000-00).
  // Com inteiro salvo, tocar e digitar troca por um novo.
  const campoCpf = document.getElementById("pag-cpf");
  campoCpf?.addEventListener("focus", (e) => {
    if (e.target.value.includes("*")
        && !window.CONTA?.carteira?.dados_compra?.cpf_salvo) {
      e.target.value = "";
    } else if (e.target.value.includes("*")) {
      e.target.select();
    }
  });
  campoCpf?.addEventListener("input", (e) => {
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
        "Código Pix de teste copiado. Pague e aguarde aprovar.";
    });
  document.getElementById("modal-cancelar")
    ?.addEventListener("click", fecharModal);
  document.querySelectorAll("[data-metodo-mp]").forEach((btn) =>
    btn.addEventListener("click", () => selecionarMetodoMP(btn.dataset.metodoMp)));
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
