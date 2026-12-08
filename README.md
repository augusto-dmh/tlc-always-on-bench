# Quatro jeitos de trabalhar com agentes de código, medidos em três rodadas

Material do teste descrito no post "Agentes Always-on (Back to 2024) Benchmark: deixaram programar menos chato, e
isso não é o mesmo que deixar mais eficiente" (Tech Leads Club), que está inteiro em [POST.md](POST.md). Aqui estão o código que rodou o teste, as tarefas, os prompts de cada
sessão, o diff que cada agente produziu e as notas.

## Resultado em poucas linhas

São 37 execuções em três rodadas.

- **Rodada 1, duas correções pequenas (14 execuções, DeepSeek V4 Pro e Sonnet 5.5):** todas resolveram a tarefa.
  Nenhum jeito de trabalhar ganhou em acerto, e a sessão simples foi a mais barata nos dois modelos.
- **Rodada 2, duas correções maiores (11 execuções, Sonnet 5.5 e Haiku 5.5):** a sessão simples no Sonnet passou
  em tudo. No Haiku, na tarefa em que ela falhou uma vez em duas, nenhum processo foi melhor do que ela.
- **Rodada 3, tarefa de Stripe do Tech Leads Club (12 execuções, Sonnet 5.5):** a cadeia de skills teve a maior
  soma (189 de 192 checagens, contra 184 da sessão simples) e foi a única a entregar um dos requisitos, por 2,7
  vezes o preço. Personas e bots por papel não passaram da sessão simples e custaram mais.

Os gráficos abaixo são da rodada 1; o da rodada 3 está em `charts/7-benchmark-stripe.png`.

![Custo](charts/5-benchmark-custo.png)

![Tempo](charts/6-benchmark-tempo.png)

As tabelas completas, execução por execução, estão em [results/tables.md](results/tables.md).

## O que foi comparado

| Jeito | O que é | Onde está no código |
|---|---|---|
| Sessão simples (`plain`) | uma sessão, a issue, nenhuma skill | `bench2/variants.py`, `plain` |
| Personas (`persona`) | engenheiro, depois revisor e QA com o diff colado, depois o engenheiro corrige | `persona`, textos em `bench2/personas/` |
| Cadeia de skills (`chain`) | plano, build, verificação, code review e uma correção, uma sessão por etapa | `chain`, `chain_stages` |
| Bots por papel (`openbot-role`) | três bots no OpenBot com os mesmos textos de persona | `openbot_role`, `scripts/openbot/ob.py` e `relay.ts` |

Modelos: DeepSeek V4 Pro nos quatro (sessões pelo opencode, bots pelo OpenBot) e Claude Sonnet 5.5 nos três
primeiros (Claude Code, `bench2/sonnet.py`). As duas colunas não se comparam entre si.

## As tarefas

| Id | Projeto | PR | Issue | O pedido |
|---|---|---|---|---|
| M08 | [monicahq/monica](https://github.com/monicahq/monica) | 8141 | 8140 | contatos criados pela API não aparecem na busca global |
| C05 | [coollabsio/coolify](https://github.com/coollabsio/coolify) | 12705 | 12688 | o plano do `coolify.json` não valida dois campos que a API e a interface validam |

Cada pasta em `monica/tasks/` e `coolify/tasks/` tem o commit de partida e o de merge (`meta.json`), o texto da issue (`issue.json`), a
seção de interface entregue ao agente (`interface.md`) e o subconjunto central de testes (`core.json`). Os testes
esperados de cada tarefa estão em `bench2/verify/<id>/expected.json`.

## Rodada 2: tarefas maiores (só sessão simples, Sonnet 5.5)

Duas correções maiores dos mesmos projetos, rodadas primeiro só com a sessão simples. A regra (`bench2/sonnet_round2.py`):
personas e cadeia só rodam na tarefa em que a sessão simples errar algum teste escondido. Ela não errou nenhum, então a
rodada parou em uma execução por tarefa. **Não há comparação entre os jeitos nesse tamanho.**

| Id | PR | Correção real | Testes escondidos | Testes antigos | Tempo | Preço de tabela |
|---|---|---|---|---|---|---|
| M07 | [monica 8126](https://github.com/monicahq/monica/pull/8126) | 38 arquivos, 814 linhas | 22 de 22 | 132 de 132 | 18 min | US$ 2,80 |
| C03 | [coolify 12585](https://github.com/coollabsio/coolify/pull/12585) | 25 arquivos, 614 linhas | 22 de 22 | 124 de 124 | 13 min | US$ 1,81 |

Resultados em `results/sonnet/plain/M07-r1` e `C03-r1`.

Para uma tarefa ainda maior, com comparação entre jeitos, veja o benchmark de Stripe do Tech Leads Club:
[RESULTS.md](https://github.com/tech-leads-club/fakeflix/blob/bench-results/.bench/stripe-trial/RESULTS.md) e
[RESULTS-composer-2.5.md](https://github.com/tech-leads-club/fakeflix/blob/bench-results/.bench/stripe-trial/RESULTS-composer-2.5.md).
Essa tarefa foi rodada aqui na rodada 3, abaixo.

## Rodada 3: Haiku, a tarefa de Stripe do Tech Leads Club e bots no Claude

Tabelas completas em [`results/tables-round3.md`](results/tables-round3.md). Resultados em `results/haiku/` e
`results/stripe/`.

**Haiku 5.5 em M07 e C03** (`bench2/haiku_round.py`, `bench2/haiku_bots.py`): as mesmas tarefas da rodada 2 num modelo
menor. Em M07 a sessão simples passou em tudo. Em C03, com duas execuções de cada jeito, a sessão simples e as personas resolveram uma
vez cada, e a cadeia e os bots não resolveram nenhuma.

**Tarefa de Stripe** (`bench2/stripe.py`, `bench2/stripe_bots.py`): o PRD de trial do benchmark do
[tech-leads-club/fakeflix](https://github.com/tech-leads-club/fakeflix) (`.bench/stripe-trial`), a partir do commit
`62f007ae`, em Sonnet 5.5, três execuções de cada jeito. A nota é: os cinco gates do repositório (migrations, build,
lint, unit, e2e) rodados no contêiner, mais a lista congelada de 64 checagens do próprio benchmark (33 de implementação,
31 de teste), cada uma julgada por três sessões novas de Sonnet que não sabem qual jeito escreveu o código; vale a
maioria. Calibração do juiz: a implementação de referência do repositório recebeu 63 de 64, só o primeiro dos três PRs
dela recebeu 31, e o repositório intocado recebeu 0.

| Jeito | Checagens em cada execução (de 64) | Soma (de 192) | Preço de tabela, 3 execuções | Minutos de sessão, 3 execuções |
|---|---|---|---|---|
| plain | 62, 61, 61 | 184 | US$ 4,09 | 60 |
| chain | 64, 63, 62 | 189 | US$ 11,08 | 101 |
| persona | 60, 57, 61 | 178 | US$ 8,78 | 111 |
| openbot-role | 60, 60, 62 | 182 | US$ 13,71 | 60 |

Os cinco gates passaram nas doze execuções.

**Bots no Claude:** o OpenBot entra na assinatura do Claude com um token de `claude setup-token` e roda os bots pelo
motor `agent-claude-sdk`, construído do código do OpenBot com uma linha de log a mais por consulta ao modelo
(`scripts/openbot/claude-engine-usage-log.patch`), que é de onde sai o custo dos bots.

Limites desta rodada, além dos gerais:

- A nota da tarefa de Stripe é dada por um modelo. As diferenças entre os jeitos são de poucas checagens.
- As dependências não estavam instaladas no ponto de partida da tarefa de Stripe (o passo de instalação rodou fora da
  pasta), embora o pedido dissesse que estavam. Valeu igual para todos os jeitos; cada execução instalou por conta própria.
- Os bots receberam o PRD como arquivo (`REQUEST.md`), porque o OpenBot limita a mensagem a 16 mil caracteres, e rodaram
  num computador com Node 24 e Postgres 16 (as sessões, Node 22 e Postgres 15).
- Dois consertos de pontuação nas execuções dos bots, com o resultado anterior guardado no `score.json`: os gates foram
  rodados de novo numa árvore limpa (`bench2/regate.py`), e o julgamento foi refeito sem os 2.727 arquivos de
  `.cache/node-gyp` que vieram do computador dos bots (`bench2/rejudge_bots.py`).
- Na segunda execução de personas no Haiku, a sessão de QA bateu no limite de 75 minutos.

## Como uma execução funciona

1. O repositório é copiado no commit anterior ao PR, com o histórico do git zerado e as dependências instaladas
   (`lib.base_dir`).
2. O agente recebe o título e o corpo da issue (sem os comentários) e a seção de interface. Os endereços do
   GitHub ficam bloqueados dentro do container (`lib.NO_UPSTREAM`).
3. O modelo fica travado, e a execução é marcada se o registro do agente mostrar outro modelo.
4. No fim, os arquivos de teste do PR real são copiados por cima do trabalho e rodados (`lib.score`). Resolvida
   é passar em todos os testes novos sem quebrar os que já passavam.

`bench2/matrix.py` roda a matriz do DeepSeek com um teto de gasto em dólares. `bench2/sonnet_matrix.py` roda a
coluna do Sonnet com regras de parada por uso da assinatura. `bench2/aggregate.py` gera as tabelas.

## O que tem em `results/`

Por execução: `result.json` (tokens, tempo, sessões), `score.json` e `junit-score.xml` (a nota), `patch.diff`
(tudo que o agente mudou), `sessions/*.prompt.md` (o prompt exato de cada sessão) e `sessions/*.result.json`
(uso e resposta final de cada sessão). Nas execuções da cadeia, `specs/` tem o plano, as revisões e os arquivos
de handoff que as etapas escreveram.

Os registros brutos de eventos de cada sessão não estão aqui.

`results/deepseek/_discarded/` guarda uma execução dos bots que foi descartada e refeita: o script deu o turno
por encerrado cedo demais. `results/deepseek/spend.jsonl` é o registro de gasto, com essa execução incluída.

## Skills usadas na cadeia

- [`tlc-spec-lean`](https://github.com/tech-leads-club/agent-skills) (Tech Leads Club, CC-BY-4.0): plano, build
  e review.
- `cdv-code-review`, do [cdv-harness](https://github.com/Clube-do-Valor/cdv-harness) na versão v0.5.0.

O teste instala as duas com o `harness sync` do próprio cdv-harness, sem editar o texto delas. As ordens
permanentes que substituem a pessoa (ninguém responde pergunta, uma etapa por sessão) estão em
`bench2/variants.py`, em `STANDING`.

## Limites

- Poucas execuções: uma por combinação na rodada 1, duas no Haiku, três no Stripe. Dá pra contar, não dá pra
  calcular taxa.
- Na rodada 1 as tarefas são pequenas e uma sessão simples já resolve as duas.
- A nota do Stripe é dada por um modelo, com ruído de 1 ou 2 checagens por execução (rejulgar o mesmo código dos
  bots mudou as notas nesse tamanho).
- Personas e bots não têm etapa de plano, então o teste não separa "dividir por papel não ajudou" de "escrever o
  critério antes ajudou".
- Resolvida é passar nos testes dos mantenedores, que em parte dependem do desenho que eles escolheram.
- A cadeia é o conjunto de skills encenado por um script, não o fluxo completo com entrevista e QA no navegador.
- O OpenBot é um produto só e precisou de três ajustes pra um bot trabalhar no DeepSeek (janela de contexto,
  vigia de silêncio, ferramentas de web). Na rodada 1 os bots não rodaram no Sonnet; no Claude eles entraram nas
  rodadas 2 (Haiku) e 3 (Sonnet).
- Três das oito execuções do DeepSeek vieram das rodadas de prova (`reused_from` no `result.json`).
- Nenhuma tarefa testa o que um bot deveria fazer melhor: gatilho de fora e memória de semanas.

## O que deu trabalho no caminho

- O OpenBot não lia a janela de contexto do DeepSeek e apagava resultados de ferramenta a partir de 100 mil
  tokens (o primeiro bot releu os mesmos arquivos por 15 minutos e não escreveu nada). Um vigia de silêncio de
  60 segundos encerrava o turno enquanto o modelo pensava. E as ferramentas de busca na web tiveram que sair pra
  o bot não achar o PR real.
- O script que conduzia os bots deu um turno por encerrado no meio do trabalho, e o bot continuou chamando o
  modelo por 36 minutos sem ninguém olhando. Essa execução foi descartada e refeita depois de corrigir o script.
- O repositório do Monica tem uma skill que manda abrir subagentes num modelo da Anthropic pra traduzir o
  changelog em todos os idiomas do projeto. Nas execuções de prova os agentes obedeceram, até o modelo ser
  travado. No Sonnet, foi essa skill que levou uma execução de personas a abrir oito subagentes e custar
  US$ 6,96 sozinha.

As tabelas execução por execução estão em `results/tables.md` e `results/tables-round3.md`.

## Pra rodar de novo

Precisa de Docker, da imagem de `monica/env/Dockerfile` (PHP 8.5, Composer, Node, Bun), de um clone de cada projeto em
`monica/repo` e `coolify/repo`, do opencode com uma chave em `bench2/secrets/opencode.env` e, pros bots, de um
OpenBot local. Os caminhos no código são os da máquina em que o teste rodou e esperam essa estrutura de pastas.

## Licença

O código deste repositório está sob a licença MIT ([LICENSE](LICENSE)).

## Conteúdo de terceiros

Os textos das issues em `monica/tasks/` e `coolify/tasks/` e os diffs em `results/` derivam do Monica (AGPL-3.0) e do Coolify (Apache-2.0) e seguem as
licenças desses projetos.
