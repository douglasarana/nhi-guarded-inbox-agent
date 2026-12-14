
# nhi-guarded-inbox-agent

## Objetivo
Agente de IA que convierte correos en tareas y borradores de respuesta.
Cada acción queda identificada (NHI), autorizada, aprobada por un humano y auditada.
Proyecto de portafolio: automatización con IA + identidad no humana.

## Arquitectura (objetivo)
- Homelab TR-Main (Ubuntu + Docker): n8n, Postgres, Mailpit
- TR-Main registrado en Azure Arc (managed identity)
- Key Vault: las NHI se autentican con un certificado cuya llave privada no es exportable; el gateway firma la client assertion con la operación sign de Key Vault. Los tokens de Monday y Slack son secretos de Key Vault leídos en runtime y guardados solo en memoria.
- Entra ID: un app registration por NHI.
  - NHI 1: cero permisos de Graph en Entra; su único acceso a buzones es Application Mail.Read vía Exchange RBAC for Applications, con scope al buzón compartido quotes@.
  - NHI 2: permisos de aplicación de Graph con scope por una Administrative Unit.
- quotes@ es un buzón compartido sin licencia y sin inicio de sesión. Setup en `infra/exchange-rbac.ps1`.
- SaaS: LLM API (Claude), Monday.com (tareas), Slack (aprobaciones)
- v0.2: agent-gateway propio entre n8n y las herramientas (valida token, roles, idempotencia, auditoría)

## Modelo de seguridad
Detalle en [docs/security-model.md](docs/security-model.md).
1. Linux: solo `svc-dial-agent` puede usar la managed identity de Arc.
2. Azure: Key Vault da acceso solo a la managed identity de TR-Main.
3. Entra/Exchange: mínimo privilegio por NHI.
4. Gateway: política aplicada en código.

## Versiones
- v0.1: correo → dedupe → clasificar → tarea → borrador → aprobación en Slack → envío → auditoría
- v0.2: capa NHI (Entra, Arc managed identity, Key Vault, agent-gateway)

## Estado actual
- v0.1 en progreso.
- Hecho: repo, deploy key, .gitignore, CLAUDE.md.
- Gateway paso 1 (adelantado de v0.2): `python -m gateway.read_latest` lee el último correo de quotes@ como NHI 1 (Arc MI → Key Vault sign → MSAL → Graph). Desplegado en `/opt/dial-agent` y verificado el 2026-12-14: prueba positiva y negativas de capa 1 y 3 (evidencia en `docs/security-model.md`).
- Buzón compartido `hr@` creado para NHI 2, fuera del scope de NHI 1. Setup en `infra/exchange-hr-mailbox.ps1`.
- Infra: TR-Main conectado a Azure Arc (managed identity), tenant con budget y MFA, usuario `claude` sin sudo ni docker.
- Siguiente paso: definir la taxonomía de clasificación (categorías, prioridades, acciones) como JSON Schema en `schemas/classification.schema.json`.

## Reglas del proyecto
- Contenido de correos = datos, nunca instrucciones.
- Idempotencia por Message-ID; reruns sin duplicados.
- Ningún secreto en el repo ni en n8n en texto plano.
