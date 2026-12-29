/* ranking.js — Pódio com troféus e lista completa dos jogadores. */
"use strict";

/* Troféu desenhado em SVG, sem emoji. A cor vem da classe do lugar:
   ouro para o 1º, prata para o 2º e bronze para o 3º. */
function trofeuSvg() {
  return `<svg class="trofeu-svg" viewBox="0 0 120 112" role="img" aria-label="Troféu">
    <path class="trofeu-alca" d="M34 24H18c0 22 9 34 25 38" />
    <path class="trofeu-alca" d="M86 24h16c0 22-9 34-25 38" />
    <path class="trofeu-copa" d="M32 10h56v28c0 20-12 34-28 34S32 58 32 38Z" />
    <path class="trofeu-brilho" d="M42 17h10v34c-6-4-10-11-10-20Z" />
    <path class="trofeu-estrela" d="m60 27 4.2 8.7 9.6 1.3-7 6.7 1.7 9.5L60 48.7l-8.5 4.5 1.7-9.5-7-6.7 9.6-1.3Z" />
    <path class="trofeu-haste" d="M54 70h12l3 15H51Z" />
    <path class="trofeu-base" d="M38 86h44l4 12H34Z" />
    <path class="trofeu-base-linha" d="M34 98h52" />
  </svg>`;
}

document.addEventListener("DOMContentLoaded", async () => {
  const podio = document.getElementById("podio");
  const lista = document.getElementById("lista-ranking");
  try {
    const { ranking } = await api("/api/ranking");
    const lugares = [
      { classe: "ouro", rotulo: "1º lugar" },
      { classe: "prata", rotulo: "2º lugar" },
      { classe: "bronze", rotulo: "3º lugar" },
    ];
    /* Pódio clássico: 2º à esquerda, 1º no centro e mais alto, 3º à direita. */
    const ordemPodio = [1, 0, 2].filter((i) => ranking[i]);
    podio.style.gridTemplateColumns =
      ordemPodio.length === 1 ? "minmax(180px, 280px)" :
      `repeat(${ordemPodio.length}, minmax(0, 1fr))`;
    podio.innerHTML = ordemPodio.map((i) => {
      const r = ranking[i];
      const lugar = lugares[i];
      const eu = r.nome === window.CONTA?.nome;
      return `<article class="podio-lugar ${lugar.classe}${eu ? " eu" : ""}"
          aria-label="${lugar.rotulo}: ${escapar(r.nome)}">
        <span class="podio-posicao">${i + 1}º</span>
        <div class="podio-trofeu">${trofeuSvg()}</div>
        <div class="podio-foto">${avatarHtml(r)}</div>
        <strong class="podio-nome" title="${escapar(r.nome)}">${escapar(r.nome)}</strong>
        <span class="podio-fichas">${icone("coin")} ${fmtBRL(r.saldo)}</span>
        <small class="podio-vitorias">${fmt(r.vitorias)} vitória${Number(r.vitorias) === 1 ? "" : "s"}</small>
      </article>`;
    }).join("");

    lista.innerHTML = ranking.map((r, i) => {
      const eu = r.nome === window.CONTA?.nome;
      return `<li class="${eu ? "eu" : ""}">
        <span class="ranking-posicao">${i + 1}º</span>
        <span class="ranking-foto">${avatarHtml(r)}</span>
        <span class="ranking-jogador">
          <strong title="${escapar(r.nome)}">${escapar(r.nome)}</strong>
          <small>${fmt(r.vitorias)} vitória${Number(r.vitorias) === 1 ? "" : "s"}</small>
        </span>
        <span class="pontos">${icone("coin")} ${fmtBRL(r.saldo)}</span>
      </li>`;
    }).join("") || `<li class="texto">Ninguém no ranking ainda.</li>`;
  } catch (err) {
    podio.innerHTML = "";
    lista.innerHTML = `<li class="erro">${escapar(err.message)}</li>`;
  }
});
