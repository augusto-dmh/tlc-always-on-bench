# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the documents in docs/ and the skills in .agents/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

ould not run in this sandbox.

## What I built

- **Start a trial:** `POST /subscription/trial` takes `{ priceId, trialDays? }`. `trialDays` is 1–30 and defaults to 14. It creates a Stripe subscription with no payment method and `missing_payment_method: 'pause'`.
- **One trial per user:** any existing subscription, including a cancelled one, returns `409` along with the existing subscription.
- **Safe to retry:** the Stripe customer and subscription calls use idempotency keys. If Stripe or Identity is down, the user gets a clear `503` or `502` and nothing is stored. A retry then succeeds without duplicates.
- **See status:** `GET /subscription/me` returns `{ hasSubscription, subscription }`. The subscription includes the status, `trialEndsAt` and `cancelAtPeriodEnd`.
- **Cancel:**
  - The existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` now call Stripe first for Stripe-backed subscriptions.
  - Someone else's subscription returns `404`, and Stripe is not called.
  - Subscriptions created before this change (no Stripe id) keep their old behaviour.
- **Webhook:** `POST /stripe/webhook` does the following:
  - It checks the Stripe signature and skips events it has already applied.
  - It ignores an event older than the last one applied.
  - It copies the Stripe subscription state onto the local subscription.
  - A trial ending without a card becomes the new `Paused` status. That status gives no access and can be cancelled or reactivated.
- **Events for other modules:** `billing.subscription.status-changed` and `billing.subscription.trial-ending`. The second comes from Stripe's `trial_will_end`, which fires 3 days before the end. Nothing listens to them yet, since the notifications channel doesn't exist.
- **Data:** `Plan.stripePriceId`, three Stripe columns on `Subscription`, and a `BillingStripeEvent` table. The migration was generated with `nx db:generate billing`.

## Decisions I made

- **Official `stripe` SDK (v23):** I added it to `package.json`. I added the `yarn.lock` entry by hand, because yarn also pruned unrelated entries.
- **User email and name:** these come from Identity's GraphQL `getProfile`, called with the caller's own token. Identity has no REST endpoint, and the PRD lists this as a dependency still to implement.
- **Shared code changes:**
  - The auth guard now stores the access token in the request context.
  - `HttpClient` has a `post` method.
  - `createNestApp` enables `rawBody`.
  - `billing-api` enables `rawBody` in `main.ts`, because the webhook needs the raw body.
- **Response change:** `SubscriptionResponseDto` gained `cancelAtPeriodEnd`. I updated the one existing test that asserted the exact response.
- **Config:** three new variables, `BILLING_STRIPE_SECRET_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET` and `BILLING_IDENTITY_API_URL`. I added placeholder values to both `.env.local` files. Real keys are needed for staging.

## Things to know

- **No dependencies at the start:** `node_modules` didn't exist, despite the task saying it was installed. I installed from the lockfile with `--ignore-scripts`.
- **Identity tests can't run here:** bcrypt's native binding needs downloads that are blocked, so the identity unit and e2e suites fail to load. Nothing I changed touches bcrypt. They should pass in a normal environment, but I couldn't confirm that.
- **Still open from the PRD:**
  - **QA-04 (plans and prices):** nothing seeds `Plan.stripePriceId`, so it blocks go-live.
  - **QA-06 (how users get notified):** only the trigger events are emitted, as the PRD allows for V1.
  - **Out of scope:** card collection, paid conversion and dunning are excluded, as the PRD says.
- **Known edge case:** if the customer-creation idempotency key (24h) expires between retries, a second Stripe customer could be created for the same user.

I documented the endpoints and config in `package/billing/README.md`. The commit used a placeholder git identity (passed with `-c`), because none was configured.

The code reviewer answered:

unique index and returns 500, which makes Stripe retry noisily.
   - Fix: insert the event with `ON CONFLICT DO NOTHING` first and branch on the result.
   - Also, `processEvent` is a `private` method with `@Transactional`, called through `this`. It works today because the decorator patches the prototype. A comment, or making the method public, would stop someone breaking it.

5. **`subscription.service.ts` (cancelSubscription): the Stripe call happens inside the DB transaction, and cancel is not idempotent (medium).**
   - The state-machine transition throws first if the subscription is already Cancelled. If Stripe cancels but the local commit then fails, a retry gets 400 even though Stripe is already cancelled.
   - The Stripe call also holds a DB transaction open for up to 10s × 3 attempts.
   - Fix: treat an already-cancelled Stripe subscription as success, and keep the Stripe call outside the transaction where possible.

6. **`subscription-stripe-sync.service.ts` (copyStripeState): status is assigned directly, so the state machine is bypassed (low/medium).**
   - The state machine forbids Paused→Trialing, but the sync can do it. There is no logging or alert when Stripe reports a transition the machine would reject.
   - That may be intended, since Stripe is the source of truth. If so, document it and log unexpected transitions.
   - `incomplete` maps to Inactive and `unpaid` maps to Suspended, with no tests for the Inactive case. The unit test list also omits `incomplete`.

7. **`package.json` and `yarn.lock`: the stripe entry was added by hand (medium, process).**
   - The `stripe@23.2.0` integrity hash was written manually. `node_modules/stripe` is at 23.2.0, but I couldn't verify the hash offline (`yarn install --frozen-lockfile --offline` fails).
   - A wrong hash breaks `yarn install --frozen-lockfile` in CI.
   - Fix: regenerate the lockfile with a real `yarn install` in a networked environment, even if that reorders other entries. Prune noise in a separate commit.

8. **`SubscriptionService.processTrialExpiry` now throws for Stripe subscriptions (low).**
   - It has no callers in the repo, so nothing breaks today. But any future scheduler will get a 400 for every Stripe subscription. Remove it or make it a no-op.

9. **Shared-code changes need tests or notes (low).**
   - `createNestApp` now enables `rawBody` for every e2e suite.
   - `AuthGuard` now stores the raw access token in the request context, which widens where a bearer token can leak (logs, error serializers). Make sure nothing dumps the CLS contents.
   - The new `HttpClient.post` has no unit test.
   - Identity's `getProfile` is called over GraphQL with the user's own token. That works, but it is a cross-module HTTP call back into the monolith. Make that dependency explicit and add a timeout and retry policy in the README.

10. **Webhook e2e coverage gaps (low).**
    - Missing cases:
      - an out-of-order API-versus-webhook sequence (see item 1)
      - concurrent duplicate delivery
      - a `trial_will_end` event for an unknown subscription
      - a signature with an old timestamp (tolerance)
      - `GET /subscription/me` for a Paused subscription
    - The "ignores older event" test only covers webhook versus webhook.

11. **Config and secrets (low).**
    - `BILLING_STRIPE_SECRET_KEY` and `BILLING_STRIPE_WEBHOOK_SECRET` are now required at boot for `BillingModule`. Deployment docs and CI env need them.
    - A fake `sk_test_...` committed in `.env.local` is acceptable for tests, but note it clearly.

12. **Migration (low).**
    - It rewrites the status enum with a rename-and-recreate. That is fine for generated output, but the `ALTER COLUMN ... TYPE` rewrites the whole Subscription table under lock. Note this for production.
    - The unique index on `Plan.stripePriceId` allows multiple NULLs, so QA-04 still needs a seed or backfill.

Items 1–5 should be fixed before approval. Item 7 needs a proper lockfile regeneration.

**CHANGES REQUESTED**

The QA specialist answered:

(11, 22, 90 tests). **identity fails** (2 suites, 0 tests run). |

**Identity failure:** every identity suite fails to load with `Cannot find module .../bcrypt/lib/binding/napi-v3/bcrypt_lib.node`. I ran the identity unit suite on the baseline commit `deb34ae` and it fails the same way. So this is not caused by the change, but it also means Identity is unverified. That matters because the change touches `AuthGuard`, `createNestApp` and `HttpClient`, which Identity can reach.

### Scenarios covered by passing tests
- **Start trial:**
  - The default 14 days and an explicit 30 days both work.
  - The Stripe request has no payment method and `missing_payment_method: 'pause'`.
  - The Stripe ids are stored.
  - Invalid `trialDays` (0, 31, 1.5, "ten") return 400.
  - A missing `priceId` returns 400.
  - A missing token returns 401.
  - An unknown price returns 404.
- **One trial per user:** an existing Trialing, Active or Cancelled subscription returns 409 with the existing subscription, and Stripe is not called.
- **Failures and retry:**
  - Stripe being down returns 503 and stores nothing. A retry then creates exactly one subscription.
  - Identity being down returns 503 without calling Stripe.
  - The idempotency keys are sent.
- **`GET /subscription/me`:** covers no subscription, an existing one, another user's data not shown, and no token.
- **Cancel:**
  - Cancel and schedule-cancel call Stripe first.
  - Someone else's subscription returns 404 with no Stripe call.
  - A Stripe failure leaves the local status unchanged.
  - A Paused subscription can be cancelled.
- **Webhook:**
  - A bad or missing signature returns 400.
  - Trialing to Paused is applied and the status-change event is emitted.
  - `active`, `past_due` and `canceled` map to the right local statuses.
  - `customer.subscription.deleted` is handled.
  - An outside scheduled cancellation is reflected.
  - A redelivered event is applied once.
  - An older event is ignored.
  - `trial_will_end` emits the trial-ending event.
  - A `created` event creates the local subscription.
  - Foreign subscriptions and unhandled event types are acknowledged and ignored.
- **State machine:** Trialing to Paused, Paused to Active and Paused to Cancelled are allowed. Paused to Trialing is rejected. Paused gives no access.

### Defects
None confirmed by execution.

**Suspected, from code reading only (I didn't reproduce it):** the API cancel paths (`SubscriptionService.cancelSubscription` and `scheduleCancel`) call `applyToExisting` without an event timestamp. They therefore leave `lastStripeEventAt` unchanged, so the stale-event guard doesn't cover them.
- **Steps:** cancel through the API, then let a webhook for an earlier Stripe event arrive late, for example a `customer.subscription.updated` with status `trialing`.
- **Expected:** the late event is ignored.
- **Likely actual:** the local status goes back to Trialing and a status-changed event fires. It would be corrected when the later `deleted` event arrives, so the effect is temporary.

### Scenarios with no test coverage
- The suspected stale-event case above.
- Two simultaneous webhook deliveries of the same event, which would hit the unique-index conflict.
- Two simultaneous `POST /subscription/trial` requests from the same user.
- The customer idempotency key expiring after 24 hours, which the colleague noted could create a duplicate Stripe customer.
- A real `/stripe/webhook` request through `billing-api` with `rawBody: true` in `main.ts`. The e2e tests use `createNestApp`, which sets `rawBody` separately. The build compiles, but I didn't start the app.
- Migration `down()` and the data migration of existing Subscription rows.
- Subscriptions created before this change (no Stripe id) on the cancel paths, beyond the existing lifecycle tests that still pass.
- `invoice.*` and `payment_failed` events, which are out of scope.
- Nothing seeds `Plan.stripePriceId` (QA-04), so no real plan can be used for a trial yet.

**FAILED**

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
