/* login.js — Tela de entrar: manda usuário/senha e vai para onde a
   pessoa queria (parâmetro ?proxima=) ou para o lobby. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("form-login")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = document.getElementById("erro-login");
    erro.textContent = "";
    try {
      await apiPost("/api/conta/entrar", {
        usuario: document.getElementById("login-usuario").value,
        senha: document.getElementById("login-senha").value,
      });
      const proxima = new URLSearchParams(location.search).get("proxima");
      location.href = proxima && proxima.startsWith("/") ? proxima : "/lobby";
    } catch (err) { erro.textContent = err.message; }
  });
});
