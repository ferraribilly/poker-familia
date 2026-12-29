/* ============================================================
   admin.js — Painel administrador (/admin).
   Login próprio (separado do jogador), lista de jogadores com
   um saldo só em R$, ajuste e auditoria.
   Não usa o api() do comum.js porque 401 aqui volta para /admin,
   não para o login dos jogadores.
   ============================================================ */
"use strict";

async function apiAdmin(caminho, corpo) {
  const resp = await fetch(caminho, {
    method: corpo === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" },
    body: corpo === undefined ? undefined : JSON.stringify(corpo || {}),
  });
  const dados = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(dados.error || "Algo deu errado. Tente de novo.");
  return dados;
}

/* ---------- entrada do painel (senha fixa) ---------- */
const formEntrar = $("#form-admin-entrar");
if (formEntrar) {
  formEntrar.addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = $("#erro-admin");
    erro.textContent = "";
    try {
      await apiAdmin("/api/admin/entrar", { senha: $("#admin-senha").value });
      location.href = "/admin";
    } catch (err) { erro.textContent = err.message; }
  });
}
/* ---------- painel ---------- */
const caixaJogadores = $("#admin-jogadores");
if (caixaJogadores) {
  let jogadores = [];
  let pendente = null;   // ação aguardando confirmação no card

  const rotuloCampo = { saldo: "Saldo" };

  function valorDigitado(texto, campo) {
    /* Valor em reais no modelo brasileiro (10,50) -> centavos. */
    const limpo = String(texto || "").replace(/[R$\s]/g, "");
    if (!limpo) return null;
    const numero = Number(limpo.replace(/\./g, "").replace(",", "."));
    if (!isFinite(numero) || numero <= 0) return null;
    return Math.round(numero * 100);
  }

  function resumoValor(campo, valor) {
    return fmtBRL(valor) + " de saldo";
  }

  function pintarTotais(totais) {
    $("#admin-totais").innerHTML = [
      ["Jogadores", fmt(totais.jogadores)],
      ["Saldo total", fmtBRL(totais.carteira_centavos)],
      ["Bloqueados", fmt(totais.bloqueados)],
    ].map(([rotulo, valor]) =>
      `<div class="stat"><strong>${valor}</strong><small>${rotulo}</small></div>`
    ).join("");
  }

  function pintarConfiguracao(configuracao) {
    const caixa = $("#admin-configuracao");
    if (!caixa) return;
    const mp = configuracao?.mercadopago;
    if (!mp) {
      caixa.innerHTML = `<p class="texto">Configuração indisponível.</p>`;
      return;
    }
    const variaveis = (mp.variaveis || []).map((v) => `
      <div class="admin-config-linha">
        <code>${escapar(v.nome)}</code>
        <span class="admin-estado ${v.configurada ? "verde" : "vermelho"}">
          ${v.configurada ? "Configurada" : "Faltando"}${
            v.fonte ? " · " + escapar(v.fonte) : ""}</span>
      </div>`).join("");
    caixa.innerHTML = `
      <div class="admin-config-linha">
        <strong>Mercado Pago</strong>
        <span class="admin-estado ${mp.ativo ? "verde" : "vermelho"}">
          ${escapar(mp.modo_rotulo || mp.modo)}</span>
      </div>
      ${variaveis}
      <div class="admin-config-linha admin-config-webhook">
        <strong>Webhook</strong>
        <code>${escapar(mp.webhook_url || "")}</code>
      </div>
      <p class="texto">${mp.ativo
        ? "Compra de saldo pelo Mercado Pago em modo teste; o webhook continua no seu servidor."
        : "Sem as credenciais (ambiente ou salvas abaixo), a compra de saldo continua simulada."}
        Os valores nunca aparecem aqui.</p>
      <div class="admin-config-mp">
        <label>Colar retorno/credenciais do Mercado Pago (teste)
          <textarea id="admin-mp-texto" rows="4" autocomplete="off"
            spellcheck="false"
            placeholder="Cole aqui o retorno com access_token e public_key"></textarea>
        </label>
        <div class="admin-config-mp-acoes">
          <button class="btn-mini dourado" type="button"
                  id="btn-admin-mp-salvar">Salvar credenciais</button>
          <label class="btn-mini admin-mp-upload">Enviar .txt
            <input id="admin-mp-arquivo" type="file" accept=".txt,text/plain" hidden>
          </label>
          ${mp.salvas_no_banco ? `<button class="btn-mini" type="button"
                  id="btn-admin-mp-apagar">Apagar salvas no banco</button>` : ""}
        </div>
        <p class="texto">Fica salvo cifrado no banco (Mongo) e só é
          usado se as variáveis do Render faltarem.${
          mp.salvas_em_br ? " Salvas em " + escapar(mp.salvas_em_br) + "." : ""}</p>
        <p id="erro-admin-mp" class="erro" role="alert"></p>
      </div>`;
  }

  function pintarAuditoria(auditoria) {
    const caixa = $("#admin-auditoria");
    if (!auditoria || !auditoria.length) {
      caixa.innerHTML = `<p class="texto">Nenhum ajuste registrado ainda.</p>`;
      return;
    }
    caixa.innerHTML = auditoria.map((item) => `
      <div class="admin-auditoria-item">
        <div><strong>${escapar(item.descricao)}</strong>
        ${item.motivo ? `<div class="texto">Motivo: ${escapar(item.motivo)}</div>` : ""}
        </div>
        <small>${escapar(item.quando_br || "")}</small>
      </div>`).join("");
  }

  let aberto = "";   // usuário do jogador com dados abertos

  function linhaHistorico(item) {
    const compra = item.tipo === "compra_saldo";
    const valor = (item.valor_centavos >= 0 ? "+" : "−")
      + fmtBRL(Math.abs(item.valor_centavos));
    const extra = [
      item.saque_id ? `ID ${item.saque_id}` : "",
      item.chave_pix_mascarada ? `chave ${item.chave_pix_mascarada}` : "",
      item.cpf_mascarado ? `CPF ${item.cpf_mascarado}` : "",
      item.telefone_mascarado ? `tel. ${item.telefone_mascarado}` : "",
    ].filter(Boolean).join(" · ");
    return `<div class="admin-historico-item">
      <span class="admin-historico-tipo ${compra ? "verde" : "vermelho"}">
        ${compra ? "Compra" : "Saque Pix"}</span>
      <div class="admin-historico-info">
        <strong>${valor}</strong>
        <small>${escapar(item.quando_br || "")}${extra ? " · " + escapar(extra) : ""}</small>
      </div></div>`;
  }

  function detalhesJogador(j) {
    const dados = [
      ["Nome", j.nome], ["E-mail/usuário", j.usuario],
      ["Saldo", fmtBRL(j.fichas)],
      ["Estado", j.bloqueada ? "Bloqueada" : "Ativa"],
      ["Cadastrado em", j.criada_em_br || "—"],
      ["Última atividade", j.ultima_atividade_br || "—"],
      ["Na mesa", j.sala ? `${j.sala} (${j.fase})` : "Não"],
      ["CPF (mascarado)", j.cpf_mascarado || "Não cadastrado"],
      ["Telefone (mascarado)", j.telefone_mascarado || "Não cadastrado"],
      ["Chave Pix (mascarada)",
       j.chave_pix_mascarada
         ? `${j.chave_pix_mascarada}${j.chave_pix_tipo ? " (" + j.chave_pix_tipo + ")" : ""}`
         : "Não cadastrada"],
    ];
    const historico = (j.historico || []).length
      ? j.historico.map(linhaHistorico).join("")
      : `<p class="texto">Nenhuma compra ou saque ainda.</p>`;
    return `<div class="admin-detalhes">
      <div class="admin-dados">${dados.map(([rotulo, valor]) => `
        <div><small>${escapar(rotulo)}</small>
        <strong>${escapar(String(valor))}</strong></div>`).join("")}
      </div>
      ${j.bloqueada && j.bloqueio_motivo ? `<div class="admin-bloqueio-motivo">
        <strong>Motivo do bloqueio:</strong> ${escapar(j.bloqueio_motivo)}
        ${j.bloqueio_em_br ? `<br><small>${escapar(j.bloqueio_em_br)}</small>` : ""}
      </div>` : ""}
      <h3>Histórico de compra e saque</h3>
      <div class="admin-historico">${historico}</div>
      <div class="admin-ajuste">
        <label>Ajustar
          <select class="admin-campo">
            <option value="saldo">Saldo (R$)</option>
          </select></label>
        <label>Operação
          <select class="admin-operacao">
            <option value="adicionar">Adicionar</option>
            <option value="retirar">Retirar</option>
          </select></label>
        <label>Valor
          <input class="admin-valor" inputmode="decimal"
                 placeholder="Ex.: 10,00"></label>
        <button class="btn-mini dourado admin-aplicar" type="button">
          ${icone("check")} Aplicar ajuste</button>
      </div>
      <div class="admin-conta-acoes">
        <button class="btn-mini admin-bloquear" type="button">
          ${icone("lock")} ${j.bloqueada ? "Desbloquear conta" : "Bloquear conta"}</button>
        <button class="btn-mini admin-reset" type="button">
          ${icone("refresh")} Redefinir senha</button>
      </div>
    </div>`;
  }

  function pintarJogadores() {
    const busca = ($("#admin-busca").value || "").trim().toLowerCase();
    const visiveis = jogadores.filter((j) =>
      !busca || j.nome.toLowerCase().includes(busca)
      || j.usuario.toLowerCase().includes(busca));
    if (!visiveis.length) {
      caixaJogadores.innerHTML = jogadores.length
        ? `<p class="texto">Nenhum jogador encontrado para essa busca.</p>`
        : `<p class="texto">Nenhum jogador cadastrado ainda.</p>`;
      return;
    }
    caixaJogadores.innerHTML = visiveis.map((j) => `
    <article class="admin-jogador ${j.bloqueada ? "bloqueado" : ""}"
             data-usuario="${escapar(j.usuario)}">
      <button class="admin-jogador-topo admin-abrir" type="button"
              aria-expanded="${aberto === j.usuario}">
        <span class="admin-avatar">${avatarHtml(j)}</span>
        <span class="admin-jogador-info">
          <strong>${escapar(j.nome)}</strong>
          <small>${escapar(j.usuario)}</small>
        </span>
        <span class="admin-linha-saldo">
          <small>Saldo</small><strong>${fmtBRL(j.fichas)}</strong>
        </span>
        <span class="admin-estado ${j.bloqueada ? "vermelho" : "verde"}">
          ${j.bloqueada ? "Bloqueada" : "Ativa"}</span>
        <span class="admin-seta" aria-hidden="true">${aberto === j.usuario ? "▴" : "▾"}</span>
      </button>
      ${aberto === j.usuario ? detalhesJogador(j) : ""}
    </article>`).join("");
  }

  async function carregar() {
    try {
      const dados = await apiAdmin("/api/admin/jogadores");
      jogadores = dados.jogadores;
      pintarTotais(dados.totais);
      pintarConfiguracao(dados.configuracao);
      pintarJogadores();
      pintarAuditoria(dados.auditoria);
    } catch (err) {
      $("#erro-admin").textContent = err.message;
    }
  }

  /* Confirmação: toda alteração passa por este card antes. */
  function pedirConfirmacao(acao) {
    pendente = acao;
    $("#admin-confirmar-texto").textContent = acao.resumo;
    $("#admin-confirmar-motivo-rotulo").firstChild.textContent =
      acao.motivoObrigatorio
        ? "Motivo real do bloqueio (obrigatório — aparece para o jogador)"
        : "Motivo (opcional)";
    $("#admin-confirmar-motivo").placeholder = acao.motivoObrigatorio
      ? "Escreva o motivo real do bloqueio"
      : "Ex.: acerto da resenha de sábado";
    $("#admin-confirmar-motivo").value = "";
    $("#erro-admin-confirmar").textContent = "";
    $("#btn-admin-confirmar").textContent = "Confirmar";
    $("#btn-admin-cancelar").textContent = "Cancelar";
    $("#admin-confirmar").classList.remove("oculto");
    document.body.classList.add("sem-rolagem");
  }
  function fecharConfirmacao() {
    pendente = null;
    $("#admin-confirmar").classList.add("oculto");
    document.body.classList.remove("sem-rolagem");
  }
  $("#btn-admin-cancelar").addEventListener("click", fecharConfirmacao);
  $("#btn-admin-confirmar").addEventListener("click", async () => {
    if (!pendente) { fecharConfirmacao(); return; }
    const erro = $("#erro-admin-confirmar");
    erro.textContent = "";
    const motivo = $("#admin-confirmar-motivo").value.trim();
    if (pendente.motivoObrigatorio && !motivo) {
      erro.textContent = "Escreva o motivo real do bloqueio. " +
        "Ele aparece na página de bloqueio do jogador.";
      $("#admin-confirmar-motivo").focus();
      return;
    }
    try {
      const corpo = { ...pendente.corpo, motivo };
      const dados = await apiAdmin(pendente.url, corpo);
      if (dados.senha_temporaria) {
        /* Mostrada uma única vez, aqui no card. */
        $("#admin-confirmar-texto").innerHTML =
          `${escapar(dados.mensagem)}<br><strong class="admin-temporaria">` +
          `${escapar(dados.senha_temporaria)}</strong>`;
        $("#btn-admin-confirmar").textContent = "Anotei, fechar";
        $("#btn-admin-cancelar").textContent = "Fechar";
        pendente = null;
        pintarAuditoria(dados.auditoria);
        return;
      }
      fecharConfirmacao();
      toast(dados.mensagem);
      await carregar();
    } catch (err) { erro.textContent = err.message; }
  });

  caixaJogadores.addEventListener("click", (e) => {
    const card = e.target.closest(".admin-jogador");
    if (!card) return;
    const jogador = jogadores.find((j) => j.usuario === card.dataset.usuario);
    if (!jogador) return;
    if (e.target.closest(".admin-abrir")) {
      aberto = aberto === jogador.usuario ? "" : jogador.usuario;
      pintarJogadores();
      return;
    }
    if (e.target.closest(".admin-aplicar")) {
      const campo = card.querySelector(".admin-campo").value;
      const operacao = card.querySelector(".admin-operacao").value;
      const valor = valorDigitado(card.querySelector(".admin-valor").value, campo);
      if (valor === null) {
        toast("Digite o valor em reais, por exemplo 10,00.");
        return;
      }
      const resumo = `${operacao === "adicionar" ? "Adicionar" : "Retirar"} ` +
          `${resumoValor(campo, valor)} ` +
          `${operacao === "adicionar" ? "para" : "de"} ${jogador.nome} ` +
          `em ${rotuloCampo[campo]}? O jogador vê o saldo novo na hora.`;
      pedirConfirmacao({
        url: "/api/admin/ajustar", resumo,
        corpo: { usuario: jogador.usuario, campo, operacao, valor },
      });
    } else if (e.target.closest(".admin-bloquear")) {
      pedirConfirmacao({
        url: "/api/admin/bloquear",
        resumo: jogador.bloqueada
          ? `Desbloquear a conta de ${jogador.nome}? Ela volta a entrar normalmente e o motivo do bloqueio é limpo.`
          : `Bloquear a conta de ${jogador.nome}? Ela cai na página de bloqueio com o motivo que você escrever abaixo e não entra até você desbloquear.`,
        motivoObrigatorio: !jogador.bloqueada,
        corpo: { usuario: jogador.usuario, bloquear: !jogador.bloqueada },
      });
    } else if (e.target.closest(".admin-reset")) {
      pedirConfirmacao({
        url: "/api/admin/redefinir-senha",
        resumo: `Redefinir a senha de ${jogador.nome}? Uma senha ` +
          "temporária nova é gerada e mostrada uma única vez; a " +
          "senha antiga para de funcionar na hora.",
        corpo: { usuario: jogador.usuario },
      });
    }
  });

  $("#admin-busca").addEventListener("input", pintarJogadores);
  $("#btn-admin-sair").addEventListener("click", async () => {
    await apiAdmin("/api/admin/sair", {}).catch(() => {});
    location.href = "/admin";
  });

  const caixaConfig = $("#admin-configuracao");
  if (caixaConfig) {
    caixaConfig.addEventListener("click", async (e) => {
      const erro = $("#erro-admin-mp");
      const mostrarErro = (msg) => { if (erro) erro.textContent = msg; };
      try {
        if (e.target.closest("#btn-admin-mp-salvar")) {
          const texto = $("#admin-mp-texto").value;
          if (!texto.trim()) {
            mostrarErro("Cole o retorno do Mercado Pago primeiro.");
            return;
          }
          const dados = await apiAdmin(
            "/api/admin/configuracao/mercadopago", { texto });
          toast(dados.mensagem);
          await carregar();
        } else if (e.target.closest("#btn-admin-mp-apagar")) {
          const dados = await apiAdmin(
            "/api/admin/configuracao/mercadopago/apagar", {});
          toast(dados.mensagem);
          await carregar();
        }
      } catch (err) { mostrarErro(err.message); }
    });
    caixaConfig.addEventListener("change", async (e) => {
      if (e.target.id !== "admin-mp-arquivo") return;
      const arquivo = e.target.files && e.target.files[0];
      if (!arquivo) return;
      const erro = $("#erro-admin-mp");
      try {
        if (arquivo.size > 64 * 1024) {
          throw new Error("Arquivo grande demais (máximo 64 KB).");
        }
        const form = new FormData();
        form.append("arquivo", arquivo);
        const resp = await fetch("/api/admin/configuracao/mercadopago",
                                 { method: "POST", body: form });
        const dados = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(dados.error || "Algo deu errado.");
        toast(dados.mensagem);
        await carregar();
      } catch (err) { if (erro) erro.textContent = err.message; }
      e.target.value = "";
    });
  }

  carregar();
}
