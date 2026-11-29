# Fase 1: MoneyPrint Cockpit sem Docker e chat que cria vídeos

*   **Author:** samue
*   **Status:** Proposed
*   **Date:** 2026-11-28

--------------------------------------------------------------------------------

## Overview

Primeira fase da transformação descrita em `concepts_brief.md`. Ela entrega três coisas, todas sobre o código que já existe:

1.  **Segurança local (S0).** O servidor deixa de expor arquivos de configuração e segredos e passa a aceitar conexões só do próprio PC.
2.  **Execução nativa no Windows, sem Docker.** Um iniciador sobe o gateway (FastAPI + SQLite), o worker de geração, o operador e o MoneyPrinterTurbo (MPT) como processos Python locais, sem Redis, Postgres, Temporal ou RustFS.
3.  **Chat que cria o vídeo.** O assistente ganha uma ação que cria o lote de geração (`create_auto_batch`), com dois modos:
    *   **Automático:** cria o vídeo direto.
    *   **Planejar:** mostra o plano e só cria depois que o usuário confirma.

Ficam para documentos seguintes: casca Tauri, fork do OpenCut, legendas animadas em ASS, novas rotas de publicação, licença e instalador.

## The Problem

Hoje o produto só roda em Docker Compose com 10 serviços. O usuário precisa instalar o Docker Desktop, rodar um `setup.ps1` interativo e esperar todos os containers ficarem saudáveis. Isso impede vender o produto como app desktop simples. É também o primeiro bloqueio para as fases seguintes (Tauri, OpenCut e instalador), porque nenhuma delas funciona com Docker por baixo.

Três fatos do código definem o problema:

*   **Os serviços pesados não são necessários para gerar vídeo.** O Growth OS (Postgres, Temporal, RustFS, growth-worker, growth-outbox) já é tratado como opcional pelo gateway (`gateway/main.py:115-128`). Mesmo assim, o `compose.yaml` faz a API esperar por eles.
*   **O Docker esconde uma falha de segurança.** `gateway/main.py:697` serve a pasta inteira do projeto como arquivos estáticos, e a autenticação cobre só `/api/*`. Dentro do container, isso não vaza nada, porque a imagem só tem 3 HTMLs e `shared/`. Rodando direto no PC, `runtime/moneyprinter/config.toml` (com as chaves de API), `runtime/secrets/admin.json` e `.env` ficam acessíveis por qualquer requisição HTTP.
*   **O chat entende o pedido, mas não cria o vídeo.** O assistente (`gateway/routers/assistant.py`) tem 11 ações e para num roteiro de Short. Para virar vídeo, o usuário precisa sair do chat, ir em "Criar", escolher canal e formato e colar o roteiro. A função que cria o vídeo já aceita assunto, roteiro, formato e canal (`AutoGenerationInput`, `gateway/auto_generation.py:42-56`).

**Proposta:** remover a dependência do Docker sem reescrever o pipeline, fechar a exposição de arquivos antes disso e ligar o chat à função de geração que já existe.

## Goals

*   **G1, segurança local.**
    *   Nenhuma requisição HTTP sem autenticação consegue ler arquivos fora de uma lista explícita de arquivos da interface (`Cockpit.html`, `index.html`, `Login.html` e `shared/`).
    *   O gateway e o `server.js` escutam só em `127.0.0.1`.
*   **G2, dados fora da pasta do programa:** adiado para a fase do instalador (ver Technical Plan). Na Fase 1, os dados continuam em `runtime/`, que fica protegido pelo G1.
*   **G3, boot nativo.** Num Windows 10 ou 11 sem Docker, com Python e FFmpeg disponíveis, um único comando de início sobe o gateway, o worker de geração, o operador e o MPT. Em seguida:
    *   a interface abre em `http://127.0.0.1:3000`;
    *   um Short de 60 s é gerado de ponta a ponta, do tema ao MP4 aprovado na checagem final.
*   **G4, sem serviços obrigatórios além do MPT.** No modo nativo, a geração e a publicação funcionam sem Redis, Postgres, Temporal ou RustFS. As telas do Growth OS mostram "indisponível" em vez de erro.
*   **G5, chat cria vídeo.**
    *   A partir de um pedido em texto ("um Short sobre X para o canal Y"), o chat cria um lote de geração com o mesmo resultado que a tela "Criar" produziria com esses dados.
    *   O usuário vê no chat o `batch_id` e um link para acompanhar em Produções.
*   **G6, dois modos no chat.**
    *   **Automático:** cria o lote na mesma resposta.
    *   **Planejar:** responde com o plano (canal, formato, tema, duração e, se pedido, a proposta de roteiro) e só cria o lote depois de uma confirmação explícita na mensagem seguinte.

    O modo fica visível e pode ser trocado na interface do chat.
*   **G7, o chat continua sem publicar.** A regra em `assistant.py:39` ("Não publique nem aprove conteúdo") fica como está. O que acontece depois do vídeo pronto segue a política atual do canal: revisão, ou operador do YouTube autorizado.
*   **G8, compatibilidade.** O caminho Docker atual continua funcionando, e os testes existentes (cerca de 183 pytest) continuam passando.

## Non-Goals

*   Casca desktop (Tauri), instalador, assinatura de código, auto-update e licença.
*   Fork e integração do OpenCut.
*   Legendas, títulos e gráficos animados (ASS).
*   Mudanças na publicação: OAuth verificado, Upload-Post, a política "privado por padrão, público opt-in" e novas plataformas.
*   Substituir o Edge TTS.
*   Novos provedores de LLM (OpenRouter).
*   Um modo "Manual" no chat. O caminho manual continua sendo a tela "Criar".
*   Um contrato `ProductionPlan` versionado. O plano do modo Planejar nesta fase é só a resposta do chat, não um documento salvo.
*   Remover o Growth OS do código ou do `compose.yaml`.
*   Empacotar o Python ou o FFmpeg. Na Fase 1, eles são pré-requisitos do PC de desenvolvimento ou de teste.

## Open Questions

*   **Fonte Arial.** O `compose.yaml` monta `C:/Windows/Fonts/arial.ttf` em `resource/fonts/Arial.ttf` do MPT. No modo nativo, o iniciador copia o arquivo para lá. Ainda não se sabe se a licença da fonte permite redistribuí-la num instalador. Isso fica para a fase do instalador.

**Respondidas em 2026-11-28** (lendo o fonte do MPT na tag `v1.3.7`, sem executar nada):
*   **Origem e requisitos do MPT.**
    *   Licença MIT, Python 3.11 ou mais novo.
    *   Sobe com `python main.py`: uvicorn em `listen_host:listen_port` (padrão `0.0.0.0:8080`).
    *   O Redis é opcional. O padrão é `enable_redis = false`, que usa o `MemoryState` em memória (`app/services/state.py:44`).
    *   Nenhuma referência a ImageMagick.
    *   O FFmpeg pode ser apontado por `ffmpeg_path` no config.
    *   O config é lido sempre de `<raiz do MPT>/config.toml` (`app/config/config.py:16`).
    *   Na Fase 1, o código do MPT continua fora do repositório: o usuário aponta para um clone da tag `v1.3.7`. Vendorizar o MPT fica para a fase do instalador.
*   **Caminho dos materiais curados.**
    *   O MPT só aceita material local que, depois de `realpath`, fique dentro de `<raiz do MPT>/storage/local_videos` (`app/utils/file_security.py:4-29`, chamado em `app/services/video.py:1574`).
    *   Ele aceita caminho relativo a essa pasta.
    *   No Windows, o `realpath` segue junctions e symlinks, então um link de pasta para `runtime/curated_materials` seria rejeitado.

    Consequência: no modo nativo, os curados são gravados direto em `<raiz do MPT>/storage/local_videos/curated`, e o gateway passa o caminho relativo `curated/<item>/<arquivo>`, que funciona igual no Docker e no nativo.
*   **Janelas de console.** Cerca de 10 chamadas ao FFmpeg e ao ffprobe usam `subprocess` sem `CREATE_NO_WINDOW`. Num PC Windows, cada chamada pisca uma janela. Para a Fase 1 é aceitável, mas a Fase 2 (Tauri) vai exigir a correção. Falta decidir se entra agora.

## Critical User Journeys (CUJs)

### CUJ 1: Primeiro início sem Docker

*   **Given:** um PC com Windows 10 ou 11 sem Docker, com Python e FFmpeg instalados, o repositório clonado e uma chave de LLM (Moonshot ou NVIDIA) e uma da Pexels em mãos.
*   **When:** o usuário roda o comando de início nativo.
*   **Then:**
    *   os dados ficam em `runtime/`;
    *   o gateway, o worker, o operador e o MPT sobem;
    *   o navegador abre `http://127.0.0.1:3000`;
    *   `GET /api/health/ready` responde pronto, com o Growth OS marcado como indisponível e sem erro;
    *   nenhum container é iniciado.

### CUJ 2: Arquivo sensível não fica acessível

*   **Given:** o gateway rodando nativo, com `runtime/moneyprinter/config.toml` e `.env` presentes na pasta do projeto.
*   **When:** uma requisição sem sessão pede `/runtime/moneyprinter/config.toml`, `/.env`, `/gateway/main.py` ou `/runtime/secrets/admin.json`.
*   **Then:**
    *   todas respondem 404;
    *   `/Cockpit.html` e `/shared/moneyprinter-runtime.js` continuam respondendo 200;
    *   uma conexão de outra máquina da rede para a porta 3000 é recusada.

### CUJ 3: Short pelo chat em modo Automático

*   **Given:** um canal do YouTube conectado e o chat em modo Automático.
*   **When:** o usuário escreve "faz um Short sobre como economizar na conta de luz para o canal Dicas".
*   **Then:**
    *   o chat responde com o canal, o formato e o tema que entendeu, e com o `batch_id` criado;
    *   o lote aparece em Produções, com o mesmo canal e formato;
    *   o vídeo segue o pipeline normal;
    *   o chat não publica nada.

### CUJ 4: Vídeo pelo chat em modo Planejar

*   **Given:** um canal conectado e o chat em modo Planejar.
*   **When:** o usuário pede "um vídeo longo de 8 minutos sobre a história do café".
*   **Then:** o chat responde com o plano (canal, formato longo, duração de 8 min, tema e ângulo proposto) e nenhum lote é criado. Depois:
    *   se o usuário responde "pode fazer", o lote é criado e o chat devolve o `batch_id`;
    *   se o usuário pede uma mudança ("muda o ângulo para curiosidades"), o chat devolve um plano revisado e continua sem criar lote.

### CUJ 5: Pedido incompleto ou inválido

*   **Given:** dois canais conectados.
*   **When:** o usuário escreve "faz um vídeo sobre futebol", sem canal e sem formato.
*   **Then:** o chat usa `clarify` para perguntar o canal e o formato, e nenhum lote é criado. Nos casos inválidos, o chat devolve em português a mensagem de erro que `create_auto_batch` já produz, por exemplo:
    *   "Vídeos longos aceitam um canal do YouTube por vez." para um vídeo longo pedido para um canal TikTok;
    *   a mensagem de canal desconectado, quando o canal escolhido não está conectado.

## Technical Plan (Architecture)

A regra geral é não reescrever nada. Os módulos que já sobem como containers continuam com o mesmo ponto de entrada (`python -m ...`). O modo nativo muda só três coisas: de onde vêm os caminhos, o host onde cada serviço escuta e o que o servidor serve como arquivo estático.

### Processos no modo nativo

O iniciador sobe 4 processos, os mesmos 4 do `compose.yaml`. O Growth OS não sobe.

```text
  iniciar-nativo.ps1  (lê runtime/, prepara o config do MPT, sobe os 4 e derruba os 4 ao sair)
      │
      ├─ python -m uvicorn gateway.main:app --host 127.0.0.1 --port 3000
      │      └─ serve a UI (Cockpit.html, shared/) e /api/*   ──HTTP──▶ MPT
      ├─ python -m gateway.generation_worker   (fila de geração, SQLite)
      ├─ python -m gateway.operator_worker     (agenda e publicação automática)
      └─ <MPT_DIR>\python main.py              (127.0.0.1:8080, enable_redis=false)

  Dados compartilhados:
      runtime\                          SQLite, segredos, vídeos  (APP_DATA_DIR)
      <MPT_DIR>\storage\local_videos\curated   materiais curados (CURATED_MATERIALS_DIR)
```

*   **Escolha:** um script de início com 4 processos, porque é a forma com menos código novo. Ele repete o que o `compose.yaml` já faz.
*   **Limite:** o script não tem supervisor. Se um processo cair, ele não volta sozinho. Quem passa a cuidar disso é a casca Tauri, na Fase 2.
*   **Dados:** ficam em `runtime/`, onde o `setup.ps1` já grava os segredos e o config. Mover para `%LOCALAPPDATA%` (G2) exigiria mudar também o `setup.ps1`. Isso vai para a fase do instalador, e o G2 sai da Fase 1.
*   **Ambiente:** o iniciador define `APP_DATA_DIR`, `TURBO_BASE_URL=http://127.0.0.1:8080`, `MPT_API_KEY_FILE`, `COCKPIT_ADMIN_FILE`, `CURATED_MATERIALS_DIR`, `MPT_ROOT` e `COCKPIT_DISABLE_LOGIN=1`, os mesmos valores que o `compose.yaml` passa hoje.
*   **Config do MPT:** o iniciador copia `runtime/moneyprinter/config.toml` para `<MPT_DIR>/config.toml` com três trocas: `enable_redis = false`, `listen_host = "127.0.0.1"` e `ffmpeg_path` apontando para o FFmpeg encontrado no PATH.
*   **Acelerador:** o `turbo-accelerator` entra pelo `PYTHONPATH`, como no Docker. O `sitecustomize.py` passa a ler a raiz do MPT de `MPT_ROOT`, que no Docker continua sendo `/MoneyPrinterTurbo`.

### Segurança local (S0)

*   **Arquivos estáticos.** O `app.mount("/", StaticFiles(directory=STATIC_ROOT))` (`gateway/main.py:697`) passa a servir só `shared/`, montado em `/shared`. `/`, `/index.html` e `/Cockpit.html` respondem com `Cockpit.html` por rota explícita, e `/Login.html` já tem rota própria. Qualquer outro caminho dá 404. No Docker, isso não muda o comportamento.
*   **Rede.** O iniciador sobe o uvicorn e o MPT em `127.0.0.1`. O `server.js` passa a escutar em `127.0.0.1`. O CSP e o `X-Frame-Options` continuam como estão, e afrouxá-los fica para a Fase 2.

### Chat que cria vídeo

```text
 UI do chat ──POST /api/assistant/chat {messages, channel_id, mode: "auto"|"plan"}──▶ assistant.py
                                                                                       │
                                     LLM escolhe a ação (JSON) ◀───────────────────────┘
                                                                                       │
   mode=auto  + create_video ─────────────────────▶ create_auto_batch() ──▶ {batch_id}
   mode=plan  + video_plan   ─────────────────────▶ devolve o plano, sem criar nada
   mode=plan  + create_video com plano confirmado ─▶ create_auto_batch() ──▶ {batch_id}
   mode=plan  + create_video sem plano anterior ──▶ vira video_plan (o servidor impede pular a etapa)
```

*   `AssistantChatInput` ganha `mode: Literal["auto", "plan"] = "plan"`. O padrão é `plan` para que um cliente antigo nunca crie vídeo sem querer.
*   O prompt passa a listar mais duas ações:
    *   `video_plan`, com args `channel`, `format`, `subject` e `duration`;
    *   `create_video`, com os mesmos args.

    O modo vai no prompt.
*   **Regra do servidor, que não depende do LLM:** no modo `plan`, `create_video` só é aceito se a mensagem anterior da assistente no histórico for um plano. A UI devolve esse plano como texto no histórico. Sem isso, a ação é convertida em `video_plan`.
*   A criação reusa o trecho que o operador já usa (`gateway/routers/agents.py:285-288`):
    *   `get_or_create_project(PROJECT_NAMES[format], channel["language"])`;
    *   `create_auto_batch(project_id, AutoGenerationInput(format, channel_ids=[id], subject, client_request_id))`.

    A chamada roda via `run_in_threadpool` porque é síncrona.
*   **Idempotência:** o `client_request_id` é o hash do histórico, então reenviar a mesma confirmação não cria um lote duplicado. `create_auto_batch` já trata isso (`auto_generation.py:144-151`).
*   **Erros:** os erros de `create_auto_batch` (canal desconectado, vídeo longo em canal TikTok, canal repetido) voltam como mensagem do chat, com o texto em português que a função já produz.
*   O chat continua sem publicar (G7). A regra no prompt não muda.

### O que não muda

*   O `compose.yaml` e o caminho Docker. Os padrões de `CURATED_MATERIALS_DIR` e `MPT_ROOT` reproduzem os caminhos atuais.
*   O pipeline de geração, o worker, o operador e a publicação.
*   O Growth OS: no nativo ele não sobe, e o gateway já trata a ausência dele.

## Alternatives Considered

### Alternativas desta fase

#### A. Worker e operador como tarefas dentro do processo do gateway

*   **Prós:** só 2 processos (gateway e MPT), o que simplifica a supervisão na Fase 2.
*   **Contras:** muda o ciclo de vida do FastAPI (`lifespan`). Um job pesado ou uma chamada síncrona (por exemplo, `derive_shorts`, `routers/jobs.py:414-419`) passaria a travar também a API. Hoje o worker e o operador estão isolados, e os testes de operador assumem processos separados.
*   **Motivo da rejeição:** Rejected by author: o iniciador com 4 processos reaproveita os pontos de entrada sem tocar no código. A fusão pode ser reavaliada quando a casca Tauri existir.

#### B. Supervisor Python que reinicia processos

*   **Prós:** reinicia o que cair e derruba todos os processos juntos de forma confiável.
*   **Contras:** é código novo que a casca Tauri vai substituir na Fase 2.
*   **Motivo da rejeição:** Rejected by author: o custo não se paga antes da Fase 2. O limite fica registrado no Technical Plan.

#### C. Dados em `%LOCALAPPDATA%` já na Fase 1 (G2 original)

*   **Prós:** separa os dados do código desde já.
*   **Contras:** exige mudar o `setup.ps1`, que grava em `runtime/`, e migrar dados de quem já usa o produto. Também não protege nada que o S0 já não proteja.
*   **Motivo da rejeição:** Rejected by author: adiado para a fase do instalador, que vai reescrever a configuração inicial de qualquer forma.

#### D. Link de pasta (junction) de `<MPT_DIR>/storage/local_videos/curated` para `runtime/curated_materials`

*   **Prós:** mantém os curados em `runtime/` como no Docker.
*   **Contras:** o MPT valida o caminho com `realpath`, que no Windows segue junctions. O material ficaria fora da pasta permitida e seria descartado em silêncio (`app/utils/file_security.py:17-29`).
*   **Motivo da rejeição:** Rejected by author: não funciona. Os curados são gravados direto na pasta do MPT, escolhida por `CURATED_MATERIALS_DIR`.

#### E. Plano do modo Planejar salvo no servidor

*   **Prós:** o plano sobrevive a um recarregamento da página, e o servidor não depende do histórico que o cliente envia.
*   **Contras:** precisa de uma tabela nova e de um ciclo de vida para o plano (expirar, cancelar). Isso é o começo do contrato `ProductionPlan`, que o brief deixou para depois.
*   **Motivo da rejeição:** Rejected by author: na Fase 1, o plano é a resposta do chat. Fica para quando o `ProductionPlan` for desenhado.

#### F. Proxy `/api` no `server.js` como forma de rodar sem Docker

*   **Prós:** já existe e não está commitado neste worktree.
*   **Contras:** o `server.js` serve só arquivos estáticos e não roda o pipeline. Sem o gateway, o proxy só troca o erro 404 por 502.
*   **Motivo da rejeição:** Rejected by author: não substitui o gateway. O `server.js` continua sendo o modo protótipo e só muda para escutar em `127.0.0.1`.

### Alternativas de produto (do `concepts_brief.md`), fora desta fase

*   **Fork do OpenCut classic como casca.** Rejected by author: arquivado em 2026-05-17.
*   **Esperar o rewrite do OpenCut ficar pronto.** Rejected by author: o prazo fica fora do controle do projeto.
*   **Electron como casca.** Rejected by author: o instalador fica cerca de 150 MB maior que com Tauri.
*   **Reescrever tudo em Rust.** Rejected by author: seriam meses refazendo cerca de 8 mil linhas, 183 testes e o MPT, sem ganho de velocidade. O gargalo é o FFmpeg e a IA.
*   **O OpenCut gravar o MP4 final.** Rejected by author: ele não tem exportação sem tela. O FFmpeg com ASS grava sempre.
*   **Modo Automático publicando em público direto.** Rejected by author: risco da regra contra conteúdo repetitivo. O padrão é privado ou agendado, e o público é opt-in.
*   **Instagram e Facebook, 3D, SaaS e IA incluída no preço.** Rejected by author: fora da v1.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Segurança:**
    *   G1 (lista explícita de arquivos estáticos e bind em `127.0.0.1`) é pré-requisito. Entra antes de qualquer outra mudança da fase.
    *   O login continua desligado no nativo (`COCKPIT_DISABLE_LOGIN=1`). Isso só é aceitável porque nada escuta fora de `127.0.0.1`.
*   **Rollback:** cada parte (S0, chat, iniciador) é um commit separado.
    *   O caminho Docker não depende do iniciador nativo.
    *   O chat volta ao comportamento antigo se o cliente não mandar `mode`, porque o padrão `plan` nunca cria vídeo sem confirmação.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Ordem

1.  S0, segurança.
2.  Caminhos configuráveis (curados e raiz do MPT).
3.  Chat que cria vídeo (backend e UI).
4.  Iniciador nativo.
5.  Documentação.

As etapas 1, 3 e 4 são commits separados.

### Target Files to Create/Modify

#### 1. `gateway/main.py` (Modify)

*   **Type / Scope:** Python, app FastAPI.
*   **Proposed Changes:**
    *   **Rotas de página.** A rota `root()` (`/`) passa a atender também `/index.html` e `/Cockpit.html`, com os decorators empilhados.
    *   **Arquivos estáticos.** O `app.mount("/", StaticFiles(directory=STATIC_ROOT, html=True))` (linha 697) vira `app.mount("/shared", StaticFiles(directory=STATIC_ROOT / "shared"), name="shared")`.
        *   `/favicon.ico`, `/Login.html` e `/.image-slots.state.json` já têm rotas próprias.
        *   Qualquer outro caminho na raiz passa a dar 404.
        *   Isso fecha `/runtime/...`, `/.env`, `/gateway/...` e `/setup.ps1`.
    *   **Pasta dos curados.** Nova função `curated_root() -> Path`, que retorna `Path(os.getenv("CURATED_MATERIALS_DIR") or DATA_DIR / "curated_materials")`.
        *   Ela é avaliada a cada chamada, e não no import, para os testes que trocam `DATA_DIR` continuarem funcionando.
        *   O padrão é igual ao caminho atual.
    *   **Entrada do chat.** `AssistantChatInput` (linha 252) ganha `mode: Literal["auto", "plan"] = "plan"`.

#### 2. `gateway/visual_specialists.py` (Modify)

*   **Type / Scope:** Python, curadoria visual.
*   **Proposed Changes:**
    *   **`material_root`** (linha 31): passa a usar `main_module().curated_root() / item_id`.
    *   **`turbo_material_url`** (linha 37): passa a retornar o caminho relativo `curated/{item_id}/{filename}` em vez do absoluto `/MoneyPrinterTurbo/storage/local_videos/curated/...`.
        *   O MPT resolve caminho relativo contra `storage/local_videos` (`app/utils/file_security.py:19-20`).
        *   No Docker, isso continua apontando para o mesmo arquivo.
    *   **Os dois validadores por regex (item e nome do arquivo) ficam como estão.**

#### 3. `gateway/services/jobs.py` (Modify)

*   **Type / Scope:** Python, artefatos de job.
*   **Proposed Changes:** a linha 229 passa a usar `m.curated_root().resolve()` em vez de `(m.DATA_DIR / "curated_materials").resolve()`. A verificação `root not in path.parents` fica igual.

#### 4. `gateway/routers/assistant.py` (Modify)

*   **Type / Scope:** Python, rota do chat.
*   **Proposed Changes:**
    *   **Prompt.**
        *   Acrescentar `video_plan` e `create_video` à lista de ações e ao formato JSON.
        *   Args das duas: `channel` (nome ou id da lista), `format` (`short` ou `long`) e `subject`.
        *   Informar `"Modo: " + input.mode` e a regra:
            *   em `auto`, use `create_video` quando o pedido tiver canal, formato e tema;
            *   em `plan`, use `video_plan` primeiro e `create_video` só depois que o usuário confirmar o último plano.
        *   Se faltar canal ou formato, use `clarify`.
        *   A frase "Não publique nem aprove conteúdo" continua.
    *   **`video_plan`.** Resolve o canal pela lista que já está carregada (`channels`) e devolve:
        *   `{"action": "video_plan", "message": "<plano em texto: canal, formato, tema>", "data": {channel_id, format, subject}}`.

        Não cria nada.
    *   **`create_video`, guarda do modo `plan`.** Se `input.mode == "plan"` e a última mensagem `assistant` do histórico não começar com o prefixo fixo do plano (`"Plano do vídeo:"`), a ação é tratada como `video_plan`. Esse prefixo é o que o `video_plan` escreve.
    *   **`create_video`, criação.** Resolve o canal e, se ele não estiver conectado, devolve a mensagem do caso existente "O canal não está conectado. Reconecte em Canais." Depois, igual a `routers/agents.py:285-288`:
        *   `project = m.get_or_create_project(m.PROJECT_NAMES[format], channel["language"])`;
        *   `batch = await run_in_threadpool(create_auto_batch, project["id"], AutoGenerationInput(format=format, channel_ids=[channel_id], subject=subject, client_request_id=<sha256 do histórico, 32 hex>))`.

        Retorna `{"action": "create_video", "message": "Vídeo na fila: …", "data": {"batch_id": …}}`.
    *   **Erros.** `HTTPException` de `create_auto_batch` vira `{"action": "clarify", "message": exc.detail}` em vez de 500.
    *   **Canal ou formato inválido.** Responde com `clarify`.

#### 5. `shared/moneyprinter-runtime.js` (Modify)

*   **Type / Scope:** JavaScript, comportamento do chat (perto das linhas 1691-1750).
*   **Proposed Changes:**
    *   **Envio.** O `POST /assistant/chat` passa a enviar `mode`, lido de um seletor novo (`#<id>Mode`). O valor fica no `localStorage` dentro de try/catch, com padrão `plan`.
    *   **Resposta `create_video` com `data.batch_id`.** A mensagem da assistente ganha um link "Acompanhar em Produções" para a rota de Produções que já existe.
    *   **Mensagens normais.** Continuam como texto escapado com `esc()`, como hoje.

#### 6. `shared/cockpit-views.js` (Modify)

*   **Type / Scope:** JavaScript, markup do chat (`assistantChat`, linhas 1542-1563).
*   **Proposed Changes:**
    *   **Seletor de modo.** Um `<select id="assistantChatMode">` com "Planejar antes" (`plan`) e "Automático" (`auto`), ao lado do seletor de canal que já existe e com `<label>` para acessibilidade.
    *   **Boas-vindas.** O texto passa a citar "criar um vídeo".
    *   **Prefixo de id.** O seletor também usa o mesmo mecanismo de troca de prefixo de id.

#### 7. `Cockpit.html` (Modify)

*   **Type / Scope:** HTML.
*   **Proposed Changes:** atualizar o `?v=` de `cockpit-views.js` e `moneyprinter-runtime.js`, para o navegador não usar a versão antiga em cache.

#### 8. `server.js` (Modify)

*   **Type / Scope:** Node, servidor do protótipo.
*   **Proposed Changes:**
    *   `server.listen(p, '127.0.0.1', …)`.
    *   O proxy `/api` não commitado deste worktree continua no mesmo commit do S0, com o texto do 502 corrigido para o comando de início nativo.

#### 9. `turbo-accelerator/sitecustomize.py` (Modify)

*   **Type / Scope:** Python, carregador do acelerador.
*   **Proposed Changes:** trocar a raiz fixa `/MoneyPrinterTurbo` por `os.environ.get("MPT_ROOT", "/MoneyPrinterTurbo")`. No Docker, o comportamento é o mesmo.

#### 10. `iniciar-nativo.ps1` (Create)

*   **Type / Scope:** PowerShell, iniciador do modo nativo.
*   **Proposed Changes:**
    *   **Parâmetro.** `-MptDir`, com padrão `$env:MPT_DIR`. É o clone do MoneyPrinterTurbo na tag `v1.3.7`.
    *   **Verificações.** O script falha com uma mensagem clara se faltar:
        *   Python 3.11 ou mais novo;
        *   `ffmpeg` no PATH;
        *   `runtime/moneyprinter/config.toml`, `runtime/secrets/mpt_api_key.txt` ou `runtime/secrets/admin.json` (nesses três casos, a mensagem manda rodar o `setup.ps1`);
        *   `<MptDir>/main.py`.
    *   **Config do MPT.** Copia `runtime/moneyprinter/config.toml` para `<MptDir>/config.toml` trocando `enable_redis = true` por `false`, `listen_host` por `"127.0.0.1"` e definindo `ffmpeg_path` com o caminho do `ffmpeg.exe` encontrado.
    *   **Fonte.** Copia `C:\Windows\Fonts\arial.ttf` para `<MptDir>\resource\fonts\Arial.ttf` se ainda não existir.
    *   **Ambiente.** Define as mesmas variáveis do `compose.yaml`:
        *   `APP_DATA_DIR = <repo>\runtime`;
        *   `TURBO_BASE_URL = http://127.0.0.1:8080`;
        *   `MPT_API_KEY_FILE` e `COCKPIT_ADMIN_FILE`;
        *   `COCKPIT_DISABLE_LOGIN = 1`;
        *   `CURATED_MATERIALS_DIR = <MptDir>\storage\local_videos\curated`;
        *   `MPT_ROOT = <MptDir>`;
        *   `PYTHONPATH = <repo>\turbo-accelerator` só no processo do MPT;
        *   `SHORT_STALE_MINUTES`, `LONG_STALE_MINUTES` e `QUEUE_STALE_MINUTES` com os padrões.
    *   **Processos.**
        *   Sobe com `Start-Process -PassThru -NoNewWindow`: o MPT (`python main.py` em `<MptDir>`), `python -m uvicorn gateway.main:app --host 127.0.0.1 --port 3000`, `python -m gateway.generation_worker` e `python -m gateway.operator_worker`.
        *   Espera `GET http://127.0.0.1:3000/api/health/live` e abre o navegador.
    *   **Saída.** Num `try/finally`, ao fechar ou com Ctrl+C, para os 4 processos.
    *   **Limite.** Comentário: `shortcut: sem supervisor, um processo que cai não reinicia; trocar pela casca Tauri na Fase 2`.

#### 11. `gateway/tests/test_gateway.py` (Modify)

*   **Type / Scope:** testes unitários (unittest, no padrão do arquivo).
*   **Proposed Changes:**
    *   **Estáticos.**
        *   `GET /runtime/moneyprinter/config.toml`, `/.env`, `/gateway/main.py` e `/setup.ps1` respondem 404.
        *   `/`, `/Cockpit.html`, `/index.html` e `/shared/moneyprinter-runtime.js` respondem 200.
    *   **Chat, com `llm_chat` mockado para devolver o JSON da ação:**
        *   (a) `mode=auto` com `create_video` cria um lote e devolve `batch_id`. Reenviar o mesmo histórico devolve o mesmo `batch_id`.
        *   (b) `mode=plan` com `create_video` sem plano anterior vira `video_plan` e não cria lote.
        *   (c) `mode=plan` com a última mensagem da assistente começando por "Plano do vídeo:" cria o lote.
        *   (d) Canal desconectado devolve `clarify` com a mensagem do canal, sem 500.
        *   (e) Sem `mode`, o padrão é `plan`.
    *   **Curados.** `CURATED_MATERIALS_DIR` definido muda a pasta usada por `material_root` e por `review_copy_for_artifact` (`services/jobs.py`).

#### 12. `gateway/tests/test_visual_specialists.py` (Modify)

*   **Type / Scope:** teste unitário.
*   **Proposed Changes:** verificar que `turbo_material_url` devolve `curated/<id>/<arquivo>`, relativo e sem `/MoneyPrinterTurbo`.

#### 13. `DOCUMENTACAO.md` (Modify)

*   **Type / Scope:** documentação.
*   **Proposed Changes:**
    *   **Nova seção "Modo nativo (sem Docker)".** Explica os pré-requisitos (Python 3.11 ou mais novo, FFmpeg e um clone do MPT na tag `v1.3.7`), mostra o comando `.\iniciar-nativo.ps1 -MptDir <pasta>` e avisa que o Growth OS não sobe e que não há reinício automático.
    *   **Assistente.** Descreve os modos Planejar e Automático e deixa claro que ele continua sem publicar.
    *   **Tabela de comandos.** Ganha o iniciador nativo.

#### 14. `CHANGELOG.md` (Modify)

*   **Type / Scope:** documentação.
*   **Proposed Changes:** em `[Unreleased]`, uma entrada para cada mudança:
    *   a correção dos arquivos estáticos e do bind;
    *   o modo nativo;
    *   a ação de criar vídeo no chat.

#### Arquivos que não mudam

*   **`compose.yaml` e `gateway/Dockerfile`:** os padrões novos reproduzem os caminhos atuais.
*   **`setup.ps1`:** o iniciador adapta o config do MPT na cópia, sem mexer no original.

### Verification Plan

*   **Unit tests:** `python -m pytest gateway/tests turbo-accelerator/tests`. Os cerca de 183 testes existentes passam, mais os novos dos itens 11 e 12.
*   **Versão:** `npm run version:check`, como na CI.
*   **Docker (regressão):** `docker compose up -d --build --wait`, depois:
    *   `GET /runtime/moneyprinter/config.toml` responde 404;
    *   a UI abre;
    *   um Short gerado com curadoria local renderiza, o que confirma o caminho relativo `curated/...` dentro do container.
*   **Nativo (CUJ 1, 2, 3 e 4):** num Windows sem Docker, `.\iniciar-nativo.ps1 -MptDir <clone v1.3.7>`. Depois:
    *   `/api/health/ready` responde pronto, com o Growth OS indisponível;
    *   `curl http://<IP da LAN>:3000/` é recusado;
    *   um Short pelo chat no modo Automático chega a MP4 aprovado na checagem final;
    *   o modo Planejar só cria o lote depois de "pode fazer".
*   **UI:** abrir o chat no navegador e conferir:
    *   o seletor de modo funciona;
    *   o link "Acompanhar em Produções" abre a tela certa;
    *   não há erros no console.

*Drafted with EGM*
