# Single Database Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run identity, Workspace and Knowledge tables from one shared `VanillaBaseAsync` metadata, engine/session, and database at `data/local.db`, while transferring Workspace and Knowledge rows from the existing files.

**Architecture:** Rebase Workspace and Knowledge models onto `BasicBaseAsync` or `RelationBaseAsync`, both sharing `VanillaBaseAsync`. Replace domain-specific engines, session dependencies, settings and Alembic environments with one async runtime connection and one migration chain. Retain the scheduler's sync engine against the same database file. Recreate local schema, copy only Workspace and Knowledge data into the new file, and retain the source files for verification/rollback.

**Tech Stack:** Python 3.12, SQLAlchemy async, Alembic, Turso embedded SQLite, stdlib `sqlite3`, pytest.

**Spec:** `docs/superpowers/specs/2026-10-23-single-database-design.md`

## Global Constraints

- `VanillaBaseAsync` is the single declarative metadata root.
- `BasicBaseAsync` remains the entity base; `RelationBaseAsync` remains the relation-table base.
- One async runtime engine, session factory, and `get_async_db` dependency target the single database; scheduler `engineSync` also targets that same database.
- Local runtime and Alembic use `TURSO_DB_PATH` (default `data/local.db`).
- Delete/recreate the existing local `local.db`; identity rows in it are intentionally not transferred.
- Copy Workspace and Knowledge rows from their current database files, preserving those files as untouched backups.
- Do not add endpoints or change HTTP contracts.
- Do not commit unless explicitly requested.
- PostgreSQL deployments with the old independent migration histories are not upgraded by this work; document this limitation.

## Review Focus

- **Colliding table names in the shared metadata:** test model registration raises no duplicate-table errors and includes every domain table (Task 1).
- **A repository or health check still targets a removed domain engine/dependency:** test the one async engine/dependency and that sync/async engines resolve to the same database (Task 2).
- **The generated initial migration omits a model or relation:** migrate a clean temporary database and compare its table set with `VanillaBaseAsync.metadata` (Task 3).
- **Source DB columns differ from the fresh target schema:** copy utility must fail before partial copy and leave sources unchanged (Task 4).
- **Partial/duplicate transfer or broken foreign keys:** test counts, IDs, rerun behavior and `PRAGMA foreign_key_check` (Task 4).

---

## File Structure

- `core/database/drivers/postgres/base.py`: shared declarative/entity/relation bases; retire the separate legacy `BaseAsync` metadata if no in-repo consumers remain.
- `src/modules/workspaces/**/models.py`, `src/modules/knowledge/**/models.py`: use shared entity/relation bases.
- `core/database/drivers/{turso,postgres}/async_connection.py` and `core/database/__init__.py`: one async engine/session/dependency and one health check.
- `core/database/drivers/{turso,postgres}/sync_connection.py`: retain the scheduler sync engine pointed at the same database.
- `core/config/settings.py`, `.env.example`: one configured database path/name.
- Workspace/Knowledge services, repositories, APIs and `src/domain/**`: use `get_async_db`.
- `core/database/migration_env.py`, `core/migrations/env.py`, `alembic.ini`, `core/migrations/versions/`: one Alembic environment and fresh initial revision; remove domain-specific migration environments.
- `scripts/merge_local_databases.py`: local-only, fail-fast transfer of Workspace and Knowledge rows into a migrated target.
- `src/tests/unitaries/workspaces/test_database_isolation.py`: replace three-store assertions with shared-metadata/one-engine assertions.
- `src/tests/unitaries/` and `core/tests/`: migration and transfer tests using temporary databases.
- `start.sh`, backend README, `docs/okf/{data,decisions,validation}.md`: document the single database and migration procedure.

## Tasks

### Task 1: Unify declarative model metadata

**Files:**
- Modify: `core/database/drivers/postgres/base.py`
- Modify: `src/modules/workspaces/**/models.py`
- Modify: `src/modules/knowledge/**/models.py`
- Test: `src/tests/unitaries/workspaces/test_database_isolation.py`

**Interfaces:**
- `VanillaBaseAsync.metadata` owns all identity, Workspace and Knowledge tables.
- `BasicBaseAsync` remains the shared base for entity tables.
- `RelationBaseAsync` remains the shared base for relation tables.

- [ ] **Step 1: Write the failing architecture tests** asserting all domain table names are present in `VanillaBaseAsync.metadata`, no domain-specific registries are imported, and representative entity/relation models share that metadata.
- [ ] **Step 2: Run `python -m pytest src/tests/unitaries/workspaces/test_database_isolation.py -q` and verify it fails on missing/isolated metadata.**
- [ ] **Step 3: Rebase each Workspace/Knowledge model** onto `BasicBaseAsync` or `RelationBaseAsync`, remove `WorkspacesBaseAsync`, `WorkspacesBasicBaseAsync`, `KnowledgeBaseAsync`, and `KnowledgeBasicBaseAsync`, and ensure the unused legacy `BaseAsync` does not retain an independent metadata registry (remove it if no consumers exist; otherwise make a compatibility alias to `VanillaBaseAsync`).
- [ ] **Step 4: Run the focused architecture tests and model-import check; verify no duplicate table registration.**

### Task 2: Consolidate runtime connections and dependency callers

**Files:**
- Modify: `core/database/drivers/turso/async_connection.py`
- Modify: `core/database/drivers/postgres/async_connection.py`
- Modify: `core/database/__init__.py`
- Modify: `core/config/settings.py`, `.env.example`
- Modify: all `src/modules/workspaces/**/{services,repository}.py`
- Modify: all `src/modules/knowledge/**/{services,repository}.py`
- Modify: `src/api/bahia/controller.py`, `src/api/extension/controller.py`, `src/api/workspaces/controller.py`
- Modify: `src/domain/{repository,services}/bahia_observability.py`
- Modify: `src/tests/e2e/setup_e2e.py` and database health/runtime tests
- Test: `src/tests/unitaries/workspaces/test_database_isolation.py`

**Interfaces:**
- Export one `engineAsync`, `SessionAsync`, `get_async_db`, and `ping_database` for async persistence.
- Workspace and Knowledge persistence signatures retain `db: AsyncSession`; only the dependency provider changes to `get_async_db`.

- [ ] **Step 1: Update the architecture tests** to assert one async engine/session/dependency, the sync scheduler engine uses the same database target, and no domain-specific engine/dependency exports remain.
- [ ] **Step 2: Run focused tests and verify failures expose the existing separate factories/configuration.**
- [ ] **Step 3: Remove Workspace/Knowledge engines, session factories, dependency generators, health pings, and path/name settings from both drivers and `core.database`; keep `engineSync`/`SessionSync` only for the scheduler and configure it against the same database path/name as the async engine.
- [ ] **Step 4: Change Workspace/Knowledge repositories, services and callers to import/use `get_async_db`; update E2E setup and health checks to use `SessionAsync`/`ping_database`.**
- [ ] **Step 5: Remove Workspace/Knowledge DB path/name entries from `.env.example`; keep `TURSO_DB_PATH` as the local path and `DB_NAME` as the single PostgreSQL database.
- [ ] **Step 6: Run the focused dependency/API/E2E setup tests and a literal search for removed identifiers; verify no runtime import references remain.**

### Task 3: Replace three Alembic histories with one fresh history

**Files:**
- Modify: `core/database/migration_env.py`
- Modify: `core/migrations/env.py`
- Modify: `alembic.ini`
- Modify: `start.sh`
- Replace: `core/migrations/versions/1ed9077763bc_initial_schema.py` with a newly generated unified initial revision
- Delete: `core/migrations_workspaces/` and `core/migrations_knowledge/`
- Test: `core/tests/` migration tests and relevant migration configuration tests

**Interfaces:**
- `alembic upgrade head` is the only schema command and targets `VanillaBaseAsync.metadata` at the one configured database.

- [ ] **Step 1: Add a migration test** using a temporary database to assert the unified target metadata and a single Alembic history.
- [ ] **Step 2: Run the migration test and verify current separate environments/configuration fail the new assertions.**
- [ ] **Step 3: Simplify migration configuration/environment to the identity-independent unified registry; remove the `workspaces` and `knowledge` Alembic groups and their start-script invocations.
- [ ] **Step 4: Generate a new initial migration from the complete registered model set; remove obsolete separate migration histories as specified.
- [ ] **Step 5: Run `python -m alembic upgrade head` against a temporary `TURSO_DB_PATH`; compare created tables to `VanillaBaseAsync.metadata.tables` and run `python -m alembic check`.**

### Task 4: Transfer Workspace and Knowledge rows into the fresh local database

**Files:**
- Create: `scripts/merge_local_databases.py`
- Test: `src/tests/unitaries/test_database_merge.py`

**Interfaces:**
- CLI inputs are explicit required paths: `--target`, `--workspaces-source`, and `--knowledge-source`.
- Transfer utility uses stdlib `sqlite3`, never deletes or writes to either source file, and exits non-zero on missing tables, incompatible columns, non-empty target tables, or failed integrity checks.

- [ ] **Step 1: Write tests with temporary source/target SQLite files** proving table/row/primary-key preservation, exact count checks, source immutability, rejection of non-empty targets, and foreign-key validation.
- [ ] **Step 2: Run `python -m pytest src/tests/unitaries/test_database_merge.py -q` and verify the utility is absent/failing.**
- [ ] **Step 3: Implement the CLI to copy all domain tables from each source except Alembic bookkeeping, require matching target tables/columns, perform each source copy transactionally, and verify `PRAGMA foreign_key_check` before success.
- [ ] **Step 4: Run utility tests; verify a failed copy rolls back destination writes and never mutates source files.**

### Task 5: Refresh docs, OKF knowledge, and end-to-end verification

**Files:**
- Modify: `start.sh`, `README.es.md`, `docs/okf/data.md`, `docs/okf/decisions.md`, `docs/okf/validation.md`
- Modify: relevant backend tests covering workspaces API and database isolation
- Runtime data: `data/local.db` (delete/recreate only after the migration and copy utility pass against temporary DBs)

- [ ] **Step 1: Update docs and OKF concepts** to describe one database, one migration command, the one-time local transfer, and the PostgreSQL migration limitation.
- [ ] **Step 2: Validate the OKF bundle** with the available OKF validator; fix all strict-mode errors/warnings.
- [ ] **Step 3: Verify the destructive workflow on temporary databases:** fresh migration, copy Workspace/Knowledge data, compare source/target table counts and IDs, and run foreign-key checks.
- [ ] **Step 4: After successful temporary verification and stopping any backend process using the file, remove the existing `data/local.db`, run `python -m alembic upgrade head`, then run the copy utility with explicit paths to the preserved `data/workspaces.db` and `data/knowledge.db` files.**
- [ ] **Step 5: Verify the resulting `data/local.db` contains all metadata tables and transferred rows; confirm both source database files remain unchanged.
- [ ] **Step 6: Run backend focused tests, full relevant test suite, `python -m alembic check`, and `git diff --check`; report any PostgreSQL deployment transition as out of scope.**

## Self-review

- **Spec coverage:** shared metadata (Task 1); one engine/config/dependency (Task 2); one fresh Alembic chain (Task 3); preserve Workspace/Knowledge data and source files (Task 4); delete/recreate local DB, document limitations and verify everything (Task 5).
- **Step scan:** each task begins with failing tests where applicable and ends with a focused verification; destructive local-file work is deferred until equivalent temporary-database verification passes.
- **Type consistency:** all module methods keep `AsyncSession`; only dependency providers change to `get_async_db`. The scheduler retains its existing synchronous session API against the same database.
- **Review focus coverage:** table collisions (Task 1); remaining legacy runtime imports (Task 2); omitted migration tables (Task 3); schema mismatch, partial transfer, duplicates and FK failures (Task 4).
- **Proportion:** five tasks map directly to the five coupled deliverables in the approved design; no commits are planned.
