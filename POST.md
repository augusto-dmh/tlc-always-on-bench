# Agentes Always-on (Back to 2024) Benchmark: deixaram programar menos chato, e isso não é o mesmo que deixar mais eficiente

Nos últimos quatro meses quase todo laboratório grande lançou o seu agente always-on: a xAI abriu o Grok Bot em agosto, a OpenAI lançou o dots no fim de setembro e a Anthropic anunciou o Claude Duet em outubro. Do lado open source, o OpenClaw (que começou como Clawdbot no fim de 2025 e foi de onde essa ideia explodiu) ganhou a companhia do Hermes, do OpenBot (que se apresenta literalmente como alternativa open source ao Grok Bot), do Rerun e, mais recentemente, dos bots do Orca, que levou a ideia pra dentro de um app feito pra orquestrar vários agentes de código.

O Waldemar já abriu as duas pontas disso aqui na comunidade, primeiro na [aula sobre agentes pessoais vs agentes teammates](https://www.techleads.club/c/aulas-semanais/aula-agentes-pessoas-vs-agentes-teammates-quando-usar-cada-um) (com o Willy, o bot de time rodando Hermes numa VPS e conversando pelo Slack e pelo Linear) e depois na [aula sobre a arquitetura dos always-on](https://www.techleads.club/c/aulas-semanais/aula-como-agentes-always-on-funcionam-grokbot-dots-duet) (roteador, fila com prioridade pro usuário, durable workflow, VM com snapshot, compactação enquanto o cache ainda está quente). Esse post não repete nenhuma das duas. Ele parte de uma desconfiança que eu fui tendo enquanto via isso acontecer, e que ficou mais concreta quando eu mesmo comecei a construir bots.

A desconfiança é que a gente já passou por "um agente por papel" uma vez, com arquivo Markdown de persona e handoff entre sessões, e saiu dele por bons motivos. Parte do que volta agora com nome de bot é esse mesmo desenho, com uma diferença real na infraestrutura e outra na experiência, e acho que essa segunda pesa mais na popularidade do que a gente admite: programar com um time de bots é mais divertido do que programar olhando um terminal.

Pra não ficar só no argumento, eu medi: quatro jeitos de trabalhar (sessão simples, personas, cadeia de skills e bots por papel) construindo mudanças reais em repositórios open source, 37 execuções em três modelos, com tudo público. O que o teste compara é a divisão do trabalho por papel. Ele não mede o que o always-on tem de próprio, que é o gatilho que vem de fora e a memória que dura semanas.

![Os quatro jeitos de trabalhar que o teste comparou](post-images/v2/8-quatro-jeitos.png)

## A gente já teve um time de agentes uma vez

Em 2023 o ChatDev simulava uma empresa de software inteira, com CEO, CTO e programador conversando entre si, e o MetaGPT resumia a mesma ideia em "Code = SOP(Team)", com gerente de produto, arquiteto e engenheiro trabalhando em linha de montagem.

Do lado de quem programava no dia a dia, a versão caseira disso era um arquivo Markdown por papel: "você é um engenheiro de software sênior, logo escreve código manutenível, segue SOLID..." numa sessão, "você é um QA especializado" em outra, "você é um code reviewer sênior" numa terceira, e o handoff entre elas era a gente copiando o resultado de uma conversa pra próxima. O BMAD Method foi quem organizou isso melhor, com Analyst, PM e Architect escrevendo o PRD, o Scrum Master transformando o plano em histórias bem detalhadas e os agentes passando notas entre si pelos arquivos de story.

Funcionava melhor do que nada, mas tinha dois problemas que foram ficando claros com o tempo:

**Persona não deixa o modelo melhor:** um estudo publicado no EMNLP 2024 testou 162 papéis diferentes em system prompts, em quatro famílias de modelos e mais de 2 mil perguntas objetivas, e concluiu que adicionar persona não melhora o desempenho, com o efeito de cada uma sendo em boa parte aleatório (escolher a persona certa pra cada pergunta até ajudaria, mas escolher automaticamente não foi melhor do que sortear). O "você é um engenheiro sênior" sempre foi mais um ritual nosso do que uma instrução útil pro modelo.

**Handoff perde contexto:** o que a sessão de review recebia era o diff e, com sorte, um resumo, sem as decisões que levaram a ele, as alternativas descartadas e as tentativas que falharam no caminho. A Cognition escreveu isso de forma bem direta no "Don't Build Multi-Agents", de 2025: compartilhar contexto, e o rastro completo do agente em vez de mensagens soltas, porque ações carregam decisões implícitas e decisões conflitantes geram resultado ruim. E a conta não sai de graça, já que a Anthropic mediu no sistema de pesquisa multiagente deles que um agente gasta cerca de 4 vezes mais tokens do que um chat, e um sistema multiagente cerca de 15 vezes.

## O que substituiu a persona foi a skill

O que veio depois resolveu os dois problemas ao mesmo tempo, mesmo sem ter sido vendido assim. Uma skill (o formato de Agent Skills que a Anthropic publicou em outubro de 2025, abriu como padrão em dezembro e que hoje roda em mais de 70 plataformas, de Cursor a Copilot) não diz quem o modelo é, diz como uma tarefa é feita, e só entra no contexto quando a tarefa aparece: no início da sessão o agente carrega só o nome e a descrição de cada skill instalada, e o conteúdo inteiro apenas quando ela é relevante.

![Arquivo de persona comparado com skill](post-images/v2/1-persona-vs-skill.png)

Na prática isso inverteu o desenho. Em vez de uma sessão especializada por papel esperando o trabalho chegar até ela, o que fica no centro é o contexto da feature (o plano aprovado, as decisões, as notas de quem construiu), e a especialização é chamada pra cima dele no momento certo: a skill de planejamento quando é hora de planejar, a de review quando já tem diff, a de QA quando tem tela pra testar. Isso pode acontecer numa sessão só ou em várias, e no meu caso são várias, como eu conto mais abaixo. O que muda em relação à persona é que cada etapa começa sabendo por que as decisões anteriores foram tomadas.

O sinal mais claro de que a persona virou procedimento talvez seja o próprio BMAD: na versão atual, cada agente com nome (a analista, o PM, o arquiteto, a dev) tem um ID de skill, e a documentação descreve a skill como algo que carrega uma persona, roda um workflow de vários passos ou executa uma tarefa focada. O time de agentes continua lá, só que entregue como skill.

## Desmontando um bot

Quando eu tiro o nome, a foto e o canal no Slack de um bot always-on, sobram quatro coisas, e vale olhar cada uma separadamente porque o valor delas é bem diferente:

![As quatro coisas que sobram quando se desmonta um bot](post-images/v2/2-desmontando-um-bot.png)

**Gatilho:** o que acorda o agente sem eu estar na frente dele, seja uma rotina agendada, um evento (um e-mail, um alerta, um card novo no Linear) ou a mensagem de alguém. É a parte que a [aula de arquitetura do Waldemar](https://www.techleads.club/c/aulas-semanais/aula-como-agentes-always-on-funcionam-grokbot-dots-duet) cobre bem, com o roteador deduplicando o que chega, a fila dando prioridade pro usuário e o durable workflow (o Grok Bot usa Temporal) permitindo retry só no passo que quebrou.

**Máquina:** um computador próprio, que abre navegador, loga onde não tem API e continua rodando com o meu computador desligado. Nem isso é tão próprio quanto o marketing sugere: a documentação do Grok Bot deixa claro que é uma microVM por usuário, compartilhada por todos os bots dele, e pede pra não tratar bots separados como fronteira de segurança.

**Memória:** o estado que sobrevive entre uma execução e outra. Ela é mais central do que parece, porque um agente always-on, nas palavras do post da Anthropic sobre o tema (de novembro), não está de fato sempre ligado, isso é só a descrição da experiência: na realidade ele passa a maior parte do tempo dormindo e acorda de tempos em tempos pra trabalhar, e é a memória que dá continuidade a execuções que no fundo são desconexas.

**Especialização:** as instruções de como fazer o trabalho. E aqui está o ponto que me fez escrever esse post, porque em todos os produtos que eu li essa camada é skill. O Claude Duet traz pro bot a memória, as skills e os apps conectados da conta do Claude. No artigo de design do Grok Bot, a xAI separa as fronteiras de forma explícita: tools e skills ficam no nível da conta, memória e rotinas pertencem ao bot. E o Willy, o bot de time que o Waldemar mostrou, implementa usando as mesmas skills que o time usa pra planejar e implementar, o que nas palavras dele faz o bot seguir a mesma barra de qualidade do time.

Ou seja, o bot acrescenta quando o trabalho acontece, onde ele acontece e o que fica lembrado entre uma vez e outra. Como o trabalho é feito continua vindo do mesmo lugar de onde vem numa sessão comum.

## Onde o bot por papel volta a ser o Markdown de persona

Isso deixa uma pergunta bem objetiva pra quem está montando bots, que é se a especialização deles está no gatilho e na memória ou só no papel.

**Bot com gatilho e bot só com papel:** Um bot de code review que recebe todo PR aberto no repositório tem gatilho e faz sentido como porteiro, porque olha o que chega, venha de quem vier, sem ninguém precisar lembrar de chamar. Já um fluxo em que eu construo a feature com um agente, passo pro bot de review, que passa pro bot de QA, que devolve pro primeiro, é o handoff de 2024 com mais infraestrutura: cada bot recebe o diff frio, sem as decisões do plano, cada um começa um contexto novo (e paga o cache de novo, que é justamente um dos custos que a aula de arquitetura mostra o Grok Bot se esforçando pra evitar com compactação proativa), e o contexto de review que ele carrega em toda sessão é genérico, enquanto o que importa na review daquela feature é específico. Quando a solução pra isso é manter uma conversa sem fim por bot, aparece o problema oposto, porque o desempenho do modelo cai conforme a entrada cresce (o Chroma mediu isso em 18 modelos e chamou de context rot).

**A régua que eu uso:** O próprio Waldemar fez esse alerta sobre os subagentes do Grok Bot: especializar por responsabilidade (código, navegador, pesquisa, vídeo) e tomar cuidado pra não criar subagente com contexto pequeno demais, porque aí se gasta muito e se fragmenta o contexto. A régua que eu tiro disso pros bots é parecida, e um bot se justifica quando o contexto que ele acumula é diferente e mais duradouro do que o contexto da tarefa. O exemplo do próprio artigo da xAI vai nessa linha (um bot jurídico precisa do histórico de uma disputa em andamento, um financeiro precisa de anos de registros), assim como o bot que o Waldemar usa pra acompanhar todo dia as métricas de uma feature em alfa no PostHog. Review e QA de uma feature não se encaixam nisso, porque o contexto relevante pra eles é a própria feature, e ele está no plano e nas notas de quem construiu ela.

**A exceção:** Tem uma exceção honesta, que é o olhar de fora. Uma verificação feita por quem não participou da construção pega coisas que quem construiu não vê, e eu uso isso: no fim da cadeia, um verificador roda em contexto limpo contra o plano aprovado, e numa rodada de melhorias de performance foi um verificador separado que pegou uma regressão real antes do merge. Só que o que dá valor ali é o contexto limpo e o critério escrito, não uma persona permanente com memória de revisor. É uma sessão nova que o workflow chama no ponto em que precisa dela, com a skill de verificação, e que termina quando entrega o veredito.

## Como eu trabalho hoje

Vale descrever o meu fluxo, porque foi nele que essa desconfiança nasceu e foi nele que eu fui medir.

Toda feature ou correção maior que uma linha começa com um comando só, que lê o card (ou a thread do Slack) e o repositório e me propõe o tamanho da execução. Daí em diante é uma cadeia de skills, sem eu pedir etapa por etapa:

1. Uma entrevista, em que o agente me pergunta tudo que ainda não está decidido e escreve as respostas num arquivo de decisões.
2. Um plano com critérios de aceite em EARS ("quando X, o sistema SHALL Y"), as entidades, a interface e as decisões difíceis de desfazer. É o único ponto em que eu paro pra revisar com calma. Essa etapa é a fase de plano da `tlc-spec-lean`, uma skill aqui da comunidade derivada da `tlc-spec-driven` do Felipe Rodrigues, que troca a lista de tarefas por um plano só, aprovado por uma pessoa.
3. O build, cortado em fatias que cabem numa sessão, com um commit por fatia (a fase de build da mesma `tlc-spec-lean`).
4. Dois leitores ao mesmo tempo, no mesmo commit, cada um numa sessão nova: um confere o código contra o plano (a fase de review da `tlc-spec-lean`) e o outro procura bug e regressão (uma skill de code review separada).
5. Uma única rodada de correção, que recebe as duas listas.
6. QA no navegador feita pelo próprio agente, com screenshot de cada passo.
7. PR aberto e card atualizado.

**Handoff por arquivo:** Cada etapa termina escrevendo um arquivo de handoff, e a sessão seguinte começa dele. Isso parece contradizer o que eu disse sobre handoff, então vale a diferença: o que passa de uma etapa pra outra não é o diff com um resumo, é o plano aprovado, o arquivo de decisões e as notas de quem construiu (o que foi descartado e por quê). É exatamente o que um bot de review por papel não recebe.

**De onde veio esse fluxo:** Esse fluxo também não nasceu assim. No fim de novembro eu li uma semana inteira das minhas sessões, 614 em cinco repositórios, e mudei três coisas por causa dos números:

- **Sessão longa custa caro:** das 117 threads principais, 27 passaram de 400 mil tokens em algum momento e ficaram com 82% do custo delas. Uma execução com handoff a cada etapa custou uns US$ 27 no orquestrador, contra US$ 51 e US$ 72 de execuções parecidas feitas em uma ou duas sessões longas. Daí a regra de encerrar a sessão quando a etapa acaba ou quando ela chega perto de 300 mil tokens, o que vier primeiro.
- **Verificar em loop rende pouco:** os verificadores levantaram 204 achados em 18 execuções, mas numa execução com três rodadas a terceira só achou coisa de severidade baixa, que nem foi corrigida. Caiu pra uma rodada.
- **Um olhar só não basta:** a code review separada, rodada 19 vezes depois da verificação contra o plano, ainda achou 85 problemas (3 de severidade alta e 30 médios). Por isso os dois leitores rodam juntos, cada um com o seu foco, e uma correção só junta as duas listas.

Repara que nenhuma dessas mudanças criou um agente novo com nome. Todas mexeram em quando uma sessão começa, o que ela recebe e quando ela termina.

## Medindo quatro jeitos de trabalhar

Até aqui é argumento, e eu queria número. A pergunta que eu levei pro teste foi direta: dado um pedido real, num repositório real, qual jeito de trabalhar entrega a mudança, e a que custo.

### Como o teste foi montado

Cada execução é um jeito de trabalhar construindo uma mudança de verdade num projeto open source, do pedido ao commit, sem ninguém pra responder pergunta.

**Os quatro jeitos:**

- **Sessão simples:** uma sessão, o pedido e nenhuma skill minha.
- **Cadeia de skills:** as minhas skills de plano, build, verificação contra o plano, code review e uma passada de correção. Cinco sessões, uma por etapa, cada uma começando do arquivo de handoff da anterior.
- **Personas:** um engenheiro constrói, um revisor e um QA recebem o diff colado com o resumo dele, e o engenheiro volta pra corrigir. Quatro sessões, com arquivos de persona no estilo de 2024.
- **Bots por papel:** três bots no OpenBot (engenheiro, revisor e QA, com os mesmos textos de persona), dividindo um computador. O engenheiro recebe o pedido e a instrução de passar o trabalho pros outros dois antes de fechar.

Os quatro recebem o mesmo texto de pedido e partem de uma cópia do repositório no commit anterior à mudança real, com o histórico do git zerado, os endereços do GitHub bloqueados e a busca na web desligada, pra o agente não conseguir ler a solução verdadeira. Cada sessão tem limite de 75 minutos, e o modelo é fixo. Eu conferi no registro de cada agente, e a exceção foram os bots no Claude: nas cinco execuções deles aparecem também chamadas a um segundo modelo da Anthropic (Haiku no Stripe, Sonnet na tarefa do Haiku). Pela minha estimativa, elas somam de 2% a 3% do custo no Stripe e de 9% a 14% na outra.

O custo é a soma dos tokens de cada execução (subagentes incluídos) multiplicada pelo preço de tabela do modelo. Nas execuções com Claude nada foi cobrado, porque rodou na minha assinatura.

O teste principal é uma feature grande, rodada três vezes em cada jeito. Em volta dele tem dois testes menores, que eu conto depois. O material todo está público em https://github.com/augusto-dmh/tlc-always-on-bench: o código que rodou o teste, o prompt exato de cada sessão, o diff que cada agente produziu e as tabelas execução por execução.

### O teste principal: a tarefa de Stripe do Tech Leads Club

**A tarefa:** A tarefa faz parte de um [benchmark que o TLC já mantém pra comparar modelos e frameworks](https://github.com/tech-leads-club/fakeflix/blob/bench-results/.bench/stripe-trial/RESULTS.md): um PRD de 16 mil caracteres pra um trial sem cartão com Stripe, com 18 critérios de aceite, num monorepo NestJS.

**A nota:** A nota tem duas partes. A primeira são os cinco gates do repositório (migrations, build, lint, testes unitários e e2e). A segunda é a lista congelada de 64 checagens do próprio benchmark, 33 sobre a implementação e 31 sobre os testes. Cada checagem foi julgada por três sessões novas de Sonnet, que não sabiam qual jeito tinha escrito o código, e vale a maioria. Antes de usar o juiz eu calibrei: a implementação de referência do repositório recebeu 63 de 64, só o primeiro dos três PRs dela recebeu 31, e o repositório intocado recebeu 0.

Três execuções de cada jeito, no Sonnet 5.5:

| Jeito | Checagens em cada execução (de 64) | Soma (de 192) | Preço de tabela, 3 execuções | Tempo, 3 execuções |
|---|---|---|---|---|
| Sessão simples | 62, 61, 61 | 184 | US$ 4,09 | 60 min |
| Cadeia de skills | 64, 63, 62 | 189 | US$ 11,08 | 101 min |
| Personas | 60, 57, 61 | 178 | US$ 8,78 | 111 min |
| Bots por papel | 60, 60, 62 | 182 | US$ 13,71 | 60 min |

![Checagens atendidas e preço de tabela na tarefa de Stripe, por jeito de trabalhar](post-images/v2/7-benchmark-stripe.png)

**Gates e implementação:** Os cinco gates passaram nas doze execuções, então ninguém entregou código quebrado. Na implementação também quase não há diferença: as doze execuções acertaram 32 ou 33 das 33 checagens.

**Cadeia de skills:** A cadeia teve a maior soma, 189 contra 184 da sessão simples, custando 2,7 vezes mais. É uma diferença pequena. A pior execução da cadeia (62) empata com a melhor da sessão simples (62), e a nota tem ruído desse mesmo tamanho: quando eu rejulguei o mesmo código dos bots, cada execução mudou em 1 ou 2 checagens.

**O requisito que só a cadeia entregou:** O que não é ruído é um requisito: "quando pausada, a assinatura não gera cobrança nem fatura em aberto". Sessão simples, personas e bots deixaram ele de fora nas nove execuções deles, e a cadeia entregou nas três. Dá pra ver o motivo no repositório: nas três execuções da cadeia, a etapa de plano escreveu esse comportamento como critério de aceite, e as etapas seguintes trabalharam em cima dele. O resto da distância são poucas checagens, a maioria de teste.

**Personas e bots por papel:** Personas (178) e bots (182) não passaram da sessão simples e custaram 2,1 e 3,4 vezes mais. Entre bots e sessão simples eu chamo de empate em qualidade, dado o ruído. Os bots foram o jeito mais caro, e nas três execuções o engenheiro passou o trabalho pros outros dois.

**O porém:** Tem um porém que pesa na leitura disso. Personas e bots não têm etapa de plano: eles recebem o pedido, constroem, e o revisor e o QA olham o diff com um resumo. Então o teste não separa "dividir por papel não ajudou" de "escrever o critério antes ajudou". O que ele mostra é que ter um revisor e um QA com nome não fez ninguém notar o requisito que faltava, e que um plano escrito fez.

### Em tarefa pequena, o processo não comprou nada

Antes do Stripe eu tinha rodado os quatro jeitos em duas correções pequenas, já mergeadas em projetos Laravel públicos (Monica e Coolify), uma vez cada, no DeepSeek V4 Pro e no Sonnet 5.5. Aqui a nota é mais simples: depois que o agente termina, eu rodo os testes que os mantenedores mergearam junto com a correção, que ele nunca viu.

As 14 execuções resolveram a tarefa. O que separou foi o custo:

![Custo pra resolver as duas correções pequenas, por jeito de trabalhar](post-images/v2/5-benchmark-custo.png)

*As escalas dos dois painéis são independentes: os modelos não se comparam entre si, porque muda também a ferramenta.*

**Sonnet:** No Sonnet a sessão simples resolveu as duas por US$ 0,76 em três minutos, contra US$ 5,40 da cadeia e US$ 8,40 das personas pro mesmo resultado. O número das personas pede um aviso, porque US$ 6,96 dele vieram de uma execução só: o repositório do Monica tem uma skill que manda abrir subagentes pra traduzir o changelog em todos os idiomas do projeto, e o agente obedeceu e abriu oito. Mesmo tirando isso, a sessão simples custou uma fração de qualquer processo. No DeepSeek ela também foi a mais barata, mas por pouco em relação aos bots.

**Bots por papel:** Os bots foram o caso mais curioso. No Monica, o bot engenheiro terminou sozinho em 24 minutos e nunca chamou o revisor nem o QA, apesar de a instrução dele mandar. Foi a execução mais barata daquela tarefa justamente porque o time não existiu. No Coolify, ele chamou os dois, o revisor levantou quatro pontos, três foram corrigidos, e a execução levou 66 minutos. As duas resolveram. Se a divisão por papel acontece ou não ficou a critério do bot, e o resultado medido foi o mesmo com ela e sem ela.

### Num modelo menor, a cadeia não ajudou

Como a sessão simples acertava tudo de primeira, eu fui procurar o ponto em que ela deixa de fechar a tarefa. Em duas correções maiores dos mesmos projetos (614 e 814 linhas na correção real), ela ainda passou em todos os testes no Sonnet. Só começou a falhar quando eu troquei o modelo pelo Haiku 5.5, e numa das duas tarefas.

Nessa tarefa rodei os quatro jeitos duas vezes cada. A sessão simples e as personas resolveram uma vez em duas. A cadeia e os bots não resolveram nenhuma, e a cadeia foi a mais cara: US$ 9,59 nas duas execuções, contra US$ 2,87 da sessão simples. Era justamente o caso em que a primeira tentativa não fechava, e o processo a mais não ajudou. São só oito execuções, e quase todas as falhas vêm de duas checagens de interface do mesmo arquivo de teste, então eu leio isso como um resultado contra a cadeia, não como uma ordem entre os jeitos.

### O que esse teste não mostra

- **Nenhuma tarefa testa o terreno em que um bot deveria ganhar:** gatilho que vem de fora e memória que dura semanas. O que foi comparado é a divisão por papel em tarefas feitas de uma vez.
- **Os bots do teste são bots por papel.** Eles usam textos de persona e não têm etapa de plano, diferente do Willy, que usa as skills do time. O resultado vale pra esse desenho, não pra qualquer bot, e o OpenBot é um produto só.
- **São poucas execuções:** três de cada jeito no Stripe, uma nas correções pequenas, duas no Haiku. Dá pra contar, não dá pra calcular taxa.
- **A nota do Stripe é dada por um modelo**, com ruído de 1 ou 2 checagens por execução. As dependências não estavam instaladas no ponto de partida (erro meu de preparação, igual pra todos os jeitos).
- **Nos bots do Stripe eu refiz a pontuação duas vezes**, porque o código deles voltou com arquivos de build do computador dos bots no meio. As duas correções favoreceram os bots: os gates passaram numa árvore limpa, e a soma das checagens foi de 180 pra 182. O repositório guarda as duas versões.
- **A cadeia é o conjunto das minhas skills encenado por um script**, uma etapa por sessão, e não o comando que eu uso no dia a dia, que tem entrevista, QA no navegador e eu revisando o plano.
- **Uma execução de bots foi descartada por erro meu.** O script que conduzia os bots deu um turno por encerrado no meio do trabalho, e o bot continuou chamando o modelo por 36 minutos sem ninguém olhando. Ela foi refeita depois de corrigir o script.

### Resumo do que os dados mostram

**Na feature de Stripe**, a cadeia de skills teve a maior soma (189 de 192 checagens, contra 184 da sessão simples) e foi a única a entregar um dos requisitos, por 2,7 vezes o preço. Personas e bots por papel não passaram da sessão simples e custaram mais do que ela.

**Nas correções pequenas**, todos os jeitos resolveram, e a sessão simples foi a mais barata. **No modelo menor**, nenhum processo foi melhor do que ela, e a cadeia não resolveu nenhuma das duas vezes.

Pra tarefa pequena e bem especificada, então, a resposta do teste é sessão simples. É por isso que o meu fluxo começa propondo o tamanho da execução, e correção pequena não passa pela cadeia inteira.

Sobre a cadeia, os dois resultados precisam ficar lado a lado. No Stripe ela pegou um requisito que ninguém mais pegou, e o motivo foi o plano escrito. No Haiku ela não ajudou e foi a mais cara. Eu continuo usando a cadeia em feature grande por causa do que vejo nas minhas sessões (em novembro a code review achou 85 problemas em 19 execuções), mas isso é a minha experiência, e o que esse teste mediu sobre ela é misto.

Sobre os bots por papel, dividir em engenheiro, revisor e QA não melhorou o resultado em nenhum dos testes, com a divisão acontecendo ou não.

Fica o convite pra quem quiser levar isso adiante: o repositório tem tudo pra repetir o teste. O que falta é mais execução em tarefa grande (o Stripe é uma tarefa só) e, principalmente, um teste do que o bot tem de próprio, com gatilho e memória. Se alguém rodar, eu quero ver os números.

## Por que então todo mundo quer um time de bots

Daí vem a parte que eu acho que pesa mais do que a gente admite: com bot, programar fica menos chato.

**O complexo vende melhor:** O próprio Waldemar escreveu, n[um dos princípios do livro](https://www.techleads.club/c/compartilhe-aprenda/principio-entregue-qualidade-inves-de-complexidade) que está sendo construído aqui na comunidade, que escrever código e resolver problemas libera dopamina e funciona como recompensa, e que por isso o complexo vende melhor do que o simples. Acho que bots são um caso parecido. Um bot com nome e foto, que te chama no Slack quando termina, que te dá bom dia com o resumo do que aconteceu de noite e que conversa com os outros bots transforma o trabalho com agentes em algo que parece um time, e é exatamente assim que os fabricantes vendem: o artigo de design do Grok Bot diz que a experiência é mais próxima de trabalhar com um colega do que de operar uma máquina remota.

**Do terminal pro app:** O mesmo vale pra migração do terminal pro app. O app do Codex (fevereiro) se apresenta como uma central de comando de agentes, e o anúncio do redesign do Claude Code desktop (abril) diz que ele foi construído pra como o desenvolvimento agêntico se sente hoje, com muita coisa em andamento e você na cadeira de orquestrador. Tem ganho de produtividade real aí, porque acompanhar cinco agentes em abas de terminal é pior do que numa tela feita pra isso (e eu contribuo com uma ferramenta que existe justamente por esse motivo), mas a palavra que o anúncio escolheu foi "se sente", e acho que ela não está ali por acaso.

**Sensação e medição:** O problema é que sensação de produtividade e produtividade são coisas que a gente mede mal. O estudo do METR de julho de 2025, com desenvolvedores experientes de projetos open source, é o exemplo mais citado: usando IA eles levaram 19% mais tempo pra fechar as tarefas, enquanto acreditavam ter ficado 20% mais rápidos. É um dado do começo de 2025, com ferramentas e modelos que já ficaram pra trás (o próprio METR marcou o resultado como desatualizado e, em fevereiro de 2026, disse que o sinal do experimento novo ficou pouco confiável porque os desenvolvedores já não aceitam trabalhar sem IA), então eu não uso ele pra dizer que IA deixa alguém mais lento. Uso pelo que ele mostra de mais durável, que é a distância entre o que a gente sente e o que acontece poder ser grande, e justamente na direção que a gente gosta. A Rachel Thomas, do fast.ai, chamou isso de "dark flow" e comparou com caça-níquel, onde perder é desenhado pra parecer ganhar, e o Steve Yegge, citado pela LeadDev, descreveu o trabalho com agentes como algo que distribui doses de dopamina e adrenalina como se estivessem em liquidação.

![Estudo do METR: a sensação de produtividade contra a medição](post-images/v2/3-metr-sensacao-vs-medicao.png)

*Fonte: METR, 10/07/2025. Dado do início de 2025, que o próprio METR já marcou como desatualizado.*

**Por que isso não é defeito:** Não acho isso um defeito por si só. Trabalho menos chato é trabalho que a gente sustenta por mais tempo, e se ter bots com nome faz alguém delegar mais e acompanhar melhor o que delegou, ótimo. O que vale é separar as duas coisas na hora de decidir arquitetura, porque "parece um time" é um ganho de experiência, enquanto "entrega mais com menos" é uma hipótese que precisa ser medida.

## O que eu vi construindo bots

E tem uma ironia nisso: eu estou construindo bots agora. No Houston, o app open source de orquestração de agentes com o qual eu contribuo, a próxima feature grande são bots, e antes de escrever uma linha eu fui medir pra que eu usaria um.

**O que eu medi antes:** Li cinco semanas das minhas próprias sessões com agentes. Chegaram em média uns 20 pedidos por semana de outras pessoas, a maioria pelo Slack, e um terço deles terminava só com uma resposta, sem mudança de código, levando uma mediana de menos de 7 minutos ativos meus e pouco mais de um dólar de tokens cada. Somadas, essas respostas custaram umas 6 horas em cinco semanas, então um bot que respondesse sozinho economizaria pouco tempo; o que ele tira é a interrupção, o que tem valor, mas é outra conta. E mais de 10% dessas respostas tinham algum erro que eu corrigi antes de mandar, o que já diz bastante sobre deixar ele mandar sozinho.

**Onde está o trabalho:** A outra coisa que ficou clara foi onde está o trabalho de construir um bot. A primeira versão dos dois primeiros bots (um que escreve o meu resumo pra daily e outro que rascunha respostas) não teve código nenhum: foi uma skill pra cada um, mais uma tarefa agendada no caso do resumo, e o texto dessas skills vai virar a primeira versão das instruções dos bots. O que está sendo de fato programado é o envelope: quem pode acordar um bot, um teto de execuções e de tempo por bot, um status que diz a verdade sobre o que rodou, atrasou ou foi perdido, o que ele pode fazer sozinho quando ninguém está olhando, e um cartão com o rascunho e a prévia exata de como a mensagem vai aparecer no Slack, que eu aprovo antes de ela sair em meu nome. Tudo isso é sobre quando, onde e com que permissão, e o como continua sendo a skill.

## Quando faz sentido um bot, e quando é skill na sessão

Juntando tudo, é essa a divisão que eu uso hoje:

**Bot:** quando o gatilho nasce fora da tua sessão (um horário, um evento, a mensagem de alguém), o procedimento se repete quase igual toda vez, a saída é pequena e fácil de revisar (um resumo, uma triagem, um rascunho) e o contexto que importa se acumula por semanas sem pertencer a nenhuma tarefa específica, como as métricas de uma feature em alfa ou o histórico de alertas de um serviço.

**Skill na sessão:** quando o trabalho depende de decisões tomadas antes na mesma feature, que é o caso de quase todo o caminho do plano ao PR. Separar isso por papel cobra o handoff, e o que se ganha com "um especialista" já vem da skill sem tirar o trabalho do contexto onde ele nasceu.

**Sessão nova com contexto limpo:** quando o que tu quer é justamente não herdar o contexto, como numa verificação independente. É um passo do workflow, e não precisa de nome, foto nem memória permanente.

E quando um bot precisa fazer trabalho de verdade, ele chama as mesmas skills, como o Willy faz. Bot se especializa por gatilho e memória, não por cargo.

## Fechando

O always-on trouxe infraestrutura nova de verdade (máquina na nuvem, fila durável, memória entre execuções, vários canais pro mesmo agente), e trouxe também uma forma de trabalhar mais gostosa do que olhar terminal, o que também conta. O que eu não compro é a ideia de que dividir o desenvolvimento de uma feature entre bots de papéis diferentes seja uma evolução em relação a um fluxo que carrega o contexto da feature de ponta a ponta e chama a skill certa na hora certa, porque esse desenho a gente já testou com Markdown de persona e saiu dele por bons motivos. No teste ali de cima, a divisão por papel não melhorou o resultado em nenhum caso: na feature de Stripe os bots por papel empataram com a sessão simples custando 3,4 vezes mais, e nas correções pequenas todos os jeitos resolveram e ela foi a mais barata. O único processo que entregou algo a mais foi o que escreve o plano antes de construir, e ele também não ganhou em todas.

Antes de dar nome e foto pra mais um bot, a pergunta que eu faria é o que acorda ele que não acordaria uma sessão comum, e o que ele lembra que a própria tarefa não carrega. Quando a resposta é só o papel que ele cumpre, provavelmente é uma skill.

E pra quem já está com bot rodando no time: ele está especializado por gatilho ou por papel, e o que vocês mediram até agora além da sensação de ter um time?

## Referências

Aulas e posts aqui da comunidade:

- Waldemar Neto, "[Aula] Agentes Pessoas vs Agentes Teammates: quando usar cada um" (29/10/2026): https://www.techleads.club/c/aulas-semanais/aula-agentes-pessoas-vs-agentes-teammates-quando-usar-cada-um
- Waldemar Neto, "[Aula] Como Agentes Always On Funcionam (GrokBot, Dots, Duet)" (17/11/2026): https://www.techleads.club/c/aulas-semanais/aula-como-agentes-always-on-funcionam-grokbot-dots-duet
- Waldemar Neto, "[Princípio] Entregue qualidade invés de complexidade" (21/10/2024): https://www.techleads.club/c/compartilhe-aprenda/principio-entregue-qualidade-inves-de-complexidade

Os produtos:

- xAI, "Introducing Grok Bot" (11/08/2026): https://grok.com/news/introducing-grok-bot
- xAI, "Designing Grok Bot for a world of persistent agents" (03/09/2026): https://grok.com/news/designing-grok-bot
- OpenAI, "Introducing dots" (29/09/2026): https://openai.com/index/introducing-dots/
- Anthropic, "Introducing Claude Duet" (21/10/2026): https://claude.com/resources/articles/claude-duet
- Anthropic, "Building always-on agents", William Hu (13/11/2026): https://claude.com/blog/building-always-on-agents
- OpenClaw: https://openclaw.ai/ · Hermes Agent: https://hermes-agent.nousresearch.com/ · OpenBot: https://github.com/CopilotKit/OpenBot · Rerun: https://github.com/rerun-build/rerun · Orca: https://github.com/stablyai/orca

A era das personas e o que veio depois:

- ChatDev (2023): https://arxiv.org/abs/2307.07924 · MetaGPT (2023): https://arxiv.org/abs/2308.00352
- BMAD Method: https://github.com/bmad-code-org/BMAD-METHOD · skills e agentes no BMAD atual: https://docs.bmad-method.org/reference/skills-and-agents/
- Zheng et al., "When 'A Helpful Assistant' Is Not Really Helpful: Personas in System Prompts Do Not Improve Performances of LLMs" (Findings of EMNLP 2024): https://arxiv.org/abs/2311.10054
- Cognition, "Don't Build Multi-Agents" (12/06/2025): https://cognition.com/blog/dont-build-multi-agents
- Anthropic, "How we built our multi-agent research system" (13/06/2025): https://www.anthropic.com/engineering/multi-agent-research-system
- Chroma, "Context Rot" (14/07/2025): https://www.trychroma.com/research/context-rot
- Anthropic, "Equipping agents for the real world with Agent Skills" (16/10/2025): https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
- Tech Leads Club, skill `tlc-spec-lean` (derivada da `tlc-spec-driven`, de Felipe Rodrigues): https://github.com/tech-leads-club/agent-skills
- Anthropic, doação do padrão Agent Skills à Agentic AI Foundation (22/10/2026): https://www.anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation

O teste:

- Código, tarefas, prompts, diffs e notas: https://github.com/augusto-dmh/tlc-always-on-bench
- Skill `cdv-code-review` e o `harness sync` usados na cadeia: https://github.com/Clube-do-Valor/cdv-harness

Produtividade, sensação e o app no lugar do terminal:

- METR, estudo com desenvolvedores open source experientes (10/07/2025): https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/ · atualização de 24/02/2026: https://metr.org/blog/2026-02-24-uplift-update/
- Rachel Thomas, "Breaking the Spell of Vibe Coding", fast.ai (28/01/2026): https://www.fast.ai/posts/2026-01-28-dark-flow/
- LeadDev, "'Addictive' agentic coding has developers losing sleep" (30/03/2026): https://leaddev.com/?p=32457
- OpenAI, "Introducing the Codex app" (02/02/2026): https://openai.com/index/introducing-the-codex-app/
- Anthropic, redesign do Claude Code desktop (14/04/2026): https://claude.com/blog/claude-code-desktop-redesign
