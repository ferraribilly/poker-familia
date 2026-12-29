/* login.js — Tela de entrar: manda usuário/senha e vai para onde a
   pessoa queria (parâmetro ?proxima=) ou para o lobby. */
"use strict";
document.addEventListener("DOMContentLoaded", () => {
  const campoUsuario = document.getElementById("login-usuario");
  // Conta guardada neste aparelho: já deixa o usuário preenchido.
  const guardada = typeof lerBackupLocal === "function" ? lerBackupLocal() : null;
  if (guardada?.conta?.usuario && campoUsuario && !campoUsuario.value) {
    campoUsuario.value = guardada.conta.usuario;
    const nota = document.createElement("p");
    nota.className = "texto centro";
    nota.textContent = "Conta guardada neste aparelho: entre com sua "
      + "senha que seu saldo volta.";
    document.getElementById("form-login")?.appendChild(nota);
  }
  document.getElementById("form-login")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = document.getElementById("erro-login");
    erro.textContent = "";
    const usuario = document.getElementById("login-usuario").value;
    const senha = document.getElementById("login-senha").value;
    try {
      try {
        await apiPost("/api/conta/entrar", { usuario, senha });
      } catch (err) {
        // Servidor reiniciou sem banco e perdeu a conta? Restaura a
        // foto guardada neste aparelho (a senha confere no servidor).
        const snapshot = typeof lerBackupLocal === "function"
          ? lerBackupLocal(usuario) : null;
        if (!snapshot) throw err;
        await apiPost("/api/conta/restaurar-local", { snapshot, senha });
      }
      const proxima = new URLSearchParams(location.search).get("proxima");
      location.href = proxima && proxima.startsWith("/") ? proxima : "/lobby";
    } catch (err) { erro.textContent = err.message; }
  });
});
