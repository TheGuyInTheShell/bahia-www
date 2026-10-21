"""Módulo: CommandLog.

Registro de los comandos que entran al sistema: acción, origen, usuario,
workspace, sesión, estado y motivos del resultado. Nunca guarda el cuerpo
del mensaje ni el razonamiento del modelo.

- `models.py` — `CommandLog`
- `schemas.py` — `CommandLogRead`, `CommandLogPage`
- `repository.py` — `CommandLogRepository`
- `services.py` — `CommandLogService`
"""
