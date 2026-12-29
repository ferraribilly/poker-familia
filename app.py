# -*- coding: utf-8 -*-
"""
app.py — Ponto de entrada do Poker (é só isto aqui na raiz).

Rode local:    python app.py            -> http://localhost:5000
Online:        gunicorn app:app         (atrás de HTTPS, com MONGO_URI)

Todo o resto mora em pastas organizadas (veja o mapa no README.md):
  servidor/  regras do jogo, contas, banco de dados e rotas
  telas/     uma tela por função (abertura, login, lobby, mesa, loja...)
  static/    css/, js/ (um por tela), img/ e ícones do PWA

Moedas 100% fictícias: sem dinheiro real, Pix, cartão ou prêmio. Saque só simulado, da mesa para a conta.
"""
import os

from servidor import criar_app

app = criar_app()

if __name__ == "__main__":
    porta = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=porta, debug=False)
