# Roadmap

The goal is a portfolio project: an AI agent in n8n that turns emails into tasks and reply drafts, where every action is done by a non-human identity (NHI), authorized, approved by a human and audited.

| Version | Theme | Done when |
|---------|-------|-----------|
| v0.1 | The agent works | An email to `quotes@` ends as a Monday task and an approved, sent reply, with an audit trail |
| v0.2 | The agent is guarded | n8n holds no credentials; every tool call goes through the gateway as an NHI with enforced policy |
| v1.0 | The portfolio is ready | Someone outside the project can understand, verify and reproduce it from the repo |

## v0.1: the agent works

Email source is `quotes@` through the gateway, reusing the NHI 1 identity chain already built. Mailpit catches outgoing mail, for development and evaluation only.

- [x] NHI 1 identity chain: Arc managed identity, non-exportable Key Vault key, client assertion, Exchange RBAC scoped to `quotes@`
- [x] Gateway reads the latest message (`python -m gateway.read_latest`), deployed to `/opt/dial-agent`, positive and negative tests recorded in [security-model.md](security-model.md)
- [x] Classification taxonomy: LLM output as JSON Schema in `schemas/classification.schema.json`, routing table in [classification.md](classification.md)
- [x] Gateway classifier: `Classifier` interface, `AnthropicClassifier` over Workload Identity Federation, schema validated in code, `python -m gateway.classify_latest` logs category and confidence only
- [x] Postgres schema: processed messages keyed by Message-ID, audit log
- [x] n8n polls the gateway every 5 minutes with an HMAC-signed request; n8n holds no tool credentials
- [x] Gateway dedupes by Message-ID in Postgres
- [x] Gateway creates the Monday task on an allowlisted board; `needs_review` and suspected injection go to a Discord card
- [ ] n8n: draft the reply with Claude
- [ ] n8n: human approval in Slack
- [ ] Send the approved reply: Mailpit in development, then Graph as `quotes@` with Application Mail.Send scoped by Exchange RBAC
- [ ] Every step writes to the audit log
- [ ] Eval set of sample emails, including prompt injection attempts

## v0.2: the agent is guarded

- [x] `hr@` shared mailbox outside NHI 1 scope, target of negative tests; JML itself is a separate project ([infra/exchange-hr-mailbox.ps1](../infra/exchange-hr-mailbox.ps1))
- [ ] Monday and Slack tokens read from Key Vault at runtime, kept in memory only
- [ ] All tool calls from n8n go through the gateway; n8n holds no tool credentials
- [ ] Gateway policy in code: allowed boards per NHI, NHI 1 never touches the JML board, deterministic pricing
- [ ] Gateway idempotency and audit for every action
- [ ] Gateway runs as a systemd service under `svc-dial-agent`
- [ ] Negative tests per layer, including a prompt injection that tries to reach the JML board

## v1.0: the portfolio is ready

- [ ] README: problem, architecture diagram, security model, how to run
- [ ] Evidence of positive and negative tests, with personal data redacted
- [ ] Short demo (video or GIF) of an email going end to end
- [ ] Threat model and design decisions write-up
- [ ] Tag `v1.0`

Each version is tagged in git when its checklist is complete.
