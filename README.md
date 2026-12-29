# Albion Market Analyzer • Auto 15
Projeto para Windows 10 e 11 x64. A primeira execução do fluxo gera a Auto 15. As seguintes geram Auto 16, 17 e assim por diante. Uma execução com falha também consome um número.

## Primeira publicação com GitHub Desktop

1. Extraia o ZIP. Confira se a pasta contém main.py e .github/workflows/publicar.yml.
2. Entre no [GitHub Desktop](https://desktop.github.com/). Em **File → New repository**, escolha o nome AlbionMarketAnalyzer e crie o repositório local em uma pasta vazia. Confira se a branch se chama **main**. Se necessário, use **Branch → Rename**.
3. Em **Repository → Show in Explorer**, cole o conteúdo extraído na raiz. Inclua .github e .gitignore. O arquivo main.py deve aparecer junto de .github. Não envie o ZIP nem a pasta de dados do aplicativo.
4. Em **Changes**, confira se aparece .github/workflows/publicar.yml, escreva “Primeira versão” em **Summary** e clique em **Commit to main**.
5. Clique em **Publish repository**. Desmarque **Keep this code private** somente se concordar em tornar o código público. O atualizador usa acesso público sem senha. Se quiser manter o código privado, pare antes de publicar e use um projeto com canal de distribuição separado.
6. Abra o repositório no site do GitHub. Em **Actions → Publicar AMA para Windows**, acompanhe a execução. Se ela não iniciou, confira se Actions está habilitado e use **Run workflow** na main. O fluxo usa o token temporário do GitHub, sem exigir token pessoal no programa.
7. Quando a execução terminar em verde, abra **Releases → Latest → Assets**. Envie aos amigos o endereço do repositório seguido de `/releases/latest`. Baixe o arquivo que termina em **Setup_x64.exe**. Os ZIPs “Source code” são para desenvolvimento.

## No PC dos amigos

Feche o AMA antigo, instale o Setup e abra pelo atalho instalado. Faça isso uma vez se a versão anterior não estiver conectada ao mesmo canal. Uma Auto 14 já configurada para esse repositório pode usar a atualização manual. Não é preciso instalar Python. O Npcap continua necessário para a captura local.

Em **Atualizações**, confira o nome do repositório e a opção de instalação ao fechar. O AMA consulta o GitHub ao abrir e a cada 30 minutos. Depois de baixar e conferir o SHA-256, ele aguarda o fechamento normal com as consultas e edições concluídas. Aguarde o instalador terminar antes de abrir novamente. O botão **Instalar agora** pede confirmação e reabre o AMA. O modo portátil fica manual.

Se fechar durante o download ou com uma consulta ativa, abra novamente e aguarde. Sem internet, a versão atual continua disponível. Antes de instalar pelo atualizador, o AMA salva uma cópia do banco, histórico e configurações existentes em `%LOCALAPPDATA%\AlbionMarketAnalyzer\backups`. Se o backup falhar, a instalação é bloqueada. Verifique a aba Atualizações. Os backups podem ocupar espaço.

## Enviar modificações

Edite main.py ou os demais arquivos, salve, faça **Commit to main** e **Push origin**. Alterações feitas pelo site também precisam chegar à main. O GitHub compila, instala em uma máquina temporária, testa bibliotecas e canal e publica o instalador. Commits rápidos podem ser agrupados na versão mais recente. Mantenha o nome do fluxo, o caminho do arquivo e o endereço do repositório para preservar a sequência e o canal.

Para testar, instale a primeira versão, altere uma linha deste README e envie a mudança. Aguarde o novo Release, abra o AMA instalado, confira o download, feche e abra de novo após a instalação. Veja o número em Atualizações.

Se uma publicação falhar, confira o primeiro passo vermelho em Actions. Se aparecer erro 403 na publicação, confira as permissões de escrita em Contents para Actions e as restrições da organização. Corrija e mande um novo commit. Para reverter um erro já publicado, reverta o commit e publique uma versão de número maior. O cliente bloqueia versões anteriores.

Proteja a conta com autenticação em dois fatores e limite quem pode enviar alterações à main. Quem controla as publicações pode distribuir executáveis. O SHA-256 verifica o arquivo recebido. O instalador não inclui assinatura digital de editor e o Windows pode exibir um aviso.
