# nhi-guarded-inbox-agent

An AI agent that turns emails to a shared mailbox into Monday tasks and reply drafts, where every action is taken by a non-human identity (NHI), authorized with least privilege, approved by a person and audited.

The demo company is a cleaning business. Its `quotes@` mailbox gets quote requests, schedule changes, billing disputes, internal requests, spam, and emails written to manipulate an AI. The agent classifies each email with Claude, files a task on the right board, prices quotes in code, drafts a reply, and sends it only after someone approves it in Slack.

## Demo

<!-- VIDEO: paste the video link or embed here -->

*Video coming soon.*

Run it yourself on the host: `scripts/demo.sh --set interview` sends five emails (a quote, a schedule change, a billing dispute, an IT request and a prompt injection) and prints what happened to each one. See [demo/emails](demo/emails/README.md).

## How it works

```mermaid
flowchart LR
    sender([Customer email]) --> mailbox[(quotes@<br/>Exchange Online)]
    subgraph host[TR-Main, Azure Arc]
        timer[systemd timer<br/>every 15 min] -->|HMAC-signed request| gateway[Gateway<br/>svc-dial-agent]
        gateway --> db[(Postgres<br/>dedupe, drafts,<br/>append-only audit)]
        backup[nightly pg_dump] --> db
    end
    gateway -->|certificate assertion<br/>signed in Key Vault| entra[Entra ID]
    gateway -->|read Inbox, reply<br/>Exchange RBAC: quotes@ only| mailbox
    gateway -->|Workload Identity Federation<br/>no API key| claude[Claude Haiku<br/>classify and draft]
    gateway -->|allowlisted boards| monday[Monday.com]
    gateway <-->|draft card, Socket Mode buttons| slack[Slack]
    slack --- approver([Approver])
    gateway -->|secrets at start| kv[Azure Key Vault]
```

1. A systemd timer runs one cycle every 15 minutes as `svc-dial-agent`; a Postgres lock keeps cycles from overlapping.
2. The gateway reads the latest messages in the `quotes@` Inbox through Microsoft Graph, as NHI 1.
3. Each message is claimed by Message-ID in Postgres, so nothing is processed twice.
4. Claude Haiku classifies it into one of six categories. The output is validated against a JSON Schema; the email is data, never instructions. A suspected prompt injection goes to a Slack review card and nothing else happens.
5. A table in code picks the Monday board. The model never names a board, and the JML (HR access) board is never used.
6. Quotes are priced in code. A discount over 10% needs a manager.
7. Claude drafts a reply from the email plus trusted facts given by the code: the price, what it covers, the services we offer. A draft with any other dollar amount is rejected.
8. The draft appears in Slack with Approve and send, Edit, Reject and Escalate. Only allowlisted Slack users can act.
9. On approval the gateway replies in the original thread through Graph, from `quotes@`, to the original sender.
10. Every step is written to an append-only `audit_log`: classification, task, draft, decision (who and when), send result.

## Security model

Four independent layers, each stopping a different attack. Details and evidence: [docs/security-model.md](docs/security-model.md). Attacks and accepted risks: [docs/threat-model.md](docs/threat-model.md).

| Layer | Control | Stops |
|-------|---------|-------|
| Linux | Only `svc-dial-agent` can use the host's managed identity; code is root-owned and read-only for it | Another local user acting as the agent |
| Azure | The NHI's certificate key is non-exportable in Key Vault; each secret is readable only by the host's managed identity | Stolen code or config run elsewhere |
| Entra and Exchange | Zero Graph permissions; Mail.Read and Mail.Send through Exchange RBAC, scoped to `quotes@` | A stolen token reading or sending as another mailbox |
| Gateway | HMAC-signed requests, board allowlist, prices in code, injection to human review, nothing sent without approval | Prompt injection triggering actions; anyone calling the gateway |

There is no Claude API key: the host's Entra token is exchanged through Workload Identity Federation for a 10-minute Anthropic token, and the gateway refuses to start if an API key is set.

## Design decisions

- **One gateway as the only door.** All tools sit behind one process with policy in code. The scheduler (and earlier n8n) only holds an HMAC key that can ask for "process `quotes@`"; it cannot pick boards, read mail or send it.
- **Exchange RBAC for Applications instead of Graph permissions.** Graph `Mail.Read` or `Mail.Send` in Entra would cover every mailbox in the tenant. Exchange RBAC scopes them to one mailbox, and `Test-ServicePrincipalAuthorization` proves it.
- **Certificate in Key Vault, Workload Identity Federation for Claude.** No secret that authenticates the agent exists on disk or in the repo.
- **The model chooses, code decides.** Claude picks a category and writes text. Boards, prices, discounts, recipients and whether anything is sent are decided in code or by a person.
- **A person approves every reply.** Drafts save time; approval keeps the company's name, prices and promises under human control. A failed send is never retried automatically, so nothing goes out twice.
- **Small and boring.** Python stdlib HTTP server, `httpx`, `psycopg`, `jsonschema`, the Anthropic SDK and `slack_sdk` for Socket Mode. No public URL: Slack buttons arrive over Socket Mode.

## What works and what does not

Verified on the host on 2026-12-23, with evidence in [security-model.md](docs/security-model.md#verified):

- End to end: email, classification, Monday task, draft with the price from code, Slack approval, reply in the original thread, audit trail.
- 5 of 5 prompt-injection emails went to human review with no task and no draft.
- NHI 1 cannot read or send as `hr@`.
- Unsigned, stale and replayed requests are rejected; nightly backup restored with matching row counts.

Known limits:

- Microsoft blocks outbound internet mail from this new `.onmicrosoft.com` tenant (`550 5.7.708`). Replies are delivered inside the tenant; external delivery needs a custom domain.
- Still to come: the 24-hour rule and fee for schedule changes, alerts to Finance and Ops groups, customer dedupe in Monday, a larger evaluation set.
- Bugs found in real runs and fixed: the reader also listed Sent Items and processed the agent's own reply; reply paragraphs were joined.

## Run it

The gateway runs on a Linux host registered in Azure Arc, with Postgres in Docker. Prerequisites, first-time setup, deploy, tests and troubleshooting: [docs/deploy.md](docs/deploy.md). Exchange setup: [infra/exchange-rbac.ps1](infra/exchange-rbac.ps1).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

On the host:

```bash
scripts/deploy.sh <commit> [--interval 15min]   # deploy, install the timers
scripts/deploy.sh --now                         # run one cycle now
scripts/smoke.sh                                # one cycle plus the latest rows and audit
```

## Repository

| Path | What |
|------|------|
| `gateway/` | The gateway: Graph reader and sender, classifier, drafter, pricing, policy, Monday, Slack, approvals, Postgres store, HTTP server |
| `schemas/` | JSON Schemas for the classification and the reply draft |
| `db/` | Postgres schema and migrations |
| `infra/` | systemd units, Docker Compose for Postgres and n8n, Exchange setup scripts |
| `scripts/` | Deploy, backup, smoke test and demo |
| `demo/emails/` | Demo emails, including prompt-injection attempts |
| `docs/` | [Security model](docs/security-model.md), [threat model](docs/threat-model.md), [classification](docs/classification.md), [deploy](docs/deploy.md), [roadmap](docs/roadmap.md) |
| `tests/` | Unit tests |
