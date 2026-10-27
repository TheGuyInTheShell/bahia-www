# Database Models

In `bah-ia`, database models are built using SQLAlchemy 2.0 with asynchronous engine support. 

## Key Architectural Rules

1. **Base Class**: Models inherit from the base of their store: `BasicBaseAsync` for the identity database, `WorkspacesBasicBaseAsync` for the Workspace database, or `KnowledgeBasicBaseAsync` for the Knowledge database. All three share `EntityCRUDMixin`, which provides the asynchronous functionality, common table arguments, and essential timestamp fields (`created_at`, `updated_at`, `deleted_at`).
2. **Type Mapping**: We exclusively use SQLAlchemy 2.0's `Mapped[T]` combined with `mapped_column()` for declarative field mapping.
3. **Encapsulation**: Models define structure, relationships, and table arguments (like indexes). They **do not** commit to the database. `db.commit()` is explicitly handled by the Controller or Service layers.
4. **Soft Deletion**: Records are generally soft-deleted via the `deleted_at` column rather than hard-deleted. Use conditional indexing to optimise performance for active records.
5. **One Shared Registry**: Identity, Workspace and Knowledge models use the shared `VanillaBaseAsync.metadata`; cross-domain foreign keys and joins can be represented in the same database.

## Agent Skills Reference

For comprehensive instructions on generating models—including simple columns, foreign keys, self-referential tree relations, and setting up complex indexes (e.g. `to_tsvector_ix` for full-text searches)—please refer to the agent skill:

👉 **[generate-model](../../.agents/skills/generate-model/SKILL.md)**

If you are generating a full business unit, refer to the module generator:

👉 **[generate-module](../../.agents/skills/generate-module/SKILL.md)**
