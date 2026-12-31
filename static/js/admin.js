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
    let limpo = String(texto || "").replace(/[R$\s]/g, "");
    if (!limpo || !/^[\d.,]+$/.test(limpo)) return null;
    /* 0.50 e 0,50 = cinquenta centavos; ponto só é milhar com
       vírgula decimal (1.234,56) ou grupo de 3 (1.234). */
    if (limpo.includes(",")) limpo = limpo.replace(/\./g, "").replace(",", ".");
    else if (/^\d+\.\d{3}(\.\d{3})*$/.test(limpo)) limpo = limpo.replace(/\./g, "");
    const numero = Number(limpo);
    if (!isFinite(numero) || numero <= 0) return null;
    return Math.round(numero * 100);
  }

  function resumoValor(campo, valor) {
    return fmtBRL(valor) + " de saldo";
  }

  function pintarTotais(totais) {
    const pill = $("#adm-saldo-total");
    if (pill) pill.textContent = fmtBRL(totais.carteira_centavos);
    $("#admin-totais").innerHTML = [
      ["Jogadores", fmt(totais.jogadores)],
      ["Saldo total", fmtBRL(totais.carteira_centavos)],
      ["Bloqueados", fmt(totais.bloqueados)],
      ["Casa · rake 5%", fmtBRL(totais.casa_centavos || 0)],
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
        <div class="admin-config-linha"><strong>Métodos no checkout</strong></div>
        <p class="texto">Ligue ou desligue Pix e cartão. O checkout
          só mostra os métodos ligados (pelo menos um ligado).</p>
        <div class="admin-mp-metodos">
          <label class="admin-mp-metodo">
            <span><strong>◆ Pix</strong><small>QR Code / copia e cola</small></span>
            <input type="checkbox" id="admin-mp-pix" role="switch"
              aria-label="Pix no checkout" ${mp.metodos?.pix === false ? "" : "checked"}>
            <span class="admin-mp-chave" aria-hidden="true"></span>
          </label>
          <label class="admin-mp-metodo">
            <span><strong>▭ Cartão</strong><small>Formulário do Mercado Pago</small></span>
            <input type="checkbox" id="admin-mp-cartao" role="switch"
              aria-label="Cartão no checkout" ${mp.metodos?.cartao === false ? "" : "checked"}>
            <span class="admin-mp-chave" aria-hidden="true"></span>
          </label>
        </div>
                <p id="erro-admin-mp-metodos" class="erro" role="alert"></p>
        <div class="admin-config-linha"><strong>Contas Mercado Pago (split de 50%)</strong></div>
        <p class="texto">Adicione contas por upload do .txt (Conta 1,
          Conta 2...). No jogo, o jogador escolhe em qual conta
          depositar; na conta extra, a venda faz split de 50%
          pra conta principal. Credenciais cifradas no banco.</p>
        <div class="admin-mp-contas">
          ${(mp.contas || []).map((c) => `
            <div class="admin-config-linha">
              <span><strong>${escapar(c.nome)}</strong>
                <small>${c.principal ? "principal · recebe o split" : "split de 50% pra principal"}${c.salvas_em_br ? " · " + escapar(c.salvas_em_br) : ""}</small></span>
              ${c.principal ? "" : `<button class="btn-mini" type="button"
                data-admin-mp-conta-apagar="${escapar(c.id)}">Apagar</button>`}
            </div>`).join("") || `<p class="texto">Nenhuma conta ainda.</p>`}
        </div>
        <label>Nome da nova conta (opcional)
          <input id="admin-mp-conta-nome" maxlength="40" autocomplete="off"
            placeholder="Ex.: Conta 1 (vazio = automático)"></label>
        <label>Colar credenciais da nova conta
          <textarea id="admin-mp-conta-texto" rows="3" autocomplete="off"
            spellcheck="false"
            placeholder="Cole o retorno com access_token e public_key da conta"></textarea>
        </label>
        <div class="admin-config-mp-acoes">
          <button class="btn-mini dourado" type="button"
                  id="btn-admin-mp-conta-adicionar">Adicionar conta</button>
          <label class="btn-mini admin-mp-upload">Enviar .txt da conta
            <input id="admin-mp-conta-arquivo" type="file" accept=".txt,text/plain" hidden>
          </label>
        </div>
        <p id="erro-admin-mp-conta" class="erro" role="alert"></p>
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
      </div>
      ${(() => { const cl = configuracao?.cloudinary; if (!cl) return "";
        const vars = (cl.variaveis || []).map((v) => `
          <div class="admin-config-linha"><code>${escapar(v.nome)}</code>
            <span class="admin-estado ${v.configurada || v.opcional ? "verde" : "vermelho"}">
              ${v.configurada ? "Configurada" : v.opcional ? "Opcional" : "Faltando"}${v.fonte ? " · " + escapar(v.fonte) : ""}</span></div>`).join("");
        return `<div class="admin-config-mp">
          <div class="admin-config-linha"><strong>Cloudinary (áudio do chat)</strong>
            <span class="admin-estado ${cl.ativo ? "verde" : "vermelho"}">${escapar(cl.modo_rotulo || "")}</span></div>
          ${vars}
          <p class="texto"><strong>${escapar(cl.caminho_rotulo || "")}</strong></p>
          <p class="texto">Caminho principal no Render:
            <code>CLOUDINARY_CLOUD_NAME</code> +
            <code>CLOUDINARY_API_KEY</code> +
            <code>CLOUDINARY_API_SECRET</code> — <strong>sem preset</strong>.
            <code>CLOUDINARY_UPLOAD_PRESET</code> é opcional e é só o
            nome de um preset unsigned; não é API Key nem API Secret.
            ${cl.ativo
            ? "Mensagem de áudio da mesa ligada, subindo pro Cloudinary."
            : "Sem Cloudinary, o chat fica só em texto (aviso discreto no botão de áudio)."}
            Os valores nunca aparecem aqui.</p>
          <label>Colar credenciais do Cloudinary
            <textarea id="admin-cloud-texto" rows="4" autocomplete="off" spellcheck="false"
              placeholder="cloud_name=... api_key=... api_secret=... (preset opcional)"></textarea></label>
          <div class="admin-config-mp-acoes">
            <button class="btn-mini dourado" type="button" id="btn-admin-cloud-salvar">Salvar credenciais</button>
            <label class="btn-mini admin-mp-upload">Enviar .txt
              <input id="admin-cloud-arquivo" type="file" accept=".txt,text/plain" hidden></label>
            ${cl.salvas_no_banco ? `<button class="btn-mini" type="button" id="btn-admin-cloud-apagar">Apagar salvas no banco</button>` : ""}
          </div>
          <p class="texto">Fica salvo cifrado no banco (Mongo) e só é usado se as variáveis do Render faltarem.${cl.salvas_em_br ? " Salvas em " + escapar(cl.salvas_em_br) + "." : ""}</p>
          <p id="erro-admin-cloud" class="erro" role="alert"></p>
        </div>`; })()}
      ${(() => { const bt = configuracao?.bitly; if (!bt) return "";
        const vars = (bt.variaveis || []).map((v) => `
          <div class="admin-config-linha"><code>${escapar(v.nome)}</code>
            <span class="admin-estado ${v.configurada ? "verde" : "vermelho"}">
              ${v.configurada ? "Configurada" : "Faltando"}${v.fonte ? " · " + escapar(v.fonte) : ""}</span></div>`).join("");
        return `<div class="admin-config-mp">
          <div class="admin-config-linha"><strong>Bitly (link curto de compartilhar)</strong>
            <span class="admin-estado ${bt.ativo ? "verde" : "vermelho"}">${escapar(bt.modo_rotulo || "")}</span></div>
          ${vars}
          <p class="texto">${bt.ativo
            ? "Compartilhar do admin e convite da mesa saem com link curto do Bitly."
            : "Sem Bitly, compartilhar sai com o link normal."}
            Os valores nunca aparecem aqui.</p>
          <label>Colar token do Bitly
            <textarea id="admin-bitly-texto" rows="3" autocomplete="off" spellcheck="false"
              placeholder="BITLY=seu-token (ou só o token)"></textarea></label>
          <div class="admin-config-mp-acoes">
            <button class="btn-mini dourado" type="button" id="btn-admin-bitly-salvar">Salvar token</button>
            <label class="btn-mini admin-mp-upload">Enviar .txt
              <input id="admin-bitly-arquivo" type="file" accept=".txt,text/plain" hidden></label>
            ${bt.salvas_no_banco ? `<button class="btn-mini" type="button" id="btn-admin-bitly-apagar">Apagar salvo no banco</button>` : ""}
          </div>
          <p class="texto">Fica salvo cifrado no banco (Mongo) e só é usado se a variável BITLY do Render faltar.${bt.salvas_em_br ? " Salvo em " + escapar(bt.salvas_em_br) + "." : ""}</p>
          <p id="erro-admin-bitly" class="erro" role="alert"></p>
        </div>`; })()}
      <div class="admin-config-mp">
        <div class="admin-config-linha"><strong>Valores de depósito (botões da Carteira)</strong></div>
        <p class="texto">Altere os valores dos botões de compra de saldo. Salvou, o jogador já vê os botões novos na Carteira.</p>
        <div class="admin-deposito-valores">
          ${(configuracao.valores_deposito_centavos || []).map((v, i) => `
            <label>Botão ${i + 1} (R$)
              <input class="admin-deposito-valor" data-indice="${i}" inputmode="decimal"
                     value="${(v / 100).toFixed(2).replace(".", ",")}"></label>`).join("")}
        </div>
        <div class="admin-config-mp-acoes">
          <button class="btn-mini dourado" type="button" id="btn-admin-deposito-salvar">Salvar valores</button>
        </div>
        <p id="erro-admin-deposito" class="erro" role="alert"></p>
      </div>
      <div class="admin-config-mp">
        <div class="admin-config-linha"><strong>Baralho do jogo</strong>
          <span class="admin-estado verde">${({ cardmeister: "CardMeister", webisso: "Webisso" })[configuracao.baralho] || "Atual"}</span></div>
        <p class="texto">Baralho padrão de mesa nova. No convidar jogador, quem cria a mesa pode escolher o baralho dela — vale pra todos daquela mesa e não muda depois.</p>
        <div class="admin-baralho-opcoes" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;width:100%;box-sizing:border-box">
          <label class="admin-baralho-opcao">
            <input type="radio" name="admin-baralho" value="atual" ${["cardmeister", "webisso"].includes(configuracao.baralho) ? "" : "checked"}>
            <span><strong>Atual</strong><small>Desenho próprio do Poker</small></span>
            <span class="admin-baralho-preview">
              <span class="carta"><span class="canto">A<i>♠</i></span><span class="naipe">♠</span><span class="canto baixo">A<i>♠</i></span></span>
              <span class="carta vermelha"><span class="canto">K<i>♥</i></span><span class="naipe">♥</span><span class="canto baixo">K<i>♥</i></span></span>
              <span class="carta verso"><span class="verso-arte">♠</span></span>
            </span>
          </label>
          <label class="admin-baralho-opcao">
            <input type="radio" name="admin-baralho" value="cardmeister" ${configuracao.baralho === "cardmeister" ? "checked" : ""}>
            <span><strong>CardMeister</strong><small>Baralho SVG clássico, figuras completas</small></span>
            <span class="admin-baralho-preview">
              <playing-card cid="As"></playing-card>
              <playing-card cid="Kh"></playing-card>
              <playing-card cid="00"></playing-card>
            </span>
          </label>
          <label class="admin-baralho-opcao">
            <input type="radio" name="admin-baralho" value="webisso" ${configuracao.baralho === "webisso" ? "checked" : ""}>
            <span><strong>Webisso</strong><small>Baralho SVG clássico (MIT)</small></span>
            <span class="admin-baralho-preview">
              <img src="/static/cartas-webisso/ace_of_spades.svg" alt="">
              <img src="/static/cartas-webisso/king_of_hearts.svg" alt="">
              <span class="carta verso"><span class="verso-arte">♠</span></span>
            </span>
          </label>
        </div>
        <div class="admin-config-mp-acoes">
          <button class="btn-mini dourado" type="button" id="btn-admin-baralho-salvar">Salvar baralho</button>
        </div>
        <p id="erro-admin-baralho" class="erro" role="alert"></p>
      </div>
      <div class="admin-config-mp">
        <div class="admin-config-linha"><strong>Limpar banco de dados</strong></div>
        <p class="texto">Apaga salas/mesas, chat, históricos de compra/saque e auditoria.
          <strong>Contas, saldo de cada jogador e credenciais salvas (Mercado Pago/Cloudinary/Bitly) ficam intactos.</strong></p>
        <div class="admin-config-mp-acoes">
          <button class="btn-mini" type="button" id="btn-admin-limpar-banco">Limpar banco (mantém saldos)</button>
        </div>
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
    const estorno = item.tipo === "estorno";
    const valor = (item.valor_centavos >= 0 ? "+" : "−")
      + fmtBRL(Math.abs(item.valor_centavos));
    const extra = [
      item.saque_id ? `ID ${item.saque_id}` : "",
      item.pagamento_id ? `pagamento ${item.pagamento_id}` : "",
      item.conta_mp_nome || "",
      item.estornado && compra ? "estornado" : "",
      item.chave_pix_mascarada ? `chave ${item.chave_pix_mascarada}` : "",
      (item.cpf || item.cpf_mascarado) ? `CPF ${item.cpf || item.cpf_mascarado}` : "",
      item.telefone_mascarado ? `tel. ${item.telefone_mascarado}` : "",
    ].filter(Boolean).map(escapar).join(" · ");
    return `<div class="admin-historico-item">
      <span class="admin-historico-tipo ${compra ? "verde" : "vermelho"}">
        ${compra ? "Compra" : estorno ? "Estorno" : "Saque Pix"}</span>
      <div class="admin-historico-info">
        <strong>${valor}</strong>
        <small>${escapar(item.quando_br || "")}${extra ? " · " + extra : ""}</small>
      </div>
      ${item.estornavel ? `<button class="btn-mini admin-estornar" type="button"
          data-pagamento="${escapar(item.pagamento_id)}"
          data-valor="${item.valor_centavos}">Estornar</button>` : ""}
      </div>`;
  }

  function detalhesJogador(j) {
    const dados = [
      ["Nome", j.nome], ["E-mail/usuário", j.usuario],
      ["Saldo", fmtBRL(j.fichas)],
      ["Estado", j.bloqueada ? "Bloqueada" : "Ativa"],
      ["Cadastrado em", j.criada_em_br || "—"],
      ["Última atividade", j.ultima_atividade_br || "—"],
      ["Na mesa", j.sala ? `${j.sala} (${j.fase})` : "Não"],
      ["CPF", j.cpf || j.cpf_mascarado || "Não cadastrado"],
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
    $("#admin-confirmar-titulo").textContent = acao.titulo || "Confirmar ajuste";
    $("#admin-confirmar-texto").textContent = acao.resumo;
    $("#admin-confirmar-motivo-rotulo").style.display =
      acao.semMotivo ? "none" : "";
    $("#admin-confirmar-motivo-rotulo").firstChild.textContent =
      acao.motivoObrigatorio
        ? "Motivo real do bloqueio (obrigatório — aparece para o jogador)"
        : "Motivo (opcional)";
    $("#admin-confirmar-motivo").placeholder = acao.motivoObrigatorio
      ? "Escreva o motivo real do bloqueio"
      : "Ex.: acerto da resenha de sábado";
    $("#admin-confirmar-motivo").value = "";
    $("#admin-confirmar-senha-rotulo").classList.toggle("oculto", !acao.comSenha);
    $("#admin-confirmar-senha").value = "";
    $("#btn-admin-confirmar").textContent = acao.confirmarRotulo || "Confirmar";
    $("#erro-admin-confirmar").textContent = "";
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
    if (pendente.comSenha && !$("#admin-confirmar-senha").value) {
      erro.textContent = "Digite a senha do administrador para executar.";
      $("#admin-confirmar-senha").focus();
      return;
    }
    try {
      const corpo = { ...pendente.corpo, motivo };
      if (pendente.comSenha) corpo.senha = $("#admin-confirmar-senha").value;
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
    if (e.target.closest(".admin-estornar")) {
      const btn = e.target.closest(".admin-estornar");
      pedirConfirmacao({
        url: "/api/admin/estornar", semMotivo: true, comSenha: true,
        confirmarRotulo: "Estornar", titulo: "Confirmar estorno",
        resumo: `Estornar ${fmtBRL(Number(btn.dataset.valor))} do pagamento ` +
          `${btn.dataset.pagamento} de ${jogador.nome} no Mercado Pago? ` +
          "O valor volta pro pagador e o saldo sai da conta do jogador.",
        corpo: { usuario: jogador.usuario, pagamento_id: btn.dataset.pagamento },
      });
    } else if (e.target.closest(".admin-aplicar")) {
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
        if (e.target.closest("#btn-admin-deposito-salvar")) {
          const erroDep = $("#erro-admin-deposito");
          const valores = [...document.querySelectorAll(".admin-deposito-valor")]
            .map((campo) => valorDigitado(campo.value, "saldo"));
          if (valores.some((v) => v === null || v < 50)) {
            if (erroDep) erroDep.textContent = "Cada valor precisa ser de R$ 0,50 pra cima, ex.: 0,50.";
            return;
          }
          try {
            const dados = await apiAdmin(
              "/api/admin/configuracao/valores-deposito",
              { valores_centavos: valores });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroDep) erroDep.textContent = err.message; }
        } else if (e.target.closest("#btn-admin-baralho-salvar")) {
          const erroBar = $("#erro-admin-baralho");
          const escolhido = document.querySelector(
            'input[name="admin-baralho"]:checked')?.value;
          try {
            const dados = await apiAdmin(
              "/api/admin/configuracao/baralho", { baralho: escolhido });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroBar) erroBar.textContent = err.message; }
        } else if (e.target.closest("#btn-admin-limpar-banco")) {
          pedirConfirmacao({
            url: "/api/admin/limpar-banco", semMotivo: true,
            resumo: "Limpar o banco? Salas/mesas, chat, históricos e auditoria são apagados. Contas, saldo de cada jogador e credenciais salvas ficam intactos.",
            corpo: { confirmacao: "LIMPAR" },
          });
        } else if (e.target.closest("#btn-admin-mp-salvar")) {
          const texto = $("#admin-mp-texto").value;
          if (!texto.trim()) {
            mostrarErro("Cole o retorno do Mercado Pago primeiro.");
            return;
          }
          const dados = await apiAdmin(
            "/api/admin/configuracao/mercadopago", { texto });
          toast(dados.mensagem);
          await carregar();
        } else if (e.target.closest("#btn-admin-cloud-salvar")) {
          const texto = $("#admin-cloud-texto").value;
          const erroCloud = $("#erro-admin-cloud");
          if (!texto.trim()) { if (erroCloud) erroCloud.textContent = "Cole as credenciais do Cloudinary primeiro."; return; }
          try {
            const dados = await apiAdmin("/api/admin/configuracao/cloudinary", { texto });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroCloud) erroCloud.textContent = err.message; }
        } else if (e.target.closest("#btn-admin-cloud-apagar")) {
          const dados = await apiAdmin("/api/admin/configuracao/cloudinary/apagar", {});
          toast(dados.mensagem); await carregar();
        } else if (e.target.closest("#btn-admin-bitly-salvar")) {
          const texto = $("#admin-bitly-texto").value;
          const erroBitly = $("#erro-admin-bitly");
          if (!texto.trim()) { if (erroBitly) erroBitly.textContent = "Cole o token do Bitly primeiro."; return; }
          try {
            const dados = await apiAdmin("/api/admin/configuracao/bitly", { texto });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroBitly) erroBitly.textContent = err.message; }
        } else if (e.target.closest("#btn-admin-bitly-apagar")) {
          const dados = await apiAdmin("/api/admin/configuracao/bitly/apagar", {});
          toast(dados.mensagem); await carregar();
        } else if (e.target.closest("#btn-admin-mp-conta-adicionar")) {
          const texto = $("#admin-mp-conta-texto").value;
          const erroConta = $("#erro-admin-mp-conta");
          if (!texto.trim()) {
            if (erroConta) erroConta.textContent =
              "Cole as credenciais da conta ou envie o .txt.";
            return;
          }
          try {
            const dados = await apiAdmin(
              "/api/admin/configuracao/mercadopago/contas",
              { texto, nome: $("#admin-mp-conta-nome").value });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroConta) erroConta.textContent = err.message; }
        } else if (e.target.closest("[data-admin-mp-conta-apagar]")) {
          const erroConta = $("#erro-admin-mp-conta");
          try {
            const dados = await apiAdmin(
              "/api/admin/configuracao/mercadopago/contas/apagar",
              { id: e.target.closest("[data-admin-mp-conta-apagar]")
                  .dataset.adminMpContaApagar });
            toast(dados.mensagem); await carregar();
          } catch (err) { if (erroConta) erroConta.textContent = err.message; }
        } else if (e.target.closest("#btn-admin-mp-apagar")) {
          const dados = await apiAdmin(
            "/api/admin/configuracao/mercadopago/apagar", {});
          toast(dados.mensagem);
          await carregar();
        }
      } catch (err) { mostrarErro(err.message); }
    });
    caixaConfig.addEventListener("change", async (e) => {
      if (["admin-mp-pix", "admin-mp-cartao"].includes(e.target.id)) {
        const pix = $("#admin-mp-pix"), cartao = $("#admin-mp-cartao");
        const erroMet = $("#erro-admin-mp-metodos");
        if (!pix.checked && !cartao.checked) {
          e.target.checked = true;   // pelo menos um ligado
          if (erroMet) erroMet.textContent =
            "Pelo menos um método precisa ficar ligado: Pix ou cartão.";
          return;
        }
        pix.disabled = cartao.disabled = true;
        try {
          const dados = await apiAdmin(
            "/api/admin/configuracao/mercadopago/metodos",
            { pix: pix.checked, cartao: cartao.checked });
          toast(dados.mensagem); await carregar();
        } catch (err) {
          if (erroMet) erroMet.textContent = err.message;
          await carregar();
        }
        return;
      }
      if (!["admin-mp-arquivo", "admin-mp-conta-arquivo", "admin-cloud-arquivo", "admin-bitly-arquivo"].includes(e.target.id)) return;
      const ehConta = e.target.id === "admin-mp-conta-arquivo";
      const ehCloud = e.target.id === "admin-cloud-arquivo";
      const ehBitly = e.target.id === "admin-bitly-arquivo";
      const arquivo = e.target.files && e.target.files[0];
      if (!arquivo) return;
      const erro = $(ehConta ? "#erro-admin-mp-conta" : ehBitly ? "#erro-admin-bitly" : ehCloud ? "#erro-admin-cloud" : "#erro-admin-mp");
      try {
        if (arquivo.size > 64 * 1024) {
          throw new Error("Arquivo grande demais (máximo 64 KB).");
        }
        const form = new FormData();
        form.append("arquivo", arquivo);
        if (ehConta) form.append("nome",
          $("#admin-mp-conta-nome")?.value || "");
        const resp = await fetch(ehConta ? "/api/admin/configuracao/mercadopago/contas" : ehBitly ? "/api/admin/configuracao/bitly" : ehCloud ? "/api/admin/configuracao/cloudinary" : "/api/admin/configuracao/mercadopago",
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

/* ---------- acompanhar ao vivo (mesa, chat, apostas) ---------- */
if (document.getElementById("adm-mesa-oval")) {
  const NAIPES_ADM = { s: "♠", h: "♥", d: "♦", c: "♣" };
  let mesasVivas = [], mesaSel = "";
  const cartaAdm = (c) => {
    if (!c || c === "back") return `<div class="carta vazia"></div>`;
    const v = c[0] === "T" ? "10" : c[0], n = NAIPES_ADM[c[1]] || "";
    const verm = c[1] === "h" || c[1] === "d";
    return `<div class="carta ${verm ? "vermelha" : ""}">
      <span class="canto">${v}<i>${n}</i></span><span class="naipe">${n}</span>
      <span class="canto baixo">${v}<i>${n}</i></span></div>`;
  };
  const horaCurta = (epoch) => epoch
    ? new Date(epoch * 1000).toLocaleTimeString("pt-BR") : "";

  function pintarMesa() {
    const mesa = mesasVivas.find((m) => m.codigo === mesaSel) || mesasVivas[0];
    $("#adm-qtd-mesas").textContent = mesasVivas.length;
    $("#adm-mesas-chips").innerHTML = mesasVivas.map((m) =>
      `<button type="button" class="adm-mesa-chip ${mesa && m.codigo === mesa.codigo ? "ativo" : ""}"
        data-codigo="${escapar(m.codigo)}">${escapar(m.nome)} · ${m.jogadores.length}</button>`).join("");
    if (!mesa) {
      $("#adm-mesa-nome").textContent = "Lobby";
      $("#adm-assentos").innerHTML = "";
      $("#adm-comunitarias").innerHTML = "";
      $("#adm-pote").textContent = "";
      $("#adm-mesa-msg").textContent =
        "Nenhuma mesa aberta agora. Quando um jogador sentar, a mesa aparece aqui ao vivo.";
      $("#adm-mesa-info").textContent = "";
      $("#adm-entrar-jogar").classList.add("oculto");
      $("#adm-chat-mesa").textContent = "";
      $("#adm-chat-msgs").innerHTML =
        `<p class="adm-chat-vazio">Sem mesa aberta, sem chat.</p>`;
      return;
    }
    mesaSel = mesa.codigo;
    $("#adm-mesa-nome").textContent = `${mesa.nome} (${mesa.codigo})`;
    const com = [...mesa.comunitarias];
    while (com.length < 5) com.push("");
    $("#adm-comunitarias").innerHTML = com.map(cartaAdm).join("");
    $("#adm-pote").textContent = mesa.pote
      ? `Pote ${fmtBRL(mesa.pote)}` : "";
    $("#adm-mesa-msg").textContent = mesa.mensagem || "";
    $("#adm-mesa-info").textContent =
      `Mão ${mesa.mao_no} · ${mesa.rua} · ${mesa.com_casa ? "Com a casa" : "Só jogadores"}` +
      (mesa.aposta_atual ? ` · aposta atual ${fmtBRL(mesa.aposta_atual)}` : "");
    /* Admin entra com jogador PRÓPRIO (nome/avatar/saldo no card),
       nunca com a conta de jogador do mesmo aparelho. Vaga livre
       ou lugar de robô entre mãos; mão rolando cheia, botão some. */
    const btnEntrar = $("#adm-entrar-jogar");
    const vagas = mesa.vagas ?? Math.max(0, (mesa.maximo || 6) - mesa.jogadores.length);
    const jaSentado = mesa.jogadores.some((j) => j.admin_jogador);
    btnEntrar.classList.toggle("oculto",
      !(mesa.pode_entrar_admin ?? vagas > 0) && !jaSentado);
    btnEntrar.textContent = jaSentado
      ? "▶ Voltar pra mesa como seu jogador"
      : vagas > 0
        ? `▶ Entrar e jogar nesta mesa (${vagas} vaga${vagas === 1 ? "" : "s"})`
        : "▶ Entrar e jogar (ocupa lugar de um robô)";
    const n = mesa.jogadores.length;
    $("#adm-assentos").innerHTML = mesa.jogadores.map((j, i) => {
      const ang = (i / Math.max(n, 1)) * Math.PI * 2 + Math.PI / 2;
      const x = 50 + Math.cos(ang) * 44, y = 50 + Math.sin(ang) * 42;
      return `<div class="adm-assento ${j.folded ? "folded" : ""} ${j.vez ? "vez" : ""}"
          style="left:${x}%;top:${y}%">
        <div class="adm-avatar">${avatarHtml(j)}</div>
        <div class="adm-assento-nome">${escapar(j.nome)}${j.is_bot ? " 🤖" : ""}
          ${j.dealer ? `<span class="adm-dealer">D</span>` : ""}</div>
        <div class="adm-assento-pilha">${fmtBRL(j.pilha)}</div>
        <div class="adm-assento-cartas">${(j.cartas || []).map(cartaAdm).join("")}</div>
        <div class="adm-assento-acao">${escapar(j.ultima_acao || "")}${
          j.aposta ? ` · ${fmtBRL(j.aposta)}` : ""}</div>
      </div>`;
    }).join("");
    $("#adm-chat-mesa").textContent = mesa.nome;
    const caixa = $("#adm-chat-msgs");
    const noFim = caixa.scrollTop + caixa.clientHeight >= caixa.scrollHeight - 40;
    caixa.innerHTML = (mesa.chat || []).length
      ? mesa.chat.map((m) => `<div class="adm-chat-msg">
          <span class="adm-avatar">${avatarHtml({ nome: m.name, avatar: m.avatar, foto: m.foto })}</span>
          <div><strong>${escapar(m.name)}</strong> <small>${horaCurta(m.hora)}</small>
          <div>${m.audio_url ? `<audio class="chat-audio-player" controls preload="none" src="${escapar(m.audio_url)}"></audio>` : escapar(m.text)}</div></div></div>`).join("")
      : `<p class="adm-chat-vazio">Nenhuma mensagem nesta mesa ainda.</p>`;
    if (noFim) caixa.scrollTop = caixa.scrollHeight;
  }

  let timerVivo = null;
  async function carregarVivo() {
    clearTimeout(timerVivo);
    try {
      const dados = await apiAdmin("/api/admin/ao-vivo");
      mesasVivas = dados.mesas || [];
      $("#adm-qtd-online").textContent = dados.online || 0;
      pintarMesa();
      $("#adm-apostas").innerHTML = (dados.apostas || []).length
        ? dados.apostas.map((a) => `<tr>
            <td>${escapar(a.mesa)}</td>
            <td><strong>${escapar(a.jogador)}</strong></td>
            <td>${escapar(a.texto)}</td>
            <td>${horaCurta(a.hora)}</td></tr>`).join("")
        : `<tr><td colspan="4" class="adm-vazio">Nenhuma aposta ainda.</td></tr>`;
    } catch (e) { /* painel segue; próxima rodada tenta de novo */ }
    /* Sem mesa ativa (nenhuma, ou todas aguardando/showdown),
       não fica consultando de 2 em 2s: só a cada 10s. Mão
       rolando continua ao vivo a cada 2s. Aba escondida para. */
    if (!document.hidden) {
      const ativa = mesasVivas.some((m) =>
        !["aguardando", "showdown"].includes(m.rua));
      timerVivo = setTimeout(carregarVivo, ativa ? 2000 : 10000);
    }
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(timerVivo);
    else carregarVivo();
  });
  $("#adm-mesas-chips").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-codigo]");
    if (chip) { mesaSel = chip.dataset.codigo; pintarMesa(); }
  });

  /* Jogador próprio do admin: nome, avatar e saldo escolhidos
     aqui; senta na vaga (ou no lugar de um robô entre mãos) e
     abre a mesa já como ele — conta do aparelho não entra. */
  let avatarAdmJogador = (window.AVATARES || [])[0]?.id || "avatar-01";
  const modalAdmJogador = $("#adm-jogador-modal");
  function pintarAvataresAdmJogador() {
    $("#adm-jogador-avatares").innerHTML = (window.AVATARES || [])
      .map((av) => `<button type="button" class="adm-jogador-avatar${
        av.id === avatarAdmJogador ? " selecionado" : ""}"
        data-avatar="${av.id}" role="radio"
        aria-checked="${av.id === avatarAdmJogador}"
        aria-label="${escapar(av.nome)}">
        <img src="${av.img}" alt="" loading="lazy"></button>`).join("");
  }
  $("#adm-jogador-avatares")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-avatar]");
    if (!btn) return;
    avatarAdmJogador = btn.dataset.avatar;
    pintarAvataresAdmJogador();
  });
  const fecharAdmJogador = () => {
    modalAdmJogador.classList.add("oculto");
    document.body.classList.remove("sem-rolagem");
  };
  $("#adm-entrar-jogar")?.addEventListener("click", () => {
    const mesa = mesasVivas.find((m) => m.codigo === mesaSel)
      || mesasVivas[0];
    if (!mesa) return;
    mesaSel = mesa.codigo;
    const meu = mesa.jogadores.find((j) => j.admin_jogador);
    if (meu) {
      /* Já sentado: vai DIRETO pra mesa do jogo, sem reabrir o
         card nem jogar pela mesa do painel admin. */
      location.assign("/mesa/" + mesa.codigo);
      return;
    }
    $("#erro-adm-jogador").textContent = "";
    pintarAvataresAdmJogador();
    modalAdmJogador.classList.remove("oculto");
    document.body.classList.add("sem-rolagem");
    $("#adm-jogador-nome").focus();
  });
  $("#btn-adm-jogador-cancelar")?.addEventListener(
    "click", fecharAdmJogador);
  modalAdmJogador?.addEventListener("click", (e) => {
    if (e.target === modalAdmJogador) fecharAdmJogador();
  });
  $("#btn-adm-jogador-entrar")?.addEventListener("click", async () => {
    const erro = $("#erro-adm-jogador");
    erro.textContent = "";
    const nome = $("#adm-jogador-nome").value.trim();
    let limpo = $("#adm-jogador-saldo").value.replace(/[R$\s]/g, "");
    if (limpo.includes(",")) {
      limpo = limpo.replace(/\./g, "").replace(",", ".");
    }
    const saldo = Math.round(Number(limpo) * 100);
    if (nome.length < 2) {
      erro.textContent = "Escreva o nome do seu jogador.";
      return;
    }
    if (!isFinite(saldo) || saldo < 100) {
      erro.textContent = "Saldo mínimo R$ 1,00. Ex.: 50,00.";
      return;
    }
    const btn = $("#btn-adm-jogador-entrar");
    btn.disabled = true;
    try {
      const dados = await apiAdmin("/api/admin/entrar-mesa", {
        codigo: mesaSel, nome, avatar: avatarAdmJogador,
        saldo_centavos: saldo,
      });
      /* Sentou: abre a MESA DO JOGO na mesma aba — admin não
         joga pela mesa do painel. */
      location.assign(dados.url || ("/mesa/" + mesaSel));
    } catch (err) {
      erro.textContent = err.message;
      btn.disabled = false;
    }
  });
  $("#adm-chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const campo = $("#adm-chat-texto"), texto = campo.value.trim();
    if (!texto || !mesaSel) return;
    campo.value = "";
    try {
      await apiAdmin("/api/admin/chat", { codigo: mesaSel, texto });
      await carregarVivo();
    } catch (err) { toast(err.message); }
  });
  const buscaTopo = $("#adm-busca-topo");
  if (buscaTopo) buscaTopo.addEventListener("input", () => {
    const busca = $("#admin-busca");
    busca.value = buscaTopo.value;
    busca.dispatchEvent(new Event("input"));
    if (buscaTopo.value) document.getElementById("adm-jogadores-secao")
      .scrollIntoView({ behavior: "smooth", block: "start" });
  });

  /* Compartilhar link do jogo: flutuante, WhatsApp ou copiar. */
  const btnCompartilhar = $("#btn-adm-compartilhar");
  const menuCompartilhar = $("#adm-compartilhar-menu");
  if (btnCompartilhar && menuCompartilhar) {
    let linkJogo = location.origin + "/";
    const aplicarLink = () => {
      $("#adm-compartilhar-whatsapp").href =
        "https://wa.me/?text=" + encodeURIComponent(
          "Bora jogar Poker? Entra pelo link: " + linkJogo);
    };
    aplicarLink();
    // Bitly no servidor (variável BITLY): troca pelo curto quando
    // voltar; sem encurtador/erro, fica o link normal.
    fetch("/api/encurtar-link", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: linkJogo }),
    }).then((r) => r.json()).then((d) => {
      if (d && d.link) { linkJogo = d.link; aplicarLink(); }
    }).catch(() => {});
    const fecharCompartilhar = () => {
      menuCompartilhar.classList.add("oculto");
      btnCompartilhar.setAttribute("aria-expanded", "false");
    };
    btnCompartilhar.addEventListener("click", () => {
      const abrir = menuCompartilhar.classList.contains("oculto");
      menuCompartilhar.classList.toggle("oculto", !abrir);
      btnCompartilhar.setAttribute("aria-expanded", String(abrir));
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#adm-compartilhar")) fecharCompartilhar();
    });
    $("#adm-compartilhar-copiar").addEventListener("click", async () => {
      const feedback = $("#adm-compartilhar-feedback");
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(linkJogo);
        } else {
          const campo = document.createElement("textarea");
          campo.value = linkJogo;
          campo.style.position = "fixed"; campo.style.opacity = "0";
          document.body.appendChild(campo); campo.select();
          document.execCommand("copy"); campo.remove();
        }
        feedback.textContent = "Link copiado ✓";
      } catch (err) { feedback.textContent = linkJogo; }
    });
  }
  carregarVivo();  // reagenda sozinho conforme mesa ativa/inativa
}
