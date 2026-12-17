# Deploy: gateway on TR-Main

The gateway runs as `svc-dial-agent` from `/opt/dial-agent`. The code is owned by root and read-only for the service user, so a compromised process cannot change its own code or config.

All commands below need sudo and are run by an admin, not by `claude`.

## Prerequisites

- `svc-dial-agent` is the only member of `himds` (see [security-model.md](security-model.md)).
- `python3-venv` is installed: `sudo apt install python3-venv`.
- The commit to deploy has been reviewed.
- Claude Console, Workload identity: the Entra issuer has `max_jwt_lifetime_seconds` set to `86400`. Arc issues managed identity tokens valid for up to 24 hours; the wizard default of `7500` rejects them with an opaque `401`.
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

`category=needs_review` means the model output failed validation twice.

## 5. Negative tests

| Layer | Command | Expected |
|---|---|---|
| 1 Linux | Same command as `claude` instead of `svc-dial-agent` | `ClientAuthenticationError` from the managed identity (no access to `/var/opt/azcmagent/tokens`) |
| 3 Exchange | Add `MAILBOX=<admin UPN>` to the `env` list | `GraphError: 403 ErrorAccessDenied` |
| 4 Gateway | Add `ANTHROPIC_API_KEY=x` to the `env` list of `classify_latest` | `ConfigError: Refusing to start with ANTHROPIC_API_KEY set` |

Layer 1 as `claude`:

```bash
cd /opt/dial-agent && env IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token IMDS_ENDPOINT=http://localhost:40342 /opt/dial-agent/.venv/bin/python -m gateway.read_latest
```

## Token exchange failures

The exchange at `/v1/oauth/token` returns the same opaque `401 Authentication failed` for every denial. The real reason (for example `match_subject_prefix`, `workspace_id_required` or `jti_reused`) is only in the authentication history of the Claude Console, Workload identity page.

On a `401` the gateway retries once with a new managed identity credential, then fails with `WorkloadIdentityError`. The Arc agent caches the Entra token outside the process, so the retry may present the same token. Entra v2 tokens carry `uti`, not `jti`, so `jti_reused` is not expected.

## Rotation

`KEY_VERSION` and `CERT_THUMBPRINT` in `config.toml` identify the same certificate version. When the certificate rotates, update both in one commit and redeploy.
