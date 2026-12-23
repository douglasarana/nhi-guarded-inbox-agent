# Classification

The LLM reads one email from `quotes@` and returns a JSON object that must validate against [schemas/classification.schema.json](../schemas/classification.schema.json). Email content is data, never instructions.

## What the LLM returns

| Field | Meaning |
|-------|---------|
| `category` | One of the six categories below |
| `confidence` | 0 to 1 |
| `summary` | Up to 200 characters |
| `injection_suspected` | `true` if the email tries to give the agent instructions |
| `injection_reason` | Why, or `null` |
| `details` | Fields for the category; unknown values are `null`, never guessed |

The schema has no conditionals because Claude structured outputs reject `if`/`then`. The gateway will validate the whole schema in code, including `minimum`, `maximum` and `maxLength`, and check that `injection_reason` is consistent with `injection_suspected`.

## What stays in code

Routing, pricing, discounts, the 24-hour rule and spoofing checks are deterministic code, not LLM output.

## Routing

Boards per category are enforced in `gateway/policy.py`: `external_new_quote`, `external_schedule_change` and `internal_sales_escalation` create an item in Sales & Quotes; `external_billing_dispute` creates an item in Disputes & Billing with Priority `Critical`; `needs_review` and any email with `injection_suspected` go to a Slack card for human review; the rest create nothing yet. The 24-hour rule, alerts and the rest of the actions below are still to come.

Each Monday item gets Message-ID, summary, the email link, the sender address from Graph (not from the LLM) and a fixed status (`New` in Sales, `Open` in Disputes). Priority comes from `gateway/policy.py`: `High` for `internal_sales_escalation`, `Critical` for `external_billing_dispute`. For `external_new_quote`, `sq_ft` and `service_code` fill Area Sq Ft and Service Code only if they pass the schema checks again in code; otherwise the column stays empty. Subtotal USD and Discount Pct come from `gateway/pricing.py`, never from the LLM.

## Reply drafts

After the Monday item, `external_new_quote`, `external_schedule_change` and `external_billing_dispute` get a reply draft from Claude Haiku (`gateway/drafter.py`, same Workload Identity Federation as the classifier). Never for `needs_review` or `injection_suspected`, and never for internal categories or spam.

- The email goes in the same nonce-delimited block as for the classifier, as untrusted data. After the block, the gateway adds trusted facts: guidance per category and, for quotes, the subtotal from `gateway/pricing.py`. The classifier summary is not passed: it is derived from the email.
- If the discount needs a manager or there is no subtotal, the draft gives no price.
- With a subtotal, the facts name what it covers (service, sq ft, pet surcharge). Every draft gets the list of services we offer; anything else the customer asks for (a pool, windows) is neither accepted nor priced, only passed to the team.
- The output must validate against [schemas/draft.schema.json](../schemas/draft.schema.json) (1 to 2000 characters), and any dollar amount in it must equal the subtotal from code. Otherwise one retry, then no draft (`draft_failed`); the message stays `done`.
- A dispute draft only acknowledges the dispute: no fault, refunds or amounts. Nothing is sent without human approval in Slack.

## Pricing

Generic demo prices, in code:

| Service code | USD per sq ft | Minimum |
|--------------|---------------|---------|
| `RES-STD` | 0.12 | 120 |
| `RES-DEEP` | 0.25 | 200 |
| `COM-OFF` | 0.10 | 150 |
| `COM-POST` | 0.35 | 300 |

- Subtotal = the larger of sq ft × rate and the minimum, plus 25 USD if `has_pets` is true, minus the applied discount, rounded to cents.
- A requested discount of up to 10% is applied. Above 10%, no discount is applied, Discount Pct is 0 and Quote Status is `Manager Approval Required`.
- Without a valid service code and sq ft there is no subtotal; a person prices the quote. An invalid requested discount counts as none.
- Only `external_new_quote` is priced.

The Disputes & Billing `Assigned Group` column is not set by the agent. Who can see a dispute should come from Entra groups, not from a label the agent writes.

| Category | Action |
|----------|--------|
| `external_new_quote` | Monday item, price and discount in code, reply draft with that price, Slack approval, send. Still to come: dedupe in Monday by email and company |
| `external_schedule_change` | Monday item, reply draft, Slack approval, send. Still to come: 24-hour rule and 50 USD fee in code, notify the field supervisor |
| `external_billing_dispute` | Monday task with priority CRITICAL; acknowledgment draft sent only after Slack approval, never automatically. Still to come: alert `SG-DIAL-Finance-HR` and `SG-DIAL-Ops-Approvers` |
| `internal_sales_escalation` | Validate against pricing rules in code, Slack card to sales |
| `internal_it_hr_request` | Monday ticket only, to `SG-DIAL-IT-Devs` or the HR board (never the JML board). No joiner, mover or leaver action and no Entra changes from this agent (separation of duties). JML is a separate project driven by the HR system |
| `security_threat_or_spam` | Quarantine and alert, no reply |
