# MoneyPrint Cockpit Desktop: app Windows de licença única para gerar e publicar vídeos

* **Author:** samue
* **Date:** 2026-11-28

## Overview

Transformar o MoneyPrint Cockpit, que hoje roda em Docker Compose com 10 serviços, num app Windows de licença única. O app roda sem Docker em PC sem GPU dedicada, com um usuário local e as chaves de API do próprio comprador.

O usuário descreve o vídeo num chat e escolhe o modo:
- **Automático:** a IA faz tudo.
- **Manual:** o usuário edita.
- **Planejamento:** a IA propõe um plano e só executa depois da aprovação.

O pipeline atual roda como processos locais: tema, roteiro, revisão editorial, voz, curadoria por LLM de visão, render no MoneyPrinterTurbo (MPT) e checagem final. A v1 acrescenta legendas, títulos e gráficos animados e publica no YouTube e no TikTok, de forma automática ou não.

A arquitetura decidida tem quatro partes:
- casca Tauri sobre o WebView2;
- fork do editor web do OpenCut novo (`apps/web`) como interface e editor manual;
- pipeline Python (gateway + Turbo) como processo local;
- FFmpeg + legendas ASS como único motor de render.

## Analysis

**Fatos verificados no código** (caminhos relativos ao repositório)
- 10 serviços em `compose.yaml`.
  - O Growth OS é tolerado como ausente em `gateway/main.py:115-128`.
  - O compose faz o `cockpit-api` esperar `postgresql` e `rustfs` (`compose.yaml:35-38`).
- Valores fixos no código:
  - formatos em `FORMAT_LOCKED` (`main.py:65`);
  - provedores de LLM num `Literal` (`main.py:152-159`).
- Publicação e chat:
  - O TikTok publica via Upload-Post, sem publicação automática (`routers/agents.py:229`).
  - O chat é proibido de publicar (`routers/assistant.py:39`), e nenhuma das 11 ações dele cria um batch.
- A checagem final de áudio e vídeo fica em `visual_specialists.py:204-227`.
- O render usa a CPU: libx264 `veryfast`, threads = CPUs (`moneyprinter_accelerator.py:627-635`). Isso combina com PC sem GPU.
- O SQLite já funciona no Windows (`services/db.py:43-78`).
- Há cerca de 183 testes pytest, e a CI roda só em Ubuntu.

**Problemas que aparecem ao sair do Docker**
- **Bloqueador de segurança.** `main.py:697` serve a raiz inteira do repositório, e a autenticação só cobre `/api/*` (`main.py:440`).
  - Fora do container, isso expõe `runtime/moneyprinter/config.toml` (que tem as chaves), `admin.json`, `.env` e o código.
  - Hoje isso só fica escondido porque o Dockerfile copia 3 HTMLs e `shared/`.
  - O `server.js` escuta em todas as interfaces. Com o login desligado, qualquer máquina da rede local controla a API.
- **Caminhos de container fixos no código:**
  - `/MoneyPrinterTurbo/...` em `visual_specialists.py:37` e `sitecustomize.py:8-9`;
  - `redis_host="redis"`;
  - `DATA_DIR` relativo.

  O FFmpeg é chamado pelo nome em cerca de 10 lugares, sem `CREATE_NO_WINDOW`.
- **O fonte do MPT não está no repositório.** Só existe a imagem fixada `v1.3.7@sha256`, e o overlay altera símbolos privados dela. Ainda falta confirmar:
  - a licença;
  - se precisa de ImageMagick;
  - se funciona com `enable_redis=false`.
- **Outros bloqueios:**
  - `derive_shorts` bloqueia o event loop (`routers/jobs.py:414-419`).
  - O CSP e o `X-Frame-Options: DENY` (`main.py:469-470`) impedem embutir a UI.

**OpenCut** (fatos do GitHub)
- O rewrite tem licença MIT e é 84% TypeScript e 14% Rust.
- Ele ainda não tem API de editor, formato de projeto documentado nem exportação sem tela.
- O app desktop dele (GPUI) "é só uma janela".
- O classic foi arquivado em 2026-05-17. Ele dependia de GPU para efeitos e estava com a exportação instável.

**Não existe contrato de plano.**
- O pipeline é uma cadeia de `if not generated.get(...)` (`auto_generation.py:765-960`) sobre um JSON sem tipo, que é descartado antes do render.
- A pausa é uma exceção.
- No código, "Planejamento" já significa o workflow do Growth OS.

**Distribuição** (conhecimento geral, não verificado na web)
- O escopo `youtube.upload` exige verificação do Google, e a cota por projeto é baixa.
- No TikTok, apps sem auditoria só postam em privado.
- A regra contra conteúdo repetitivo ou inautêntico mira stock + TTS em volume.
- O Edge TTS usa um endpoint não oficial. Se ele cair, cai para todos os clientes, e há risco legal em revendê-lo.

**Atrito para o comprador.** Hoje são 6 a 7 credenciais: LLM, NVIDIA, Pexels, Pixabay, Coverr, Upload-Post e um projeto Google.

## Goals vs. Non-Goals

**In-Scope Goals**
- Instalador Windows sem Docker, rodando em PC sem GPU dedicada.
- Chat que cria o vídeo.
- Os modos Automático, Manual e Planejamento.
- Reaproveitar o pipeline atual.
- Legendas, títulos e gráficos animados.
- Publicação no YouTube e no TikTok, automática ou não.
- Chave de API do usuário (Moonshot, NVIDIA e OpenRouter).
- Licença única.

**Out-of-Scope Non-Goals** (decisões do autor)
- Instagram e Facebook. Ficam para depois, via MCP ou biblioteca open source.
- 3D (three.js, Babylon.js).
- Billing, SaaS e multiusuário.
- Custo de IA bancado pelo produto.

**Non-Goals sugeridos pelos revisores**
- Growth OS, Temporal, Postgres, RustFS e Redis na v1.
- Editor de timeline completo como requisito da v1.
- Páginas mortas e `lattice-app/` no instalador.

## Alternatives Weighed

**Rejeitadas pelo autor**
- **Instagram e Facebook na v1.** Rejected by author: ficam para depois.
- **3D.** Rejected by author: fora da v1.
- **SaaS ou multiusuário.** Rejected by author: o modelo é licença única com um usuário local.
- **IA embutida no preço.** Rejected by author: o usuário usa as próprias chaves.
- **Fork do OpenCut classic como casca.** Rejected by author: foi arquivado em 2026-05-17.
- **Esperar o rewrite do OpenCut ficar pronto.** Rejected by author: o prazo fica fora do controle do projeto.
- **Electron como casca.** Rejected by author: o instalador fica cerca de 150 MB maior.
- **Reescrever tudo em Rust.** Rejected by author: seriam meses refazendo cerca de 8 mil linhas, 183 testes e o MPT, sem ganho de velocidade, porque o gargalo é o FFmpeg e a IA.
- **O OpenCut gravar o MP4 final sempre.** Rejected by author: ele não tem exportação sem tela, e isso exigiria um segundo motor no modo Automático.
- **Automático publicar em público direto.** Rejected by author: risco da regra contra conteúdo repetitivo no canal do cliente.
- **Automático pedir sempre aprovação.** Rejected by author: isso tira o "automático".

**Sugestões dos revisores, ainda não decididas**
1. **Contrato `ProductionPlan` versionado.**
   - Campos: `schema_version`, `mode`, `approval`, `brief`, `steps[]`, `script`, `voice`, `timeline` e `publish_targets[]`.
   - Os modos viram políticas de aprovação sobre o mesmo documento.
   - Primeiro passo: salvar o `generated` como `plan.json`.
2. **"Manual" significa editar o plano:** roteiro, cenas, troca de clipes entre os candidatos e estilo de legenda. A timeline completa fica no OpenCut. Variante: lançar só dois modos.
3. **Publicação:**
   - YouTube: client OAuth próprio verificado, ou projeto Google do usuário com assistente guiado.
   - TikTok: Upload-Post como add-on, ou upload assistido.
4. **Um só runtime Python** (embedded ou PyInstaller onedir), com:
   - `ffmpeg.exe` LGPL com libass;
   - instalador assinado;
   - auto-update (Velopack).
5. **Uma chave no caminho mínimo:** OpenRouter para texto e visão, mais Pexels.
   - Chaves guardadas no DPAPI ou no Credential Manager.
   - Provedores como um registro compatível com OpenAI.
6. **TTS atrás de uma interface,** com Piper ou Kokoro local, ou Azure com a chave do usuário.

## Key Decisions & Staging for Next Steps

**Decisões do autor (2026-11-28)**
1. **Casca e editor.**
   - Tauri sobre o WebView2. O Rust fica só na casca.
   - Fork do editor web do OpenCut novo (`apps/web`, Vite + TypeScript).
   - Pipeline Python (gateway + Turbo) como sidecar local.
   - O app desktop GPUI do OpenCut fica de fora.
   - **Condição:** um spike de 3 a 5 dias primeiro. Buildar no Windows, rodar numa GPU integrada, carregar um vídeo gerado pelo pipeline e exportar um Short.
   - **Se o spike falhar:** a UI Cockpit atual vira a interface dentro do Tauri, e o OpenCut fica para depois.
   - **Riscos aceitos:**
     - o rewrite ainda está em andamento, então o fork vai exigir merges manuais;
     - não há API nem formato de projeto documentados;
     - o núcleo Rust pode depender de GPU.
2. **Motor de render.**
   - O FFmpeg (via Turbo) grava sempre o MP4 final, em CPU.
   - Legendas, títulos e gráficos animados viram dados no plano, compilados para ASS (`\k`, `\move`, `\t`, `\fad`) e gravados com libass.
   - O OpenCut serve para a edição manual e reexporta.
   - Motion e anime.js servem como referência de estilo e para animar a UI.
3. **Política do Automático.**
   - Por padrão, gera e agenda como privado ou não listado.
   - Publicar em público é opt-in por canal.
   - Há um limite diário, e só publica se o vídeo passar na checagem final.

**Em aberto**
1. Ida e volta entre o plano e a timeline do OpenCut depois de uma edição manual.
2. Definição dos modos:
   - uma tabela de etapa por modo;
   - nomes que não colidam com o "Planejamento" do Growth OS;
   - se o chat pode publicar (inverte `assistant.py:39`).
3. Rota de publicação por plataforma (YouTube e TikTok).
4. Licença: ativação offline, número de máquinas e se as atualizações estão incluídas.
5. Metas de "simples": minutos até o primeiro vídeo e número de contas a criar.
6. Substituto do Edge TTS.

**Spikes, em ordem**

| Spike | Duração | O que faz |
|---|---|---|
| S0 | horas | `StaticFiles` com lista explícita, `DATA_DIR` em `%LOCALAPPDATA%` e bind em 127.0.0.1. Pré-requisito de tudo. |
| S1 | 1-2 dias | Origem e licença do MPT. |
| S2 | 3-5 dias | Boot nativo no Windows, sem Docker, e um Short de ponta a ponta. |
| S3 | 2 dias | Benchmark em CPU (Short de 60 s e vídeo de 10 min) mais protótipo de legenda ASS animada. |
| S4 | começa no dia 1 | Viabilidade de OAuth com Google e TikTok. |
| S5 | 3 dias | Tauri + sidecar Python + FFmpeg, assinatura, SmartScreen e Defender. |
| S6 | 3-5 dias | Fork do `apps/web` do OpenCut novo no Tauri, numa GPU integrada, carregando um vídeo do pipeline e exportando. |
| S7 | 2 dias | Licença e updater. |

**Fatia mínima vendável sugerida**
- Instalador Tauri sem Docker.
- Chat que cria o job, em Automático ou em Planejar e Aprovar.
- Pipeline atual com presets de legenda ASS.
- YouTube privado ou agendado.
- TikTok assistido.
- Uma única chave de LLM.
- OpenCut para a edição manual, se o S6 passar.

**Objeções principais e estado delas**
1. **O OpenCut como base.** Tratada pela decisão 1, com o spike S6 como condição.
2. **Dois motores de render e nenhum contrato de plano.** O motor está resolvido pela decisão 2. O contrato de plano continua em aberto.
3. **Distribuição e regras das plataformas.** Tratada em parte pela decisão 3. A rota de OAuth, a cota e o Edge TTS continuam em aberto. A exposição de segredos pelo `StaticFiles` (S0) vem antes de qualquer build nativo.
