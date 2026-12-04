# HelpDesk

Sistema web de gerenciamento de chamados e suporte técnico, desenvolvido em Python com FastAPI e SQLite.

## Funcionalidades

- Autenticação com sessão de oito horas, restaurada ao recarregar a página, e três perfis de acesso: funcionário, técnico e administrador.
- Abertura, atribuição, transferência e remoção de responsáveis; encerramento rápido na listagem e encerramento administrativo direto com justificativa quando não resolvido.
- Atualização automática do painel e dos chamados a cada cinco segundos, enquanto a aba está ativa.
- Prioridades, categorias, histórico de comentários e status.
- Dashboard com indicadores, filtros e exportação CSV.
- Cadastro, edição, desativação e reativação de usuários pela administração, com redefinição de senha.
- Notificações de novas respostas com leitura individual, atualização automática e confirmação de leitura no próprio chamado.
- Comentários com atalhos de teclado e histórico que preserva a posição de leitura ao reabrir o chamado durante a sessão.
- Interface responsiva, ações de atendimento em rodapé fixo e documentação interativa da API.

## Tecnologias

Python · FastAPI · SQLAlchemy · SQLite · HTML · CSS · JavaScript

## Execução local

Requisitos: Python 3.11 ou superior e Git.

No PowerShell:

```powershell
git clone https://github.com/Cuca-Lereio/Helpdesk-system.git
cd Helpdesk-system
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m backend.bootstrap
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

O comando de inicialização solicita nome, usuário e senha do primeiro administrador. Não há credenciais padrão. Após entrar, cadastre os técnicos e funcionários na área de usuários.

- Aplicação: http://127.0.0.1:8000
- API: documentação interativa desativada por padrão. Para desenvolvimento local, defina `HELPDESK_API_DOCS=1` antes de iniciar o servidor.

O banco é criado automaticamente em `data/helpdesk.sqlite3`. A variável de ambiente `HELPDESK_DB` permite alterar esse caminho.

## Testes

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

## Estrutura

```text
backend/
  main.py        # aplicação e interface
  db.py          # modelos e persistência
  security.py    # autenticação e permissões
  schemas.py     # validação de dados
  routes.py      # API REST
  bootstrap.py   # primeiro administrador
frontend/
  index.html
  assets/
tests/
docs/
```

[Arquitetura e regras de acesso](docs/architecture.md)

## Estado do projeto

Versão 0.3.1, com execução local e acesso remoto testado em rede privada. A aplicação requer um servidor Python; não é hospedável somente pelo GitHub Pages.

Licença MIT.

## Segurança — 0.3.0

Formulários com POST explícito, limite de 64 KiB por corpo HTTP, limite geral de 600 requisições/minuto por IP, login limitado a 10 tentativas/minuto por IP e 10 por conta em 5 minutos (persistente no SQLite). Em um proxy compartilhado, os limites por IP podem ser compartilhados. Operações de escrita revalidam a sessão, o perfil e o estado da conta sob a trava de escrita do SQLite. A rota autenticada `GET /api/admin/audit` é restrita a administradores e registra ações sobre contas sem armazenar senhas. Novas tabelas são criadas automaticamente, sem apagar chamados ou usuários existentes.

A listagem utiliza páginas de 50 chamados na interface (máximo de 100 por requisição), com busca no servidor. O histórico carrega inicialmente as 100 últimas entradas e permite consultar as anteriores. O painel agrega contagens no SQLite e a exportação CSV é transmitida progressivamente. O fluxo de CI inclui varredura de dependências e de segredos em todas as referências Git disponíveis.
