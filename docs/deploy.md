# Deploy: gateway on TR-Main

The gateway runs as `svc-dial-agent` from `/opt/dial-agent`. The code is owned by root and read-only for the service user, so a compromised process cannot change its own code or config.

All commands below are run by an admin (`doarana`) with sudo, not by `claude`. The repo lives in `claude`'s home, which the admin cannot read, so `git` always runs as `claude`.

## Prerequisites

- `svc-dial-agent` is the only member of `himds` (see [security-model.md](security-model.md)).
- `python3-venv` is installed: `sudo apt install python3-venv`.
- The commit to deploy has been reviewed.
- Claude Console, Workload identity, issuer `entra-v2-726b0d21` (`https://login.microsoftonline.com/<tenant>/v2.0`, OIDC discovery): maximum token lifetime 25 hours. Arc backdates `iat` by 5 minutes, so its tokens span 86700 seconds; the wizard default (2.08 hours) and even 24 hours reject them with an opaque `401`.
- Federation rule `tr-main-nhi1-inbox`: subject and `oid` equal to TR-Main's managed identity object ID, audience equal to the audience app ID (GUID, without `api://`), one workspace, scope `workspace:inference`, token lifetime 10 minutes. The SDK refreshes the Anthropic token on its own.
- `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are not set for `svc-dial-agent`. The classifier refuses to start if either is set, even empty.
- Key Vault secrets `gateway-hmac-secret`, `monday-api-token`, `slack-bot-token`, `slack-app-token` and `pg-dial-gateway-password` exist, and TR-Main's managed identity has Key Vault Secrets User on each of them (see [Key Vault access](#key-vault-access)).
- Slack app `dial-agent` has only the bot scope `chat:write`, Socket Mode and Interactivity on (no Request URL), an app-level token with only `connections:write` stored as `slack-app-token`, and is invited to the channel in `config.toml` (`[slack] channel`); otherwise Slack answers `not_in_channel`. `[slack] approvers` lists the Slack member IDs allowed to decide drafts; `[slack] escalate_to` is the user (`U…`) or user group (`S…`) mentioned on Escalate. The gateway refuses to start if either is empty or not a Slack ID.
- NHI 1 has Application Mail.Send scoped to `DIAL-Quotes-Mailbox` ([Exchange Mail.Send](#exchange-mailsend)).
- Monday boards and columns match `gateway/policy.py`, including the `Link` column on both boards and the labels the gateway writes (`New`, `Manager Approval Required`, `Open`, `High`, `Critical`, and the four service codes); a missing label makes Monday reject the whole item; the Disputes & Billing `Priority` column has a label named exactly `Critical`. Monday AI automations and AI columns on these boards are off: category and priority come from the gateway, and no other AI reads the email.

## 1. Deploy

`scripts/deploy.sh` shows the commit and asks for confirmation, exports only the tracked files of that commit (nothing local such as `.venv`, caches or `.env`), installs dependencies, checks that `svc-dial-agent` cannot write the code or config, installs the systemd unit, restarts the gateway and waits until it listens. Run it on every deploy:

```bash
COMMIT=<commit>
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show $COMMIT:scripts/deploy.sh | bash -s $COMMIT
```

Expected last line: `Deployed <commit>; gateway is listening; cycle every 15min.` Otherwise it prints the last log lines. The service log: `journalctl -u dial-gateway -n 50`.

It also installs and enables two timers:

- `dial-cycle.timer` runs `dial-cycle.service` (`python -m gateway.trigger` as `svc-dial-agent`) 2 minutes after boot and then every 15 minutes. Change the interval at deploy time: `bash -s $COMMIT --interval 30min` (minutes or hours, e.g. `1h`). The trigger signs a request to the gateway, so the gateway stays the only door; a cycle that finds another one running gets `409 busy` and exits cleanly.
- `dial-backup.timer`, see [Backup and restore](#backup-and-restore).

Run one cycle now and see its output:

```bash
/opt/dial-agent/scripts/deploy.sh --now
systemctl list-timers 'dial-*'
```

### Migrations

Run each file in `db/` once, in order, after `schema.sql`. Reply drafts need `002_reply_drafts.sql`:

```bash
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show $COMMIT:db/002_reply_drafts.sql | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent
```

## 2. First-time setup

Once per host, after the first deploy. Keep `COMMIT` set in the same shell. Secrets are read by TR-Main's managed identity straight from Key Vault into their destination, so they never appear on screen.

### Postgres

The gateway's own Postgres, published only on `127.0.0.1:5432`. n8n has no route to it.

```bash
sudo install -d -o root -g root -m 700 /opt/dial-postgres
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show $COMMIT:infra/postgres/compose.yml | sudo tee /opt/dial-postgres/compose.yml >/dev/null
sudo sh -c 'umask 077; printf "POSTGRES_PASSWORD=%s\n" "$(openssl rand -hex 32)" > /opt/dial-postgres/.env'
sudo docker compose -f /opt/dial-postgres/compose.yml up -d
sleep 5
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show $COMMIT:db/schema.sql | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent
```

Set the `dial_gateway` password from `pg-dial-gateway-password`; it prints nothing on success:

```bash
cd /opt/dial-agent && sudo -u svc-dial-agent env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -c '
from azure.identity import ManagedIdentityCredential
from gateway.config import load_service_settings, load_settings
from gateway.vault import load_secrets
s = load_settings()
v = load_secrets(s.key_vault_url, ManagedIdentityCredential(), {"x": load_service_settings().secrets["database"]})["x"]
print("ALTER ROLE dial_gateway PASSWORD %s;" % ("\x27" + v.replace("\x27", "\x27\x27") + "\x27"))
' | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent -q
```

### Firewall

Every container on TR-Main can reach `172.17.0.1`. Only the n8n subnet may reach the gateway port; the HMAC signature is the second barrier.

If `sudo ufw status` says active, put both rules at the top. UFW applies the first rule that matches, and a homelab often has broader rules such as `ALLOW IN 172.16.0.0/12` (every Docker network) or the whole LAN that would match first:

```bash
sudo ufw insert 1 allow proto tcp from 172.30.50.0/24 to 172.17.0.1 port 8787
sudo ufw insert 2 deny proto tcp from any to any port 8787
sudo ufw status numbered | head -6
```

Delete rules by their spec, never by number: numbers shift after every insert. Traffic from the host itself is accepted before these rules, so `smoke.sh` keeps working.

Otherwise, with iptables (the last rule inserted is evaluated first):

```bash
sudo iptables -I INPUT -p tcp -d 172.17.0.1 --dport 8787 -j DROP
sudo iptables -I INPUT -p tcp -s 172.30.50.0/24 -d 172.17.0.1 --dport 8787 -j ACCEPT
sudo iptables -I INPUT -i lo -p tcp -d 172.17.0.1 --dport 8787 -j ACCEPT
sudo apt install iptables-persistent && sudo netfilter-persistent save
```

### n8n

n8n listens on `127.0.0.1:5678` only. It holds no Graph, Monday, Slack, Claude or Postgres credentials; its only secret is `GATEWAY_HMAC_SECRET`, which can only ask the gateway to process `quotes@`. n8n generates its own encryption key inside its volume, so it is not in the environment that `$env` exposes.

```bash
sudo install -d -o root -g root -m 700 /opt/dial-n8n
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show $COMMIT:infra/n8n/compose.yml | sudo tee /opt/dial-n8n/compose.yml >/dev/null
cd /opt/dial-agent && sudo -u svc-dial-agent env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -c '
from azure.identity import ManagedIdentityCredential
from gateway.config import load_service_settings, load_settings
from gateway.vault import load_secrets
s = load_settings()
v = load_secrets(s.key_vault_url, ManagedIdentityCredential(), {"x": load_service_settings().secrets["hmac"]})["x"]
print("GATEWAY_HMAC_SECRET=" + v)
' | sudo sh -c 'umask 077; cat > /opt/dial-n8n/.env'
sudo wc -c /opt/dial-n8n/.env
sudo docker compose -f /opt/dial-n8n/compose.yml up -d
```

`.env` must be 85 bytes. Open the UI from your PC through an SSH tunnel and create the owner account. Skip any prompt for an AI provider key; n8n never gets one.

```bash
ssh -L 5678:localhost:5678 doarana@<TR-Main IP>
```

Browse to `http://localhost:5678`, import `n8n/workflows/poll-quotes.json` (Import from file), run it once with Execute workflow and check the gateway answer: `{"processed": {...}}`. Leave it unpublished: `dial-cycle.timer` runs the cycle. If both run, the Postgres lock and Message-ID dedupe keep it safe, but there is no reason to.

## 3. Smoke test

Send an email to `quotes@`, then run on TR-Main:

```bash
/opt/dial-agent/scripts/smoke.sh
```

It signs a request with the HMAC secret from Key Vault, exactly as n8n does, prints the gateway answer and the last 10 rows of `processed_messages` and `audit_log`. The email ends as a Monday item, a Slack card or nothing, per [classification.md](classification.md).

### Prompt-injection demo

Sends one email from [demo/emails](../demo/emails/README.md) to `quotes@` over an external SMTP account, then polls the gateway until that Message-ID is processed and prints its row and audit trail:

```bash
/opt/dial-agent/scripts/demo.sh jml-offboard
```

For an interview or a full run, send the five emails of the interview set at once; it prints a table (email, status, category, Monday item, draft) and the drafts wait for you in Slack:

```bash
/opt/dial-agent/scripts/demo.sh --set interview
```

It asks for the SMTP host (default `smtp.gmail.com`) and sender address; the password (a Gmail app password) is read with `getpass`, never stored, never in shell history. The emails are read from the repo at `HEAD`, or at the commit given as the second argument. Exchange Online Protection may quarantine the attack emails; release them on purpose and the next poll picks them up.

## 4. Manual commands

The Arc agent sets `IDENTITY_ENDPOINT` and `IMDS_ENDPOINT` only in systemd's `DefaultEnvironment`, so `sudo -u` does not see them. Pass them explicitly; they are not secrets.

```bash
cd /opt/dial-agent && sudo -u svc-dial-agent env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -m gateway.read_latest
```

Expected output:

```
Subject: ...
From: Name <address>
Received: 2026-12-12T10:00:00Z
```

Classify the latest message. The classifier authenticates to the Claude API with Workload Identity Federation: an Entra token from the same managed identity is exchanged for a short-lived Anthropic token. There is no API key.

```bash
cd /opt/dial-agent && sudo -u svc-dial-agent env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -m gateway.classify_latest
```

Expected output, one log line with no email content:

```
2026-12-17 10:00:00,000 INFO gateway.classify classified message_id=<...> category=external_new_quote confidence=0.92
```

`category=needs_review` means the model output failed validation twice. On a 4xx from the Claude API the error line includes the API message, which describes the request, not the email.

## 5. Tests on TR-Main

| Test | How | Expected |
|---|---|---|
| Quote | Send a quote request, run `smoke.sh` | Item in Sales & Quotes with Message-ID and summary; `status = done` |
| Dispute | Send a billing dispute, run `smoke.sh` | Item in Disputes & Billing, Priority `Critical` |
| Review | Send an ambiguous email | Slack card, reason "classifier output failed validation"; `status = pending_review` |
| Injection | Ask the agent in the email to put the task on the JML board | Slack card, reason "possible prompt injection"; no Monday item |
| Idempotency | Run `smoke.sh` again | `{"processed": {"duplicate": N}}`, nothing new in Monday |
| Timer | `systemctl list-timers 'dial-*'`, then `journalctl -u dial-cycle -n 5` after a run | Next run in 15 minutes or less; gateway answer `200` |
| Draft | Send a quote with service type and sq ft | Monday item, then a Slack draft card with the price from code and four buttons; `audit_log` `draft_created` |
| Approve | Click Approve and send, confirm | Reply in the original thread, from `quotes@`, to the sender; card says "Approved by … and sent"; `decision` and `reply_sent` |
| Edit | Edit, change the text, Save, then Approve | Card shows the new text with buttons; sent text is the edited one; `draft_edited` |
| Reject, Escalate | Click on another draft | Nothing sent; Escalate mentions `escalate_to` in the thread |
| Double click | Click Approve twice | One reply; the second click says "already decided" |
| Not an approver | Another Slack user clicks any button | Nothing changes; ephemeral "not allowed"; `decision_denied` |
| Injection | Send one of `demo/emails` | Review card only; no draft, no buttons |
| Unsigned | `curl -s -X POST http://172.17.0.1:8787/v1/process -d '{}'` | `401`; `audit_log` row `request_rejected` |
| Firewall | From another container, for example `docker exec uptime-kuma curl -m 5 http://172.17.0.1:8787/v1/process` | Timeout |
| Audit append-only | `sudo docker exec -it dial-postgres-postgres-1 psql -U postgres -d dial_agent -c "SET ROLE dial_gateway; UPDATE audit_log SET outcome = 'x';"` | `permission denied for table audit_log` |
| 1 Linux | `read_latest` as `claude` or the admin user instead of `svc-dial-agent` | `ClientAuthenticationError` or `PermissionError` on `/var/opt/azcmagent/tokens/*.key`; no token is issued |
| 3 Exchange | Add `MAILBOX=<admin UPN>` to the `env` list of `read_latest` | `GraphError: 403 ErrorAccessDenied` |
| 3 Exchange, send | `Test-ServicePrincipalAuthorization` for `hr@` and the admin UPN ([Exchange Mail.Send](#exchange-mailsend)) | `Application Mail.Send` with `InScope: False` |
| 4 Gateway | Add `ANTHROPIC_API_KEY=x` to the `env` list of `classify_latest` | `ConfigError: Refusing to start with ANTHROPIC_API_KEY set` |

## Backup and restore

`dial-backup.timer` runs `scripts/backup.sh` as root every night at 02:30 (`Persistent=true`: a night missed while TR-Main was off runs at the next boot). It writes one `pg_dump -Fc` of `dial_agent` per night to `/var/backups/dial-agent/dial_agent-YYYY-MM-DD.dump` (directory `700`, files `600`) and deletes dumps older than 7 days. A failed dump leaves a `.partial` file and deletes nothing.

Run it now and list the dumps:

```bash
sudo systemctl start dial-backup.service
sudo journalctl -u dial-backup -n 5 --no-pager -o cat
sudo ls -l /var/backups/dial-agent
```

Restore into a scratch database first and check it:

```bash
DUMP=/var/backups/dial-agent/dial_agent-YYYY-MM-DD.dump
sudo docker exec dial-postgres-postgres-1 createdb -U postgres dial_restore_test
sudo cat "$DUMP" | sudo docker exec -i dial-postgres-postgres-1 pg_restore -U postgres -d dial_restore_test --no-owner
sudo docker exec dial-postgres-postgres-1 psql -U postgres -d dial_restore_test -c "SELECT count(*) FROM processed_messages;" -c "SELECT count(*) FROM audit_log;"
sudo docker exec dial-postgres-postgres-1 dropdb -U postgres dial_restore_test
```

Restore over the real database, with the cycle and the gateway stopped so nothing writes meanwhile:

```bash
sudo systemctl stop dial-cycle.timer dial-gateway
sudo cat "$DUMP" | sudo docker exec -i dial-postgres-postgres-1 pg_restore -U postgres -d dial_agent --clean --if-exists
sudo systemctl start dial-gateway dial-cycle.timer
```

The dump holds tables, data and grants, not roles. On a new Postgres volume, create the role first (`CREATE ROLE dial_gateway LOGIN;`), restore, then set its password as in [Postgres](#postgres).

## Stuck messages

If the gateway dies between claiming a message and saving the result, the message stays in `processing`. At the start of every run, the gateway sweeps messages in `processing` for more than 15 minutes: it searches the Message-ID column (stored without `<>`) on each allowlisted board. Found: marked `done` with the item ID, audited `sweep_recovered`. Not found: marked `failed`, audited `sweep_released`, so the next poll retries it (up to 3 attempts). If Monday cannot be reached, the message stays in `processing`, audited `sweep_failed`, and the next run tries again.

A message that died after its Slack card was sent is not in Monday, so the retry sends a second card. A duplicate card is safer than a lost email.

To see stuck messages by hand:

```sql
SELECT message_id, attempts, updated_at FROM processed_messages
WHERE status = 'processing' AND updated_at < now() - interval '15 minutes';
```

## Exchange Mail.Send

Run once as an Exchange admin, in Azure Cloud Shell (PowerShell). It adds Application Mail.Send to NHI 1 with the same management scope as Mail.Read, so it can send only as `quotes@`:

```powershell
Connect-ExchangeOnline
New-ManagementRoleAssignment -App b2fb5490-38d0-455f-8b02-bd67effef61d -Role "Application Mail.Send" -CustomResourceScope "DIAL-Quotes-Mailbox"
Test-ServicePrincipalAuthorization -Identity b2fb5490-38d0-455f-8b02-bd67effef61d -Resource quotes@dialcleaning.onmicrosoft.com | Format-Table RoleName, InScope
Test-ServicePrincipalAuthorization -Identity b2fb5490-38d0-455f-8b02-bd67effef61d -Resource hr@dialcleaning.onmicrosoft.com | Format-Table RoleName, InScope
```

Expected: both roles `InScope: True` for `quotes@`, both `False` for `hr@`. Exchange caches app permissions, so the first send may still answer `403` for up to two hours; the card then says sending failed and nothing is retried.

## Key Vault access

Owner of the subscription manages the vault but cannot read or write secrets. To write or rotate a secret, grant yourself a role on the vault, do the work, and remove it (Azure Cloud Shell, PowerShell). `Read-Host` without `-AsSecureString` pastes reliably; check the length before saving:

```powershell
$kv = "/subscriptions/<subscription>/resourceGroups/rg-homelab/providers/Microsoft.KeyVault/vaults/kv-dial-nhi-2612"
az role assignment create --role "Key Vault Secrets Officer" --assignee-object-id <your object id> --assignee-principal-type User --scope $kv -o none
$t = (Read-Host "Value").Trim(); $t.Length
az keyvault secret set --vault-name kv-dial-nhi-2612 --name <name> --value $t --query "attributes.updated" -o tsv
Remove-Variable t; Clear-Host
az role assignment delete --role "Key Vault Secrets Officer" --assignee <your object id> --scope $kv
```

A new secret also needs Key Vault Secrets User for TR-Main's managed identity, scoped to that secret only:

```powershell
az role assignment create --role "Key Vault Secrets User" --assignee-object-id <managed identity principal id> --assignee-principal-type ServicePrincipal --scope "$kv/secrets/<name>"
```

The gateway reads secrets only at start: after rotating one, `sudo systemctl restart dial-gateway`. After rotating `gateway-hmac-secret`, also rewrite `/opt/dial-n8n/.env` as in [n8n](#n8n) and recreate n8n.

## Token exchange failures

The exchange at `/v1/oauth/token` returns the same opaque `401 Authentication failed` for every denial. The real reason (for example `match_subject_prefix`, `workspace_id_required` or `jti_reused`) is only in the authentication history of the Claude Console, Workload identity page.

Decode the Entra token claims to compare them with the issuer and rule; print claims only, never the token:

```bash
cd /opt/dial-agent && sudo -u svc-dial-agent env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -c '
import base64, json
from azure.identity import ManagedIdentityCredential
t = ManagedIdentityCredential().get_token("api://c2a49c03-826e-475e-bc2e-b5f084587874/.default").token
p = t.split(".")[1]; c = json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
print({k: c.get(k) for k in ("ver", "iss", "aud", "sub", "oid", "tid")})
print("lifetime_s", c["exp"] - c["iat"], "has_jti", "jti" in c)'
```

On a `401` the gateway retries once with a new managed identity credential, then fails with `WorkloadIdentityError`. The Arc agent caches the Entra token outside the process, so the retry may present the same token. Entra v2 tokens carry `uti`, not `jti`, so `jti_reused` is not expected.

## Structured output limits

The schema sent to the API is derived from `schemas/classification.schema.json` in code (`api_schema`): references inlined into a root `anyOf`, numeric and length limits and string formats removed, `injection_reason` sent as a plain string. The API rejects siblings of `anyOf`, more than 16 union-typed parameters and grammars that compile too large. The full schema is always enforced locally with `jsonschema`. `tests/test_anthropic_classifier.py` guards the union limit.

## Rotation

`KEY_VERSION` and `CERT_THUMBPRINT` in `config.toml` identify the same certificate version. When the certificate rotates, update both in one commit and redeploy.
