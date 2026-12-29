/* ============================================================
   admin.js — Painel administrador (/admin).
   Login próprio (separado do jogador), lista de jogadores com
   saldo em R$ e saldo fora da mesa, ajuste e auditoria.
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

  const rotuloCampo = { saldo: "Saldo",
                        guardado: "Saldo fora da mesa" };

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
      ["Fora da mesa", fmtBRL(totais.guardado)],
      ["Bloqueados", fmt(totais.bloqueados)],
    ].map(([rotulo, valor]) =>
      `<div class="stat"><strong>${valor}</strong><small>${rotulo}</small></div>`
    ).join("");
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

  function pintarJogadores() {
    const busca = ($("#admin-busca").value || "").trim().toLowerCase();
    const visiveis = jogadores.filter((j) =>
      !busca || j.nome.toLowerCase().includes(busca)
      || j.usuario.toLowerCase().includes(busca));
    if (!visiveis.length) {
      caixaJogadores.innerHTML =
        `<p class="texto">Nenhum jogador encontrado.</p>`;
      return;
    }
    caixaJogadores.innerHTML = visiveis.map((j) => `
    <article class="admin-jogador ${j.bloqueada ? "bloqueado" : ""}"
             data-usuario="${escapar(j.usuario)}">
      <div class="admin-jogador-topo">
        <span class="admin-avatar">${avatarHtml(j)}</span>
        <div class="admin-jogador-info">
          <strong>${escapar(j.nome)}</strong>
          <small>${escapar(j.usuario)}</small>
          <small>Última atividade: ${escapar(j.ultima_atividade_br)}
            ${j.sala ? ` · na mesa ${escapar(j.sala)} (${escapar(j.fase)})` : ""}</small>
        </div>
        <span class="admin-estado ${j.bloqueada ? "vermelho" : "verde"}">
          ${j.bloqueada ? "Bloqueada" : "Ativa"}</span>
      </div>
      <div class="admin-saldos">
        <div><small>Saldo</small><strong>${fmtBRL(j.fichas)}</strong></div>
        <div><small>Fora da mesa</small><strong>${fmtBRL(j.guardado)}</strong></div>
      </div>
      <div class="admin-ajuste">
        <label>Ajustar
          <select class="admin-campo">
            <option value="saldo">Saldo (R$)</option>
            <option value="guardado">Saldo fora da mesa (R$)</option>
          </select></label>
        <label>Operação
          <select class="admin-operacao">
            <option value="adicionar">Adicionar</option>
            <option value="retirar">Retirar</option>
            <option value="zerar">Zerar fora da mesa</option>
          </select></label>
        <label>Valor
          <input class="admin-valor" inputmode="decimal"
                 placeholder="Ex.: 10,00"></label>
        <button class="btn-mini dourado admin-aplicar" type="button">
          ${icone("check")} Aplicar ajuste</button>
      </div>
      ${j.bloqueada && j.bloqueio_motivo ? `<div class="admin-bloqueio-motivo">
        <strong>Motivo do bloqueio:</strong> ${escapar(j.bloqueio_motivo)}
        ${j.bloqueio_em_br ? `<br><small>${escapar(j.bloqueio_em_br)}</small>` : ""}
      </div>` : ""}
      <div class="admin-conta-acoes">
        <button class="btn-mini admin-bloquear" type="button">
          ${icone("lock")} ${j.bloqueada ? "Desbloquear conta" : "Bloquear conta"}</button>
        <button class="btn-mini admin-reset" type="button">
          ${icone("refresh")} Redefinir senha</button>
      </div>
    </article>`).join("");
  }

  async function carregar() {
    try {
      const dados = await apiAdmin("/api/admin/jogadores");
      jogadores = dados.jogadores;
      pintarTotais(dados.totais);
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
    if (e.target.closest(".admin-aplicar")) {
      const campo = card.querySelector(".admin-campo").value;
      const operacao = card.querySelector(".admin-operacao").value;
      if (operacao === "zerar" && campo !== "guardado") {
        toast("Zerar é só para o saldo fora da mesa.");
        return;
      }
      const valor = operacao === "zerar" ? 0
        : valorDigitado(card.querySelector(".admin-valor").value, campo);
      if (operacao !== "zerar" && valor === null) {
        toast("Digite o valor em reais, por exemplo 10,00.");
        return;
      }
      const resumo = operacao === "zerar"
        ? `Zerar o saldo fora da mesa de ${jogador.nome} ` +
          `(${fmtBRL(jogador.guardado)} saem da conta)?`
        : `${operacao === "adicionar" ? "Adicionar" : "Retirar"} ` +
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

  carregar();
}
