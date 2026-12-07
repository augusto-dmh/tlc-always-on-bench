# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the documents in docs/ and the skills in .agents/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

The Stripe trial lifecycle is built and committed (`a0cdc6e`). Build, lint and the full unit and e2e suites pass (billing e2e: 56 tests, 31 of them new).

**Setup:** `node_modules` was missing, even though the task said dependencies were installed. I ran `yarn install --frozen-lockfile` from the registry, which didn't change `package.json` or `yarn.lock`. The repo has no git identity, so I committed with a one-off `-c` identity and left the git config alone.

**What it does**
- **Start a trial:** `POST /subscription/trial` takes `{ priceId, trialDays? }`. `trialDays` is 1–30 and defaults to 14. The Stripe subscription is created with no payment method and `missing_payment_method: 'pause'`. The plan is found through a new `Plan.stripePriceId` column.
- **One trial per user:** any existing subscription, including a cancelled one or one on another plan, returns `409` with the existing subscription.
- **Safe retries:** Stripe calls carry deterministic idempotency keys. A Stripe or identity failure returns `502` and writes nothing locally.
- **View status:** `GET /subscription/me` returns the status, `trialEndsAt`, `currentPeriodEnd`, `cancelAtPeriodEnd` and `canceledAt`, or `404` if the user has no subscription. The same cancellation fields now appear on the cancel responses.
- **Cancel:** the existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` call Stripe first and then copy back the state Stripe returns. A subscription that isn't the caller's returns `404`. A subscription with no Stripe id keeps the old local-only cancel path.
- **Webhooks:** `POST /webhooks/stripe` checks the HMAC signature on the raw body, with a 5-minute tolerance. It skips events it has already processed, ignores older events than the last one applied, and returns `5xx` on failure so Stripe redelivers.
- **Paused status:** a new `Paused` status covers trials that end without a card. Paused users have no access and can go back to `Active` or be cancelled.
- **Events:** `billing.subscription.status-changed` and `billing.subscription.trial-ending` are emitted through the app's event emitter. The contracts are in `@tlc/shared-module/public-api`. Nothing consumes them yet, so no notifications are sent.
- **Migration:** generated with `nx db:generate billing`. It adds the new columns, the `BillingStripeWebhookEvent` table and the `Paused` enum value.

**Decisions I made**
- **No Stripe SDK:** I call the Stripe API over the shared `HttpClient` (extended with `post` and `delete`) and pin `Stripe-Version` to `2024-06-20`. Tests mock it with nock.
- **User data from identity:** billing reads the user's email and name from identity's GraphQL `getProfile`, forwarding the caller's token. That needed two shared changes: `AuthGuard` now stores the access token in the request context, and the apps and `createNestApp` enable `rawBody`. Config adds `BILLING_STRIPE_API_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_STRIPE_API_URL` and `BILLING_IDENTITY_API_URL`. I added fake test values to the `.env.local` files.
- **Retries instead of a queue:** I used Stripe's own redelivery plus the event ledger, not a Bull queue.
- **Race on `created`:** if an event for one of our subscriptions arrives before the trial request has saved locally, it returns an error so Stripe retries. Events for subscriptions that aren't ours are acknowledged and ignored.

**Still open**
- **QA-04:** `Plan.stripePriceId` is empty for every plan, so someone must set real price ids before go-live.
- **Existing gaps I left alone:**
  - The old `POST /subscription`, which creates a local-only subscription, bypasses the one-trial rule.
  - `GET /subscription/user/:userId` is unauthenticated, and its `userId` parameter isn't bound, so it doesn't work as written.
- **Edge case:** if a retry uses different params after a failed local save, more than 24 hours later, a duplicate Stripe subscription is possible.

The code reviewer answered:

r subscription (the colleague noted this).
   - Fix: look up or search by `metadata.fakeflixUserId` before creating, or key only on stable inputs. Persist `stripeCustomerId` per user.

7. **Medium.** `identity-user.client.ts` and `billing.module.ts`: billing calls identity over HTTP and GraphQL with the user's bearer token, even inside the monolith.
   - This breaks the repo's own rule that modules talk through facades and public API ("Explicit communication", "State isolation"). It also couples billing to identity's GraphQL schema, to the `localhost:3000` default, and to a new required env var.
   - Use an identity facade or public-api interface. Failing that, justify the choice in docs.
   - A related smell: `AuthGuard` now puts the raw access token into CLS for every module.

8. **Medium.** `config.ts`, env files: `BILLING_STRIPE_API_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET` and `BILLING_IDENTITY_API_URL` are now required by the zod schema for every app that loads billing config.
   - I found no other config artifacts updated: no `.env.example`, CI or deploy docs. Fake secrets are committed in `.env.local`, which is acceptable only if that file is already tracked for test values.
   - Update the docs and CI, and make sure the monolith still boots without Stripe configured, or fails with a clear message.

9. **Medium.** `stripe-webhook.service.ts`: events are published after the transaction commits.
   - If emitting throws, the handler returns 5xx. The ledger row is already committed, so the retry is skipped and the event is lost.
   - Emit inside a try/catch with logging, or use an outbox. `process` is also a private `@Transactional` method called via `this`. It works here, but add a test or comment on that.

10. **Medium.** Trial length and plan eligibility are not checked.
    - `trialDays` is client-chosen (1–30) and ignores `Plan.trialPeriod`.
    - Any plan matched by `stripePriceId` can be trialled. I found no check that the plan is active or sellable.
    - Fix: derive the trial length from the plan, or cap it by the plan.

11. **Low.** `stripe-subscription.mapper.ts`: `Object.assign` of the mapped state overwrites `endDate` with null and ignores `autoRenew`.
    - It also bypasses the state machine on purpose, so an unexpected transition such as `Cancelled` to `Active` from a stale or odd event is applied silently. Log disallowed transitions at least.

12. **Low.** `subscription.controller.ts`: `console.error` is used in `startTrial` instead of the Logger.
    - The catch-all `HttpException` rethrow is fine.
    - `toResponse(subscription: unknown)` loses typing.

13. **Low.** The migration down path fails if any `Paused` rows exist, and it is formatted differently from the codebase (generated, so acceptable).

14. **Low.** `StripeClient.constructWebhookEvent` hand-rolls signature verification.
    - It looks correct: it uses constant-time comparison, a timestamp tolerance and a length check. The official `stripe` SDK would remove the maintenance and version-drift risk (see finding 2). The no-SDK choice should be justified in docs.

15. **Low.** Test gaps.
    - There are no unit specs for `StripeWebhookService`, `SubscriptionTrialService` or `SubscriptionStripeSyncService`.
    - E2e is missing these cases: the stale-after-local-cancel race (finding 1), concurrent trial requests, a malformed webhook payload, an unknown Stripe status, a paused user resuming to `Active`, and the `processTrialExpiry` interaction.
    - A test that a 409 for an existing local-only subscription works would help.

16. **Open items to track.** `Plan.stripePriceId` is empty for all plans, so the feature cannot work until real price ids are set. Add a seed or migration step, or a runbook. The unauthenticated, unbound `GET /subscription/user/:userId` should be fixed or removed soon. Billing now exposes more data on it.

I did not run the build or tests. This review is from the diff plus a read of `subscription.service.ts`.

**CHANGES REQUESTED**

The QA specialist answered:

- **Start trial:**
  - The default is 14 days.
  - `trialDays` is forwarded, and 30 works.
  - 0, 31, 1.5 and a missing `priceId` return 400.
  - A missing token returns 401.
  - An unknown price returns 404.
  - No payment method is sent, and the pause behaviour and idempotency key are set.
  - Access is granted right after the trial starts.
  - The status-changed event fires.
- **One trial per user:** a cancelled subscription on another plan returns 409 with the existing subscription, and no second row is written.
- **Failures and retries:**
  - A Stripe 500 returns 502 and writes nothing locally.
  - The retry succeeds and reuses the same idempotency keys.
  - An identity outage returns 502 without calling Stripe.
- **`GET /subscription/me`:** it returns the status and trial end, or 404 when the user has no subscription.
- **Cancel:**
  - Immediate cancel and cancel at period end both go through Stripe and copy its state back.
  - Another user's subscription returns 404 and Stripe is not called.
  - A Stripe failure returns 502 and leaves the local status unchanged.
  - Cancelling an already cancelled subscription returns 400.
- **Webhook signature:** a wrong signature, a missing signature and a stale timestamp (10 minutes old) all return 400.
- **Webhook processing:**
  - A paused event moves the subscription to `Paused`, removes access and emits an event.
  - A deleted event marks it `Cancelled`.
  - A redelivered event is processed once.
  - An older event is ignored.
  - A trial-ending event emits its trigger, and not for a subscription that is no longer in trial.
  - Subscriptions that aren't ours, and event types the code doesn't handle, are acknowledged.
  - An event for one of our subscriptions that isn't stored yet returns 500.
- **State machine and mapping:** the Trialing, Paused, Active and Cancelled transitions are covered, and so are all 8 Stripe-to-local status mappings.
- **Regression:** the existing subscription e2e tests pass with the new response fields.

## Defects

None found.

## Not covered by any test (risk to know about)

1. **Real Stripe contract.** No test checks that the Stripe request shapes and the `2024-06-20` version pin are accepted by the real API.
2. **Real identity call.** The GraphQL `getProfile` call to identity is only mocked. A test against the real identity module is missing.
3. **Concurrent webhook delivery.** Two simultaneous deliveries of the same event could hit the unique constraint on the event ledger and return 500. Stripe would then retry and the event would be skipped. No test covers this.
4. **Concurrent `POST /subscription/trial`.** The unique-violation path in `saveNewIfStripeSubscriptionIsUnused` is not exercised.
5. **Webhook edge cases:**
   - Malformed JSON in a correctly signed body.
   - A signature header with several `v1` values.
   - Out-of-order events that land in the same second.
   - The `created` event arriving before the local save, then succeeding on redelivery.
6. **Cancelling a `Paused` subscription.** The immediate-cancel and schedule-cancel behaviour for `Paused` is not tested end to end. The unit test covers only the state machine.
7. **Local-only cancel.** The old cancel path for a subscription with no Stripe id is not tested.
8. **Config.** Missing or invalid `BILLING_STRIPE_*` values failing at startup is not tested.
9. **Migration `down`** and the running `nx start` apps. The AGENTS.md notes a known webpack entity-glob problem with `nx start`, and the new `stripe` entity glob is not checked there.
10. **Known gaps the colleague left open:**
    - Plan `stripePriceId` is empty for every plan, so the trial endpoint returns 404 until prices are set. Real price ids are needed before go-live.
    - `POST /subscription` bypasses the one-trial rule.
    - `GET /subscription/user/:userId` is unauthenticated and doesn't work as written.
    - A retry with different parameters after more than 24 hours could create a duplicate Stripe subscription.

**PASSED**

Address what they raised, where they are right.

The issue:

# Implement this product requirements document (PRD)

# Integração com Stripe — Documento de Requisitos de Produto (PRD)

**Autor:** Produto / Tech Lead (Waldemar Neto)
**PM responsável:** João
**Status:** Aprovado para planejamento — decisões QA-01/02/03/05 resolvidas (demais em aberto)
**Última atualização:** 11/06/2026
**Versão:** 0.2 (era 0.1)

---

## Contexto

A Fakeflix vai operar como uma plataforma de streaming **global** e precisa cobrar assinaturas recorrentes de forma confiável, em vários países e moedas. Hoje o pagamento é **simulado** (um mock que "aprova" 90% das tentativas aleatoriamente): não processa dinheiro real, não oferece teste grátis, não suporta múltiplas moedas e exige alto esforço de manutenção.

Para destravar o lançamento internacional e a receita recorrente, vamos integrar o **Stripe**. Esta primeira entrega foca no que tem maior alavancagem de produto com menor fricção: **permitir que o usuário comece um teste grátis sem precisar cadastrar cartão**, e manter o status da assinatura sempre consistente e confiável.

> **Decisão de produto que precisa de sign-off (importante).** Esta V1 entrega o **ciclo de vida do teste grátis** (iniciar trial → acompanhar → cancelar → reagir ao fim do trial), mas **não habilita a cobrança/conversão para pago**. A coleta de cartão e a conversão de trial em assinatura paga ficam para a **fatia seguinte (Monetização)**. Em outras palavras: na V1 o usuário pode experimentar grátis, mas ainda não há como ele virar pagante. Isso é proposital (validar onboarding e a base de ciclo de vida primeiro), mas precisa ser aceito explicitamente pelo Produto. Ver **Questões em Aberto QA-01**.
> 
> 
> **➡️ RESOLVIDO (QA-01): Aceito.** Produto aprovou entregar a V1 como trial-lifecycle, sem monetização.
> 

---

## Definição do Problema

**Para os usuários:** não existe uma forma real de assinar a Fakeflix, e não há teste grátis. Pedir cartão logo na entrada gera fricção e derruba a conversão. Usuários querem experimentar o serviço antes de se comprometer.

**Para o negócio:** sem uma integração de pagamentos de verdade, não conseguimos monetizar, não atendemos múltiplos países/moedas, não temos uma fonte confiável do ciclo de vida das assinaturas (criação, renovação, cancelamento, falha) e seguimos pagando o custo de manter um sistema interno que não vai a produção.

---

## Objetivos

### Objetivos Primários (V1 — Ciclo de Vida do Trial)

- **Onboarding sem fricção:** permitir que o usuário inicie um **teste grátis de 14 dias sem cadastrar cartão**.
- **Status sempre confiável:** o Stripe é a **fonte da verdade** do ciclo de vida; o status que o usuário vê (em teste, ativo, cancelado, pausado) reflete a realidade em até poucos minutos.
- **Controle do usuário:** o usuário pode **ver o status** da sua assinatura e **cancelar** (imediatamente ou ao fim do período).
- **Comunicação proativa:** o sistema sabe quando um trial está prestes a acabar, habilitando um aviso ao usuário.

### Objetivos Secundários

- Preparar a base para a **conversão trial → pago** na fatia seguinte (sem retrabalho de arquitetura).
- Suporte multinacional/multimoeda como fundação (mesmo que a cobrança venha depois).
- Auditabilidade e consistência operacional (suporte e finanças confiam no status).

---

## Não está no escopo desta versão

| O quê | Por quê |
| --- | --- |
| **Coleta de cartão / conversão de trial em pago** | Vai para a fatia de **Monetização** (próxima entrega). É o pré-requisito para qualquer cobrança real. |
| **Tela e API de gerenciamento de métodos de pagamento** | Mesma capacidade da fatia de Monetização; a V1 assume trial sem cartão. |
| **Cobrança recorrente / renovação paga** | Depende da coleta de cartão; sem cartão não há cobrança. |
| **Tratamento de falha de pagamento / régua de cobrança (dunning)** | Sem cartão não existe cobrança que possa falhar de verdade; só faz sentido após a Monetização. |
| **Listagem de faturas para o usuário final** | Adiado para a v1.1. |
| **Disputas / chargebacks, automação de impostos, Customer Portal** | Tratados externamente pelo Stripe ou adiados; fora do MVP. |
| **Notificações por e-mail/push de fim de trial** | A V1 gera o gatilho/evento; o envio pertence ao canal de notificações (frente separada). |

---

## Personas de Usuário

### Bruno — O Novo Usuário (Experimentador)

Bruno ouviu falar da Fakeflix e quer experimentar antes de pagar. Ele abandona qualquer serviço que peça cartão de cara. Quer começar a assistir hoje, sem compromisso.

**Necessidade:** iniciar um teste grátis em segundos, sem cadastrar cartão, e saber claramente quando o teste termina.

---

### Lia — A Usuária em Teste

Lia está no meio do teste grátis. Ela quer saber quanto tempo ainda tem, e poder cancelar facilmente se decidir que não é para ela — sem medo de ser cobrada por engano.

**Necessidade:** visibilidade do status do seu teste e um cancelamento simples e confiável.

---

### Marina — Operações / Suporte (Interna)

Marina atende usuários e precisa confiar no que o sistema mostra. Se um usuário diz "cancelei mas continua aparecendo como ativo", ela precisa que o status interno seja a verdade.

**Necessidade:** status de assinatura consistente, atualizado e auditável entre o Stripe e a Fakeflix.

---

## Histórias de Usuário

### P0: Iniciar Teste Grátis sem Cartão

**Como novo usuário**, quero iniciar um teste grátis de um plano sem cadastrar cartão, para experimentar a Fakeflix sem compromisso.

**Por que P0:** é o coração da V1 e o maior redutor de fricção de ativação.

**Critérios de Aceite:**

1. QUANDO um usuário autenticado solicita iniciar um teste informando o plano (`priceId`) e a duração (`trialDays`, padrão 14) ENTÃO o sistema SHALL criar a assinatura em modo de teste **sem exigir método de pagamento** e retornar o status `em teste` com a data de término.
2. QUANDO o usuário não informa a duração ENTÃO o sistema SHALL usar **14 dias** como padrão.
3. QUANDO o usuário já possui um teste ou assinatura ativa para o mesmo plano ENTÃO o sistema SHALL impedir a criação duplicada e informar a assinatura existente.
4. QUANDO o teste é criado com sucesso ENTÃO o usuário SHALL ter acesso imediato ao conteúdo (status `em teste`).
5. QUANDO ocorre uma falha temporária ao falar com o Stripe ou com o cadastro do usuário ENTÃO o sistema SHALL retornar um erro claro e **não** deixar o usuário em estado inconsistente (a tentativa pode ser repetida com segurança, sem criar duplicidade).

> **➡️ Ajuste por decisões resolvidas:** QA-03 → `trialDays` aceita **1–30 dias** (padrão 14, validação 1–30). QA-05 → critério 3 passa a valer para **qualquer** assinatura/teste do usuário (um trial por usuário, não só por plano).
> 

---

### P0: Ver o Status da Minha Assinatura

**Como usuário**, quero ver o status atual do meu teste/assinatura e quando ele termina, para saber em que ponto estou.

**Por que P0:** sem visibilidade, o usuário não confia e o suporte recebe chamados.

**Critérios de Aceite:**

1. QUANDO um usuário consulta sua assinatura ENTÃO o sistema SHALL exibir o status atual (`em teste`, `ativo`, `pausado`, `cancelado`) e, quando aplicável, a **data de término do teste**.
2. QUANDO o status muda no Stripe (ex.: o teste expira) ENTÃO o status exibido na Fakeflix SHALL refletir a mudança em poucos minutos.
3. QUANDO o usuário não possui nenhuma assinatura ENTÃO o sistema SHALL deixar claro que não há assinatura ativa.

---

### P0: Cancelar Assinatura

**Como usuário**, quero cancelar minha assinatura/teste de forma simples, imediatamente ou ao fim do período, para ter controle e confiança.

**Por que P0:** controle de cancelamento é requisito básico de confiança e de conformidade.

**Critérios de Aceite:**

1. QUANDO um usuário solicita cancelamento imediato ENTÃO o sistema SHALL cancelar a assinatura no Stripe e refletir o status `cancelado` na Fakeflix.
2. QUANDO um usuário solicita cancelamento ao fim do período ENTÃO o sistema SHALL agendar o cancelamento, mantendo o acesso até o fim do período vigente, e sinalizar que o cancelamento está agendado.
3. QUANDO o cancelamento se efetiva ENTÃO o status exibido SHALL ser atualizado automaticamente, sem ação adicional do usuário.
4. QUANDO um usuário tenta cancelar uma assinatura que não é dele ENTÃO o sistema SHALL negar a operação.

---

### P1: Aviso de Fim de Teste

**Como usuário em teste**, quero ser avisado antes de o teste acabar, para decidir se continuo.

**Por que P1:** janela-chave de conversão; mesmo sem cobrança na V1, o gatilho precisa existir para a comunicação proativa.

**Critérios de Aceite:**

1. QUANDO faltam 3 dias para o fim do teste ENTÃO o sistema SHALL emitir um gatilho de "teste terminando" associado ao usuário e à data de término.
2. QUANDO o teste termina ENTÃO o sistema SHALL emitir um gatilho de mudança de status para que outras áreas (ex.: notificações) possam reagir.
3. QUANDO o canal de notificações ainda não existe ENTÃO o gatilho SHALL ser registrado/disponibilizado para consumo futuro (a V1 não bloqueia por causa disso).

---

### P1: Comportamento ao Fim do Teste sem Cartão

**Como negócio**, quero definir o que acontece quando um teste termina e o usuário não cadastrou cartão, para manter o estado limpo e previsível.

**Por que P1:** decisão de produto com impacto direto na experiência e na futura conversão.

**Critérios de Aceite:**

1. QUANDO um teste termina sem método de pagamento ENTÃO o sistema SHALL aplicar o comportamento definido pelo Produto: **pausar** (recomendado — permite retomar a *mesma* assinatura quando houver cartão) **ou** cancelar (recomeço limpo).
2. QUANDO o comportamento escolhido é "pausar" ENTÃO o usuário SHALL ver o status `pausado` e **não** SHALL ser cobrado nem gerar faturas em aberto.
3. QUANDO o comportamento escolhido é "cancelar" ENTÃO o usuário SHALL ver o status `cancelado` e uma futura assinatura será um novo registro.

> Recomendação de engenharia/produto: **pausar**, porque preserva a assinatura para conversão sem fricção quando a fatia de Monetização entrar. Ver QA-02.
> 
> 
> **➡️ RESOLVIDO (QA-02): Pausar.** Stripe `trial_settings.end_behavior.missing_payment_method = 'pause'`; novo status `pausado` (sem cobrança/faturas, retomável `pausado → ativo`).
> 

---

### P2 (Fatia de Monetização — fora da V1): Converter Teste em Assinatura Paga

**Como usuário em teste**, quero adicionar um método de pagamento e converter para um plano pago, para continuar usando após o teste.

**Por que P2 / fora da V1:** depende da coleta de cartão (Checkout/Element), tratamento de SCA/3D Secure e multimoeda. É a próxima fatia, registrada aqui para visibilidade do roadmap.

**Critérios de Aceite (rascunho, para a próxima fatia):**

1. QUANDO um usuário adiciona um método de pagamento durante ou após o teste ENTÃO o sistema SHALL associá-lo à assinatura e habilitar a cobrança recorrente.
2. QUANDO uma assinatura está `pausada` e o usuário adiciona cartão ENTÃO o sistema SHALL **retomar a mesma assinatura**.
3. QUANDO uma cobrança falha ENTÃO o sistema SHALL iniciar a régua de cobrança (dunning) e comunicar o usuário.

---

## Métricas e Critérios de Sucesso

### V1 (Ciclo de Vida do Trial)

| Métrica | Baseline (atual) | Meta |
| --- | --- | --- |
| Taxa de ativação de teste (% de elegíveis que iniciam trial) | n/a (não existe) | > 30% no primeiro mês |
| Sucesso técnico ao iniciar teste (sem erro) | n/a | > 99% |
| Consistência de status (divergências Stripe × Fakeflix) | n/a | ~0 (reconciliado por webhooks) |
| Tempo de propagação de mudança de status | n/a | < 5 min (p95) |
| Taxa de cancelamento durante o teste | n/a | Monitorar (sinal de fit de produto) |

### Fatia de Monetização (próxima — para referência)

| Métrica | Meta |
| --- | --- |
| Conversão de teste → pago | A definir com Produto |
| Sucesso de cobrança recorrente | > 98% |
| Recuperação de falha de pagamento (dunning) | A definir |

---

## Dependências

| Dependência | Status | Responsável | Observações |
| --- | --- | --- | --- |
| `identity` — dados do usuário (e-mail, nome) | A implementar | Engenharia | Necessário para criar o cliente no Stripe; pré-requisito do início do teste |
| Conta Stripe + chaves (test/live) e webhook configurado | A obter | Produto/Eng | Acesso ao painel e definição de ambiente de teste (staging) |
| Catálogo de planos/preços no Stripe (`priceId`) | A definir | Produto | **Quais planos e valores entram no lançamento?** Ver QA-04 |
| Infra de eventos (webhooks) e fila | Disponível | Engenharia | Já existe Redis/fila no ecossistema; reusado pela billing |
| Canal de notificações (e-mail/push) | Inexistente | Produto | A V1 só emite o gatilho; o envio depende deste canal |

---

## Questões em Aberto

| # | Questão | Responsável | Prazo | Resposta / Decisão |
| --- | --- | --- | --- | --- |
| QA-01 | **V1 sem monetização é aceitável?** A V1 entrega o ciclo de vida do teste, mas não cobra; a conversão vem na fatia seguinte. | Produto/Negócio | Antes do início da V1 | ✅ **Sim, aceito.** V1 = trial-lifecycle; conversão/cobrança na fatia de Monetização. |
| QA-02 | Ao fim do teste **sem cartão**: **pausar** (recomendado) ou **cancelar**? | Produto | Antes da P0 iniciar | ✅ **Pausar.** `missing_payment_method: 'pause'`; novo status `pausado`, retomável e sem faturas. |
| QA-03 | Duração do teste: fixa em 14 dias ou variável por plano/campanha? (proposta: aceitar 1–30 dias) | Produto | Planejamento do sprint | ✅ **Variável 1–30 dias, padrão 14.** `trialDays` opcional, validado 1–30. |
| QA-04 | Quais **planos e preços** (`priceId`) entram no lançamento? Há diferença por país/moeda? | Produto | Antes da P0 ir ao ar | ⏳ **Pendente (Produto).** Não bloqueia o design (resolvido via `Plan.stripePriceId`); **bloqueia o go-live**. |
| QA-05 | Permitir **múltiplos testes** para o mesmo usuário/e-mail, ou bloquear para evitar abuso? | Produto | Antes da P0 ir ao ar | ✅ **Bloquear.** Um trial por usuário (anti-abuso); reavaliar com dados. |
| QA-06 | Comunicação de fim de teste: e-mail, push, in-app? Depende do canal de notificações. | Produto | Antes da P1 | ⏳ **Pendente (Produto), fora do escopo V1.** V1 só emite os gatilhos; meio de envio fica para a frente de notificações. |
| QA-07 | Estratégia de conformidade (LGPD/GDPR/SCA) quando a cobrança começar — confirmar requisitos por mercado-alvo. | Produto/Jurídico | Antes da Monetização | ⏳ **Pendente (Produto/Jurídico).** Endereçada na fatia de Monetização (recursos nativos do Stripe). |

---

## Riscos

| Risco | Probabilidade | Impacto | Mitigação |
| --- | --- | --- | --- |
| Expectativa de monetização não atendida na V1 | Média | Alto | Alinhar explicitamente (QA-01) que a V1 é trial-lifecycle; comunicar o roadmap da fatia de Monetização. |
| Abuso de testes repetidos (múltiplos trials por pessoa) | Média | Médio | Definir regra anti-abuso (QA-05): limitar trial por usuário/e-mail; reavaliar com dados. |
| Inconsistência de status se um evento do Stripe falhar | Média | Alto | Stripe como fonte da verdade; processamento com repetição automática e deduplicação; reconciliação por eventos. |
| Dependência do `identity` atrasar o início do trial | Média | Alto | Tratar a consulta de dados do usuário como pré-requisito do marco da V1; alinhar cronograma entre times. |
| Estado "sujo" ao fim do teste (faturas em aberto sem cartão) | Média | Médio | Definir comportamento explícito de fim de teste (QA-02); recomendação: pausar, evitando faturas pendentes. |
| Conformidade ao iniciar cobrança (SCA/impostos por país) | Média | Alto | Endereçar na fatia de Monetização usando recursos nativos do Stripe (SCA/3D Secure, multimoeda). |
