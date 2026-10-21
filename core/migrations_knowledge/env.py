"""Alembic environment for the Knowledge database.

Target registry: ``KnowledgeBaseAsync`` (area catalogue, global document
references, provenance relations and global embeddings).

Run with::

    alembic -n knowledge upgrade head
"""

import os
import sys

# Ensure project root is in path
root_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if root_path not in sys.path:
    sys.path.append(root_path)

from core.database.migration_env import KNOWLEDGE, run_migrations

run_migrations(KNOWLEDGE)
