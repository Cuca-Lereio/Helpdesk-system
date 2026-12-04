# Arquitetura

O HelpDesk utiliza uma aplicação FastAPI para servir a interface e a API no mesmo endereço. A persistência é feita em SQLite por meio do SQLAlchemy.

```mermaid
flowchart LR
    A[Navegador] --> B[FastAPI / API REST]
    B --> C[Autenticação e regras de acesso]
    C --> D[SQLAlchemy]
    D --> E[(SQLite)]
```

## Perfis de acesso

| Operação | Funcionário | Técnico | Administrador |
| --- | --- | --- | --- |
| Abrir chamado | Sim | Sim | Sim |
| Consultar | Próprios | Próprios, abertos sem responsável e atribuídos a si | Todos |
| Assumir | Não | Sim | Atribui a um técnico |
| Trocar ou remover responsável | Não | Não | Sim, exceto chamados encerrados |
| Alterar status | Não | Chamados atribuídos a si | Sim |
| Encerrar | Não | Resolvidos atribuídos a si | Qualquer não encerrado; justificativa obrigatória se não resolvido |
| Comentar | Próprios | Próprios ou atribuídos a si | Todos |
| Cadastrar, editar, desativar e reativar usuários | Não | Não | Sim |

Os comentários são visíveis aos usuários autorizados a consultar o chamado. Não há comentários internos nesta versão.

## Fluxo de atendimento

```mermaid
stateDiagram-v2
    [*] --> Aberto
    Aberto --> EmAtendimento: atribuição
    EmAtendimento --> Resolvido
    Resolvido --> EmAtendimento: reabertura
    EmAtendimento --> Aberto: remoção do responsável
    Resolvido --> Aberto: remoção do responsável
    Resolvido --> Encerrado
    Aberto --> Encerrado: administrador com justificativa
    EmAtendimento --> Encerrado: administrador com justificativa
    Encerrado --> [*]
```

Ao remover o responsável, o chamado retorna à fila de abertos. A transferência mantém o status atual e registra a mudança no histórico. Chamados encerrados não podem ser reatribuídos. O administrador pode encerrar diretamente um chamado aberto ou em atendimento mediante justificativa obrigatória, registrada no histórico junto com o autor da ação. O técnico responsável só encerra chamados resolvidos. Chamados encerrados sem responsável não entram na fila de técnicos, mantendo acesso ao solicitante e administradores. O encerramento é confirmado tanto na listagem quanto nos detalhes.

## Segurança

Senhas usam PBKDF2-HMAC-SHA256 com salt individual. As sessões expiram em oito horas; apenas o hash do token é persistido. A interface usa um cookie HttpOnly com SameSite=Strict e Secure em HTTPS, sem armazenamento de tokens no localStorage. Requisições de alteração autenticadas por cookie exigem um cabeçalho próprio da aplicação. O acesso por token Bearer continua disponível para clientes da API. Atualizar a página restaura uma sessão válida. Alterar o login, a senha ou o perfil de uma conta revoga suas sessões. Administradores não podem alterar o próprio perfil; técnicos com chamados não encerrados devem transferir ou remover a atribuição antes de mudar de perfil. As permissões são verificadas pelo servidor, não apenas pela interface.

O banco de dados fica fora da pasta pública. O CSV trata valores que poderiam ser interpretados como fórmulas. O login possui limitação de dez tentativas por minuto por IP em memória e dez tentativas por conta em cinco minutos, persistidas no SQLite. A API limita o tráfego a 600 requisições por minuto por IP e o corpo de requisições de escrita a 64 KiB. As operações de escrita revalidam a sessão e a autorização sob a trava de escrita do SQLite. O registro administrativo é acessível apenas a administradores. A documentação interativa da API é desativada por padrão.

Antes de exposição pública, configurar HTTPS, proxy e limites de tráfego, recuperação de senhas, backups, migrações de esquema e revisão de segurança. A versão 1.0.0 tem escopo de execução local e em rede privada, com um processo de aplicação. Consulte a [revisão de segurança](security-audit.md) e o [guia operacional](operations.md).

## Gestão de contas e notificações

Desativar uma conta revoga as sessões e impede novos logins. Os chamados não encerrados atribuídos a ela voltam à fila de abertos; registros anteriores são preservados. O administrador não pode desativar a própria conta. A reativação não restaura sessões antigas.

O sino consulta comentários de outros usuários nos chamados relevantes para a conta atual, com atualização periódica e registro de leitura individual no banco. O painel lista as 50 respostas mais recentes e contabiliza as não lidas. As tabelas adicionais são criadas na inicialização, sem substituir os registros existentes.

## Apresentação do histórico

O histórico apresenta cartões em linha do tempo com o nome do autor, seu perfil atual, o tipo de evento e a data. O perfil é consultado na tabela de usuários; não representa uma fotografia histórica da função no momento da ação. O conteúdo dos registros é inserido como texto no DOM. As ações de atendimento e o campo de resposta permanecem no rodapé, independentes da rolagem do histórico.
