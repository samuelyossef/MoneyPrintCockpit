# MoneyPrint Cockpit 💸

Cockpit local para gerar, revisar e publicar vídeos pelo MoneyPrinterTurbo. A aplicação usa FastAPI, SQLite e Docker. Não há autenticação local, cadastro público, billing, organizações, planos nem usuários simulados.

A documentação de uso e de arquitetura está em [DOCUMENTACAO.md](DOCUMENTACAO.md). Este arquivo cobre só como subir e operar a instalação.

## Primeiro uso

No PowerShell, com o Docker Desktop aberto:

```powershell
.\setup.ps1
docker compose up -d --build --wait
```

O setup grava `runtime/secrets/mpt_api_key.txt`, `runtime/moneyprinter/config.toml` e senhas locais aleatórias para o PostgreSQL e o armazenamento S3 do Growth OS em `.env`, fora do versionamento. Com volume já existente, a senha do PostgreSQL é aplicada em serviço, sem perda de dados (`.\setup.ps1 -RotateGrowthPassword` troca manualmente).

Abra [http://127.0.0.1:3000/](http://127.0.0.1:3000/). O cockpit abre diretamente, sem tela ou credencial de login. A porta fica limitada ao loopback.

## Operação

```powershell
npm start                              # docker compose up -d --wait
npm run static                         # protótipo visual; sem API nem geração
docker compose up -d --build --wait
docker compose ps
docker compose logs cockpit-api --tail 100
```

Readiness: `GET /api/health/ready`. Liveness: `GET /api/health/live`. As rotas locais não exigem usuário autenticado; mutações da API exigem o token CSRF interno emitido por `GET /api/runtime/bootstrap`. O Swagger fica desligado; use `ENABLE_API_DOCS=1` só para diagnóstico local.

Testes do gateway: instale `gateway/requirements.txt` e `gateway/requirements-dev.txt` e rode `python -m pytest gateway/tests`. O CI roda esses testes e o `npm run version:check` a cada push.

> A API é administrativa e deve permanecer publicada somente em `127.0.0.1`. Não exponha a porta 3000 diretamente à rede sem uma camada de autenticação.

## Versão

`VERSION` é a versão exibida no cockpit e retornada por `GET /api/version`, pela readiness e pelos metadados OpenAPI. `package.json` espelha esse valor. Confira com `npm run version:check`. Para incrementar: `npm run version:bump -- patch` (ou `minor`, `major`, ou uma versão explícita). Registre o resumo em `CHANGELOG.md` e crie a tag `vX.Y.Z` no commit da release.

Versão atual: 1.2.0.
