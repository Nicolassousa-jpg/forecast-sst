# Forecast SST

[![testes](https://github.com/Nicolassousa-jpg/forecast-sst/actions/workflows/tests.yml/badge.svg)](https://github.com/Nicolassousa-jpg/forecast-sst/actions/workflows/tests.yml)

Sistema web para planejar e controlar o orçamento de **Saúde, Segurança e Meio Ambiente (SST)** de uma operação logística com dezenas de unidades (CADs).
Os supervisores ajustam o forecast mensal de cada categoria de custo. Os gerentes acompanham o cluster, e um validador aprova ou rejeita cada mudança, com auditoria completa.

> **Projeto de portfólio.** Construído para uma operação logística real e publicado aqui em **modo demonstração**. A empresa ("Acme Logística"), as pessoas, os códigos de unidade e **todos os valores são fictícios**.

**Stack:** Python 3.11 · Flask · Flask-SocketIO (gevent) · gspread / Google Sheets API · bcrypt · pytest · Tailwind CSS · Chart.js · Lucide

![Fila de aprovações do validador](docs/img/validador.png)

Uma proposta enviada pelo supervisor aparece na fila do validador sem recarregar a página (Socket.IO):

![Solicitação chegando em tempo real](docs/img/aprovacao-tempo-real.gif)

<details>
<summary><b>Mais telas</b></summary>

**Cockpit nacional** (orçado, realizado e projetado com filtros cruzados)

![Cockpit nacional](docs/img/cockpit.png)

**Dashboard do supervisor** (forecast × orçamento × realizado dos seus CADs)

![Dashboard do supervisor](docs/img/dashboard.png)

**Reporte mensal de custos** (HC, volume, CPI e custo por categoria, exportável)

![Reporte de custos](docs/img/reporte.png)

**Login com o painel do modo demonstração**

![Login](docs/img/login.png)

</details>

## O que o sistema faz

| Perfil | O que vê e faz |
|---|---|
| **Supervisor** | Edita o forecast mensal dos seus CADs dentro da janela de edição; cada mudança vira uma solicitação com justificativa |
| **Gerente / Gerente nacional** | Acompanha o cluster (ou o país): orçado × forecast × realizado, desvios e reporte de custos |
| **Validador** | Fila de aprovações em tempo real, cockpit nacional com filtros cruzados, edição direta e histórico de auditoria |
| **Desenvolvedor** | Painel técnico: usuários, escopos, cache, backups, saúde das planilhas e anomalias |

Destaques técnicos:

- **Google Sheets como banco de dados**, via `gspread`, com cache em memória, aquecimento no startup, refresh em background e retry com backoff para lidar com a cota da API.
- **Tempo real** com Flask-SocketIO: novas solicitações, aprovações e notificações chegam sem recarregar a página.
- **Autenticação própria**: bcrypt, troca forçada no primeiro acesso, histórico de senhas, bloqueio por tentativas, rate limit e captcha no "esqueci minha senha".
- **Janela de edição** controlada pelo validador (agendada, aberta ou fechada).
- **Reporte de custos** por unidade (HC, volume e custo por categoria), exportável para Excel.
- Front-end com Tailwind, Chart.js e Lucide. A tela do validador é dividida em 13 módulos JS (`static/js/validador/`).

## Rodando a demo

Precisa de Python 3.11.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # Linux/macOS: cp .env.example .env
python app.py
```

Abra <http://localhost:5000> e escolha um perfil no painel **Modo demonstração** da tela de login. A senha de todas as contas é `demo1234`.

## Testes

```bash
pip install -r requirements-dev.txt
pytest
```

São 45 testes que rodam sem internet nem credencial, porque usam o Google Sheets simulado. Eles cobrem as regras de senha, o rate limit, o captcha, as faixas de desvio do orçamento, a janela de edição por perfil, o cache com retry para o erro 429 e fluxos de ponta a ponta: login, permissões, e uma proposta do supervisor aprovada (ou rejeitada) pelo validador. O GitHub Actions roda tudo a cada push.

## Como o modo demo funciona

Com `DEMO_MODE=1`, cada módulo que abriria uma conexão com o Google recebe um cliente simulado ([`demo_sheets.py`](demo_sheets.py)). Ele implementa o mesmo pedaço da API do `gspread` que o app usa (`open_by_key`, `worksheet`, `get_all_values`, `update`, `append_row`, ...) e lê as planilhas de [`demo_data/`](demo_data/).

Assim o código do app é o mesmo nos dois modos. Na demo, as edições, aprovações e notificações funcionam de verdade, mas ficam só na memória e somem quando o servidor reinicia.

Os dados de `demo_data/` preservam o formato das planilhas originais (abas, colunas, layout), mas todo o conteúdo foi substituído:

- valores multiplicados por fatores aleatórios por unidade, mês e linha;
- unidades, clusters, pessoas, e-mails, fornecedores e contas contábeis renomeados;
- justificativas e comentários trocados por textos genéricos.

## Estrutura

```
app.py                      entrada local: create_app() + socketio.run()
wsgi.py                     entrada de produção (gunicorn)
forecast_sst/
├── __init__.py             create_app(): configura o Flask e registra os blueprints
├── config.py               variáveis de ambiente (.env) e modo demo
├── extensions.py           socketio e logger compartilhados
├── hooks.py                modo manutenção, páginas de erro
├── bootstrap.py            aquece o cache e inicia o refresh em background
├── auth/decorators.py      login_required e role_required
├── blueprints/             rotas HTTP, só entrada e saída
│   ├── paginas.py          /, /dashboard, /validador, /desenvolvedor
│   ├── auth.py             login, sessão, troca de senha, esqueci minha senha
│   ├── forecast.py         forecast, janela de edição, aprovações, auditoria, gastos
│   ├── reporte.py          reporte de custos e heatmap
│   ├── notificacoes.py     notificações e eventos do Socket.IO
│   └── dev.py              painel técnico
└── services/               regras de negócio e leitura das planilhas
    ├── forecast.py, orcamento.py, sap.py, janela.py, desvio.py
    └── notificacoes.py, usuarios.py, backups.py, comum.py
auth_sheet.py               autenticação (bcrypt, bloqueio, histórico de senhas)
sheets.py, cache.py         acesso às planilhas, cache e retry
reporte_custos.py           reporte mensal de custos por unidade
heatmap_cluster.py          heatmap de orçamento × realizado por cluster
demo_sheets.py, demo_data/  Google Sheets simulado e planilhas fictícias
tests/                      pytest
templates/, static/         front-end
```

## O que eu aprendi

- **A cota da API do Google é o gargalo.** Com dezenas de usuários abrindo o dashboard ao mesmo tempo, as leituras diretas estouravam o limite de requisições (erro 429). A solução foi uma camada de cache com TTL, aquecida no startup e renovada em background, mais retry com backoff exponencial. Também troquei várias leituras por uma só em lote (`values_batch_get`).
- **Planilha não é banco de dados, mas dá para tratá-la como um.** As abas mudam de layout com o tempo. Por isso os leitores procuram o cabeçalho e as colunas pelo nome, não pela posição, e ignoram linhas totalizadoras.
- **Tempo real muda o fluxo de trabalho.** Antes, o validador precisava atualizar a página para ver pedidos novos. Com Socket.IO, cada perfil entra em uma "sala" e recebe só os eventos que lhe dizem respeito.
- **Um arquivo de 6 mil linhas não escala.** O sistema começou com tudo em um `app.py`. Separei as rotas em blueprints e as regras em `services/`, com uma fábrica `create_app()`. Isso deixou o código testável: os testes criam o app sem servidor e sem planilha real.
- **Segurança começa simples.** Senhas com bcrypt, bloqueio após tentativas, rate limit por IP e captcha no "esqueci minha senha" cobrem os ataques mais comuns sem depender de serviço externo.

## Modo real

Com `DEMO_MODE=0`, o app lê e grava em planilhas reais do Google Sheets, com o mesmo código. Para montar o seu ambiente com os dados fictícios:

1. No Google Cloud, crie um projeto, ative as APIs **Google Sheets** e **Google Drive** e crie uma service account com uma chave JSON. Salve a chave como `credentials.json` na raiz do projeto.
2. Crie 5 planilhas vazias no seu Drive (usuários, login, forecast, orçamento e reporte) e compartilhe cada uma com o e-mail da service account, como **Editor**.
3. Copie `.env.example` para `.env`, troque para `DEMO_MODE=0` e preencha os IDs das planilhas.
4. Rode `python scripts/popular_planilhas.py`. Ele cria as abas e copia o conteúdo de `demo_data/` para as planilhas.

A cota de leitura da API do Google é de 60 requisições por minuto por usuário. O cache do app existe justamente para ficar abaixo dela. Nenhuma credencial nem ID de planilha faz parte deste repositório.
