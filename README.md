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

## Mapas de Avalon

O botão **Mapas • Avalon** abre uma janela independente do mercado. O catálogo
offline inclui 400 nomes, tiers de mapas, pontos grandes/pequenos por recurso,
baús e entradas de masmorras. Filtre por esses campos ou pesquise parte do nome.
O tier do mapa não equivale ao tier de cada ponto de coleta. Os dados são
estáticos, sem temporizadores, conexões atuais ou posição de jogadores.

Ao selecionar um mapa, a imagem de referência é consultada sob demanda em
[Avalon Atlas](https://github.com/Pililink/Avalon-Atlas) (commit
`b99f7abf064935a966813b394aad5456f653c165`); apenas metadados são empacotados.
Quantidades de pontos por tamanho, baús e entradas foram conferidas com
[All Things Albion](https://allthingsalbion.com/en/zones/roads) (dados
1.32.050, consultados em 29/12/2026). Crédito e licença MIT de Avalon Atlas em
`AVALON_ATLAS_LICENSE.txt`. As imagens de referência continuam na fonte; a
disponibilidade depende dela. Sem internet, fotos próprias e dados do catálogo
continuam acessíveis.

No Windows, os atalhos ficam ativos ao abrir a janela Avalon; use-os somente se permitido
pelas regras do jogo:

- **N:** captura automaticamente o mapa grande aberto e seu nome. Quando
  a leitura não é confiável, o recorte fica disponível para revisão. Não há envio
  de teclas ao jogo.
- **Ctrl+Shift+M:** mantenha o cursor sobre o nome visível do portal, no mapa ou
  minimapa, e acione o atalho para OCR local. Somente uma correspondência exata
  e única seleciona um mapa; em caso de dúvida, use a busca manual.
- Também é possível importar ou colar prints e pesquisar manualmente.
- **Salvar captura:** confirme o nome, inclusive para mapas desconhecidos.
  O PNG mantém a resolução original. O acervo é local em `avalon/` dentro da
  pasta de dados do AMA; o instalador não substitui esses arquivos. Faça cópias
  dessa pasta para transportar ou manter backup dos prints.

A janela é externa ao jogo; use um segundo monitor, modo janela sem bordas ou
modo janela lado a lado. A prévia flutuante opcional não ativa a janela. Os atalhos são desligados ao fechar a janela e
nunca leem memória do jogo, enviam comandos, mapeiam ligações entre portais ou
registram automaticamente caminhos. O OCR usa os idiomas instalados do
Windows; na ausência de OCR, digite o nome.
Confira os [termos do Albion Online](https://albiononline.com/terms_and_conditions)
e a orientação sobre ferramentas de mapeamento antes de usar atalhos durante
o jogo. O AMA não garante que ferramentas de terceiros sejam aprovadas.

### Captura automática, consulta por mouse e biblioteca offline

- Na janela **Mapas • Avalon**, o botão **Só baús azuis** filtra os mapas
  conhecidos com baús azuis. Clique no cabeçalho Azuis para ordenar.
- A opção **Consultar portal ao parar/clicar** consulta somente o texto visível
  perto do cursor quando o Albion está em primeiro plano. Aguardamos cerca
  de 350 ms de repouso do mouse (até três tentativas espaçadas, apenas se o nome não for reconhecido) e usamos OCR local com correspondência exata.
  O recorte mais amplo e uma variante de contraste podem corrigir erros do OCR. Um nome parecido com outro do catálogo não é tratado como ausente; nunca selecionamos uma aproximação. Só exibimos “Mapa não registrado” após três tentativas no mesmo portal, com pelo menos duas leituras consecutivas concordantes. O mapa anterior permanece aberto se o nome não for identificado. O resultado
  aparece na janela externa já aberta. **Prévia flutuante** mostra uma janela não ativável enquanto o cursor permanece no portal, quando o modo de vídeo permitir. Prints locais e referências offline têm prioridade; a prévia avisa sobre carregamento, ausência de mapa registrado ou falha da biblioteca. Resultados atrasados de um portal anterior são descartados. O AMA não envia teclas, move o mouse ou registra
  ligações entre regiões.
- **Baixar biblioteca (400)** consulta as imagens públicas do Avalon Atlas na
  versão fixa indicada acima e armazena os originais WebP no cache privado
  `avalon/referencias/`. Os metadados já vêm no instalador. O download é
  opcional, sequencial, retomável e pode ser pausado. Se a fonte bloquear ou
  faltar conexão, tente mais tarde. Uma imagem capturada pelo usuário sempre
  tem preferência sobre a de referência.
- Ao abrir **Mapas • Avalon** no Windows, os atalhos, consulta por portal e
  **Salvar N automaticamente** estão ativos por padrão. Pressione N para abrir
  o mapa grande. O AMA detecta a moldura, lê o nome na faixa abaixo do
  minimapa (e corrobora com o cabeçalho quando necessário) e guarda somente
  o recorte do mapa na resolução original. Pressionar N para fechar o mapa
  não salva a tela normal. A calibração manual é opcional para HUDs diferentes.
  O primeiro print válido é preservado, inclusive data e contagem. Duas leituras do mapa aberto devem concordar antes da captura; pressionar N de novo invalida uma captura anterior pendente. Somente a revisão manual permite substituir um print existente com confirmação.
- Nomes novos concordantes nas duas regiões entram no acervo; quando a leitura
  é incerta ou falha, o recorte fica salvo localmente em **Revisar prints**, sem duplicar capturas equivalentes
  para evitar associar uma imagem ao mapa errado. A prévia centraliza as
  imagens no fundo do programa, corta faixas cinzas e deixa transparente o exterior
  da moldura identificada, sem alterar arquivos originais. A prévia flutuante
  e a prévia do catálogo usam a mesma moldura losangular original em dourado
  âmbar, com pontos cardeais e uma faixa compacta embaixo (nome, tier e ícones
  de baús azuis, verdes e dourados do catálogo, mais ícones dos recursos
  com **P** para spots pequenos e **G** para grandes; multiplicadores
  aparecem quando há mais de um com o mesmo recurso/tamanho). O exterior é transparente:
  mostra o jogo no Windows ao passar o mouse, ou o fundo do programa no
  catálogo. Grupos de quatro verdes aparecem separadamente (ex.: 2 + 1×4);
  — significa dado desconhecido. Se a imagem não for losangular, ela é
  enquadrada por inteiro dentro da moldura, sem pontos cardeais presumidos.
  A opção Ver original abre uma janela separada ajustada à tela, com resolução
  1:1 opcional; o catálogo permanece com moldura e imagem centralizada.
  Referências da biblioteca com recorte significativo ou sem contorno confiável
  são ignoradas (sem excluir metadados nem arquivos) e exibem **Sem mapa de
  referência**. Prints locais têm prioridade e não são rejeitados por esse
  filtro. A detecção considera a moldura e o canal de transparência de imagens
  estreitas, mantendo apenas terreno visível.
  A miniatura é gerada fora do thread da interface, com um único worker,
  prioridade para o portal sob o mouse e cache limitado. Em Revisar prints, selecione um para
  conferir, atribuir nome e salvar; Ctrl/Shift permitem selecionar vários e excluir
  somente os pendentes, com confirmação.
- O painel de detalhes do catálogo usa a mesma identidade visual do mapa:
  título com tier, informações de captura, grupos com ícones próprios para
  recursos grandes/pequenos, baús e masmorras, e barra de ações adaptável à
  largura da janela. Os números representam o catálogo estático; zero é
  diferente de dado desconhecido (—). As notas completas continuam em
  Notas e tiers; a linha do painel é um resumo para preservar espaço do mapa.
- As opções de captura de tela são desligadas ao fechar a janela Avalon.
  Ao reabrir o catálogo, as opções anteriores são restauradas. Consulte o suporte do jogo sobre a permissão para reconhecimento automático
  de tela antes de ativá-las. Nenhuma consulta comprova que um baú esteja
  disponível naquele momento. O catálogo é de características estáticas.



## Fama • sessões

Abra **Fama • sessões** na barra lateral. No modo API, escolha o nome exato do personagem; na leitura de tela ele é opcional. Escolha o servidor (por padrão o do mercado), a categoria principal e um rótulo livre
para a atividade (Avalon, masmorra, mundo aberto, etc.).

- **API pública:** ao iniciar, o AMA consulta o perfil público Gameinfo do
  Albion e guarda a linha de base. A cada dois minutos consulta novamente em
  segundo plano. A diferença dos contadores mostra a fama observada em PvE,
  Avalon (subconjunto de PvE), coleta, craft/refino, pesca, plantação/criação e
  abates PvP, quando cada contador está disponível. Fama/hora refere-se à
  categoria escolhida e ao tempo de sessão. Nenhum subtotal é somado ao total.
- O Gameinfo é a interface usada pelo site do jogo, sem garantia de atualização
  imediata, estabilidade ou cobertura. Pode retornar dados antigos, inclusive
  ganhos anteriores ao início da sessão, ou não refletir ganhos recentes.
  Confira a atualização informada pelo perfil, aguarde e consulte antes de
  encerrar. Campos ausentes e contadores que diminuem nunca geram ganhos.
  Sessões API não são uma medição em tempo real nem de créditos de combate.
- **Tela (ao vivo, Windows; experimental):** modo padrão. Captura visual do Albion em primeiro plano, com dois trabalhadores e fila limitada. O ícone vermelho orienta a leitura do recorte numérico; o OCR do Windows é local, com Tesseract como alternativa quando instalado. **Testar leitura (15 s)** mostra os valores identificados e contadores de diagnóstico, sem registrar no histórico. Não soma
  valores de bônus em parênteses nem números sem vínculo. Selecione a atividade
  atual (Combate/up ou Coleta) para avisos com ícone sem categoria; o ícone
  sozinho não distingue a atividade. Pode perder avisos rápidos ou com OCR
  ilegível. O primeiro quadro é referência contra repetição. Não é uma medição
  garantida do jogo; não usa dados da memória nem emite comandos.
- **Leituras da tela:** o valor só é lançado quando dois tratamentos de contraste concordam. Uma leitura divergente fica sem lançamento; pode ser tentada novamente nos quadros seguintes. A aba guarda os 200 últimos lançamentos confirmados, com o texto do OCR e opção de retirar um lançamento errado da sessão ativa. Os totais antigos não são alterados automaticamente. A leitura visual continua aproximada; a API fornece os contadores do perfil quando atualizados.
- **Manual:** permite somar fama por categoria na mesma sessão. Combate e Coleta
  têm cartões próprios de ganho e taxa/hora (tempo total da sessão). Lançamentos
  manuais também podem complementar a leitura visual. API e captura visual
  não são somadas entre si.
- O histórico local é salvo a cada lançamento/consulta em `fama_v1.sqlite3`
  (na pasta de dados do AMA). O atualizador inclui esse banco no backup. Fechar
  a janela de fama não encerra a sessão; fechar o AMA encerra com a última
  leitura salva. Em encerramento inesperado, a linha fica como "Não encerrada",
  com a duração até a última leitura. Não há leitura de memória, captura
  adicional de pacotes, nem comandos enviados ao jogo para este módulo.

## Navegação e desempenho

**Mapas • Avalon** e **Fama • sessões** ficam antes da árvore de categorias;
também podem ser abertos no menu **Ferramentas**. Os botões laterais são mais
compactos para caber em janelas menores. Nenhum mapa ou histórico foi removido.

O mercado continua com 100 resultados por página, filtros e edição de
quantidade, mas só desenha as linhas e colunas visíveis (com pequena margem).
O recálculo local agrupa mudanças em intervalos mínimos de 12 segundos; a
captura e o armazenamento das ofertas continuam ativos. Desmarque **Recalcular
ao vivo** junto aos controles de captura se preferir reduzir o uso de CPU
durante o jogo. O mercado poderá ser atualizado manualmente e, ao remarcar,
os dados capturados ainda pendentes serão considerados.

Consultas periódicas do último baú e dos registros locais são realizadas em
segundo plano; quando a captura está ocupada, o painel adia a leitura de
estado em vez de travar a interface esperando um bloqueio. A inicialização
do esquema SQLite é reutilizada por arquivo, sem apagar ou migrar dados
desnecessariamente. A pesquisa Avalon também agrupa digitações e usa a lista
de arquivos da biblioteca local.

## Atualização e navegação responsivas

A atualização completa continua consultando as mesmas fontes e todas as
qualidades, com as mesmas regras de lucro, risco, foco, liquidez e profundidade.
A lista anterior permanece disponível durante a consulta. Depois de reunir as
fontes, o AMA calcula uma prévia única, em vez de repetir toda a análise AODP;
apenas as linhas selecionadas para validação são copiadas e alteradas. Os
filtros extensos e as listas de valores das colunas são preparados em segundo
plano, com a solicitação mais recente tendo prioridade. As listas grandes de
valores têm páginas de 500 opções, mas a seleção e a busca abrangem todos os
valores. A consulta de detalhes e o histórico de transações não esperam as
escritas do SQLite na interface.

A captura mantém as interfaces Npcap abertas durante a sessão, sem recriá-las
a cada segundo. Leituras SQLite usam WAL sem o bloqueio global de escrita;
arquivamento em lotes curtos preserva todas as observações. O recálculo local
considera somente produtos afetados e toda sua cadeia de insumos. Quando o AMA
está minimizado ou em outra aba, o recálculo de mercado aguarda o retorno ao
Mercado/Detalhes; preços, baús e compras continuam sendo capturados.

Em **Diagnóstico > Verificar novamente**, consulte o maior atraso observado
na interface, o atraso durante a última atualização e a quantidade de
operações em memória. São medidas locais, não dados enviados pela rede.


## Histórico de compras e vendas
A página **Histórico** lista somente compras registradas (captura e manuais).
As vendas e os anúncios ficam em **Vendas**, sem apagar registros antigos.
Selecione linhas com Ctrl/Shift ou Ctrl+A para obter a quantidade e o total
gasto incluindo taxas, juros e extras. Valores sem preço são explicitamente
parciais. Ao atualizar, compras antigas no registro de captura que não estavam
espelhadas no histórico são restauradas sem sobrescrever correções manuais.
Compras confirmadas por ID exato de oferta local são gravadas mesmo sem os
detalhes de uma operação abertos; se o ID não for reconhecido, somente a
associação contextual anterior de item único pode ser usada (sem inventar preço).
A captura depende da cidade confirmada, da identificação da oferta e da resposta
de sucesso; mensagens não decodificadas não geram compras presumidas.


### Estabilidade (regressão desde Auto 18)

- A última análise salva continua compatível com a base antiga: leitura incremental e cancelável, evitando descompactar todo o JSON gigante na memória.
- A lista de mercado anterior permanece enquanto uma atualização consulta, calcula, valida e salva os resultados; a lista final é publicada uma única vez.
- **Recalcular ao vivo (opcional)** vem desligado nesta revisão. Preços, compras e baús continuam sendo capturados e armazenados normalmente; Atualizar preços usa esses dados. Quando ativado, o recálculo fica limitado para não disputar processamento com a atualização e os filtros.
- Captura com o ciclo limitado da Auto 18, comandos de captura e consultas ao histórico sem bloquear o Tk. As comparações de baú são renderizadas somente quando a aba está aberta.
- Falhas na fila principal não interrompem os próximos eventos. Consulte Diagnóstico para verificar atrasos e erros de interface. Nenhuma tabela de compras, vendas, preços, mapas ou fama é removida.

### Captura de cidade, baú e compras

- A captura mantém os sockets UDP 5056 abertos durante as consultas, com reconexão automática e tolerância a adaptadores indisponíveis. A gravação de observações de preços tem fila limitada independente, para não bloquear a recepção de eventos. O diagnóstico mostra interfaces ativas, falhas, fila e descartes.
- A cidade ainda exige identificação exata pelo jogo ou confirmação manual. Compras e baús sem cidade confirmada não são atribuídos a uma cidade presumida. Se não houver reconhecimento, atravesse uma região e reabra o baú; consulte Diagnóstico para comparar os contadores.

### Encerramento automático para atualização

O Setup verifica os processos do executável no caminho exato da instalação. Solicita o fechamento normal, aguarda até 15 segundos e encerra apenas as instâncias confirmadas que ficaram presas. Antes de substituir os arquivos, verifica se o EXE está liberado (inclusive se o cliente anterior for antigo). O atualizador aguarda também a fila de gravação da captura antes do backup e evita iniciar outro Setup durante uma instalação. Outros programas e cópias portáteis em caminhos distintos não são encerrados; bloqueios externos e falta de permissão continuam impedindo a substituição insegura.
