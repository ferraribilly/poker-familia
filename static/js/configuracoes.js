/* configuracoes.js — Liga/desliga música, sons, luzes e chat.
   Tudo fica guardado neste aparelho (localStorage via Prefs). */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const prefs = Prefs.ler();
  const musica = document.getElementById("cfg-musica");
  const volume = document.getElementById("cfg-volume");
  const som = document.getElementById("cfg-som");
  const animacao = document.getElementById("cfg-animacao");
  const chat = document.getElementById("cfg-chat");
  musica.checked = prefs.musica; volume.value = prefs.volume;
  som.checked = prefs.som; animacao.checked = prefs.animacao;
  chat.checked = prefs.chat;

  function salvar() {
    Prefs.salvar({ musica: musica.checked, volume: Number(volume.value),
                   som: som.checked, animacao: animacao.checked,
                   chat: chat.checked });
  }
  musica.addEventListener("change", () => {
    salvar();
    if (musica.checked) iniciarMusica(); else pararMusica();
  });
  volume.addEventListener("input", () => {
    salvar();
    if (musica.checked) iniciarMusica();  // reaplica o volume na hora
  });
  [som, animacao, chat].forEach((el) => el.addEventListener("change", salvar));
});
