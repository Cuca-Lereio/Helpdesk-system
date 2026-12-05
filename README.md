# HelpDesk System

<img src="frontend/assets/marca-helpdesk.svg" width="64" alt="Marca HelpDesk">

[![Tests](https://github.com/Cuca-Lereio/Helpdesk-system/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Cuca-Lereio/Helpdesk-system/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Version](https://img.shields.io/badge/version-1.0.2-blue)

Sistema web de gestão de chamados de suporte técnico, com controle de acesso por perfil, acompanhamento do ciclo de atendimento e indicadores operacionais. A aplicação reúne uma API REST em Python e uma interface web responsiva, com persistência local em SQLite.

## Demonstração visual

Referências de design ilustrativas de uma versão anterior, geradas com dados fictícios. Não são capturas do sistema em execução e podem apresentar diferenças em relação à versão atual.

### Visão geral

![Referência visual do dashboard](docs/visuals/dashboard.webp)

<details>
<summary>Mais referências de interface</summary>

### Gestão de chamados

![Referência visual da listagem de chamados](docs/visuals/chamados.webp)

### Histórico de atendimento

![Referência visual dos detalhes de um chamado](docs/visuals/atendimento.webp)

### Administração de usuários

![Referência visual da administração de usuários](docs/visuals/usuarios.webp)

</details>

## Funcionalidades

| Módulo | Recursos |
| --- | --- |
| Atendimento | Abertura, categorização, prioridade, atribuição, transferência, resolução, reabertura e encerramento de chamados. |
| Administração | Cadastro, edição, desativação e reativação de usuários; redefinição de credenciais e registro de ações administrativas. |
| Comunicação | Histórico de atendimento em linha do tempo, identificação visual dos perfis, comentários, notificações individuais e sincronização automática. |
| Gestão | Dashboard, busca e filtros no servidor, paginação de chamados e exportação CSV. |
| Segurança | Autenticação, sessões revogáveis, autorização no servidor, validação de entradas e limites de requisições. |

O encerramento administrativo pode ocorrer sem atribuição de um técnico. Chamados não resolvidos exigem justificativa, registrada no histórico junto ao autor da ação.

## Perfis de acesso

| Perfil | Responsabilidades |
| --- | --- |
| Funcionário | Abrir chamados, consultar as próprias solicitações e acompanhar o atendimento. |
| Técnico | Consultar a fila de chamados abertos sem responsável, assumir e atender chamados atribuídos a si. |
| Administrador | Gerenciar usuários, chamados, responsáveis, encerramentos e auditoria administrativa. |

## Arquitetura

```mermaid
flowchart LR
    A["Interface web"] --> B["API REST · FastAPI"]
    B --> C["Autenticação e autorização"]
    C --> D["Regras de negócio"]
    D --> E["SQLAlchemy"]
    E --> F[("SQLite")]
```

**Stack:** Python 3.11+, FastAPI, Uvicorn, SQLAlchemy, SQLite, HTML, CSS e JavaScript. Testes com pytest e HTTPX, integração contínua com GitHub Actions. A interface é servida pela própria aplicação, sem etapa de compilação do front-end.

A aplicação utiliza sessões opacas com expiração, cookies HttpOnly no navegador, armazenamento de hashes de credenciais, proteção CSRF, consultas parametrizadas e renderização textual de conteúdo fornecido por usuários. Listagens e históricos são paginados; a exportação CSV é transmitida progressivamente.

## Execução local

Requisitos: Python 3.11 ou superior e Git. Exemplo para Windows (PowerShell):

```powershell
git clone https://github.com/Cuca-Lereio/Helpdesk-system.git
cd Helpdesk-system
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m backend.bootstrap
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Acesse **http://127.0.0.1:8000**. O comando de inicialização cria o primeiro administrador mediante credenciais escolhidas pelo operador; não há senha padrão.

O banco é criado em `data/helpdesk.sqlite3`. Para utilizar outro caminho, configure a variável de ambiente `HELPDESK_DB` antes da inicialização. A documentação interativa da API está desativada por padrão e pode ser habilitada em ambiente de desenvolvimento com `HELPDESK_API_DOCS=1`.

## Qualidade e segurança

A integração contínua verifica a compilação do código Python, a suíte pytest em Python 3.11 e 3.14, a sintaxe JavaScript, o histórico Git com Gitleaks e as dependências com pip-audit.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Uma revisão estática e dez verificações manuais de segurança foram realizadas na versão 0.3.0, incluindo autorização, isolamento de chamados, entradas maliciosas controladas, limitação de login e revogação de sessões. As versões posteriores incluem testes de regressão para o fluxo de encerramento.

- [Relatório de revisão e validação de segurança](docs/security-audit.md)
- [Arquitetura e regras de acesso](docs/architecture.md)
- [Guia de operação e backup](docs/operations.md)
- [Histórico de versões](CHANGELOG.md)

## Estrutura

```text
backend/     API, autenticação, regras de negócio e persistência
frontend/    Interface web e recursos estáticos
tests/       Testes automatizados
docs/        Documentação técnica e operacional
.github/     Pipeline de integração contínua
```

## Escopo

Versão 1.0.2, destinada à execução local e em rede privada. O acesso remoto foi validado durante o desenvolvimento em uma rede privada, com dois usuários em dispositivos distintos. A configuração de infraestrutura e os controles operacionais devem ser avaliados para cada implantação.

Distribuído sob a [licença MIT](LICENSE).
