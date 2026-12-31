/* ============================================================
   live.js — Câmera ao vivo (Live) na mesa do Poker.
   - Botão Live flutuante igual ao de mensagem: ligou, pede
     permissão e a câmera entra no lugar da minha foto.
   - Quem está na mesa e também ligou o Live vê, ouve e é
     visto/ouvido (WebRTC direto aparelho a aparelho; o
     servidor só passa a sinalização em /api/live).
   - Câmera leve 320x240 a 15fps + microfone com cancelamento
     de eco, ruído e ganho automático. Botão de mudo silencia
     só o meu microfone; meu retorno fica mudo pra não dar eco.
   - Clicar num vídeo aumenta o rosto; clicar de novo volta.
   - Desligar volta a foto e fecha as conexões.
   Câmera só funciona em https (ou localhost).
   ============================================================ */
"use strict";

(() => {
  const wrap = document.getElementById("mesa-wrap");
  const botao = document.getElementById("btn-live-flutuante");
  const botaoMudo = document.getElementById("btn-live-mudo");
  if (!wrap || !botao) return;
  const codigo = wrap.dataset.codigo;
  let ICE = { iceServers: [
    { urls: "stun:stun.l.google.com:19302" },
    { urls: "stun:stun1.l.google.com:19302" },
  ] };

  let meuStream = null;          // minha câmera (null = desligado)
  const streams = new Map();     // player_id -> MediaStream (meu + outros)
  const conexoes = new Map();    // player_id -> RTCPeerConnection
  const icePendentes = new Map(); // ICE que chegou antes da descrição
  let presenca = new Set();      // quem está Live na mesa agora
  let timerSinais = null;
  let timerPresenca = null;
  let ligando = false;
  let microfoneMutado = false;

  const erroMesa = (msg) => {
    const el = document.getElementById("erro-mesa");
    if (el) el.textContent = msg;
    if (typeof toast === "function") toast(msg);
  };

  /* Gruda cada stream no vídeo do assento certo. A mesa redesenha
     os assentos a cada atualização; por isso reaplica sempre que
     o HTML dos assentos muda (MutationObserver abaixo). */
  function aplicarVideos() {
    document.querySelectorAll("[data-live-video]").forEach((video) => {
      const stream = streams.get(video.dataset.liveVideo);
      const selo = document.querySelector(
        `[data-live-selo="${CSS.escape(video.dataset.liveVideo)}"]`);
      if (stream) {
        if (video.srcObject !== stream) video.srcObject = stream;
        video.classList.remove("oculto");
        // Meu retorno mudo (sem eco); adversário com som ligado.
        video.muted = video.dataset.liveVideo === String(meuId);
        video.volume = 1;
        video.play().catch(() => {});
        selo?.classList.remove("oculto");
      } else {
        if (video.srcObject) video.srcObject = null;
        video.classList.add("oculto");
        selo?.classList.add("oculto");
      }
    });
  }
  new MutationObserver(aplicarVideos).observe(
    document.getElementById("assentos"),
    { childList: true, subtree: false });

  /* Clicar no vídeo aumenta o rosto; clicar de novo volta. */
  const ampliado = document.getElementById("live-ampliado");
  const videoAmpliado = document.getElementById("live-ampliado-video");
  document.getElementById("assentos").addEventListener("click", (e) => {
    const video = e.target.closest("[data-live-video]");
    if (!video || video.classList.contains("oculto")) return;
    const stream = streams.get(video.dataset.liveVideo);
    if (!stream) return;
    videoAmpliado.srcObject = stream;
    videoAmpliado.muted = true;  // som fica no assento, sem duplicar
    document.getElementById("live-ampliado-nome").textContent =
      video.dataset.liveNome || "";
    // Mesmo modelinho do assento: saldo da placa e cor neon do lugar.
    const assento = video.closest(".assento");
    document.getElementById("live-ampliado-saldo").textContent =
      assento?.querySelector(".placa .fichas")?.textContent.trim() || "";
    ampliado.style.setProperty("--neon",
      assento ? getComputedStyle(assento).getPropertyValue("--neon")
        : "#f2c14e");
    ampliado.classList.remove("oculto");
    videoAmpliado.play().catch(() => {});
  });
  ampliado.addEventListener("click", () => {
    ampliado.classList.add("oculto");
    videoAmpliado.srcObject = null;
  });

  async function sinalizar(para, tipo, dados) {
    try {
      await apiPost("/api/live/sinal",
        { code: codigo, player_id: meuId, para, tipo, dados });
    } catch { /* o outro lado desligou no meio: ignora */ }
  }

  function fecharConexao(playerId, manterIce = false) {
    const pc = conexoes.get(playerId);
    if (pc) { pc.close(); conexoes.delete(playerId); }
    if (!manterIce) icePendentes.delete(playerId);
    if (playerId !== meuId) streams.delete(playerId);
    aplicarVideos();
  }

  function novaConexao(playerId) {
    fecharConexao(playerId, true);
    const pc = new RTCPeerConnection(ICE);
    conexoes.set(playerId, pc);
    meuStream.getTracks().forEach((t) => pc.addTrack(t, meuStream));
    pc.ontrack = (e) => {
      streams.set(playerId, e.streams[0]);
      aplicarVideos();
    };
    pc.onicecandidate = (e) => {
      if (e.candidate) sinalizar(playerId, "ice", e.candidate.toJSON());
    };
    pc.onconnectionstatechange = () => {
      if (["failed", "closed"].includes(pc.connectionState)) {
        fecharConexao(playerId);
      }
    };
    return pc;
  }

  async function oferecer(playerId) {
    const pc = novaConexao(playerId);
    const oferta = await pc.createOffer();
    await pc.setLocalDescription(oferta);
    sinalizar(playerId, "offer", pc.localDescription.toJSON());
  }

  async function aplicarIcePendentes(playerId, pc) {
    const fila = icePendentes.get(playerId) || [];
    icePendentes.delete(playerId);
    for (const candidato of fila) {
      await pc.addIceCandidate(candidato).catch(() => {});
    }
  }

  async function tratarSinal(sinal) {
    if (!meuStream) return;
    const de = sinal.de;
    try {
      if (sinal.tipo === "offer") {
        const pc = novaConexao(de);
        await pc.setRemoteDescription(sinal.dados);
        await aplicarIcePendentes(de, pc);
        const resposta = await pc.createAnswer();
        await pc.setLocalDescription(resposta);
        sinalizar(de, "answer", pc.localDescription.toJSON());
      } else if (sinal.tipo === "answer") {
        const pc = conexoes.get(de);
        if (pc && pc.signalingState === "have-local-offer") {
          await pc.setRemoteDescription(sinal.dados);
          await aplicarIcePendentes(de, pc);
        }
      } else if (sinal.tipo === "ice") {
        const pc = conexoes.get(de);
        if (pc && pc.remoteDescription) {
          await pc.addIceCandidate(sinal.dados).catch(() => {});
        } else {
          // ICE chegou antes da offer/answer: guarda pra aplicar
          // assim que a descrição remota entrar, senão a conexão
          // fica só de um lado.
          const fila = icePendentes.get(de) || [];
          fila.push(sinal.dados);
          icePendentes.set(de, fila);
        }
      }
    } catch (e) { console.warn("Live: sinal ignorado", sinal.tipo, e); }
  }

  /* Presença: quem ligou o Live na mesa. Eu ofereço conexão pra
     quem tem id maior que o meu (um lado só oferece, sem choque);
     quem tem id menor oferece pra mim. */
  function sincronizarPresenca(lista) {
    presenca = new Set(lista);
    if (!meuStream) return;
    for (const playerId of [...conexoes.keys()]) {
      if (!presenca.has(playerId)) fecharConexao(playerId);
    }
    for (const playerId of presenca) {
      if (playerId === meuId || conexoes.has(playerId)) continue;
      if (String(meuId) < String(playerId)) oferecer(playerId);
    }
  }

  async function consultarSinais() {
    if (!meuId) return;
    try {
      const dados = await api(
        `/api/live/sinais?code=${codigo}&player_id=${meuId}`);
      sincronizarPresenca(dados.live || []);
      for (const sinal of dados.sinais || []) await tratarSinal(sinal);
    } catch { /* sem rede um instante: tenta no próximo ciclo */ }
  }

  async function anunciarPresenca() {
    if (!meuId) return;
    try {
      const dados = await apiPost("/api/live",
        { code: codigo, player_id: meuId, ativo: !!meuStream });
      sincronizarPresenca(dados.live || []);
    } catch { /* idem */ }
  }

  function atualizarBotao() {
    const ativo = !!meuStream;
    botao.classList.toggle("ativo", ativo);
    botao.setAttribute("aria-pressed", String(ativo));
    botao.setAttribute("aria-label", ativo
      ? "Desligar câmera e microfone ao vivo"
      : "Ligar câmera e microfone ao vivo");
    botao.innerHTML =
      `<span class="live-ponto" aria-hidden="true"></span> `
      + (ativo ? "Live ligado" : "Live");
    const temMicrofone = !!meuStream?.getAudioTracks().length;
    botaoMudo?.classList.toggle("oculto", !(ativo && temMicrofone));
    botaoMudo?.classList.toggle("mutado", microfoneMutado);
    botaoMudo?.setAttribute("aria-pressed", String(microfoneMutado));
    botaoMudo?.setAttribute("aria-label", microfoneMutado
      ? "Ativar meu microfone" : "Silenciar meu microfone");
    if (botaoMudo) {
      botaoMudo.title = microfoneMutado
        ? "Microfone silenciado — toque para ativar"
        : "Silenciar meu microfone";
      botaoMudo.innerHTML = `<svg class="icone" aria-hidden="true">`
        + `<use href="#${microfoneMutado ? "i-mic-off" : "i-mic"}"></use></svg>`;
    }
  }

  botaoMudo?.addEventListener("click", () => {
    const trilhas = meuStream?.getAudioTracks() || [];
    if (!trilhas.length) return;
    microfoneMutado = !microfoneMutado;
    trilhas.forEach((t) => { t.enabled = !microfoneMutado; });
    atualizarBotao();
  });

  async function ligar() {
    if (ligando || meuStream) return;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      erroMesa("Câmera e microfone só funcionam no link https do Poker.");
      return;
    }
    ligando = true;
    let avisoMicrofone = "";
    try {
      meuStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: 320, height: 240,
                 frameRate: 15 },  // leve para 6 telas
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch {
      // Microfone negado não derruba o Live: entra só com câmera
      // (ouve os outros, mas não fala) e avisa na tela.
      try {
        meuStream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user", width: 320, height: 240,
                   frameRate: 15 },
          audio: false,
        });
        avisoMicrofone = "Microfone negado: Live só com câmera. "
          + "Libere o microfone nas permissões para falar.";
      } catch {
        erroMesa("Permissão da câmera negada. Libere câmera e "
          + "microfone nas permissões do navegador e toque em Live de novo.");
        ligando = false;
        return;
      }
    }
    ligando = false;
    microfoneMutado = false;
    if (avisoMicrofone) erroMesa(avisoMicrofone);
    try {
      const cfg = await api("/api/live/config");
      if (cfg.iceServers?.length) ICE = { iceServers: cfg.iceServers };
    } catch { /* fica o STUN padrão */ }
    streams.set(meuId, meuStream);
    atualizarBotao();
    aplicarVideos();
    await anunciarPresenca();
    consultarSinais();
    timerPresenca = setInterval(anunciarPresenca, 4000);
    timerSinais = setInterval(consultarSinais, 1000);
  }

  function desligar(avisarServidor = true) {
    if (!meuStream) return;
    meuStream.getTracks().forEach((t) => t.stop());
    meuStream = null;
    microfoneMutado = false;
    streams.delete(meuId);
    for (const playerId of [...conexoes.keys()]) fecharConexao(playerId);
    clearInterval(timerPresenca);
    clearInterval(timerSinais);
    timerPresenca = timerSinais = null;
    atualizarBotao();
    aplicarVideos();
    ampliado.classList.add("oculto");
    videoAmpliado.srcObject = null;
    if (avisarServidor && meuId) {
      apiPost("/api/live",
        { code: codigo, player_id: meuId, ativo: false }).catch(() => {});
    }
  }

  /* Botão Live arrastável com o dedo: arrastou, move e guarda a
     posição neste aparelho, sem ligar/desligar. Toque parado
     continua ligando/desligando a câmera. */
  const CHAVE_POS_LIVE = "poker-live-posicao";
  let suprimirCliqueLive = 0;
  const colocarBotaoLive = (x, y) => {
    const pos = {
      x: Math.min(Math.max(4, x), Math.max(4, innerWidth - botao.offsetWidth - 4)),
      y: Math.min(Math.max(4, y), Math.max(4, innerHeight - botao.offsetHeight - 4)),
    };
    botao.classList.add("posicionado");
    botao.style.left = pos.x + "px"; botao.style.top = pos.y + "px";
    return pos;
  };
  try {
    const pos = JSON.parse(localStorage.getItem(CHAVE_POS_LIVE) || "null");
    if (pos && isFinite(pos.x) && isFinite(pos.y)) colocarBotaoLive(pos.x, pos.y);
  } catch { /* posição padrão ao lado do áudio */ }
  let dedoLive = null, inicioLive = null, origemLive = null, arrastouLive = false;
  botao.addEventListener("pointerdown", (e) => {
    if (dedoLive !== null) return;
    dedoLive = e.pointerId; arrastouLive = false;
    inicioLive = { x: e.clientX, y: e.clientY };
    const r = botao.getBoundingClientRect();
    origemLive = { x: r.left, y: r.top };
    try { botao.setPointerCapture(e.pointerId); } catch {}
  });
  botao.addEventListener("pointermove", (e) => {
    if (e.pointerId !== dedoLive || !inicioLive || !origemLive) return;
    const dx = e.clientX - inicioLive.x, dy = e.clientY - inicioLive.y;
    if (!arrastouLive && Math.hypot(dx, dy) < 8) return;
    arrastouLive = true;
    botao.classList.add("arrastando");
    colocarBotaoLive(origemLive.x + dx, origemLive.y + dy);
    e.preventDefault();
  });
  const soltarLive = (e) => {
    if (e.pointerId !== dedoLive) return;
    dedoLive = null; inicioLive = null; origemLive = null;
    botao.classList.remove("arrastando");
    if (arrastouLive) {
      suprimirCliqueLive = Date.now();
      const r = botao.getBoundingClientRect();
      try { localStorage.setItem(CHAVE_POS_LIVE,
        JSON.stringify({ x: Math.round(r.left), y: Math.round(r.top) })); } catch {}
    }
    arrastouLive = false;
  };
  botao.addEventListener("pointerup", soltarLive);
  botao.addEventListener("pointercancel", soltarLive);
  botao.addEventListener("contextmenu", (e) => e.preventDefault());
  addEventListener("resize", () => {
    if (!botao.classList.contains("posicionado")) return;
    const r = botao.getBoundingClientRect();
    colocarBotaoLive(r.left, r.top);
  });

  botao.addEventListener("click", (e) => {
    if (Date.now() - suprimirCliqueLive < 350) { e.preventDefault(); return; }
    if (!meuId) { erroMesa("Entrando na mesa… tente de novo."); return; }
    if (meuStream) desligar(); else ligar();
  });
  window.addEventListener("pagehide", () => {
    if (meuStream && meuId) {
      fetch("/api/live", {
        method: "POST", keepalive: true,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          { code: codigo, player_id: meuId, ativo: false }),
      }).catch(() => {});
    }
  });
  atualizarBotao();
  window.__liveConexoes = conexoes;  // diagnóstico no console
})();
