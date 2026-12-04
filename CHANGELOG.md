# Changelog

Mudanças relevantes do MoneyPrinter Cockpit são registradas aqui por versão. As versões seguem SemVer: MAJOR para incompatibilidades, MINOR para funcionalidades compatíveis e PATCH para correções compatíveis.

## [Unreleased]

- Chat do Criar: quando o assistente pergunta em qual canal publicar, os canais conectados aparecem como botões logo abaixo da pergunta, junto com "Sem canal" (Biblioteca). Um clique responde.
- Histórico de conversas no chat do Criar: cada conversa fica salva e aparece na barra lateral, logo abaixo de "Criar"; clicar reabre a conversa inteira, com o plano, os avisos e o andamento do vídeo. Cada conversa pode ser renomeada, arquivada (e desarquivada) ou excluída; excluir é definitivo, mas os vídeos criados nela continuam na Biblioteca. Rotas novas em `/api/assistant/conversations`; `POST /api/assistant/chat` aceita `conversation_id` e só grava a conversa quando ele vem.
- Origens mistas de cenas: "Banco + imagens de IA" e "Banco + vídeos de IA". Cada cena busca primeiro no banco, e a IA gera as que o banco não cobre. O critério "Quando usar IA" (Configurações, perfil do canal ou pedido no chat do Criar) também pode mandar para a IA as cenas que o agente considerar difíceis para um banco ou uma proporção fixa delas. "Máximo de clipes de vídeo de IA por vídeo" limita o gasto com vídeo de IA, e um vídeo só de IA que possa passar desse limite é recusado antes de começar.
- Cenas de IA: o pedido usa a busca do agente de palavras-chave, a imagem reprovada ganha uma segunda tentativa com o motivo da reprovação e o vídeo é julgado pelo quadro do meio.
- Correção: desde a mudança que passou a criar o contexto SSL uma só vez, a curadoria pelos bancos falhava em toda busca com "Não foi possível preparar o vídeo": três funções usavam um nome que não existia no módulo.
- Correção: a revisão final de um vídeo com cenas de IA terminava em erro porque procurava a página de origem do banco.
- O revisor ortográfico reserva resposta proporcional ao roteiro. Antes, roteiros de 10 a 15 minutos podiam voltar cortados.

- Tela Criar no formato de chat: o assistente fica no centro e, ao lado, o painel "Em produção" (vídeo gerando, fila e prontos recentes), atualizado pela sincronização de vídeos. O formulário antigo continua em "Criar com formulário". Os balões do chat seguem o novo visual.
- O chat da tela Criar e o do painel lateral mostram a mesma conversa. Antes, um não via as mensagens do outro.
- Desempenho: o Cockpit abre sem tela em branco, porque a barra lateral e a barra do topo aparecem antes de `/api/status` responder. O gateway passa a criar o contexto SSL uma só vez. Antes, cada cliente HTTP recarregava o pacote de certificados (2 a 10 s no Windows) e travava todas as requisições: as chamadas da abertura caíram de 3 a 5 s para cerca de 0,2 s.

- Segurança: o gateway recusa `Host` e, nas escritas, `Origin` que não sejam `localhost`, `127.0.0.1` ou `::1`, o que bloqueia DNS rebinding. Outros nomes podem ser liberados em `COCKPIT_ALLOWED_HOSTS`. A regra veio do `origin/master`.

- Visual no estilo da Apple:
  - **Base:** fonte do sistema, um só azul de destaque (#0066CC; #4DA3FF no tema escuro) e paleta de cinzas nova nos dois temas.
  - **Barra lateral:** itens com ícones azuis e o item ativo preenchido de azul. Configurações e Sistema (logs) vêm da barra do topo para a lateral; "Produções" passa a se chamar "Biblioteca". Recolher a lateral agora é animado.
  - **Barra do topo:** os quatro selos de estado viram uma linha discreta ("Tudo funcionando", a tarefa ativa ou "Turbo offline"). O LLM e o ambiente ficam na dica ao passar o mouse.
  - **Botões:** o principal passa a ser azul.
  - **Tema:** o botão de tema alterna entre automático (padrão, segue o sistema e muda junto com ele), claro e escuro. A barra de progresso da geração deixa o roxo e usa tons do azul de destaque.

- Remove a autenticação local do Cockpit: as páginas de login/cadastro, credenciais de administrador, sessões e rotas de autenticação saem do produto. O bootstrap local passa a fornecer somente o token CSRF interno, preservando a proteção contra mutações originadas por outros sites e as autorizações externas de YouTube/TikTok.

- `iniciar-nativo.ps1` passa a usar `runtime\MoneyPrinterTurbo` quando `-MptDir` e `MPT_DIR` não são informados.
- O player da tela de Vídeos deixa de abrir mudo. O vídeo final sempre teve a narração, mas o atributo `muted` fazia parecer que saía sem voz. A miniatura pequena continua muda.

- Primeiro vídeo completo pelo chat com a nova curadoria; correções encontradas no caminho:
  - A medição de vídeos usa só o `ffmpeg`, porque o `ffprobe` não é mais necessário no gateway.
  - O juiz de Visão no OpenRouter pede raciocínio curto e tem folga de tokens, como o Texto.
  - Configurações deixa de mostrar Pexels, Pixabay ou Coverr como configurados quando a chave é vazia (`[""]`).
  - Um envio que nem conectou ao Turbo vira falha que pode ser repetida, em vez de "conferir antes de repetir".
  - A documentação do modo nativo pede `edge-tts` 7.3.1 no Turbo. A 7.2.7 recebe 403 da Microsoft, e a 7.4.x não tem `srt_composer`.

- Modelos baratos e gratuitos primeiro:
  - O padrão do OpenRouter passa a ser `openrouter/free`, que só usa modelos gratuitos.
  - As listas do OpenRouter mostram os modelos gratuitos primeiro, depois do mais barato ao mais caro, com o preço no nome.
- Modelos que raciocinam:
  - No OpenRouter, o texto pede raciocínio curto (`effort: low`) e ganha folga de tokens para isso.
  - Se o modelo gastar todo o limite raciocinando sem responder, o pedido é repetido uma vez com limite maior. Só se paga pelo que for usado.
  - Quando ainda assim não houver resposta, o erro diz isso em vez de "JSON inválido".
- O chat inclui o plano (formato, canal, tema, opções) na chave do pedido. Assim, a mesma conversa com um plano diferente cria um vídeo novo em vez de dar "solicitação já usada".

- Curadoria de cenas com Pexels, Pixabay e Coverr (geração automática e chat):
  - O banco escolhido no vídeo é consultado primeiro; o seguinte só quando ele não traz nada que sirva. Antes, os três eram sempre consultados, em ordem fixa.
  - As buscas de vídeo e de foto do mesmo banco rodam juntas.
  - O modelo de Visão julga primeiro a miniatura da busca, e só o material aprovado é baixado por inteiro. Antes, até 5 vídeos completos eram baixados por trecho.
  - Chave rejeitada e limite de uso deixam de ser ignorados e aparecem na mensagem de pausa do trecho.
  - O Pixabay passa a usar `safesearch` e filtra a orientação das fotos.

- Assistente integrado:
  - O Texto usa outro provedor que tenha chave quando o escolhido não tem, e o chat avisa.
  - O chat cria vídeos sem canal conectado, no canal interno "Biblioteca", que não aparece nas listas e não pode ser publicado.
  - O chat aceita a origem das cenas (banco, imagens de IA, vídeos de IA) e a duração.
  - O chat acompanha o andamento do vídeo criado até ficar pronto, com o link "Assistir".
  - Nova ação `settings_status`, que responde com o estado real dos modelos por função.
  - Corrige a escolha de canal pelo nome no chat: o prompt usava `args.channel`, mas a resolução só lia `channel_name`.

- Modelo por função: Texto, Visão, Imagem e Vídeo têm provedor e modelo próprios em Configurações, com listas ao vivo filtradas por função. Uma chave OpenRouter serve às quatro funções.
  - A curadoria e a revisão passam a usar o modelo de Visão, e não mais o de Texto.
  - A geração de imagem pode usar o OpenRouter (`/images`).
  - Nova origem de cenas "Vídeos gerados por IA" (OpenRouter `/videos`, assíncrona).
  - Funções sem escolha mantêm o comportamento anterior.

- Adiciona o OpenRouter como provedor de IA. Inclui chave validada em `/key` sem gastar créditos e lista de modelos ao vivo, só com modelos que respondem em texto. Gateway, roteiro do Short no Turbo e curadoria visual passam a usar o mesmo modelo. O padrão é `openrouter/auto`.
- As listas de modelos da NVIDIA são consultadas toda vez que Configurações abre e mostram só os modelos oferecidos no momento. O padrão NVIDIA passa a ser `moonshotai/kimi-k3.1-pro`, porque o `kimi-k3` foi retirado.

- Segurança: o gateway deixa de servir a pasta inteira do projeto como arquivos estáticos. Agora só `/`, `/index.html`, `/Cockpit.html` e `/shared/` são servidos. Fora do Docker, isso impede ler `runtime/` (chaves e admin), `.env` e o código-fonte. O `server.js` passa a escutar só em `127.0.0.1`.
- Modo nativo sem Docker: `iniciar-nativo.ps1` sobe gateway, worker, operador e MoneyPrinterTurbo (tag `v1.3.7`) como processos locais, sem Redis e sem o Growth OS. O `setup.ps1 -Native` prepara o `runtime/` sem exigir o Docker. Novas variáveis: `CURATED_MATERIALS_DIR` (pasta dos materiais curados) e `MPT_ROOT` (raiz do Turbo para o acelerador).
- O caminho dos materiais curados enviado ao Turbo passa a ser relativo (`curated/<item>/<arquivo>`) e funciona no Docker e no nativo.
- O assistente pode colocar um vídeo na fila (ações `video_plan` e `create_video`). O novo campo `mode` em `POST /api/assistant/chat` aceita `plan` (padrão: mostra o plano e exige confirmação) ou `auto`. O chat continua sem publicar.

- Divide os serviços de domínio do gateway em `gateway/services/` (`util`, `db`, `runtime`, `observability`, `projects`, `turbo`, `jobs`, `settings`, `scripts`, `assistant`, `channels`, `agents`); `gateway/main.py` mantém configuração, modelos, montagem da aplicação e um facade que re-exporta os serviços, preservando `gateway.main` como namespace compartilhado (testes e workers não mudam).
- `setup.ps1` aplica a senha local do PostgreSQL em serviço com `ALTER USER` quando o volume do Growth OS já existe — não é mais preciso `docker compose down -v` nem perder dados — e ganha o switch `-RotateGrowthPassword` para troca manual a qualquer momento.
- Divide as rotas HTTP do gateway em `gateway/routers/` (`system`, `runtime`, `projects`, `settings`, `jobs`, `assistant`, `scripts`, `channels`, `agents`); `gateway/main.py` mantém os serviços compartilhados e a montagem da aplicação.
- Adiciona CI no GitHub Actions: testes do gateway com pytest e checagem do SemVer unificado (`npm run version:check`).
- Remove do versionamento os artefatos locais (`scraps/`, `screenshots/`, `uploads/`, `screens/`, `graphify-out/`, `.playwright-cli/` e PNGs/HTMLs soltos na raiz); os arquivos permanecem no disco e passam a ser ignorados pelo git.
- Remove `support.js` do versionamento: é um runtime gerado do canvas de design, sem consumidor no produto (o arquivo permanece no disco, ignorado).
- Marca `lattice-app/` como protótipo visual congelado e fonte única desses arquivos; cópias antigas em `uploads/` foram removidas.
- `setup.ps1` passa a gerar senhas locais aleatórias do Growth OS (PostgreSQL/MinIO) em `.env` (fora do versionamento); os defaults de desenvolvimento continuam apenas como fallback do Compose.
- Ajusta os healthchecks do `cockpit-api` e do `moneyprinterturbo` no `compose.yaml` (intervalo/timeout menores e `start_period` do cockpit-api de 90s para 30s) para acelerar o `docker compose up -d --wait`.
- `server.js` (modo `npm run static`) responde 404, e não 500, para diretórios sem `index.html`.

## [1.2.0] - 2026-09-26

- Estabelece o primeiro identificador SemVer unificado para interface, API e pacote.
- Adiciona endpoint de versão, identificação no cockpit e fluxo documentado de atualização.
