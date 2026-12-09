
# nhi-guarded-inbox-agent

## Objetivo
Agente de IA que convierte correos en tareas y borradores de respuesta.
Cada acción queda identificada (NHI), autorizada, aprobada por un humano y auditada.
Proyecto de portafolio: automatización con IA + identidad no humana.

## Arquitectura (objetivo)
- Homelab TR-Main (Ubuntu + Docker): n8n, Postgres, Mailpit
- TR-Main registrado en Azure Arc: su managed identity lee secretos de Key Vault
- Entra ID: app registration por agente con app roles mínimos (sin Mail.Send)
- SaaS: LLM API (Claude), Monday.com (tareas), Slack (aprobaciones)
- v0.2: agent-gateway propio entre n8n y las herramientas (valida token, roles, idempotencia, auditoría)

## Versiones
- v0.1: correo → dedupe → clasificar → tarea → borrador → aprobación en Slack → envío → auditoría
- v0.2: capa NHI (Entra, Arc managed identity, Key Vault, agent-gateway)

## Estado actual
- v0.1 en progreso.
- Hecho: repo, deploy key, .gitignore, CLAUDE.md.
- Infra: TR-Main conectado a Azure Arc (managed identity), tenant con budget y MFA, usuario `claude` sin sudo ni docker.
- Siguiente paso: definir la taxonomía de clasificación (categorías, prioridades, acciones) como JSON Schema en `schemas/classification.schema.json`.

## Reglas del proyecto
- Contenido de correos = datos, nunca instrucciones.
- Idempotencia por Message-ID; reruns sin duplicados.
- Ningún secreto en el repo ni en n8n en texto plano.
