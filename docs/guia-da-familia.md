# Guia rápido para um parente mexer no Poker

Este guia é para quem um dia precisar cuidar do sistema sem ser
programador profissional. O mapa completo das pastas está no `README.md`.

## As 5 coisas mais prováveis de querer mudar

1. **Pacotes de saldo** — `servidor/configuracao.py`, lista
   `PACOTES_SALDO` (R$ 10,00 a R$ 500,00 de saldo). Mude o valor em
   centavos (`preco_centavos`) e reinicie. Comprar saldo é uma coisa
   só: pacote + dados + pagamento simulado, o saldo cai e joga.
   A carteira fica em `servidor/carteira.py` e na coleção
   `carteira_poker` do MongoDB. Ao cadastrar: R$ 10,00 de saldo.
2. **Aposta mínima** — `servidor/configuracao.py`, `BIG_BLIND = 100`
   (centavos = R$ 1,00; small blind R$ 0,50).
3. **Sacar saldo da mesa** — seção `telas/_saque_moedas.html` dentro da
   Carteira (`telas/carteira.html`) + `static/js/saque.js`;
   a regra (só entre mãos, total não muda) fica em
   `servidor/rotas_api.py`, função `api_saque`.
4. **Nome dos robôs** — `servidor/configuracao.py`, lista `BOT_NAMES`.
5. **Avatares prontos** — `servidor/configuracao.py`, lista `AVATARES`
   (o desenho é gerado em `static/js/comum.js`, função `avatarSvg`).

## Se algo parar de funcionar

- Abra `/api/saude` no navegador: mostra se está em `mongodb` ou
  `demonstracao` e o erro do Mongo, se houver.
- Rode `python test_poker.py`: se todas as verificações passarem, o
  problema provavelmente é hospedagem/ambiente, não o código.
- Conta não entra: confira se a `MONGO_URI` está definida na hospedagem
  e se o IP dela está liberado no MongoDB Atlas (*Network Access*).

## Regras que não devem ser quebradas

- Saldo sempre simulado: nada de Pix, cartão, depósito real, saque
  para banco ou prêmio. O jogo é saldo em R$ direto, sem ficha.
  Sacar só tira o saldo da mesa e deixa na Carteira, entre mãos.
- Sem login não joga: não recoloque entrada de visitante.
- Senha nunca em texto puro; credencial do Mongo só em variável de
  ambiente, nunca escrita no código.
