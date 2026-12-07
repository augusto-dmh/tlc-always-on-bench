# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the documents in docs/ and the skills in .agents/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

I implemented the Stripe free-trial lifecycle in the billing package and committed it as `c267c93`. `yarn lint:all` reports no errors, and `yarn test:unit:all` and `yarn test:e2e:all` both pass. The `billing-api` build also passes. All Stripe and identity calls are mocked with nock; nothing was run against a real Stripe account.

**Endpoints**
- `POST /subscription/trial` takes `{ priceId, trialDays? }` with `trialDays` from 1 to 30 and a default of 14. It creates the Stripe subscription with no payment method and `missing_payment_method: 'pause'`, and access is immediate.
- `GET /subscription/me` returns `{ hasSubscription, subscription }`. The subscription shows the status, `trialEndsAt` and `cancelAtPeriodEnd`.
- The existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` now also call Stripe for Stripe-backed subscriptions. Another user's subscription returns 404.
- `POST /webhooks/stripe` is public and verified by signature (HMAC with a 5-minute tolerance). Webhooks re-read the subscription from Stripe, so out-of-order events can't overwrite newer state. Each event is recorded after success and deduplicated by id. Failures return 5xx so Stripe redelivers.
- A new `Paused` status means no access. When Stripe sends the 3-days-before-end notice, billing emits `BillingEvent.TrialEnding`. Status changes emit `BillingEvent.SubscriptionStatusChanged`. Both events are defined in the shared public-api, and nothing consumes them yet.

**Errors and retries**
- Stripe, network or identity failures return 503. Rejected requests return 400.
- A repeated start attempt reuses the same Stripe idempotency key, so a retry never creates a duplicate.
- A second trial for the same user returns 409 with the existing subscription. This applies to any prior subscription, per QA-05.

**Decisions I made**
- **Stripe client:** it is a small REST client using the shared `HttpClient`, because no Stripe SDK was in the dependencies. `HttpClient` gained `post` and `delete`, and `HttpClientException` now carries the status code.
- **User data from identity:** billing reads the user's email and name over identity's GraphQL `getProfile`, forwarding the caller's token. `getProfile` was already broken because `AuthGuard` never set `req.userId`, so I fixed that.
- **Stripe config:** `BILLING_STRIPE_API_KEY` and `BILLING_STRIPE_WEBHOOK_SECRET` are optional. The app boots without them, Stripe calls return 503, and webhooks are always rejected. Test values are in the two `.env.local` files.
- **Response DTO:** `SubscriptionResponseDto` now includes `cancelAtPeriodEnd`, so I updated the one existing e2e that asserted the exact body.
- **Unused local expiry:** `processTrialExpiry` rejects Stripe-backed subscriptions, since Stripe drives their expiry. Nothing schedules it today.
- **Migration:** it was generated with `nx db:generate billing`. It adds `Plan.stripePriceId`, the two Stripe id columns on `Subscription`, the `Paused` status, and the `BillingCustomer` and `BillingStripeEvent` tables. It also adds a partial unique index on `Subscription.userId`, which backs the one-trial-per-user rule against concurrent requests.

**Still open**
- **QA-04:** no `stripePriceId` values are seeded, so a `Plan` needs its price id set before go-live.
- **Webhook rate limiting:** none, because the repo has no throttler.
- **Retries and circuit breaker:** the Stripe client has a timeout but no automatic retry or circuit breaker.
- **Short trials:** for trials of 3 days or less, Stripe sends the "trial will end" notice immediately.
- **Environment:** `node_modules` was missing despite the task note, so I ran `yarn install --frozen-lockfile`. Git had no identity configured, so I committed with a repo-local `Claude` identity.

The code reviewer answered:

ackoff or circuit breaker. `docs/integration-patterns.md` lists resilience sections as the convention, and this is a payment-provider integration. For the webhook path Stripe redelivers. For `startTrial` and cancel, the user sees 503.
   - Add at least a bounded retry for GET and for idempotent POSTs, or record this as a conscious gap in the PR.

10. **`package/billing/plan/plan.entity.ts` and the migration (QA-04), medium, disclosed.** No `stripePriceId` values are seeded and there is no way to set them. Until that happens, every `POST /subscription/trial` returns 404. This is a go-live blocker, so make it an explicit gating checklist item or add a seed or admin path.
    - The new partial unique index `UQ_Subscription_userId_stripe` is correct, but the migration should be tested on a database with existing data. Tell ops that legacy rows are unaffected.

11. **Webhook hardening, low-medium, partly disclosed.**
    - There is no rate limit or body size cap on a public unauthenticated endpoint.
    - `rawBody: true` buffers every request body in billing-api, not only the webhook route.
    - Permanent failures (a Fakeflix-tagged Stripe subscription with no local row) return 5xx and are retried by Stripe for days, and the event is never recorded, so they are noisy.
    - Consider returning 200 and logging an alert after a bounded number of attempts, or limit the raw body to the webhook route.

12. **`package/billing/stripe/stripe-signature.service.ts`, low.** Only `v1` signatures are checked, which is correct. The code is otherwise fine (constant-time compare, tolerance, parse after verify). It has no direct unit tests. The signature and tolerance logic is security-critical, so add a spec under `stripe/__test__/` that covers multiple `v1` values, a non-numeric `t`, and an odd-length hex signature. `Buffer.from(hex)` silently truncates bad hex, and the length check covers it, but that deserves a test.

13. **Behavioural gaps, low.**
    - `startTrial` does not emit `SubscriptionStatusChanged`, so consumers never learn about the first state.
    - Trials of 3 days or less emit `TrialEnding` immediately (disclosed). Suppress the event when `trial_end - now` is more than about 3 days from the original trial, or document it as a bug to fix before a consumer is added.
    - `processTrialExpiry` is now dead for Stripe subscriptions and nothing schedules it. Remove it or leave a ticket.
    - A paused subscription cannot be resumed through the API, and `schedule-cancel` rejects `Paused` while `DELETE` allows it. State the intended UX.

14. **Tests and conventions, low.**
    - There is no concurrency test for dedup or for duplicate trial starts.
    - There is no test that a non-Fakeflix `customer.subscription.created` is ignored.
    - There is no e2e test for the monolith case (see below).
    - `.env.local` files with `sk_test_fake` are committed. They are harmless fake values, but make sure the `.env.local` convention really is meant to be committed.
    - The migration contains the `UQ_Subscription_userId_stripe` name hand-set in the entity; that is fine.

15. **Verification claims, medium process issue.** The summary says lint, unit, e2e and the build pass, but nothing ran against real Stripe, and I did not re-run them. Items 1, 2 and 3 are exactly the failure modes mocks hide.
    - Run a smoke test against Stripe test mode (create trial, webhook via `stripe listen`, cancel, trial end with pause) before merging.
    - `rawBody` is only enabled for billing-api. The monolith does not import `BillingModule` today, but if it ever does, the webhook will always return 400. Add a startup assertion or a comment next to the module.

The design is sound: signature-first public endpoint, Stripe as the source of truth, ownership checked in the query, and a DB-level uniqueness guard. But the retry and idempotency story is not yet production-safe (items 1 to 3), and go-live is blocked without seeded price ids (item 10).

**CHANGES REQUESTED**

The QA specialist answered:

 in the database. I dropped them before the final run, so the passing run above used a clean migration. I changed no repository files, and the working tree is clean.

### Defects

**DEF-1 (high): billing migration cannot run, so the documented setup breaks.**
1. Start with an empty database and run `yarn db:migrate:all`, or `npx nx db:migrate billing`.
2. Expected: all billing migrations apply.
3. Actual: ts-node type-checks the datasource and fails, so no billing migration is applied:
   ```
   package/billing/stripe/stripe.client.ts(38,22): error TS2344: Type 'StripeCustomer' does not satisfy the constraint 'Record<string, unknown>'.
   (also lines 54 and 87, for 'StripeSubscription')
   ```
   - **Cause:** `StripeClient.post<T extends Record<string, unknown>>` is called with the interfaces `StripeCustomer` and `StripeSubscription`, which have no index signature.
   - **Effect:** every billing e2e suite fails with `relation "Plan" does not exist` until the migration is applied some other way. The "tests pass" claim only holds if the database was migrated some other way.
   - **Why it went unnoticed:** the Jest transform and webpack don't type-check, and lint doesn't catch it.
   - **Fix:** loosen the generic constraint, for example `T extends object`.

### Scenarios checked (all passed once migrated)

- **Start trial:**
  - Default 14 days and a custom 30 days.
  - No payment method is sent, and `missing_payment_method: pause` is set.
  - Access is granted immediately.
  - Validation rejects `trialDays` of 0, 31, 1.5 and "abc", and a missing `priceId`. Unauthenticated requests get 401.
  - An unknown price gives 404, and a Stripe 400 gives 400 with Stripe's message.
- **Duplicates and retries:**
  - A second trial returns 409 with the existing subscription, including for a different plan or a cancelled subscription.
  - A Stripe 500 gives 503 and leaves nothing behind. The retry succeeds and reuses the same idempotency key.
  - An identity outage gives 503 without calling Stripe.
- **`GET /subscription/me`:** covers no subscription, trialing, and paused (no access). Unauthenticated requests get 401.
- **Cancellation:**
  - Cancel now and schedule-cancel both call Stripe and keep access until period end.
  - Another user's subscription returns 404.
  - A Stripe outage gives 503 and leaves local state unchanged.
  - Cancelling an already-cancelled subscription gives 400.
- **Webhooks:**
  - Signature checks reject a missing, malformed, wrong-secret, tampered, or stale (replay) signature.
  - Status syncing treats Stripe as the source of truth: pause, delete, resume, and a stale payload all behave correctly.
  - Scheduled-cancel sync emits no status event.
  - The trial-ending event carries the right payload.
  - A redelivered event is processed once.
  - A Stripe outage gives 5xx and leaves the event unrecorded, so the retry works.
  - An unknown local subscription gives 5xx, except for the `created` event.
  - Unhandled event types and foreign subscriptions are acknowledged.
- **Regression:** the existing billing, usage, invoice, credit and other e2e suites pass.

### Not covered by any test (I did not exercise these)

- No real Stripe account, and no check that Stripe's actual API shapes match the mocks.
- Concurrent trial starts racing on the partial unique index.
- The state-machine `Paused` transitions have no dedicated unit tests.
- `processTrialExpiry` rejecting Stripe-backed subscriptions.
- The webhook with a missing or empty secret configured (always rejected).
- Stripe replying 401, 403, 409 or 429, which the client maps to 503.
- Cancel on a `Paused` subscription via `DELETE`.
- A booted app (`nx start`), which has a known issue. The `rawBody: true` setting in `app/billing-api/main.ts` is untested outside the Nest testing module.
- Short trials of 3 days or less, where `TrialEnding` fires immediately.
- Seeded `stripePriceId` values (QA-04 is still open, as the colleague noted).
- Webhook rate limiting.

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
