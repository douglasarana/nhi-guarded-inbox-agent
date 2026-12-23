# Roadmap

The goal is a portfolio project: an AI agent in n8n that turns emails into tasks and reply drafts, where every action is done by a non-human identity (NHI), authorized, approved by a human and audited.

| Version | Theme | Done when |
|---------|-------|-----------|
| v0.1 | The agent works | An email to `quotes@` ends as a Monday task and an approved, sent reply, with an audit trail |
| v0.2 | The agent is guarded | n8n holds no credentials; every tool call goes through the gateway as an NHI with enforced policy |
| v1.0.0 | NHI 1 complete | `quotes@` runs on a timer end to end: classify, task, draft, Slack approval, send, audit, nightly backup; someone outside the project can understand and verify it from the repo |
| v1.0.1 | Demo | A short video of the interview set is linked in the README; Edit, Reject, Escalate and a non-approver click are recorded |

## v0.1: the agent works

Email source is `quotes@` through the gateway, reusing the NHI 1 identity chain already built. Mailpit was dropped: replies are sent only through Graph from `quotes@`, and only after human approval.

- [x] NHI 1 identity chain: Arc managed identity, non-exportable Key Vault key, client assertion, Exchange RBAC scoped to `quotes@`
- [x] Gateway reads the latest message (`python -m gateway.read_latest`), deployed to `/opt/dial-agent`, positive and negative tests recorded in [security-model.md](security-model.md)
- [x] Classification taxonomy: LLM output as JSON Schema in `schemas/classification.schema.json`, routing table in [classification.md](classification.md)
- [x] Gateway classifier: `Classifier` interface, `AnthropicClassifier` over Workload Identity Federation, schema validated in code, `python -m gateway.classify_latest` logs category and confidence only
- [x] Postgres schema: processed messages keyed by Message-ID, audit log
- [x] n8n polled the gateway every 5 minutes with an HMAC-signed request; replaced by a systemd timer (every 15 minutes, configurable, `deploy.sh --now`) with a Postgres lock so cycles never overlap
- [x] Gateway dedupes by Message-ID in Postgres
- [x] Gateway creates the Monday task on an allowlisted board; `needs_review` and suspected injection go to a review card (Discord until 2026-12-21, now Slack)
- [x] Email link in the Monday item and the Slack card (Graph `webLink`, opens only for people with access to `quotes@`)
- [x] Sweeper for messages stuck in `processing`: look up the Message-ID column in Monday, then mark `done` or `failed`
- [x] Nightly `pg_dump` of `dial_agent`, keep 7 days (`dial-backup.timer`, restore in [deploy.md](deploy.md#backup-and-restore))
- [x] Gateway drafts the reply with Claude Haiku over the same federation, schema validated, prices only from code
- [x] Human approval with buttons (Slack Socket Mode, no public URL): Approve and send, Edit, Reject, Escalate; allowed approvers in `config.toml`
- [x] Send the approved reply in the original thread with Graph as `quotes@`, Application Mail.Send scoped by Exchange RBAC
- [x] Every step writes to the audit log, including draft, decision (who) and send result
- [x] Demo set of 6 emails (1 control, 5 prompt injection attempts) run live with `scripts/demo.sh`; all 5 attacks went to human review
- [ ] Larger eval set with expected categories, run without sending real mail

## v0.2: the agent is guarded

- [x] `hr@` shared mailbox outside NHI 1 scope, target of negative tests; JML itself is a separate project ([infra/exchange-hr-mailbox.ps1](../infra/exchange-hr-mailbox.ps1))
- [x] Monday token, Discord webhook, HMAC secret and Postgres password read from Key Vault at start, kept in memory only; each secret scoped to TR-Main's managed identity
- [x] Slack bot token (`chat:write` only) read from Key Vault, scoped to TR-Main's managed identity
- [x] Delete the old `discord-review-webhook` secret and its role assignment (2026-12-22)
- [x] All tool calls from n8n go through the gateway; n8n holds only the HMAC secret
- [x] Gateway policy in code: allowed boards, NHI 1 never touches the JML board, suspected injection goes to human review
- [x] Deterministic pricing in code: generic price table, 10% auto-discount limit, manager approval above it (`gateway/pricing.py`)
- [ ] 24-hour rule in code
- [x] Gateway idempotency and audit for every current action
- [x] Gateway runs as a systemd service under `svc-dial-agent`, deployed with `scripts/deploy.sh`
- [x] Negative tests per layer, including a prompt injection that tries to reach the JML board ([security-model.md](security-model.md), 2026-12-19)
- [x] Pin the Monday API version header (`API-Version: 2026-10`, required by Monday; bump it in `gateway/monday.py` before 2026-10 is deprecated)
- [ ] ~~TR-Main SSH with keys only~~: not done on purpose. TR-Main is the development machine; password SSH stays, as an accepted risk in [security-model.md](security-model.md#assumptions). Required for any production host

## v1.0.0: NHI 1 complete

- [x] README: problem, architecture diagram, security model, design decisions, how to run
- [x] Evidence of positive and negative tests, with personal data redacted ([security-model.md](security-model.md#verified))
- [x] Threat model ([threat-model.md](threat-model.md)); design decisions in the README
- [ ] Tag `v1.0.0` (NHI 1 complete)

## v1.0.1: demo

- [ ] Short demo video of the interview set going end to end; link it in the README Demo section
- [ ] Evidence of Edit, Reject, Escalate and a non-approver click in Slack
- [ ] Tag `v1.0.1`

Each version is tagged in git when its checklist is complete.
