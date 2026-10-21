"""Alembic environment for the Workspace database.

Target registry: ``WorkspacesBaseAsync`` (workspaces, memberships, actor
profiles, invitations, sessions, messages, operations, audit events,
document references and workspace-scoped embeddings).

Run with::

    alembic -n workspaces upgrade head
"""

import os
import sys

# Ensure project root is in path
root_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if root_path not in sys.path:
    sys.path.append(root_path)

from core.database.migration_env import WORKSPACES, run_migrations

run_migrations(WORKSPACES)
