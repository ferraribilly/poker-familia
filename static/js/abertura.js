/* abertura.js — Loading simples: enche a barra e segue para o destino. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const caixa = document.getElementById("abertura");
  const destino = caixa?.dataset.destino || "/login";
  const barra = document.getElementById("abertura-progresso");
  const trilho = barra?.parentElement;
  let pct = 0;
  const timer = setInterval(() => {
    pct = Math.min(100, pct + 4);
    if (barra) barra.style.width = pct + "%";
    if (trilho) trilho.setAttribute("aria-valuenow", String(pct));
    if (pct >= 100) { clearInterval(timer); location.href = destino; }
  }, 90);
});
