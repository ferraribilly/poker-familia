/* abertura.js — Splash animada: barra de progresso e depois segue para
   o lobby (logado) ou login (deslogado). Botão Pular vai na hora. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const caixa = document.getElementById("abertura");
  const destino = caixa?.dataset.destino || "/login";
  const barra = document.getElementById("abertura-progresso");
  const status = document.getElementById("abertura-status");
  const frases = ["Preparando a mesa…", "Embaralhando as cartas…",
                  "Separando o saldo…", "Chamando os robôs…"];
  let pct = 0;
  const timer = setInterval(() => {
    pct = Math.min(100, pct + 4);
    if (barra) barra.style.width = pct + "%";
    if (status) status.textContent = frases[Math.min(frases.length - 1, pct / 28 | 0)];
    if (pct >= 100) { clearInterval(timer); location.href = destino; }
  }, 90);
  document.getElementById("btn-pular-abertura")
    ?.addEventListener("click", () => { clearInterval(timer); location.href = destino; });
});
