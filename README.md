# Poker

Texas Hold'em profissional em tempo real para jogar com amigos
no fim de semana — inclusive quem está em outro país, entrando pelo link.

**Simulação de família, sem dinheiro real.** O jogo é com **saldo
em reais brasileiros (R$), um saldo só**: todo mundo começa com
**R$ 10,00 de saldo**, aposta mínima R$ 1,00 (blinds R$ 0,50/R$ 1,00),
e aposta, pote e saldo na mesa são todos em R$ — sem ficha e sem
conversão. Comprar é uma coisa só: **comprar saldo** na Carteira
(pacote + dados + pagamento simulado aprovado, o saldo cai e joga).
Saque é via chave Pix cadastrada, com confirmação simulada:
sacou, saiu — o valor baixa do saldo total. Sem transferência
Pix real, cartão, depósito real nem prêmio. Jogo de
cartas para adultos (+18), só por diversão.

## Como funciona

- **Uma tela para cada função**, cada uma no seu endereço:
  `/` abertura animada → `/login` → `/registro` (com foto de perfil
  opcional ou avatar pronto) → `/lobby` → `/mesas` → `/mesa/<código>`
  (o jogo) → `/carteira` (saldo, comprar saldo, sacar via Pix e
  histórico, tudo na mesma tela) → `/perfil` → `/ranking` →
  `/regras` → `/configuracoes`.
- **Sem registro/login não entra de jeito nenhum.** Não existe visitante:
  deslogado só acessa abertura, login e registro; o resto manda para o
  login (páginas) ou responde 401 (API).
- **Conta de verdade**: nome, e-mail/usuário e senha guardada só como
  hash PBKDF2 com salt. A sessão (90 dias) também só fica guardada como
  hash do token. Saldo em R$, foto/avatar,
  nível/XP e estatísticas ficam salvos e voltam em qualquer aparelho.
- **Carteira (`/carteira`)**: um saldo só em R$, com comprar saldo,
  sacar via Pix e histórico com data e hora no modelo brasileiro —
  sem abas nem botões repetidos. Bônus do dia: +2% do saldo (sem saldo, sem bônus).
- **Comprar saldo**: pacote de saldo, nome completo, CPF (validado)
  e telefone com DDD, botão Gerar pagamento e comprar. Simulação,
  sem cobrança: aprovou, o saldo cai na conta. CPF
  inteiro não é guardado — só mascarado; telefone idem.
- **Foto ou avatar pronto**: no registro dá para mandar uma foto pequena
  (validada e reduzida para 256×256 no servidor) ou escolher um avatar
  pronto (personagens para escolher). A foto/
  avatar aparece no topo, no lobby, no perfil, no ranking e na mesa.
- **Mesas numeradas automáticas**: **Jogar agora** cai na primeira
  mesa aguardando com vaga (**Mesa 1**, **Mesa 2**, **Mesa 3**…,
  até 6 jogadores cada); se lotou ou já está jogando, monta a
  próxima numerada sem esperar acabar. Mesa jogando — inclusive
  sozinho com 5 robôs — continua sem parar: robô **não cede
  lugar** e ninguém entra nela pelo caminho automático; quem chega
  monta a mesa dele e escolhe jogar com robôs ou convidar gente
  pelo código/link `/mesa/<código>`. Convite só entra com vaga de
  verdade (lugar livre). Robôs completam a mesa até 6 ao iniciar.
  Aposta mínima: **R$ 1,00** (blinds R$ 0,50/R$ 1,00). Destaque visual
  **SUA VEZ** piscando quando é a sua vez — **sem voz falada**. No
  celular a mesa é oval **deitada**, ocupando a largura, com topo,
  sala, mensagem, painel de saldo, suas cartas e botões de ação na
  mesma tela, sem rolar para jogar; virando o celular de lado, a
  mesa fica à esquerda e painel/ações à direita. A tela só rola
  sozinha se algum botão ficar fora da vista, e o histórico
  continua abaixo, separado, para ler rolando.
- **Mesa neon estilo profissional**: jogadores ao redor da mesa oval com
  foto/avatar grande em anel neon brilhante, nome e saldo na placa
  embaixo (saldo abreviado: 450K, 1,5M), aposta em selo losango ao
  lado, cartinhas dos outros ao lado do avatar e você embaixo no
  centro, maior, com as cartas grandes na frente. Histórico em
  terminal colorido e chat continuam em painéis separados, abaixo.
- **Navegação enxuta, sem botão repetido**: menu do topo e rodapé
  do celular têm só Início, Mesas, Carteira, Ranking e Perfil.
  Cada ação tem **um lugar certo**: comprar saldo e sacar são
  seções dentro da Carteira do rodapé (sem barra de abas no topo
  dela; comprar também aparece no card de bloqueio da mesa sem saldo),
  música mora em Configurações, Versão para Computador/Celular
  mora no botão visível do topo,
  Regras/Configurações/Sair moram no Perfil, Baixar app (com X)
  mora no topo, Copiar link mora na mesa e Jogar agora mora no
  Início. O saldo do topo é só mostrador. Os endereços antigos
  `/loja`, `/saque` e `?aba=...` caem na seção certa da Carteira.
- **Compra de saldo dentro da Carteira**: pacotes de saldo em R$
  (R$ 10,00, R$ 20,00, R$ 50,00, R$ 100,00, R$ 250,00 e R$ 500,00),
  quantidade com menos/mais, dados do comprador e pagamento
  simulado; aprovou, o saldo cai na conta e já joga. Clique duplo
  não credita duas vezes. Sem zoom sozinho ao comprar
  (`touch-action: manipulation`, campos de no mínimo 16px, card de
  confirmação parado); zoom manual com dois dedos continua.
- **Saldo ao vivo**: painel "Meu saldo" na mesa (na mesa, apostado
  nesta mão, pote e meu saldo total) mexendo na hora a
  cada aposta, ganho, perda, compra, bônus e saque, com variação
  (+/-) e resultado líquido da mão no fim. O saldo do topo é o total
  ao vivo (fora da pilha + na mesa + apostado + recompra pendente) e pisca
  verde/vermelho quando muda. A placa de cada jogador mostra o número
  exato, sem abreviar. Pote pago zera na tela. Uma conta senta numa
  mesa só: criar/entrar em outra entre mãos libera o lugar antigo sem
  duplicar saldo; no meio da mão, bloqueia.
- **Sacar via Pix**: seção dentro da Carteira com saldo, disponível
  para saque, saldo depois, chave Pix cadastrada só mascarada e
  editável, valor em R$, sacar tudo, confirmação simulada e
  histórico com ID do saque, data e hora. A notificação push do
  saque mostra só o valor e o ID do saque. Sacou, saiu: o valor baixa do saldo
  total de verdade. Só entre uma mão e outra se estiver sentado.
  Sem transferência Pix real.
- **Extras**: musiquinha de fundo discreta ligável em
  Configurações, luzes premium, chat da família em botão flutuante redondo, sem mensagens prontas, bônus do dia,
  ranking e **PWA instalável**: `static/manifest.json` servido em
  `/manifest.json` (nome, cores black premium, idioma pt-BR e ícones
  192/512, incluindo maskable) + service worker + botão **Baixar app**
  com X para dispensar no topo. Ao clicar, abre a instalação do
  navegador quando ele oferece; se não oferecer, mostra o passo a
  passo do Android/Chrome e do iPhone/Safari. Fechou pelo X, fica
  lembrado no aparelho e dá para baixar depois em
  Perfil → Configurações. Para instalar de verdade fora do
  `localhost`, o site precisa estar em HTTPS.
  O topo é compacto e sem anúncio.
- **Versão para Computador**: botão visível no topo que troca a
  tela para o modo computador
  (viewport `width=1280`, layout largo com zoom e rolagem lateral
  no celular) e volta com "Voltar para Versão Celular"
  (`width=device-width, initial-scale=1.0`). A escolha fica
  guardada no aparelho e vale para todas as telas.

## Rodar no computador (demonstração)

```bash
pip install -r requirements.txt
python app.py          # http://localhost:5000
python test_poker.py   # testes automáticos (mais de 90 verificações)
```

Sem `MONGO_URI`, o sistema roda em **modo demonstração local**: as contas
ficam em `data/contas.json` neste computador (a tela mostra o selo
"modo demonstração local" no rodapé). Serve para testar; para deixar
online para a família, use o MongoDB abaixo.

## MongoDB (produção)

As contas, carteiras e sessões ficam no MongoDB, nas coleções
**`contas`** (perfil embutido: saldo, foto/avatar, XP, estatísticas),
**`carteira_poker`** (usuário, `saldo_carteira`/`saldo_carteira_centavos`,
chave Pix do saque só mascarada, histórico de compras/saques Pix simulados e
datas no modelo brasileiro), **`sessoes`** (só o hash do token),
**`admin_poker`** (sessões do painel administrador; a senha vem
só da variável de ambiente `POKER_SENHA_ADMIN`),
**`sessoes_admin`** (só o hash do token do administrador),
**`auditoria_admin`** (cada ajuste do painel, com data e hora) e
**`salas_poker`** (foto de cada mesa/sala: código, jogadores, pilhas
e mão em andamento — salva a cada mudança e restaurada na subida,
para deploy/reinício não apagar as salas).
**Em produção (Render) o Mongo é obrigatório:** sem `MONGO_URI`
o servidor mostra erro claro e não joga em JSON efêmero — era o
JSON apagado a cada deploy que fazia a mesa sumir depois do push.
Sem `MONGO_URI` fora de produção, a demonstração local guarda o
equivalente em `data/contas.json`, com aviso na tela.

**Cache de sessão/conta/carteira:** ficam na memória do servidor por
5 segundos, para o polling da mesa (450ms) + saldo (2s) não martelar
o Mongo com a mesma busca sem parar. Mesa, cartas, apostas e pote
**não** passam por cache — vêm direto da sala em memória a cada
polling, em tempo real entre os jogadores. Saldo gravado (fim de mão,
depósito, saque, bônus, ajuste do admin) atualiza o cache na mesma
hora; só mudança feita fora do servidor (direto no Mongo) pode levar
até 5 segundos para aparecer.
Nenhuma credencial fica no código nem no zip: tudo vem de variáveis
de ambiente.

| Variável | Para quê |
|---|---|
| `MONGO_URI` | Endereço de conexão do MongoDB (Atlas ou local) |
| `MONGO_DB` | Nome do banco (opcional; padrão `poker_familia`) |
| `PORT` | Porta do servidor (opcional; padrão `5000`) |
| `POKER_DATA_FILE` | Só no modo demonstração: onde fica o JSON local |
| `POKER_SENHA_ADMIN` | Senha do painel `/admin` (só no Render; sem ela ninguém entra) |
| `MP_ACCESS_TOKEN_TESTE` | Access token de TESTE do Mercado Pago (só no Render; compra de saldo pelo checkout transparente de teste) |
| `MP_PUBLIC_KEY_TESTE` | Public key de TESTE do Mercado Pago (vai p/ o navegador montar o Payment Brick Pix/cartão de teste) |
| `CLOUDINARY_CLOUD_NAME` | Cloudinary p/ áudio das mensagens da mesa (opcional; sem ele o chat fica só texto) |
| `CLOUDINARY_UPLOAD_PRESET` | OPCIONAL: nome de preset unsigned do Cloudinary (não é API Key nem Secret; só alternativa sem key+secret) |
| `CLOUDINARY_API_KEY` | API key do Cloudinary (com cloud name + secret, liga o áudio assinado, sem preset) |
| `CLOUDINARY_API_SECRET` | API secret do Cloudinary (só no Render; com cloud name + key, liga o áudio assinado, sem preset) |
| `BITLY` | Token do Bitly (Render ou salvo cifrado no admin → Configuração → Bitly, colar/.txt; ambiente manda; encurta o link de compartilhar do admin/convite; sem token ou com erro, vai o link normal) |

**Mercado Pago em modo teste:** com `MP_ACCESS_TOKEN_TESTE` e
`MP_PUBLIC_KEY_TESTE` definidas no Render, a compra de saldo usa o
checkout transparente do Mercado Pago (Pix e cartão de teste —
cada um liga/desliga no admin → Configuração → Mercado Pago →
Métodos no checkout, salvo no Mongo, pelo menos um ligado e o
checkout só mostra os ligados — sem
dinheiro real), com `device_id` do security.js. O webhook é o
servidor que já existe (`notification_url` =
`https://wfsvp.onrender.com/checkout_trasparente/notificacoes`);
neste app não há webhook — o saldo só cai depois de consultar o
pagamento na API do MP e ver `approved` com valor e referência
batendo. Sem as duas variáveis, a compra continua simulada e a
tela avisa. As credenciais de teste também podem ser coladas/enviadas
em .txt no admin → Configuração (salvas cifradas no Mongo).
**Contas extras com split de 50%:** no admin → Configuração →
Mercado Pago → Contas, cada upload de .txt (ou colar credenciais)
adiciona Conta 1, Conta 2... (cifradas no Mongo, nome opcional).
No checkout o jogador escolhe em qual conta depositar; conta extra
cria o pagamento com o token dela e `application_fee` de 50% do
valor, que vai pra conta principal (split do checkout transparente
em marketplace; token da conta extra precisa ser o OAuth dela
autorizando a aplicação principal). Conta principal não tem split.

**Áudio nas mensagens:** botão de microfone no chat da mesa grava
(segurar grava, soltar envia, arrastar cancela; máx. 10s) e sobe pro Cloudinary; quem está na mesa toca pra ouvir.
Liga com `CLOUDINARY_CLOUD_NAME` + `CLOUDINARY_API_KEY` +
`CLOUDINARY_API_SECRET` (upload assinado, SEM preset), no
Render — `CLOUDINARY_UPLOAD_PRESET` é opcional, só nome de preset
unsigned como alternativa — ou colado/enviado em .txt no admin → Configuração (cifrado
no Mongo). Sem Cloudinary, fica sem áudio com aviso discreto e o
chat continua em texto. Nenhuma tela recarrega puxando pra baixo
(pull-to-refresh desligado no app inteiro, rolagem normal segue).

## Painel administrador (`/admin`)

Quem organiza o jogo entra em **`/admin`** (link discreto também no
Perfil) com a senha definida na variável de ambiente
**`POKER_SENHA_ADMIN`** no Render, separada da conta de jogador.
Sem essa variável, ninguém entra no painel. Não há criação de
senha no primeiro acesso nem troca de senha pelo painel, e a
senha nunca fica escrita no código nem no Git. Cinco senhas erradas seguidas bloqueiam novas
tentativas por 10 minutos.

No painel dá para ver cada jogador (foto/avatar, saldo na mesa, sacado,
total, última atividade e estado da conta) e, com
confirmação e motivo opcional: adicionar/retirar saldo, zerar o
sacado e redefinir a senha do
jogador (senha temporária mostrada uma única vez). **Bloquear conta
exige o motivo real do bloqueio**: o jogador cai na página
`/bloqueio` vendo esse motivo, sem acesso a lobby, mesa, carteira
ou jogo, até o administrador desbloquear (o motivo é limpo).
Saldo nunca fica negativo, ajuste na mesa entra entre mãos (ou como
recompra pendente no meio da mão, sem quebrar a mão) e **tudo** fica
registrado na auditoria do painel, com data e hora brasileiras.

**MongoDB Atlas (grátis):**
1. Crie conta em mongodb.com/atlas e um cluster gratuito (M0).
2. Em *Database Access*, crie um usuário com senha forte.
3. Em *Network Access*, libere o IP da hospedagem (ou `0.0.0.0/0` se a
   hospedagem tiver IP variável — a senha forte protege).
4. Em *Connect → Drivers*, copie a URI, algo como
   `mongodb+srv://usuario:senha@cluster0.xxxx.mongodb.net/`.
5. Na hospedagem (Render, Railway, VPS...), defina a variável de
   ambiente `MONGO_URI` com essa URI. Nunca cole a URI no código.

**MongoDB local:** instale o MongoDB e use
`MONGO_URI=mongodb://localhost:27017`.

Se a `MONGO_URI` estiver definida mas o MongoDB não responder, o
sistema falha fechado com erro claro (nunca cai para demonstração
em produção) e tenta restaurar as mesas de novo na próxima
requisição.

**Subir online:** publique atrás de HTTPS (necessário para instalar o
PWA e para o cookie de sessão seguro), por exemplo:
`gunicorn app:app` com `MONGO_URI` definida no ambiente.

## Mapa da estrutura (onde fica cada coisa)

```
poker-familia-servidor/
├── app.py                  Ponto de entrada: `python app.py` / `gunicorn app:app`
├── requirements.txt        Dependências (Flask, gunicorn, pymongo, Pillow)
├── test_poker.py           Testes automáticos em demonstração (+ mock do Mongo)
├── README.md               Este arquivo
├── docs/
│   └── guia-da-familia.md  Guia rápido para um parente mexer no sistema
├── servidor/               O "cérebro" (Python), um arquivo por assunto:
│   ├── __init__.py         Monta o aplicativo Flask (criar_app)
│   ├── configuracao.py     Constantes: aposta mínima, pacotes de saldo, avatares
│   ├── banco.py            MongoDB (MONGO_URI) ou demonstração local (JSON)
│   ├── carteira.py         Carteira (coleção carteira_poker)
│   ├── mercadopago.py      Mercado Pago modo teste (token só do ambiente)
│   ├── contas.py           Registro, login, sessão, perfil e foto de perfil
│   ├── jogo.py             Motor do Texas Hold'em: baralho, mãos, salas, robôs
│   ├── salas_salvas.py     Salas salvas no banco: deploy não apaga as mesas
│   ├── admin.py            Painel administrador (/admin): senha, ajustes, auditoria
│   ├── rotas_paginas.py    Uma rota para cada tela (com trava de login)
│   └── rotas_api.py        Rotas /api/... (conta, loja, saque, mesas, chat)
├── telas/                  Uma tela por função (HTML):
│   ├── base.html           Molde comum: topo compacto, menu enxuto, rodapé
│   ├── _comprar_fichas.html Seção Comprar saldo dentro da Carteira
│   ├── _saque_moedas.html  Seção Sacar via Pix na Carteira
│   ├── abertura.html       Splash animada com luzes premium
│   ├── login.html          Entrar na conta
│   ├── registro.html       Criar conta (foto opcional + avatares prontos)
│   ├── lobby.html          Início: saldo, jogar agora, código
│   ├── mesas.html          Mesas numeradas: aguardando/jogando e vagas
│   ├── mesa.html           O jogo: mesa oval, SUA VEZ, chat, histórico
│   ├── carteira.html       Carteira completa: saldo, compra, saque, histórico
│   ├── perfil.html         Foto/avatar, nível, estatísticas, sair
│   ├── ranking.html        Ranking da família
│   ├── regras.html         Como joga e força das mãos
│   └── configuracoes.html  Música, sons, luzes, chat, modo computador
└── static/                 Arquivos que o navegador baixa:
    ├── css/base.css        Visual premium de todas as telas
    ├── js/                 Um JavaScript por tela + o comum:
    │   ├── comum.js        Avatar SVG, música, instalar app, sair, avisos
    │   ├── abertura.js     Barra de progresso da splash
    │   ├── login.js        Enviar login
    │   ├── registro.js     Prévia da foto e escolha do avatar
    │   ├── lobby.js        Jogar agora, entrar com código, bônus do dia
    │   ├── mesas.js        Mesas numeradas em ordem e vagas
    │   ├── mesa.js         Jogo em tempo real (consulta o estado a cada 1,5s)
    │   ├── carteira.js     Conferir carteira uma vez ao abrir (sem polling)
    │   ├── loja.js         Painel de compra estável, sem recarregar sozinho
    │   ├── saque.js        Sacar da mesa p/ conta (só entre mãos)
    │   ├── perfil.js       Estatísticas e salvar foto/avatar/nome
    │   ├── ranking.js      Pódio e lista do ranking
    │   └── configuracoes.js Preferências deste aparelho
    ├── img/logo.svg        Logo (ficha dourada desenhada em SVG)
    ├── manifest.json       Manifesto do PWA (virar app instalável)
    ├── icons/              Ícones do PWA (192/512, maskable e Apple)
    └── sw.js               Service worker do PWA (instalar no celular)
```

Todo arquivo tem cabeçalho em português explicando para que serve, e as
funções têm comentários — feito para um parente conseguir mexer um dia.

## Limitações honestas

- As mesas são salvas no MongoDB a cada mudança e restauradas na
  subida: deploy/reinício volta com código, jogadores, pilhas e a
  mão do ponto em que estava (com `MONGO_URI` configurada).
- O saldo da conta é atualizado no fim de cada mão; sair no meio de uma
  mão pode deixar o saldo como estava no início dela.
- A foto de perfil fica embutida na conta (imagem pequena, ~256×256);
  não é um álbum de fotos.
- Sem `MONGO_URI` é só demonstração local — não deixe a família jogar
  "para valer" (na resenha) sem o MongoDB configurado.


## Sem MongoDB (storage do navegador)

Sem `MONGO_URI`, conta e saldo ficam guardados no storage do
navegador de cada jogador (neste aparelho) e são restaurados ao
entrar com a senha, mesmo se o servidor reiniciar e apagar o
disco. Com `MONGO_URI` configurada, quem manda é o MongoDB e
nenhuma cópia fica no aparelho.
