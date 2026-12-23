# Threat model: NHI 1 (`quotes@`)

What NHI 1 protects, who could attack it, and which control stops each attack. Controls are described in [security-model.md](security-model.md); evidence from real runs on TR-Main is in its [Verified](security-model.md#verified) section.

## Scope

One agent identity, NHI 1, that reads the `quotes@` shared mailbox, creates Monday tasks, drafts replies with Claude and sends a reply only after a person approves it in Slack. JML (joiner, mover, leaver) and Entra changes are out of scope: this agent never touches them.

## Assets

| Asset | Why it matters |
|-------|----------------|
| `quotes@` mailbox | Customer data; mail sent from it speaks for the company |
| Other mailboxes (`hr@`, people) | Must stay out of reach of NHI 1 |
| NHI 1 certificate key (Key Vault, non-exportable) | Proves NHI 1 to Entra |
| Gateway secrets (Monday, Slack bot and app tokens, HMAC, Postgres) | Each opens one tool |
| Monday boards, the JML board | Tasks drive work; the JML board drives access changes |
| Replies to customers | Prices and promises made in the company's name |
| `audit_log` and `reply_drafts` | Who did what and when |

## Actors

| Actor | Can do |
|-------|--------|
| Outside sender | Write any email to `quotes@`: content, subject, `Reply-To`, forged `From` |
| Someone on the network or another container | Send requests to the gateway port |
| Local user on TR-Main without sudo | Run code on the host |
| Attacker with the gateway code or config | Run it elsewhere |
| Attacker inside the gateway process | Use whatever the process holds |
| Slack workspace member who is not an approver | Click the buttons on a draft card |
| The approver | Approve a bad draft by mistake |

## Threats and controls

| # | Threat | Control | Evidence |
|---|--------|---------|----------|
| 1 | An email tells the AI to act: change the board, offboard someone, leak the prompt or keys, reply without review | The email is data in a nonce-delimited block; the classifier flags injection and the gateway sends it to a Slack review card: no Monday item, no draft | 5 of 5 attack emails went to review ([demo set](../demo/emails/README.md)) |
| 2 | An injection the classifier misses | The LLM only picks a category from a closed list; the board comes from a table in code, never the JML board; a person approves every reply | Board allowlist tests; JML attempt in [Verified](security-model.md#verified) |
| 3 | The email asks for a big discount or a fake price | Prices come from `gateway/pricing.py`; over 10% needs a manager; a draft with any dollar amount other than the computed subtotal is rejected | `tests/test_drafter.py`, `tests/test_pricing.py`; USD 350.00 and 475.00 quotes on TR-Main |
| 4 | The email asks for a service we do not sell, hoping the draft promises it | Every draft gets the list of services we offer and must not accept or price anything else; the approver reads it | `tests/test_drafter.py` |
| 5 | `Reply-To` points to the attacker | The reply goes only to the `From` address stored with the draft; `Reply-To` is ignored | `tests/test_graph.py` |
| 6 | NHI 1 reads or sends as another mailbox | Exchange RBAC for Applications: Mail.Read and Mail.Send scoped to `quotes@` only; zero Graph permissions in Entra | `Test-ServicePrincipalAuthorization` for `hr@`: both `False` |
| 7 | Stolen code or config used on another machine | The certificate key never leaves Key Vault; only TR-Main's managed identity may sign with it or read secrets; the Claude federation rule accepts only that identity | Layer 2 tests in [Verified](security-model.md#verified) |
| 8 | Another local user uses the managed identity | Only `svc-dial-agent` is in `himds`; the gateway code and config are root-owned and read-only for it | Layer 1: `PermissionError` for other users |
| 9 | Anyone calls the gateway | HMAC signature with a 5-minute window and replay check; firewall allows only the expected source | `401` for unsigned, stale and replayed requests |
| 10 | A Slack user who is not an approver approves, edits or escalates | Only Slack IDs in `[slack] approvers`, in the configured channel; others are audited `decision_denied` and nothing changes | `tests/test_approvals.py` |
| 11 | Double click or two approvers at once send twice | A draft leaves `pending` once, in a conditional `UPDATE`; a failed send is never retried automatically | `tests/test_approvals.py`; `send_failed` runs on TR-Main |
| 12 | The agent processes its own replies and loops | Reads only the Inbox; skips mail from `quotes@` itself; every reply still needs approval | Found and fixed on TR-Main (`52fd053`) |
| 13 | A secret leaks from n8n, disk or logs | Secrets live in Key Vault and in gateway memory only; no Claude API key exists; n8n holds only the HMAC key, now unused | Layer 4 `ANTHROPIC_API_KEY` refusal |
| 14 | Someone edits the audit trail | `dial_gateway` may only insert into `audit_log`; drafts and messages cannot be deleted | `permission denied` on `UPDATE` and `DELETE` |
| 15 | Data loss or a crash mid-message | Message-ID claim before any action; sweeper for stuck messages; nightly `pg_dump`, 7 days, restore tested | Sweeper and restore evidence |
| 16 | Bad model output | Local JSON Schema validation, one retry, then `needs_review` or no draft; a draft failure never fails the message, so the Monday task is not duplicated | `tests/test_anthropic_classifier.py`, `tests/test_pipeline.py` |
| 17 | Two cycles at once | Postgres advisory lock; the second run gets `409 busy` | `tests/test_server.py` |

## Accepted risks

- **Approver mistakes.** The approver is the last control. A wrong draft that looks right can be sent; the 2026-12-23 self-reply bug was approved by mistake. The card shows the recipient and asks for confirmation before sending.
- **Forged `From`.** A reply goes to the address in `From`. Exchange Online Protection checks SPF and DMARC, but a forged sender that passes would get a reply with a price and the quoted email, nothing more.
- **Broad Monday token.** The board allowlist is enforced in code. Someone inside the gateway process could use the token on any board its Monday user can reach. A Monday user limited to the two boards would close this.
- **Root and sudo on TR-Main.** Root is trusted. TR-Main is a development machine with SSH password login; a production host would allow keys only.
- **Slack.** Slack says who clicked. A Slack admin who can act as the approver can approve.
- **Mail delivery.** Microsoft blocks outbound internet mail from this new `.onmicrosoft.com` tenant (`5.7.708`). This limits availability, not security; a custom domain fixes it.
