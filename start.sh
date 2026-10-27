#!/bin/sh

# Fail immediately if any command fails
set -e

echo "Starting deployment script..."

# ===== DEBUG: Diagnose container state =====
echo "--- Python & Uvicorn version ---"
python --version
uvicorn --version || echo "Uvicorn not found in path"
echo "===== END DEBUG ====="

# Push Alembic schema to database if the service exists
# La app arranca igual sin esquema (arranque optimista), pero el fallo debe quedar
# explícito: sin tablas, los módulos que las usan quedan degradados en runtime.
# El backend mantiene una sola base para identidad, workspaces y knowledge.
echo "Pushing Alembic schema to database (if configured)..."
if alembic upgrade head; then
  echo "Database schema up to date."
else
  echo "ERROR: Alembic NO aplicó las migraciones. Revisa DB_DRIVER y la configuración de la base." >&2
  echo "ERROR: Las tablas que falten aparecerán como 'relation does not exist' en runtime." >&2
fi

echo "Starting FastAPI server..."

# Start the Python server. Shield Socket.IO sessions are process-local;
# scale workers only after adding a shared Socket.IO manager/session store.
exec uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers
