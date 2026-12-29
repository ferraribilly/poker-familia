/* registro.js — Criar conta com foto opcional (prévia na hora) e
   avatar pronto. Envia como formulário para o servidor validar a foto. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const campoAvatar = document.getElementById("registro-avatar");
  const campoNome = document.getElementById("registro-nome");
  const previa = document.getElementById("foto-previa");
  const grade = document.getElementById("avatares-prontos");
  let fotoEscolhida = false;

  function pintarPrevia() {
    if (fotoEscolhida) return;
    previa.innerHTML = avatarSvg(campoAvatar.value, campoNome.value || "Você");
  }
  montarEscolhaAvatar(grade, campoAvatar, "Você", campoAvatar.value);
  grade.addEventListener("avatar-escolhido", pintarPrevia);
  campoNome.addEventListener("input", pintarPrevia);
  pintarPrevia();

  document.getElementById("registro-foto")?.addEventListener("change", (e) => {
    const arquivo = e.target.files[0];
    fotoEscolhida = Boolean(arquivo);
    if (arquivo) {
      const img = document.createElement("img");
      img.className = "avatar-img"; img.alt = "Prévia da sua foto";
      img.src = URL.createObjectURL(arquivo);
      previa.replaceChildren(img);
    } else pintarPrevia();
  });

  document.getElementById("form-registro")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = document.getElementById("erro-registro");
    erro.textContent = "";
    try {
      const resp = await fetch("/api/conta/registrar",
        { method: "POST", body: new FormData(e.target) });
      const dados = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(dados.error || "Não deu para criar a conta.");
      if (dados.backup_local && typeof salvarBackupLocal === "function") {
        salvarBackupLocal(dados.backup_local);
      }
      location.href = "/lobby";
    } catch (err) { erro.textContent = err.message; }
  });
});
