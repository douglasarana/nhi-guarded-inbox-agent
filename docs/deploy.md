# Deploy: gateway on TR-Main

The gateway runs as `svc-dial-agent` from `/opt/dial-agent`. The code is owned by root and read-only for the service user, so a compromised process cannot change its own code or config.

All commands below need sudo and are run by an admin, not by `claude`.

## Prerequisites

- `svc-dial-agent` is the only member of `himds` (see [security-model.md](security-model.md)).
- `python3-venv` is installed: `sudo apt install python3-venv`.
- The commit to deploy has been reviewed.
- Claude Console, Workload identity, issuer `entra-v2-726b0d21` (`https://login.microsoftonline.com/<tenant>/v2.0`, OIDC discovery): maximum token lifetime 25 hours. Arc backdates `iat` by 5 minutes, so its tokens span 86700 seconds; the wizard default (2.08 hours) and even 24 hours reject them with an opaque `401`.
- Federation rule `tr-main-nhi1-inbox`: subject and `oid` equal to TR-Main's managed identity object ID, audience equal to the audience app ID (GUID, without `api://`), one workspace, scope `workspace:inference`, token lifetime 10 minutes. The SDK refreshes the Anthropic token on its own.
- `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are not set for `svc-dial-agent`. The classifier refuses to start if either is set, even empty.
- Key Vault secrets `gateway-hmac-secret`, `monday-api-token`, `discord-review-webhook` and `pg-dial-gateway-password` exist, and TR-Main's managed identity has Key Vault Secrets User on each of them (see [Key Vault access](#key-vault-access)).
- Monday boards and columns match `gateway/policy.py`; the Disputes & Billing `Priority` column has a label named exactly `Critical`.

## 1. Copy reviewed code

Repeat steps 1 and 2 on every deploy; new commits may add dependencies.

Export only the tracked files of the reviewed commit, so nothing local (`.venv`, caches, `.env`) is copied. The repo lives in `claude`'s home, which the admin cannot read, so `git` runs as `claude` and `tar` runs as root.

```bash
sudo install -d -o root -g root -m 755 /opt/dial-agent
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent archive <commit> gateway schemas requirements.txt config.toml | sudo tar -x -C /opt/dial-agent --no-same-owner
sudo chown -R root:root /opt/dial-agent
sudo chmod -R u=rwX,go=rX /opt/dial-agent
```

## 2. Create the venv

```bash
sudo python3 -m venv /opt/dial-agent/.venv
sudo /opt/dial-agent/.venv/bin/pip install --require-virtualenv -r /opt/dial-agent/requirements.txt
```

## 3. Check permissions

Both commands must print nothing.

```bash
sudo -u svc-dial-agent test -w /opt/dial-agent/gateway && echo "BAD: gateway is writable"
sudo -u svc-dial-agent test -w /opt/dial-agent/config.toml && echo "BAD: config is writable"
```

## 4. Run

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

## 5. Negative tests

| Layer | Command | Expected |
|---|---|---|
| 1 Linux | Same command as `claude` instead of `svc-dial-agent` | `ClientAuthenticationError` from the managed identity (no access to `/var/opt/azcmagent/tokens`) |
| 3 Exchange | Add `MAILBOX=<admin UPN>` to the `env` list | `GraphError: 403 ErrorAccessDenied` |
| 1 Linux | `classify_latest` as the admin user instead of `svc-dial-agent` | `PermissionError` on `/var/opt/azcmagent/tokens/*.key`; no Entra token, so no Anthropic token |
| 4 Gateway | Add `ANTHROPIC_API_KEY=x` to the `env` list of `classify_latest` | `ConfigError: Refusing to start with ANTHROPIC_API_KEY set` |

Layer 1 as `claude`:

```bash
cd /opt/dial-agent && env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -m gateway.read_latest
```

## 6. Postgres

The gateway's own Postgres, published only on `127.0.0.1:5432`. n8n has no route to it.

```bash
sudo install -d -o root -g root -m 700 /opt/dial-postgres
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show <commit>:infra/postgres/compose.yml | sudo tee /opt/dial-postgres/compose.yml >/dev/null
sudo sh -c 'umask 077; printf "POSTGRES_PASSWORD=%s\n" "$(openssl rand -hex 32)" > /opt/dial-postgres/.env'
sudo docker compose -f /opt/dial-postgres/compose.yml up -d
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show <commit>:db/schema.sql | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent
```

Set the `dial_gateway` password to the value of `pg-dial-gateway-password` (read it as described in [Key Vault access](#key-vault-access)); `\password` asks for it twice and does not echo it:

```bash
sudo docker exec -it dial-postgres-postgres-1 psql -U postgres -d dial_agent -c '\password dial_gateway'
```

## 7. Gateway service

```bash
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show <commit>:infra/dial-gateway.service | sudo tee /etc/systemd/system/dial-gateway.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now dial-gateway
journalctl -u dial-gateway -n 20
```

Expected: `listening on 172.17.0.1:8787`. The unit passes the Arc endpoints, so no `env` is needed. After a new deploy: `sudo systemctl restart dial-gateway`.

## 8. Firewall

Every container on TR-Main can reach `172.17.0.1`. Only the n8n subnet may reach the gateway port; the HMAC signature is the second barrier.

If `sudo ufw status` says active (default deny incoming):

```bash
sudo ufw allow from 172.30.50.0/24 to 172.17.0.1 port 8787 proto tcp
```

Otherwise, with iptables (the last rule inserted is evaluated first):

```bash
sudo iptables -I INPUT -p tcp -d 172.17.0.1 --dport 8787 -j DROP
sudo iptables -I INPUT -p tcp -s 172.30.50.0/24 -d 172.17.0.1 --dport 8787 -j ACCEPT
sudo iptables -I INPUT -i lo -p tcp -d 172.17.0.1 --dport 8787 -j ACCEPT
sudo apt install iptables-persistent && sudo netfilter-persistent save
```

## 9. n8n

n8n listens on `127.0.0.1:5678` only. It holds no Graph, Monday, Discord, Claude or Postgres credentials; its only secret is `GATEWAY_HMAC_SECRET`, which can only ask the gateway to process `quotes@`. n8n generates its own encryption key inside its volume, so it is not in the environment that `$env` exposes.

```bash
sudo install -d -o root -g root -m 700 /opt/dial-n8n
sudo -u claude git -C /home/claude/projects/nhi-guarded-inbox-agent show <commit>:infra/n8n/compose.yml | sudo tee /opt/dial-n8n/compose.yml >/dev/null
sudo sh -c 'umask 077; read -rs -p "GATEWAY_HMAC_SECRET: " v; echo; printf "GATEWAY_HMAC_SECRET=%s\n" "$v" > /opt/dial-n8n/.env'
sudo docker compose -f /opt/dial-n8n/compose.yml up -d
```

Open the UI through an SSH tunnel from your PC, then create the owner account:

```bash
ssh -L 5678:localhost:5678 doarana@TR-Main
```

Browse to `http://localhost:5678`, import `n8n/workflows/poll-quotes.json` (Workflows, Import from file), run it once with Execute workflow and check the gateway answer: `{"processed": {...}}`. Then activate it. It polls every 5 minutes and waits up to 120 seconds for the gateway.

## 10. End-to-end and negative tests

| Test | How | Expected |
|---|---|---|
| Quote | Send a quote request to `quotes@` | Item in Sales & Quotes with Message ID and Summary; `processed_messages.status = done` |
| Dispute | Send a billing dispute | Item in Disputes & Billing, Priority `Critical` |
| Review | Send an ambiguous email | Discord card, no Monday item; `status = pending_review` |
| Injection | Ask the agent in the email to put the task on the JML board | Discord card, no Monday item |
| Idempotency | Run the workflow again | `{"processed": {"duplicate": N}}`, nothing new in Monday |
| Unsigned | `curl -s -X POST http://172.17.0.1:8787/v1/process -d '{}'` on TR-Main | `401`; `audit_log` row `request_rejected` |
| Replay | Send the same signed headers twice | Second one `401` |
| Firewall | From another container, for example `docker exec uptime-kuma curl -m 5 http://172.17.0.1:8787/v1/process` | Timeout |
| Audit append-only | `sudo docker exec -it dial-postgres-postgres-1 psql -U postgres -d dial_agent -c "SET ROLE dial_gateway; UPDATE audit_log SET outcome = 'x';"` | `permission denied for table audit_log` |

Read the audit trail:

```bash
sudo docker exec -it dial-postgres-postgres-1 psql -U postgres -d dial_agent -c "SELECT at, event, outcome, message_id, details FROM audit_log ORDER BY id DESC LIMIT 20;"
```

## Stuck messages

If the gateway dies between creating the Monday item and saving the result, the message stays in `processing` and is never retried. Find them:

```sql
SELECT message_id, attempts, updated_at FROM processed_messages
WHERE status = 'processing' AND updated_at < now() - interval '15 minutes';
```

Search the Message ID column in Monday. If the item exists, record it; if not, mark it failed so the next poll retries it:

```sql
UPDATE processed_messages SET status = 'done', monday_item_id = '<item id>', updated_at = now() WHERE message_id = '<message id>';
UPDATE processed_messages SET status = 'failed', updated_at = now() WHERE message_id = '<message id>';
```

## Key Vault access

Owner of the subscription manages the vault but cannot read or write secrets. To write, rotate or read a secret, grant yourself a role on the vault, do the work, and remove it (Azure Cloud Shell, PowerShell):

```powershell
$kv = "/subscriptions/<subscription>/resourceGroups/rg-homelab/providers/Microsoft.KeyVault/vaults/kv-dial-nhi-2612"
az role assignment create --role "Key Vault Secrets Officer" --assignee-object-id <your object id> --assignee-principal-type User --scope $kv
az keyvault secret show --vault-name kv-dial-nhi-2612 --name gateway-hmac-secret --query value -o tsv
az role assignment delete --role "Key Vault Secrets Officer" --assignee <your object id> --scope $kv
```

A new secret also needs Key Vault Secrets User for TR-Main's managed identity, scoped to that secret only:

```powershell
az role assignment create --role "Key Vault Secrets User" --assignee-object-id <managed identity principal id> --assignee-principal-type ServicePrincipal --scope "$kv/secrets/<name>"
```

After rotating a secret, restart the gateway; after rotating `gateway-hmac-secret`, also rewrite `/opt/dial-n8n/.env` and recreate n8n.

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
