# Guia operacional

## Inicialização e atualização

O escopo da versão 1.0.0 é uma instância local com um processo Uvicorn e SQLite. Mantenha a pasta de dados fora da área de arquivos estáticos. Para acesso remoto, prefira rede privada autorizada com HTTPS e regras de acesso restritivas.

Antes de atualizar uma instalação com dados existentes:

1. Encerre o servidor e confirme que não há outro processo escrevendo no banco.
2. Crie uma cópia de segurança do banco em um diretório privado, fora do repositório.
3. Atualize o código com `git pull --ff-only origin main` (se o histórico local já estiver sincronizado).
4. Verifique as dependências, inicie o serviço e valide autenticação, consulta de chamados e permissões.

Não execute inicialização de um novo banco por cima de um banco existente. O comando de bootstrap é destinado à criação do primeiro administrador.

## Backup e recuperação

Com todos os processos que utilizam o SQLite encerrados, copie o arquivo de banco para um local com acesso restrito. Se existirem arquivos auxiliares associados ao banco (como WAL ou journal), não descarte esses arquivos: preserve o conjunto consistente ou utilize a API de backup do SQLite. Uma cópia online deve utilizar o mecanismo de backup do SQLite, em vez de copiar um banco em uso.

Registre a data de cada backup, proteja-o como dado sensível e valide a recuperação em um diretório de teste separado. Não publique o banco, seus arquivos auxiliares ou backups no Git.

## Verificações antes de disponibilizar o serviço

- Confirmar a autorização dos dispositivos e usuários na rede privada, bem como a ausência de exposição pública não planejada.
- Conferir firewall, endereço de escuta do Uvicorn e HTTPS do acesso remoto.
- Restringir permissões de leitura e escrita da pasta de dados aos operadores e ao processo necessário.
- Manter o Swagger e OpenAPI desativados fora do ambiente de desenvolvimento.
- Verificar versões efetivamente instaladas e executar auditoria de dependências. Os arquivos requirements usam intervalos de versões; uma implantação reproduzível deve fixar e validar as versões resolvidas para seu ambiente.
- Configurar rotina de backup e testar a recuperação.
- Revisar o compartilhamento de IP pelo proxy: os limites em memória são por processo e podem ser compartilhados por clientes atrás do mesmo endereço.
- Validar requisitos de capacidade, privacidade e retenção dos dados antes de ampliar o escopo da implantação.

## Contas e registros

Cadastre contas individuais com senhas exclusivas. Utilize o menor perfil de acesso necessário. Desative contas que perderam autorização: a operação revoga sessões, preserva o histórico e devolve chamados não encerrados à fila quando necessário.

A auditoria administrativa registra alterações de contas e pode ser consultada por administradores na API. O histórico de chamados preserva ações e justificativas de encerramento. Esses registros não substituem monitoramento de infraestrutura ou um sistema externo de logs imutáveis.

## Manutenção de segurança

Execute os testes em banco separado, com dados sintéticos. Revise os resultados de Gitleaks e pip-audit no GitHub Actions. Se uma credencial real for identificada no histórico, revogue-a ou rotacione-a antes de tratar sua remoção. Não inclua valores sensíveis em relatórios públicos.
