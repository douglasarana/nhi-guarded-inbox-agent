# Security model

Four independent layers. Each one stops a different attack, so a single failure does not expose the system.

| # | Layer | Where it is enforced | Attack it stops |
|---|-------|----------------------|-----------------|
| 1 | Linux | TR-Main: only `svc-dial-agent` can use the Arc managed identity. It is the sole member of `himds`, has no shell, no sudo and is not in `docker`. | Another local user on TR-Main using the managed identity. |
| 2 | Azure | Key Vault grants Key Vault Crypto User and Key Vault Secrets User only to TR-Main's managed identity. | Stolen code running on another machine. |
| 3 | Entra and Exchange | Least privilege per NHI. NHI 1 has zero Graph permissions; its only mailbox access is Application Mail.Read via Exchange RBAC for Applications, scoped to the `quotes@` shared mailbox. NHI 2 has Graph application permissions scoped by an Administrative Unit. | A stolen token doing more than its role allows. |
| 4 | Gateway | Policy enforced in code: allowed boards only, never the JML board, deterministic pricing. | Prompt injection triggering forbidden actions. |

## Credentials

- NHIs authenticate with a certificate whose private key is non-exportable in Key Vault. The gateway signs the client assertion with the Key Vault sign operation.
- Monday and Slack tokens are Key Vault secrets, read at runtime and kept in memory only.
- `quotes@` is a shared mailbox with no license and no sign-in. Setup: [`infra/exchange-rbac.ps1`](../infra/exchange-rbac.ps1).

## Verified

On 2026-12-11, `Test-ServicePrincipalAuthorization` for NHI 1 returned `InScope: True` for `quotes@` and `InScope: False` for an admin mailbox.

On 2026-12-14, with `python -m gateway.read_latest` deployed per [deploy.md](deploy.md):

| Test | Run as | Result |
|------|--------|--------|
| End to end | `svc-dial-agent`, `MAILBOX=quotes@` | Latest message printed. Arc managed identity, Key Vault sign, client assertion, Entra token for NHI 1 and Graph read all worked with no secret on disk. |
| Layer 1 | Admin user without `himds` | `PermissionError` reading `/var/opt/azcmagent/tokens/*.key`. No token is issued. |
| Layer 3 | `svc-dial-agent`, `MAILBOX=hr@` | `403 ErrorAccessDenied`. `Test-ServicePrincipalAuthorization` returns `InScope: False` for `hr@`. |

`hr@` is a shared mailbox reserved for NHI 2, so this also shows isolation between NHIs.

## Assumptions

- Anyone with sudo on TR-Main can run commands as `svc-dial-agent`. Root is trusted; the boundary of layer 1 is who has sudo. `claude` has none.
