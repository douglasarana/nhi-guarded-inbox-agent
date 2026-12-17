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

## 1. Copy reviewed code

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
