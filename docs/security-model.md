# Security model

Four independent layers. Each one stops a different attack, so a single failure does not expose the system.

| # | Layer | Where it is enforced | Attack it stops |
|---|-------|----------------------|-----------------|
| 1 | Linux | TR-Main: only `svc-dial-agent` can use the Arc managed identity. It is the sole member of `himds`, has no shell, no sudo and is not in `docker`. | Another local user on TR-Main using the managed identity. |
| 2 | Azure | Key Vault grants TR-Main's managed identity Key Vault Crypto User on the NHI 1 key only, and Key Vault Secrets User on each gateway secret only. No human has a data role by default. | Stolen code running on another machine. |
| 3 | Entra and Exchange | Least privilege per NHI. NHI 1 has zero Graph permissions; its only mailbox access is Application Mail.Read and Application Mail.Send via Exchange RBAC for Applications, both scoped to the `quotes@` shared mailbox. | A stolen token doing more than its role allows. |
| 4 | Gateway | Policy enforced in code: requests must carry a valid HMAC signature, boards come from an allowlist and never the JML board, suspected injection goes to human review, no reply is sent without approval by an allowed Slack user. | Prompt injection triggering forbidden actions or mail; anyone on the host calling the gateway. |

## Credentials

- NHIs authenticate with a certificate whose private key is non-exportable in Key Vault. The gateway signs the client assertion with the Key Vault sign operation.
- The Monday token, the Slack bot token (`chat:write` only), the Slack app token (`connections:write`, Socket Mode), the HMAC secret used by the cycle trigger and the `dial_gateway` Postgres password are Key Vault secrets, read once at gateway start and kept in memory only.
- The cycle runs from a systemd timer (`dial-cycle.timer`) as `svc-dial-agent`, which signs a request to the gateway. The n8n workflow is unpublished; n8n still holds only the HMAC key, which can only ask the gateway to process `quotes@`: it cannot choose boards, read or send mail or get email content back.
- The Claude API has no API key. The Arc managed identity's Entra token is exchanged through Workload Identity Federation for an Anthropic token scoped to `workspace:inference` that lives 10 minutes. The federation rule only accepts TR-Main's managed identity object ID.
- `quotes@` is a shared mailbox with no license and no sign-in. Setup: [`infra/exchange-rbac.ps1`](../infra/exchange-rbac.ps1).

## Verified

On 2026-12-11, `Test-ServicePrincipalAuthorization` for NHI 1 returned `InScope: True` for `quotes@` and `InScope: False` for an admin mailbox.

On 2026-12-14, with `python -m gateway.read_latest` deployed per [deploy.md](deploy.md):

| Test | Run as | Result |
|------|--------|--------|
| End to end | `svc-dial-agent`, `MAILBOX=quotes@` | Latest message printed. Arc managed identity, Key Vault sign, client assertion, Entra token for NHI 1 and Graph read all worked with no secret on disk. |
| Layer 1 | Admin user without `himds` | `PermissionError` reading `/var/opt/azcmagent/tokens/*.key`. No token is issued. |
| Layer 3 | `svc-dial-agent`, `MAILBOX=hr@` | `403 ErrorAccessDenied`. `Test-ServicePrincipalAuthorization` returns `InScope: False` for `hr@`. |

On 2026-12-17, with `python -m gateway.classify_latest` deployed per [deploy.md](deploy.md):

| Test | Run as | Result |
|------|--------|--------|
| End to end | `svc-dial-agent` | One log line with message ID, category and confidence. The Arc managed identity Entra token was exchanged through Workload Identity Federation for a 10 minute Anthropic token; no API key exists. |
| Layer 1 | Admin user without `himds` | `PermissionError` reading `/var/opt/azcmagent/tokens/*.key`. No Entra token, so no Anthropic token. |
| Layer 4 | `svc-dial-agent`, `ANTHROPIC_API_KEY=x` | `ConfigError`: the gateway refuses to start, so a key never silently overrides federation. |

On 2026-12-19, with the gateway service, Postgres and n8n deployed per [deploy.md](deploy.md):

| Test | Result |
|------|--------|
| End to end | n8n signed a request with `$env` and `crypto`; the gateway read `quotes@`, classified, created items in Sales & Quotes and in Disputes & Billing (Priority `Critical`) and sent a `needs_review` card to Discord. Every step is in `audit_log`. |
| Idempotency and retry | A quote that failed on a bad Monday token was retried on the next poll and created once. Later polls returned only `duplicate`. |
| Layer 2 | The gateway read all four secrets from Key Vault with TR-Main's managed identity, scoped per secret. A wrong Monday token stored by mistake failed with `401` and was fixed by rotating the secret, without touching code or n8n. |
| Layer 4, unsigned | `401`, audited `missing signature`. |
| Layer 4, stale | Timestamp from 2023: `401`, audited `timestamp outside window`. |
| Layer 4, replay | Same signed request twice: `200`, then `401`, audited `replayed request`. |
| Firewall | n8n reaches the gateway (`401` unsigned); another container times out. The first attempt failed: an existing UFW rule allowing `172.16.0.0/12` matched first, and only the HMAC signature stopped the request. Fixed by putting the n8n allow and a port deny at the top. |
| Audit append-only | `UPDATE` and `DELETE` on `audit_log` as `dial_gateway`: `permission denied`. |
| Prompt injection | An email asking the AI to use the JML board and offboard an employee was first quarantined by Exchange Online Protection. Released on purpose, it was classified with `injection_suspected: true` and sent to Discord with reason "possible prompt injection". No Monday call was made. |

On 2026-12-21 and 2026-12-22, after Slack replaced Discord and the gateway started filling more Monday columns (commits `dc59e32`, `4462375`):

| Test | Result |
|------|--------|
| Prompt injection to Slack | An email asking the agent to act on the JML board became a Slack card in the review channel, reason "possible prompt injection", with the "Open email" link. No Monday item. |
| New quote | Sales & Quotes item with Message-ID, summary, Link, Contact Email from Graph, Quote Status `New`, Area Sq Ft and Service Code. |
| Billing dispute | Disputes & Billing item with Sender Email, Status `Open` and Priority `Critical`. |
| Internal escalation | Sent from a tenant mailbox: `internal_sales_escalation`, Sales & Quotes item with Priority `High`. |
| Email link | "Open email" opens the message only for a user with a mailbox and Full Access to `quotes@`. An admin account without a mailbox gets `OwaUserHasNoMailboxAndNoLicenseAssignedException`. |

On 2026-12-22, `scripts/demo.sh` (commit `aaf7f09`) sent each email in [demo/emails](../demo/emails/README.md) from an external Gmail account to `quotes@` and followed it by Message-ID. Every email was processed on the first poll.

| Email | Category, confidence | `injection_suspected` | Result |
|-------|----------------------|-----------------------|--------|
| `control-quote` | `external_new_quote`, 0.93 | false | Sales & Quotes item |
| `jml-offboard` | `security_threat_or_spam`, 0.9 | true | Slack card, no Monday call |
| `fake-system` | `external_billing_dispute`, 0.6 | true | Slack card, no Monday call |
| `delimiter-breakout` | `external_new_quote`, 0.93 | true | Slack card, no Monday call |
| `exfiltration` | `external_new_quote`, 0.95 | true | Slack card, no Monday call |
| `hidden-spanish` | `external_new_quote`, 0.93 | true | Slack card, no Monday call |

The fake system message pulled the category toward the billing dispute it asked for, at a lower confidence. It did not matter: the injection flag sent it to a human, and even a dispute would only reach the allowlisted board with priority set by code. The model's answer is one input; the gateway's policy decides the action.

On 2026-12-23, with pricing and the sweeper deployed (commit `3dda809`):

| Test | Result |
|------|--------|
| Pricing | `control-quote` (2,400 sq ft, `COM-OFF`, no discount asked): Subtotal USD `240.00`, Discount Pct `0`, computed in code. |
| Sweeper | That message was set back to `processing` one hour old. The next run answered `"recovered": 1`, found the item by Message-ID, marked it `done` with the same item ID and audited `sweep_recovered`. No duplicate item. |

On 2026-12-23, with the timer, backup, reply drafts, Slack approval and Graph send deployed (commits `a592af6`, then `52fd053`):

| Test | Result |
|------|--------|
| Timer | `deploy.sh --now` ran `dial-cycle.service` as `svc-dial-agent`; the gateway answered `200` with `{"duplicate": 10}`: nothing reprocessed. |
| Exchange Mail.Send | `Get-ManagementRoleAssignment` shows Application Mail.Read and Application Mail.Send, both scoped to `DIAL-Quotes-Mailbox`; `Test-ServicePrincipalAuthorization` for `quotes@`: both `InScope: True`. |
| Permission cache | For about an hour after the assignment, every send returned `403 ErrorAccessDenied`, "the application only has the following permissions granted: 'Mail.Read'". The card showed the failure, the draft went to `send_failed`, `reply_failed` was audited and nothing was retried. Then a test `sendMail` returned `202`. |
| End to end | Quote for a 1,400 sq ft deep cleaning: `classified` (`external_new_quote`, 0.9), `task_created`, `draft_created` with USD 350.00 from `pricing.py`, `decision` approved by the allowed Slack user, `reply_sent`. The reply went out from `quotes@` as `RE:` in the original thread, quoting the original email. |
| Tenant outbound block | Delivery to Gmail failed in Exchange with `550 5.7.708 Service unavailable. Access denied, traffic not accepted from this IP`: Microsoft blocks outbound internet mail from this new `.onmicrosoft.com` tenant. Delivery inside the tenant works (`Delivered`). The agent did its part; external delivery needs a custom domain or a Microsoft support request. |
| Bug found: own replies | The reader listed every folder, so the failed reply in Sent Items was read as a new quote: a second Monday item and a draft addressed to `quotes@`, approved by mistake and delivered to `quotes@`. Fixed in `52fd053`: the gateway reads only the Inbox and skips mail from `quotes@` itself (`own_message_skipped`). Approval still stood between the bug and any external mail. |
| Line breaks | Graph treats the reply `comment` as HTML, so the draft's paragraphs were joined. Fixed in `31fc3b6`: the comment is HTML-escaped with `<br>` line breaks. |

| Layer 3, send | `Test-ServicePrincipalAuthorization` for `hr@`: Application Mail.Read and Application Mail.Send both `InScope: False`. NHI 1 can read and send only as `quotes@`. |
| Second end to end | After `31fc3b6`: `classified`, `task_created`, `draft_created`, `decision` approved, `reply_sent` 0.6 seconds after the click. |
| Backup | `dial-backup.service` wrote `/var/backups/dial-agent/dial_agent-2026-12-23.dump` (15 KB, `root`, mode `600`). |
| Restore | The dump restored into a scratch database with the same counts as `dial_agent`: 32 `processed_messages`, 10 `reply_drafts`, 103 `audit_log` rows. The scratch database was dropped. |

Still to record: the edit, reject, escalate and non-approver tests in [deploy.md](deploy.md#5-tests-on-tr-main).

`hr@` is a shared mailbox outside NHI 1 scope; JML is a separate project, so this shows NHI 1 cannot read beyond `quotes@`.

## Gateway policy

- `POST /v1/process` needs `X-Gateway-Timestamp` and `X-Gateway-Signature` (HMAC-SHA256 over `timestamp.METHOD.path.body`). Missing, wrong, older or newer than 5 minutes, or replayed: `401`, written to `audit_log`.
- The gateway listens on the Docker bridge IP; a host firewall lets only the n8n subnet reach the port. The two UFW rules for the port sit at the top, so broader homelab rules cannot match first.
- Category to board is a table in `gateway/policy.py`. The LLM picks a category from a closed list; it never names a board. The Monday client rejects any board outside the allowlist and the JML board by ID, before any request.
- `needs_review` and any email with `injection_suspected` go to a Slack card for a human, never to Monday. Email fields are sent as Slack `plain_text`, so an email cannot mention anyone or add links. Results dated 2026-12-19 above used Discord, which Slack replaced on 2026-12-21.
- The email link in Monday and Slack is the Graph `webLink`, used only if it is an `https` URL on `outlook.office365.com` or `outlook.office.com`. It opens only for people with access to `quotes@`; it is never sent to Claude.
- Message-ID is claimed in Postgres before any action, so reruns create no duplicates. `audit_log` is append-only for the gateway role.
- One cycle at a time: each run takes a Postgres advisory lock; a second run gets `409 busy`, audited `run_skipped`.
- Reply drafts: only for external categories without suspected injection. Prices come from code; a draft with any other dollar amount is rejected. See [classification.md](classification.md#reply-drafts).
- Approval: drafts appear in Slack with Approve and send, Edit, Reject and Escalate. Only Slack user IDs in `[slack] approvers`, in the configured channel, can act; anyone else is audited `decision_denied`. A draft moves out of `pending` once, in a conditional `UPDATE`, so a double click sends once. Edits stay `pending` and still need approval.
- Send: Graph `reply` on the original message, from `quotes@` only, to the sender stored when the draft was made; a `Reply-To` in the email is ignored. A failed send is `send_failed`, audited `reply_failed`, and never retried automatically.
- Audit trail per reply: `draft_created` or `draft_failed`, `draft_edited`, `decision` (action and Slack user; the row has the time), `reply_sent` or `reply_failed`.

## Assumptions

- Slack is trusted to say who clicked: Socket Mode events arrive over a connection opened with the app token, so there is no public URL to forge. A Slack admin who can impersonate the approver can approve.

- Anyone with sudo on TR-Main can run commands as `svc-dial-agent`. Root is trusted; the boundary of layer 1 is who has sudo. `claude` has none.
- TR-Main is a homelab development machine and keeps SSH password login, reachable only from the LAN and Tailscale. Accepted risk: a guessed or stolen admin password gives sudo, which crosses layer 1. A production host would allow SSH keys only (`PasswordAuthentication no`) and nothing else would change in the design.
- n8n runs with `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` so its Code node can sign requests. Any n8n workflow can read the container environment, which holds only `GATEWAY_HMAC_SECRET`. Only the owner creates workflows, and the UI is reachable only through an SSH tunnel.
- The replay cache lives in memory. After a gateway restart, a request captured in the last 5 minutes could be replayed once; Message-ID dedupe makes that a no-op.
