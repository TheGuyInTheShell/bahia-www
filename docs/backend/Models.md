# Database Models

In `easy-pos`, database models are built using SQLAlchemy 2.0 with asynchronous engine support. 

## Key Architectural Rules

1. **Base Class**: All models must inherit from `core.database.BasicBaseAsync`. This provides the fundamental asynchronous functionality, common table arguments, and essential timestamp fields (`created_at`, `updated_at`, `deleted_at`).
2. **Type Mapping**: We exclusively use SQLAlchemy 2.0's `Mapped[T]` combined with `mapped_column()` for declarative field mapping.
3. **Encapsulation**: Models define structure, relationships, and table arguments (like indexes). They **do not** commit to the database. `db.commit()` is explicitly handled by the Controller or Service layers.
4. **Soft Deletion**: Records are generally soft-deleted via the `deleted_at` column rather than hard-deleted. Use conditional indexing to optimise performance for active records.

## Agent Skills Reference

For comprehensive instructions on generating models—including simple columns, foreign keys, self-referential tree relations, and setting up complex indexes (e.g. `to_tsvector_ix` for full-text searches)—please refer to the agent skill:

👉 **[generate-model](../../.agents/skills/generate-model/SKILL.md)**

If you are generating a full business unit, refer to the module generator:

👉 **[generate-module](../../.agents/skills/generate-module/SKILL.md)**
