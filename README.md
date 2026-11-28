# MoneyPrint Cockpit 💸

Cockpit local para gerar, revisar e publicar vídeos pelo MoneyPrinterTurbo. A aplicação usa FastAPI, SQLite e Docker. Não há login: a interface abre direto na máquina local. Não há billing, organizações, planos nem usuários simulados.

A documentação de uso e de arquitetura está em [DOCUMENTACAO.md](DOCUMENTACAO.md). Este arquivo cobre só como subir e operar a instalação.

## Primeiro uso

No PowerShell, com o Docker Desktop aberto:

```powershell
.\setup.ps1
docker compose up -d --build --wait
```

O setup grava senhas locais aleatórias para o PostgreSQL e o armazenamento S3 do Growth OS em `.env`, fora do versionamento; com volume já existente, a senha do PostgreSQL é aplicada em serviço, sem perda de dados (`.\setup.ps1 -RotateGrowthPassword` troca manualmente).

Abra [http://127.0.0.1:3000](http://127.0.0.1:3000). A porta fica limitada ao loopback.

## Operação

```powershell
npm start                              # docker compose up -d --wait
npm run static                         # protótipo visual; sem API nem geração
docker compose up -d --build --wait
docker compose ps
docker compose logs cockpit-api --tail 100
```

Readiness: `GET /api/health/ready`. Liveness: `GET /api/health/live`. Escritas na API exigem o token CSRF de `GET /api/auth/session`. O Swagger fica desligado; use `ENABLE_API_DOCS=1` só para diagnóstico local.

Testes do gateway: instale `gateway/requirements.txt` e `gateway/requirements-dev.txt` e rode `python -m pytest gateway/tests`. O CI roda esses testes e o `npm run version:check` a cada push.

## Versão

`VERSION` é a versão exibida no cockpit e retornada por `GET /api/version`, pela readiness e pelos metadados OpenAPI. `package.json` espelha esse valor. Confira com `npm run version:check`. Para incrementar: `npm run version:bump -- patch` (ou `minor`, `major`, ou uma versão explícita). Registre o resumo em `CHANGELOG.md` e crie a tag `vX.Y.Z` no commit da release.

Versão atual: 1.2.0.
