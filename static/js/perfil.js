/* perfil.js — Estatísticas, trocar foto/avatar/nome e sair da conta. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  pintarNivel("perfil");
  const stats = window.CONTA.perfil.stats;
  document.getElementById("stats-grid").innerHTML = [
    ["cards", "Mãos jogadas", stats.maos], ["trophy", "Vitórias", stats.vitorias],
    ["coin", "Maior prêmio", `${fmtBRL(stats.maiorPremio)}`],
    ["cart", "Compras", stats.compras],
  ].map(([ic, rotulo, valor]) =>
    `<div class="stat"><small>${icone(ic)} ${rotulo}</small><strong>${valor}</strong></div>`).join("");

  const campoAvatar = document.getElementById("perfil-avatar");
  montarEscolhaAvatar(document.getElementById("avatares-prontos"),
                      campoAvatar, window.CONTA.nome, campoAvatar.value);

  document.getElementById("form-perfil")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = document.getElementById("erro-perfil");
    erro.textContent = "";
    const form = new FormData(e.target);
    if (document.getElementById("perfil-remover-foto").checked) {
      form.set("remover_foto", "1");
    }
    try {
      const resp = await fetch("/api/conta/perfil", { method: "POST", body: form });
      const dados = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(dados.error || "Não deu para salvar o perfil.");
      window.CONTA = dados.conta;
      pintarMeuAvatar();
      toast("Perfil salvo! Foto/avatar já aparecem no lobby e na mesa.");
    } catch (err) { erro.textContent = err.message; }
  });
});
