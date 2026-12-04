# Revisão e validação de segurança

**Data das verificações manuais:** 4 de dezembro de 2026  
**Versão avaliada manualmente:** 0.3.0  
**Versão de regressão funcional:** 0.3.1

## Objetivo e método

Avaliar controles de autenticação, autorização, tratamento de entradas, exposição de dados e disponibilidade em um sistema HelpDesk de execução local. O trabalho incluiu revisão estática do código da versão 0.2.8, aplicação de contramedidas na versão 0.3.0, execução de testes automatizados e verificações manuais em uma instalação local autorizada, usando contas existentes e uma conta exclusiva de auditoria.

As verificações manuais foram limitadas a requisições controladas, sem testes de carga, exploração de serviços externos ou tentativa de obtenção de credenciais reais. Os resultados abaixo descrevem os cenários efetivamente observados; não constituem certificação de segurança nem avaliação de toda a infraestrutura.

## Revisão das 14 categorias

| Nº | Categoria | Resultado da revisão |
| --- | --- | --- |
| 1 | Rotas administrativas | Autorização no servidor; acesso anônimo e perfis não administrativos bloqueados nos cenários testados. |
| 2 | Acesso indevido a objetos (IDOR/BOLA) | Consultas limitadas ao escopo do perfil; três chamados alheios inacessíveis à conta de funcionário utilizada no teste. |
| 3 | Exposição de segredos | Formulários com POST explícito; hashes de senhas e tokens persistidos em vez dos valores originais. |
| 4 | Preços e descontos | Não aplicável: não há transações comerciais. |
| 5 | Quantidades em pedidos | Não aplicável: não há carrinho ou pedidos comerciais. |
| 6 | Confirmação de pagamentos | Não aplicável: não há integração de pagamentos. |
| 7 | Abuso de cupons | Não aplicável: não há cupons. |
| 8 | Assinaturas premium | Não aplicável: não há assinaturas comerciais. |
| 9 | Elevação de privilégios | Administração de perfis restrita; tentativa manual de autoelevação rejeitada. |
| 10 | Tentativas de autenticação e expiração | Limites por IP e conta, expiração e revogação de sessões. O login utiliza senha, não códigos temporários. |
| 11 | Injeção de instruções em IA | Não aplicável: não há integração com IA. |
| 12 | XSS | Renderização com textContent e política CSP; entradas HTML e JavaScript de teste exibidas como texto. |
| 13 | Segredos no Git | Gitleaks verificou as referências disponíveis. Seis ocorrências históricas foram confirmadas como credenciais sintéticas de testes e registradas por fingerprint específico. |
| 14 | Banco exposto, consultas e uploads | SQLite fora dos recursos estáticos, SQLAlchemy com parâmetros, sem upload de arquivos. Permissões locais dependem do ambiente. |

## Evidências dos testes manuais

| Nº | Cenário | Resultado observado |
| --- | --- | --- |
| 1 | Consulta sem autenticação | Oito rotas privadas retornaram HTTP 401; arquivo de banco, .env, Swagger e OpenAPI retornaram HTTP 404. |
| 2 | Perfil técnico | Rotas administrativas retornaram 403; recursos autorizados retornaram 200. |
| 3 | Perfil funcionário | Rotas administrativas retornaram 403; perfil próprio, listagem, painel e notificações retornaram 200. |
| 4 | Isolamento de objetos | Chamados de terceiros consultados pela conta de funcionário retornaram 404. |
| 5 | Autoelevação de perfil | Alteração para administrador rejeitada com 403; perfil permaneceu funcionário. |
| 6 | SQL Injection | Uma entrada de teste na busca retornou 200 e lista vazia, sem exposição observada de dados. |
| 7 | Corpo HTTP acima do limite | Uma requisição superior a 64 KiB retornou 413. |
| 8 | XSS armazenado | Trechos HTML/JavaScript inseridos na descrição de um chamado foram exibidos literalmente, sem execução observada. |
| 9 | Limitação de autenticação | Dez tentativas inválidas retornaram 401; a décima primeira retornou 429. |
| 10 | Revogação de sessão | Após desativação da conta de auditoria, a sessão anteriormente autenticada retornou 401. |

**Resultado:** dez cenários concluídos com o comportamento esperado. O teste manual de autenticação não isolou os limites por IP e por conta; a persistência do limite por conta é coberta separadamente por teste automatizado. O teste de XSS avaliou a descrição do chamado, não todos os possíveis campos e contextos de renderização. O teste de SQL Injection avaliou uma entrada da busca; a revisão do código complementou a verificação.

A conta de auditoria foi desativada ao final do procedimento. Não são publicados senhas, tokens, dados pessoais, endereços de rede privada ou registros brutos da instalação utilizada.

## Contramedidas e referências de implementação

| Controle | Implementação |
| --- | --- |
| Autenticação e sessão | [backend/security.py](../backend/security.py): PBKDF2-HMAC-SHA256, salt individual, comparação de hash, sessão opaca e expiração, verificação de conta ativa. |
| Autorização | [backend/routes.py](../backend/routes.py): escopo de chamados, permissões administrativas, regras de transição de status. |
| Escritas concorrentes | [backend/security.py](../backend/security.py): revalidação da sessão e perfil sob trava de escrita; transações e validações de estado na API. |
| Limites e cabeçalhos HTTP | [backend/main.py](../backend/main.py): corpo de até 64 KiB, limite de tráfego, CSP, proteção de enquadramento e cache de respostas privadas. |
| Validação de entrada | [backend/schemas.py](../backend/schemas.py): tipos, limites de campos e rejeição de propriedades extras. |
| Renderização segura | [frontend/assets/app.js](../frontend/assets/app.js): inserção de texto via DOM, sem interpretação como HTML. |
| Persistência | [backend/db.py](../backend/db.py): SQLite, chaves estrangeiras, tabelas de sessões, auditoria e limitação por conta. |
| Gestão de segredos | [.gitignore](../.gitignore), [.gitleaksignore](../.gitleaksignore) e pipeline de CI; exceções limitadas aos registros históricos sintéticos verificados. |
| Regressão | [tests/test_helpdesk.py](../tests/test_helpdesk.py): autenticação, isolamento, permissões, sessões, CSRF, limites, paginação e encerramento. |

## Evidências de integração contínua

- [Versão 0.3.0 — revisão de segurança (PR #1)](https://github.com/Cuca-Lereio/Helpdesk-system/pull/1).
- [Execução aprovada na main — 0.3.0](https://github.com/Cuca-Lereio/Helpdesk-system/actions/runs/47266174298).
- [Versão 0.3.1 — encerramento administrativo (PR #2)](https://github.com/Cuca-Lereio/Helpdesk-system/pull/2).
- [Execução aprovada na main — 0.3.1](https://github.com/Cuca-Lereio/Helpdesk-system/actions/runs/47269954822).

As execuções citadas incluíram pytest em Python 3.11 e 3.14, verificação de sintaxe JavaScript, Gitleaks e pip-audit. Resultados de scanners são limitados às regras, referências e dependências resolvidas no momento de cada execução.

## Verificações operacionais

A revisão não avaliou de forma independente as permissões do sistema de arquivos, firewall, regras de acesso remoto, disponibilidade sob carga, recuperação de backups ou versões instaladas em cada estação. A adoção em outro ambiente deve incluir essas verificações e uma avaliação de riscos proporcional aos dados tratados. Consulte o [guia operacional](operations.md).
