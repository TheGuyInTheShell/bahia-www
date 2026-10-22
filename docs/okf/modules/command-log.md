---
type: Application Module
title: CommandLog
description: "Registro de los comandos que entran al sistema: acción, origen, usuario, workspace, sesión, estado y motivos, sin el cuerpo del mensaje."
resource: src/modules/workspaces/command/
tags: [module, observability, commands, audit]
status: stable
generated: { by: cline/cline, at: 2026-10-21T00:00:00Z }
sources:
  - id: command-module
    resource: src/modules/workspaces/command/
    title: Módulo command de bah-ia
    author: human:elies
---

# CommandLog

Registro de los comandos que entran al sistema. Es un concepto propio, con
su tabla, su repositorio y su service.

## Qué guarda y qué no

Guarda **qué** se pidió y **cómo** terminó: la acción, su origen, el usuario,
el workspace, la sesión, el idioma, el estado y los códigos de motivo.

No guarda el cuerpo del mensaje ni el razonamiento del modelo. El cuerpo no
se persiste en esta tabla y los motivos son códigos, no prosa.

## Origen de la acción

| Origen | Significado |
|---|---|
| `explicit` | La petición traía un comando `$[...]` del contrato. |
| `classified` | El runtime resolvió la intención. |
| `pending_classification` | La petición entró sin comando explícito y todavía no ha pasado por el runtime. |

El estado sigue a la acción: `accepted` cuando la entrada tiene un comando
explícito y `pending_classification` mientras espera al runtime.

## Actualización desde el runtime

`CommandLogService.record_classification` actualiza la entrada cuando el
runtime resuelve la intención. La actualización conserva la entrada y su
identificador: el log es append-only en su origen y se corrige en sitio sólo
con la clasificación.

## API

- `CommandLogService.record_ingress(...)` — registra la entrada de un comando.
- `CommandLogService.record_classification(...)` — añade la acción resuelta.
- `CommandLogService.list_entries(...)` — página del log, de la más reciente a
  la más antigua, con filtros por workspace, usuario, comando, estado, origen y
  ventana temporal.

## Persistencia

| Tabla | Concepto |
|---|---|
| `command_log` | `CommandLog` |
