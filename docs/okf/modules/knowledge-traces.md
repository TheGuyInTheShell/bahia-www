---
type: Application Module
title: Knowledge Traces
description: "Canal efímero y autenticado que entrega a su dueño la traza observable de una ejecución de comandos de Knowledge."
resource: src/sockets/knowledge_traces/
tags: [module, knowledge, tracing, socket, test]
status: stable
generated: { by: opencode/deepseek-v4.1-flash-free, at: 2026-11-15T20:45:00Z }
sources:
  - id: trace-transport
    resource: src/sockets/knowledge_traces/socket.py
    title: Socket de trazas efímeras
    author: human:elies
  - id: trace-context
    resource: core/lib/debug/session_trace.py
    title: Contexto y publicación de trazas
    author: human:elies
  - id: trace-extension-lab
    resource: extension-bahia/src/laboratory/
    title: Laboratorio de comandos de la extensión
    author: human:elies
  - id: trace-panel-lab
    resource: src/app/templates/bahia/laboratory/
    title: Laboratorio de comandos del panel
    author: human:elies
---

# Knowledge Traces

Canal de observabilidad para el laboratorio de comandos de Knowledge. No es
el `DEBUG_TRACE` del logger: es una entrega estructurada, por ejecución, que
solo recibe el usuario autenticado que inició esa ejecución.

## Habilitación

La captura está apagada por defecto con
`KNOWLEDGE_TEST_TRACE_ENABLED = False`. Solo un despliegue de desarrollo o
prueba aprobado la activa. Sin la bandera, una petición que declare un run
de traza falla antes de ejecutar el servicio y una suscripción de socket se
rechaza con `trace_disabled`.

## Correlación

- Una petición HTTP declara su ejecución con la cabecera opcional
  `X-Bahia-Trace-Run`, que debe ser un UUID. Sin cabecera, el comando
  conserva su comportamiento normal.
- El identificador de usuario sale siempre del JWT, nunca del payload.
- Cada evento lleva `run_id`, `sequence` y `occurred_at`. La secuencia se
  asigna al emitir, de modo que el cliente puede ordenar aunque los eventos
  se publiquen de forma asíncrona.

## Transporte

El namespace `/knowledge_traces` expone:

| Evento cliente | Payload | Respuesta |
|---|---|---|
| `trace.subscribe` | `{ run_id }` | `trace.subscribed` con el run, o `socket_error` |

El servidor entra solo en la sala `knowledge-trace:{user_id}:{run_id}`. Los
eventos internos del canal se reenvían como `trace.event` a esa sala; dos
usuarios o dos runs concurrentes no comparten eventos.

La forma del evento es:

```json
{
  "run_id": "uuid",
  "sequence": 3,
  "occurred_at": "2026-11-15T00:00:00+00:00",
  "event": "synthesis.response",
  "data": {}
}
```

## Privacidad y retención

Los eventos pueden contener prompts completos, respuestas consumidas,
consultas de recuperación y extractos. No incluyen credenciales ni
razonamiento privado del modelo. No se persisten en base de datos ni en el
logger: viven en memoria durante la ejecución y el cliente de laboratorio
solo conserva su copia en memoria para exportarla explícitamente.

## Superficie

- `bind_test_trace(user_id, run_id)` liga el contexto actual.
- `emit_test_trace(event, **data)` publica solo con bandera y contexto.
- `reset_test_trace(token)` restaura el contexto anterior.
- `room_for(user_id, run_id)` define la sala privada del run.

## Clientes

El mismo contrato se consume desde dos superficies:

- **Extensión:** la página de laboratorio abre desde el Side Panel, usa la
  sesión de la extensión y conserva chats y trazas en memoria hasta cerrar o
  recargar la página.
- **Panel de bah-ia:** `/bahia/laboratory` usa la sesión por cookie del panel,
  el token CSRF de la página y el permiso `bahia.read`; conserva el mismo
  estado efímero y la misma exportación explícita.

Ninguna superficie envía el historial del chat de prueba al backend: cada
comando lleva solo la instrucción o el documento formateado. La aprobación de
un commit sigue siendo una acción separada en ambas.
