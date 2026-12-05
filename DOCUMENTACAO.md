# MoneyPrinter Cockpit

Documentação da aplicação local que gera, revisa e publica vídeos pelo MoneyPrinterTurbo. Versão 1.2.0.

Esta é a documentação do produto em execução. O modo `npm run static` abre só o protótipo visual: não chama a API e não gera vídeo.

## O que a aplicação faz

O cockpit é uma interface local para o trabalho diário de canais de YouTube e TikTok:

- criar Short ou vídeo longo a partir do perfil de um canal;
- acompanhar trabalhos, revisão, biblioteca e publicação;
- conectar canais e autorizar, por canal do YouTube, uma grade de publicação automática;
- consultar crescimento (metas YPP, oportunidade e planejamento) e resultados dos canais.

O cockpit é uma aplicação local sem autenticação de usuário. Não há login, cadastro público, organizações, planos, faturas nem painel de assinantes.

## Como subir

Pré-requisitos: Docker Desktop em execução e PowerShell.

```powershell
.\setup.ps1
docker compose up -d --build --wait
```

`setup.ps1` cria `runtime/secrets/mpt_api_key.txt` e `runtime/moneyprinter/config.toml`. Chaves de Moonshot/Kimi, Pexels e Upload-Post podem ficar em branco e ser preenchidas depois. Os valores de exemplo estão em `.env.example`. Não coloque segredos no navegador nem no repositório.

O setup também grava em `.env` senhas locais aleatórias para o PostgreSQL e o armazenamento S3 do Growth OS (o arquivo fica fora do versionamento e é lido automaticamente pelo Docker Compose; valores já presentes são preservados). Se o volume do PostgreSQL já existir de uma instalação anterior, a senha nova é aplicada em serviço com `ALTER USER`, sem recriar o volume e sem perder dados; serviços em execução são recriados para enxergar a senha nova. Para trocar a senha manualmente a qualquer momento, rode `.\setup.ps1 -RotateGrowthPassword`.

Abra [http://127.0.0.1:3000/](http://127.0.0.1:3000/). O cockpit abre diretamente, sem tela de login.

| Comando | Efeito |
| --- | --- |
| `npm start` | `docker compose up -d --wait` |
| `npm run static` | `node server.js`, apenas o protótipo |
| `.\iniciar-nativo.ps1 [-MptDir <pasta>]` | modo nativo, sem Docker (veja abaixo) |
| `docker compose ps` | estado dos serviços |
| `docker compose logs cockpit-operator --tail 100` | log do agendador |

### Modo nativo (sem Docker)

O modo nativo roda o gateway, o worker de geração, o operador e o MoneyPrinterTurbo como processos locais. O Growth OS (PostgreSQL, Temporal, RustFS, Redis) não sobe, e as telas dele mostram "indisponível".

Pré-requisitos:
- Python 3.11 ou mais novo, com `pip install -r gateway/requirements.txt`.
- FFmpeg no PATH. O `ffprobe` não é preciso para o gateway.
- Um clone do MoneyPrinterTurbo na tag `v1.3.7`, com as dependências dele instaladas. Se existir `.venv` dentro do clone, o iniciador usa esse Python.
- No ambiente do Turbo, `edge-tts` 7.3.1 (`pip install "edge-tts==7.3.1"`). A 7.2.7, fixada pela tag `v1.3.7`, recebe 403 da Microsoft, e o vídeo falha na narração com "failed to synthesize audio". A 7.4.x removeu o `edge_tts.srt_composer`, que o Turbo importa, e ele nem inicia.
- `.\setup.ps1 -Native` já executado. O `-Native` pula a parte do Docker e do Growth OS, e o Docker não precisa estar instalado.

```powershell
.\setup.ps1 -Native
git clone --branch v1.3.7 https://github.com/harry0703/MoneyPrinterTurbo.git runtime\MoneyPrinterTurbo
.\iniciar-nativo.ps1
```

Sem `-MptDir` (nem a variável `MPT_DIR`), o iniciador usa `runtime\MoneyPrinterTurbo`. Não deixe o clone numa pasta temporária: a limpeza do Windows apaga arquivos do `.venv`, e o Turbo para de iniciar com `No module named ...`.

O que o iniciador faz:
- Grava `<MptDir>\config.toml` a partir de `runtime\moneyprinter\config.toml`, sem Redis e escutando só em `127.0.0.1`.
- Abre `http://127.0.0.1:3000`.
- Ao fechar (Ctrl+C), para os quatro processos.

Os materiais curados ficam em `<MptDir>\storage\local_videos\curated`, porque o Turbo só aceita material local dentro dessa pasta.

Não há reinício automático: se um processo cair, rode o iniciador de novo.

Readiness: `GET /api/health/ready`. Liveness: `GET /api/health/live`. A versão sai em `GET /api/version` e no campo `version` da readiness.

## Serviços

| Serviço | Função |
| --- | --- |
| `cockpit-api` | API e interface em `127.0.0.1:3000` |
| `cockpit-operator` | Publicação automática na grade configurada |
| `cockpit-generation-worker` | Processamento da fila de geração |
| `moneyprinterturbo` | Roteiro, voz, materiais e render |
| `redis` | Fila do Turbo e stream de eventos do Growth OS |
| `postgresql` | Domínio do Growth OS em `127.0.0.1:5433` |
| `temporal` | Workflows duráveis em `127.0.0.1:7233` |
| `rustfs` | Armazenamento S3 compatível persistente do Growth OS |
| `growth-worker` | Planejamento |
| `growth-outbox` | Publicação at-least-once dos eventos no Redis |

O Growth OS usa RustFS 1.0.4 como armazenamento S3 compatível em volume persistente. A API e o console do armazenamento não são expostos em portas do host.

PostgreSQL e Temporal só escutam em `127.0.0.1`. As senhas do PostgreSQL e do armazenamento S3 são geradas aleatoriamente pelo `setup.ps1` em `.env`; os defaults de desenvolvimento (ex.: `moneyprinter-local`) permanecem no `compose.yaml` apenas como fallback para rodar sem setup e não devem ser usados fora da máquina local.

## Acesso local

O Cockpit não possui autenticação de usuário. Não há login, cadastro, cookie de sessão ou credencial de administrador. A API e a interface são publicadas exclusivamente em `127.0.0.1:3000`.

O gateway também recusa requisições cujo `Host` (e, nas escritas, `Origin`) não seja `localhost`, `127.0.0.1` ou `::1`. Isso bloqueia ataques de DNS rebinding, em que uma página externa tenta ler o token CSRF pela porta local. Para acessar por outro nome, liste-o em `COCKPIT_ALLOWED_HOSTS`, separado por vírgulas.

Na inicialização, o frontend obtém em `GET /api/runtime/bootstrap` um token CSRF interno, persistido em `runtime/secrets/csrf_token`. O navegador precisa enviá-lo no header `X-CSRF-Token` em operações `POST`, `PUT`, `PATCH` e `DELETE`. Essa verificação continua impedindo que outro site use o navegador local para alterar ou publicar conteúdo por meio do Cockpit.

A autorização externa de YouTube e TikTok continua separada: o operador ainda precisa autorizar cada conta de canal no serviço correspondente.

> Não exponha a porta 3000 à LAN, à internet ou a um proxy sem adicionar uma camada de autenticação.

## Estrutura do código

- `gateway/main.py` — configuração, modelos de entrada, montagem da aplicação FastAPI e um facade que re-exporta os serviços. `gateway.main` continua sendo o namespace compartilhado: workers (`cockpit-operator`, `cockpit-generation-worker`) e testes usam esse módulo diretamente.
- `gateway/services/` — serviços de domínio por área: `util` (tempo), `db` (SQLite e schema), `runtime` (bootstrap e token CSRF), `observability` (notificações/eventos), `projects`, `turbo` (cliente do MoneyPrinterTurbo), `jobs`, `settings` (defaults, provedores e LLM), `scripts`, `assistant`, `channels` (perfis, credenciais e publicação) e `agents` (estratégia, analytics e operadores). Cada módulo acessa o restante por `gateway.main`, no mesmo padrão de `gateway/auto_generation.py`.
- `gateway/routers/` — rotas HTTP por área: `system` (saúde, versão, status, logs, notificações), `runtime` (bootstrap local), `projects`, `settings`, `jobs`, `assistant`, `scripts`, `channels` e `agents`. Cada módulo expõe um `APIRouter` e acessa os serviços por `gateway.main`, no mesmo padrão de `gateway/auto_generation.py`.
- `gateway/growth/` — domínio do Growth OS (PostgreSQL, Temporal, outbox).
- `gateway/auto_generation.py` — preparação durável e revisão editorial antes do render.
- `lattice-app/` — protótipo visual congelado; sem build e fora do produto (veja o README do diretório).
- `scraps/`, `screenshots/`, `uploads/`, `screens/`, `graphify-out/`, `.playwright-cli/` — artefatos locais de desenvolvimento, ignorados pelo git.

Testes do gateway: `pip install -r gateway/requirements.txt -r gateway/requirements-dev.txt` e `python -m pytest gateway/tests`. O CI (`.github/workflows/ci.yml`) roda esses testes e o `npm run version:check` a cada push e pull request.

## Interface

O menu principal segue o trabalho diário:

| Tela | Uso |
| --- | --- |
| Início | Painel do dia |
| Criar | Escolha o canal e depois Short ou vídeo longo. O perfil do canal preenche os parâmetros. Ajustes desta geração ficam em Opções avançadas |
| Produções | Trabalhos, revisão, biblioteca e publicação |
| Canais | Contas conectadas, perfil e automação |
| Crescimento | Estratégia, agentes e Growth OS |
| Resultados | Métricas dos canais e dos vídeos publicados |

Chat, notificações, configurações e logs ficam fora desse menu: o chat abre pelo botão Chat; notificações, configurações e logs ficam no topo.

Rascunhos de criação são guardados no navegador por canal e formato. Na primeira abertura de um canal, um rascunho antigo compatível é recuperado sem apagar a cópia original.

O tema claro/escuro fica no `localStorage`.

Arquivos HTML de atividade, usuários, planos e faturas continuam no repositório como páginas estáticas antigas. Eles não fazem parte do cockpit em Docker e não têm API de billing. As antigas páginas de login e cadastro foram removidas.

## Geração

O Turbo baixa até três materiais em paralelo, reutiliza um cache local de 10 GB por 14 dias e consulta Pexels, Pixabay e Coverr nessa ordem quando um provedor não devolve um clipe válido. `MATERIAL_*` em `.env.example` ajusta esses limites. O encoder final é `libx264`.

Roteiros recebem orientação de abertura, progressão, exemplos, conclusão e texto próprio para narração. Uma reprovação editorial permite uma tentativa automática de correção. Roteiros enviados ou revisados manualmente continuam sob controle de quem opera. O painel mostra duração estimada, quantidade de palavras e frases longas. Essas estimativas não substituem a duração medida no áudio.

### Origem das cenas

A origem vale por vídeo e é escolhida no Criar, no chat, no perfil do canal ou em Configurações, nessa ordem de prioridade.

| Origem | O que acontece em cada cena |
| --- | --- |
| Pexels, Pixabay ou Coverr | Busca no banco escolhido e, se ele não trouxer cena que sirva, nos outros com chave. Sem cena aprovada, a geração pausa para escolha manual. |
| Imagens ou vídeos gerados por IA | Todas as cenas vêm da função Imagem ou Vídeo. |
| Banco + imagens de IA, Banco + vídeos de IA | Banco primeiro. A IA gera a cena quando nenhum material do banco é aprovado, inclusive sem chave de banco. |

Nas origens mistas, "Quando usar IA" define as cenas que a IA gera antes de consultar o banco:
- **Só quando o banco não tiver cena boa** (padrão): nenhuma.
- **O agente escolhe:** o modelo de Texto indica os trechos que um banco de filmagens reais dificilmente mostra, como conceitos abstratos, dados, processos internos e cenas históricas ou hipotéticas.
- **Proporção fixa:** a porcentagem configurada, distribuída ao longo do vídeo a partir da abertura.

Nos três critérios, a IA continua sendo a reserva das demais cenas. Toda cena gerada passa pelo mesmo juiz de visão do banco. Uma imagem reprovada ganha uma segunda tentativa com o motivo da reprovação. Um vídeo de IA tem uma tentativa só, porque é cobrado por segundo. "Máximo de clipes de vídeo de IA por vídeo" (padrão 20) limita esse gasto: só IA em vídeo é recusado antes de começar quando a duração pode passar do limite, e o misto para de gerar ao atingi-lo e pausa a cena para escolha manual.

### Curadoria e revisão

A curadoria compara até cinco candidatos por cena. Até três cenas são avaliadas ao mesmo tempo. Downloads preferem a versão Full HD disponível. A revisão final mede o áudio com FFmpeg e bloqueia pico de -40 dB ou menos e silêncios acima de quatro segundos. Essa medição não transcreve a voz nem comprova pronúncia.

Trabalhos antigos são considerados parados depois de 45 minutos (Short), 180 minutos (vídeo longo) ou 360 minutos na fila. Esses prazos vêm de `SHORT_STALE_MINUTES`, `LONG_STALE_MINUTES` e `QUEUE_STALE_MINUTES`.

## Publicação

Publicar continua sendo uma ação explícita, exceto nos canais do YouTube com operador autorizado.

Em Crescimento, no operador de cada canal do YouTube, a autorização começa desligada. Quando ligada, a grade define dias, horário e fuso IANA. O serviço `cockpit-operator` gera o vídeo, confere arquivo e metadados, envia ao YouTube como privado com `publishAt` e reconcilia a publicação pública. TikTok e canais sem autorização permanecem em revisão. Falha pausa o operador e aparece em Agentes e Notificações. Salvar o operador de novo, depois de corrigir a causa, limpa a pausa. Um envio de resultado incerto precisa ser conferido no YouTube antes de nova tentativa.

## Growth OS

A base local do Growth OS usa PostgreSQL 16, Temporal e Redis Streams. A tela calcula o gap YPP só com métricas orgânicas qualificadas, produz um Opportunity Score explicável e inicia um workflow de planejamento. A publicação desse fluxo permanece em revisão humana.

Rotas novas usam o prefixo `/api/v1/growth`:

- `GET /api/v1/growth/health`
- `POST /api/v1/growth/goals/evaluate`
- `POST /api/v1/growth/opportunities/score`
- `POST /api/v1/growth/workflows`
- `GET /api/v1/growth/workflows/{workflow_id}`

As rotas anteriores, sob `/api`, continuam ativas.

Diagnóstico:

```powershell
docker compose ps
docker compose logs growth-worker growth-outbox --tail 100
docker compose exec -T redis redis-cli XLEN growth:events
```

## Provedores de IA

Em Configurações › Modelos e IA ficam as chaves de cada provedor (uma por provedor) e o **modelo de cada função**. Cada função tem seu próprio provedor e modelo, e a mesma chave serve a todas as funções em que aquele provedor for escolhido.

| Função | Para que serve | Provedores |
| --- | --- | --- |
| Texto | Roteiros, metadados, estratégia, chat e o roteiro do Short no Turbo | Kimi (Moonshot), NVIDIA, OpenRouter |
| Visão | Julgar as cenas na curadoria e revisar vídeos prontos. Sem escolha, usa o modelo de Texto | NVIDIA, OpenRouter |
| Imagem | Origens "Imagens geradas por IA" e "Banco + imagens de IA", e miniaturas. Sem escolha, usa NVIDIA FLUX.1 Schnell | NVIDIA, OpenRouter |
| Vídeo | Origens "Vídeos gerados por IA" e "Banco + vídeos de IA". Desativado até ser escolhido | OpenRouter |

No OpenRouter, a geração de vídeo é assíncrona: o app envia o pedido, acompanha o andamento a cada 10 s por até 10 minutos e baixa o MP4. Cada clipe é cobrado por segundo. Reinicie o Turbo depois de trocar o modelo de Texto.

As listas de modelos da NVIDIA e do OpenRouter vêm da API de cada provedor toda vez que Configurações abre. Só aparecem os modelos oferecidos naquele momento. Se o modelo salvo for retirado, a tela avisa para escolher outro.

No OpenRouter:
- A chave é conferida em `GET /api/v1/key`, que não gasta créditos.
- O padrão é `openrouter/auto`, o roteador do próprio OpenRouter.
- A lista mostra só modelos que respondem com texto. "· imagem" marca os que aceitam imagem. A curadoria visual exige um desses.

## Assistente

O chat responde em linguagem natural com o provedor de linguagem já configurado no cockpit. Ele consulta canais e trabalhos, calcula metas YPP, pontua oportunidades, inicia um plano durável, gera um roteiro de Short ou coloca um vídeo na fila. Pedido incompleto vira pergunta de esclarecimento. A conversa não publica nem aprova conteúdo.

Para pedir um vídeo, diga o tema e se é Short ou vídeo longo. Opcionalmente, diga também:
- a duração: Short de 60, 75 ou 90 s; longo de 5, 8, 10 ou 15 min. O padrão é 75 s ou 8 min.
- a origem das cenas: banco de filmagens, imagens ou vídeos gerados por IA, ou banco com imagens ou vídeos de IA. O padrão é o do canal ou das Configurações.
- com banco e IA, quando a IA entra: só nas cenas que o banco não cobrir, nas cenas que o agente escolher ou numa proporção fixa (a porcentagem vem de Configurações). O padrão é o do canal ou das Configurações.
- o canal.

Sem canal conectado, ou se você disser "sem canal", o vídeo é feito no canal interno **Biblioteca**. Ele não aparece em Canais e nunca é publicado: o vídeo fica em Produções para assistir e baixar. Depois de criar o vídeo, o chat mostra o andamento a cada 5 s e oferece "Assistir" quando o vídeo fica pronto.

Perguntas sobre modelos, chaves ou o que falta configurar recebem o estado real das quatro funções, com o botão "Abrir Configurações". Se o provedor de Texto escolhido não tiver chave, o app usa outro que tenha (OpenRouter, NVIDIA ou Moonshot, nessa ordem) e avisa no chat.

O seletor "Ao pedir um vídeo" escolhe o modo:
- **Mostrar o plano antes** (padrão): o chat mostra canal, formato e tema e só cria o vídeo depois de uma confirmação ("pode fazer"). O servidor bloqueia a criação sem esse plano.
- **Criar direto (automático):** o vídeo entra na fila na mesma resposta.

Nos dois modos, o vídeo segue o pipeline e a revisão normais. Reenviar a mesma conversa não cria um lote duplicado.

Quando o assistente pergunta em qual canal publicar, os canais conectados aparecem como botões abaixo da pergunta, junto com **Sem canal** (o vídeo fica na Biblioteca). Clicar num botão responde na hora.

### Histórico de conversas

Cada conversa do Criar é salva no SQLite do cockpit, mensagem a mensagem. A barra lateral lista as conversas logo abaixo do item **Criar**, da mais recente para a mais antiga. Clicar numa conversa a reabre com o plano, os avisos e o andamento do vídeo, e dá para continuar de onde parou. O título começa como o início da primeira mensagem.

Cada linha da lista tem três ações:
- **Renomear:** troca o título (até 120 caracteres).
- **Arquivar:** tira a conversa da lista principal. "Ver arquivadas" mostra essas conversas e permite desarquivar. Escrever numa conversa arquivada a traz de volta.
- **Excluir:** apaga a conversa e as mensagens, sem volta. Os vídeos criados nela continuam na Biblioteca.

Ao abrir o app, o Criar começa numa conversa nova. O botão "Nova conversa" também começa uma, sem apagar a anterior.

## API principal

As rotas locais abaixo não exigem usuário autenticado. Operações de mutação exigem o token CSRF interno; leituras e health checks são diretos. Swagger só aparece com `ENABLE_API_DOCS=1`.

| Área | Rotas |
| --- | --- |
| Runtime | `/api/runtime/bootstrap` |
| Saúde | `/api/health/live`, `/api/health/ready`, `/api/health`, `/api/version`, `/api/status` |
| Canais | `/api/channels`, conexão YouTube e TikTok, refresh |
| Trabalhos | criação por projeto, consulta, retry, cancelamento, eventos, artefatos, metadados, aprovação e publicação |
| Lotes | `/api/generation-batches` e revisão por item |
| Roteiros | `/api/scripts/short`, `/api/scripts/long`, `/api/scripts/terms` |
| Operador | `/api/agents/operators` e execução manual por canal |
| Analytics | `/api/analytics/overview`, `/api/agents/analytics` |
| Ajustes | `/api/settings/providers`, `/api/settings/generation-defaults` |
| Assistente | `POST /api/assistant/chat`; histórico em `/api/assistant/conversations` (listar, abrir, renomear ou arquivar com `PATCH`, excluir) |
| Avisos | `/api/notifications`, `/api/logs` |

O estado operacional do cockpit fica no SQLite em `runtime`. O domínio novo de crescimento fica no PostgreSQL.

## O que não usar como guia

`npm start` não sobe o `server.js`. O servidor Node é somente `npm run static`.

Não há deploy previsto para Vercel, Netlify ou um Nginx com os HTML soltos. A operação suportada é o Docker Compose nesta máquina.

Não existe o fluxo de telas `#/gerador`, `#/youtube` e `#/custos` como menu atual. Essas views antigas, quando ainda existem no código, são alcançadas de dentro de Criar, Produções, Crescimento e Resultados.

## Problemas comuns

**O Cockpit mostra “Não foi possível iniciar o Cockpit local”.** Confirme se o `cockpit-api` está em execução e se `GET /api/runtime/bootstrap` responde. Se o token CSRF mudou, recarregue a página para renovar o bootstrap.

**Uma URL antiga ainda aponta para `/Login.html`.** Esse endereço redireciona para `/` por compatibilidade; não existe mais uma função de login.

**`/api/health/ready` não responde.** Veja `docker compose ps` e o log do `cockpit-api`. A API espera o Turbo e o PostgreSQL saudáveis.

**Geração não anda.** Confira `moneyprinterturbo` e `cockpit-generation-worker`, e se as chaves do provedor de linguagem e do Pexels foram gravadas no setup.
