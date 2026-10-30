---
type: Application Module
title: AI
description: "Runtime de operaciones sobre LangGraph: clasificación de intención, herramientas allowlisted, síntesis y embeddings."
resource: src/modules/ai/
tags: [module, ai, langgraph, providers, tools]
status: stable
generated: { by: opencode/deepseek-v4.1-flash, at: 2026-10-28T00:00:00Z }
sources:
  - id: ai-module
    resource: src/modules/ai/
    title: Módulo ai de bah-ia
    author: human:elies
---

# AI

Runtime de operaciones. El grafo dirige la secuencia de una petición y las
decisiones de autorización, ruta, límite y commit son deterministas: viven en
el código, no en el prompt.

## Conceptos

| Submódulo | Qué resuelve |
|---|---|
| `providers` | Contratos `ClassifierProvider`, `SynthesisProvider` y `EmbeddingProvider`, y la política de reintentos. |
| `commands` | Resolución de la intención: comandos explícitos, clasificación y aclaración. |
| `classifier` | Clasificación de intención con JEV SDK o adapter JSON de OpenRouter. |
| `synthesis` | Síntesis de respuestas con el modelo de lenguaje configurado en Options (OpenRouter); Gemini queda como adapter alternativo. |
| `embedding` | Proveedores locales y OpenRouter para embeddings. |
| `normalizer` | Normaliza el documento de un commit con el modelo configurado, aplica el mapeo de su respuesta JSON y lo repara con los errores OKF estructurados, sin alterar su significado. |
| `configuration.py` | Configuración OpenRouter no secreta, tipada y persistida mediante Options; incluye el modelo del clasificador, el modelo de lenguaje para commits y los embeddings. |
| `catalog.py` | Catálogo OpenRouter filtrado por capacidad, con el precio vigente de entrada y salida por millón de tokens. |
| `tools` | Herramientas allowlisted y su alcance. |
| `graph` | Runtime de operaciones sobre LangGraph. |

## Precedencia de la intención

1. Un comando explícito `$[...]` del contrato **prevalece**: no se pregunta
   al modelo.
2. Sin marcador, decide el clasificador.
3. La confianza baja o la ambigüedad **detienen** la ejecución y piden una
   elección.

El regex es un respaldo y solo actúa cuando el clasificador no está
disponible. Si el clasificador falla por otra razón, la operación falla de
forma explícita: no se degrada a una interpretación silenciosa.

Comandos del contrato: `conversation`, `search`, `search:one`, `workspace`,
`find`, `commit` y `actor:<id>`.

## Herramientas

La lista de herramientas se declara por operación y no se amplía en runtime.
Los argumentos se validan en código antes de invocar el handler:

- un argumento fuera de la herramienta se descarta;
- los argumentos que el modelo no decide —usuario, Actor, destinatario,
  ámbito— se descartan siempre;
- una ruta absoluta, con `..` o con symlink externo se rechaza antes de
  tocar el filesystem.

El modelo nunca fija el remitente, el destinatario ni los permisos: esos
valores vienen del contexto autenticado.

## Proveedores

Los adapters están detrás de interfaces propias y se sustituyen sin cambiar el
contrato del flujo.

| Regla | Comportamiento |
|---|---|
| Intentos | **Tres como máximo**, incluido el primero. |
| Reintento | Solo ante errores transitorios y peticiones idempotentes. |
| Tiempo | Presupuesto de tiempo por operación y por llamada. |
| Salida inválida | Error explícito: nunca se reinterpreta. |
| Proveedor ausente | Fallo o borrador. **No hay fallback automático.** |

La clave `OPENROUTER_API_KEY` permanece en el entorno. La URL base y los
modelos seleccionados se guardan como una opción `context="ai",
name="openrouter"`; el seed aplica sólo cuando falta la opción. El clasificador
no tiene modelo predeterminado: el destino de un commit usa el
`classifier_model` guardado, leído desde la caché de configuración, y reutiliza
el proveedor mientras el modelo y la URL base no cambien. Sin ese valor el
commit se detiene con un error explícito, sin proveedor implícito. Los modelos
de chat se filtran por salida estructurada, los de embeddings por modalidad
`embedding`, y Jev se presenta por separado porque su endpoint anuncia salida
`decisions` sin parámetros estructurados compatibles con el adapter JSON
actual.

### Mapeo de la respuesta del modelo

Un modelo puede devolver el documento con nombres y anidación propios. El
mapeo guardado en `commit_normalizer_mapping` declara, para cada campo del
contrato del sistema, la ruta en el JSON del modelo: por ejemplo
`result.document.markdown`. Las listas se indexan con un número
(`items.0.text`). Si el mapeo falta, el normalizador acepta el contrato
directo `{"document": "..."}`.

La ruta guardada gobierna la petición, no solo la lectura. Con el mapeo
directo `document` el proveedor exige el esquema estricto
`{"document": "..."}`; con una ruta propia pide JSON libre e indica al modelo
que coloque el documento completo en esa ruta, para que la anidación guardada
pueda existir. Al leer, la ruta se resuelve primero; si no devuelve texto y la
respuesta trae el campo directo `document`, se usa ese valor y queda en la
traza. Si tampoco existe, la salida es inválida: nunca se busca el documento
en otra parte.

La pantalla de Opciones permite probar un modelo con una entrada fija y ver su
JSON. La prueba no guarda nada; una respuesta que no sea JSON deja el mapeo
deshabilitado. El backend valida la ruta al guardar y vuelve a resolverla al
normalizar: un valor que no sea un texto no vacío se rechaza como salida
inválida.

## Prompts e idioma

Todo prompt de sistema está en inglés. El idioma de la respuesta es el de la
persona y se pide explícitamente en la instrucción.

## Runtime

El grafo es síncrono por petición: sin cola, sin workers, sin checkpoint
durable y sin reanudación después de un reinicio. Cada operación tiene un
presupuesto de tiempo y de pasos, y el estado que se conserva es el
necesario para la auditoría: nunca el razonamiento del modelo.

## Dependencias

| Paquete | Uso |
|---|---|
| `langgraph` | Runtime del grafo de operaciones. |
| `google-genai` | Adapter alternativo de síntesis con Gemini. |
| `httpx` | Catálogo, normalizador, comandos y síntesis con OpenRouter. |
| `typesafe-sdk` | Clasificación con JEV. |
