"""Exporta el esquema SQLAlchemy completo a un diagrama DBML.

Uso:
    python scripts/export_dbml.py [salida.dbml]

Importa todos los `models.py` descubiertos por `core.database.models_registry`
(módulos + addons) y serializa la metadata compartida de `VanillaBaseAsync`.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from sqlalchemy import Column, ForeignKeyConstraint, Integer, Table
from sqlalchemy.dialects import sqlite
from sqlalchemy.orm import configure_mappers
from sqlalchemy.sql.elements import ClauseElement
from sqlalchemy.sql.schema import UniqueConstraint

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from core.database import VanillaBaseAsync  # noqa: E402
from core.database.models_registry import import_models  # noqa: E402

RESERVED = {"table", "tablegroup", "ref", "enum", "project", "note", "indexes"}


def ident(name: str) -> str:
    """Cita un identificador DBML solo cuando es necesario."""
    if name.lower() in RESERVED or not name.replace("_", "").isalnum():
        return f'"{name}"'
    return name


def dbml_type(column: Column) -> str:
    compiled = column.type.compile(dialect=sqlite.dialect())
    return compiled.lower().replace(" ", "")


def literal(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return f"`{value.isoformat()}`"
    return "'" + str(value).replace("'", "\\'") + "'"


def default_value(column: Column) -> str | None:
    """Default DBML: literal Python o expresión SQL (func.now(), texto crudo)."""
    arg = getattr(column.default, "arg", None)
    if isinstance(arg, ClauseElement):
        return f"`{arg}`"
    if arg is not None and not callable(arg):
        return literal(arg)
    server = column.server_default
    if server is not None:
        text = getattr(server, "arg", None)
        if text is not None:
            return f"`{getattr(text, 'text', text)}`"
    return None


def model_classes() -> list[type]:
    try:
        configure_mappers()
    except Exception:
        pass
    registry = getattr(VanillaBaseAsync, "registry", None)
    if registry is None:
        return []
    return [c for c in registry._class_registry.values() if isinstance(c, type)]


def class_for(table: Table, classes: list[type]):
    return next((c for c in classes if getattr(c, "__table__", None) is table), None)


def table_group(table: Table, classes: list[type]) -> str | None:
    model = class_for(table, classes)
    if model is None:
        return None
    parts = model.__module__.split(".")
    for root in ("modules", "addons"):
        if root in parts and len(parts) > parts.index(root) + 1:
            tail = parts[parts.index(root) + 1]
            return f"addons.{tail}" if root == "addons" else tail
    return None


def plain_index(index) -> tuple[list[str], bool] | None:
    """Columnas simples del índice, o None si usa expresiones."""
    columns = [expression for expression in index.expressions]
    if not all(isinstance(column, Column) for column in columns):
        return None
    return [column.name for column in columns], index.unique


def unique_column_sets(table: Table) -> set[tuple[str, ...]]:
    sets: set[tuple[str, ...]] = {
        (column.name,) for column in table.columns if column.unique
    }
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            sets.add(tuple(sorted(column.name for column in constraint.columns)))
    return sets


def is_single_unique(column: Column, primary: tuple[str, ...]) -> bool:
    """La columna es única por sí sola (UNIQUE o PK de una sola columna)."""
    return bool(column.unique) or (column.primary_key and len(primary) == 1)


def ref_operator(column: Column, primary: tuple[str, ...]) -> str:
    """Operador DBML que respeta nulabilidad y unicidad de la columna FK.

    ``>`` (many-to-one) exige NOT NULL; ``>?`` admite nulos; ``-``/``-?``
    son one-to-one (columna FK única).
    """
    if is_single_unique(column, primary):
        return "-?" if column.nullable else "-"
    return ">?" if column.nullable else ">"


def render_table(table: Table, classes: list[type]) -> list[str]:
    primary = tuple(column.name for column in table.columns if column.primary_key)
    composite_pk = len(primary) > 1
    lines = [f"Table {ident(table.name)} {{"]
    ordered = [c for c in table.columns if c.primary_key] + [
        c for c in table.columns if not c.primary_key
    ]
    for column in ordered:
        settings: list[str] = []
        if column.primary_key and not composite_pk:
            settings.append("pk")
        if not column.nullable and not (column.primary_key and not composite_pk):
            settings.append("not null")
        if column.unique and not column.primary_key:
            settings.append("unique")
        default = default_value(column)
        if default is not None:
            settings.append(f"default: {default}")
        suffix = f" [{', '.join(settings)}]" if settings else ""
        lines.append(f"  {ident(column.name)} {dbml_type(column)}{suffix}")

    indexed = unique_column_sets(table)
    entries: list[tuple[tuple[str, ...], bool, str | None]] = []
    if composite_pk:
        entries.append((primary, True, None))
    for index in table.indexes:
        parsed = plain_index(index)
        if parsed is None:
            continue
        columns, is_unique = parsed
        key = tuple(sorted(columns))
        if is_unique and (key in indexed or (composite_pk and key == tuple(sorted(primary)))):
            continue
        entries.append((tuple(columns), is_unique, index.name))
    entries.sort(key=lambda entry: (entry[0], str(entry[2] or "")))

    indexes: list[str] = []
    for columns, is_unique, name in entries:
        if name is None:
            indexes.append(f"    ({', '.join(ident(c) for c in columns)}) [pk]")
            continue
        flags = (["unique"] if is_unique else []) + [f"name: {literal(name)}"]
        indexes.append(f"    ({', '.join(ident(c) for c in columns)}) [{', '.join(flags)}]")
    if indexes:
        lines.extend(["", "  indexes {", *indexes, "  }"])

    model = class_for(table, classes)
    doc = (model.__doc__ if model else None) or ""
    summary = " ".join(doc.strip().split())
    if summary:
        lines.extend(["", f"  Note: {literal(summary[:400])}"])
    lines.append("}")
    return lines


def render_refs(table: Table) -> list[str]:
    primary = tuple(column.name for column in table.columns if column.primary_key)
    refs: list[tuple[str, str]] = []
    for constraint in table.constraints:
        if not isinstance(constraint, ForeignKeyConstraint):
            continue
        constraints = sorted(constraint.elements, key=lambda element: element.parent.name)
        name = str(constraint.name) if constraint.name else (
            f"fk_{table.name}_{'_'.join(e.parent.name for e in constraints)}"
        )
        for element in constraints:
            remote = element.column.table
            ref_name = name if len(constraints) == 1 else f"{name}_{element.parent.name}"
            refs.append(
                (
                    ref_name,
                    f"Ref {ident(ref_name)}: {ident(table.name)}.{ident(element.parent.name)}"
                    f" {ref_operator(element.parent, primary)}"
                    f" {ident(remote.name)}.{ident(element.column.name)}",
                )
            )
    refs.sort(key=lambda entry: entry[0])
    return [line for _, line in refs]


def plural_singular(token: str) -> str:
    """Forma singular aproximada de un token de nombre de tabla."""
    return token[:-1] if token.endswith("s") else token


def token_window_match(stem: list[str], table_tokens: list[str]) -> bool:
    """El nombre de tabla contiene los tokens del stem como ventana contigua."""
    size = len(stem)
    if size == 0 or size > len(table_tokens):
        return False
    for start in range(len(table_tokens) - size + 1):
        window = table_tokens[start : start + size]
        if all(plural_singular(token) == expected for token, expected in zip(window, stem)):
            return True
    return False


def infer_target(column_name: str, table: Table, groups: dict[str, str]) -> Table | None:
    """Tabla destino inferida para una columna ``*_id`` sin FK declarada.

    Acorta el nombre por la izquierda (``owner_user_id`` → ``user``) y elige la
    tabla candidata más cercana al módulo de origen y con menos tokens extra.
    """
    metadata = table.metadata
    candidates: list[tuple[int, int, int, str, Table]] = []
    tokens = column_name.split("_")[:-1]
    source_group = groups.get(table.name)

    for cut in range(len(tokens)):
        stem = tokens[cut:]
        for name, other in metadata.tables.items():
            if other is table:
                continue
            other_tokens = name.split("_")
            if not token_window_match(stem, other_tokens):
                continue
            pk = [column for column in other.columns if column.primary_key]
            if len(pk) != 1 or pk[0].name != "id":
                continue
            candidates.append(
                (
                    0 if groups.get(name) and groups.get(name) == source_group else 1,
                    len(other_tokens) - len(stem),
                    len(name),
                    name,
                    other,
                )
            )
        if candidates:
            break

    if not candidates:
        return None
    candidates.sort(key=lambda candidate: candidate[:4])
    best = candidates[0]
    if len(candidates) > 1 and candidates[1][:4] == best[:4]:
        return None
    return best[4]


USER_COLUMNS = {"created_by", "updated_by", "deleted_by"}


def render_inferred_refs(table: Table, groups: dict[str, str]) -> list[str]:
    """Refs deducidas por convención ``<tabla>_id`` para columnas sin FK."""
    primary = tuple(column.name for column in table.columns if column.primary_key)
    declared = {
        element.parent.name
        for constraint in table.constraints
        if isinstance(constraint, ForeignKeyConstraint)
        for element in constraint.elements
    }
    refs: list[str] = []
    for column in table.columns:
        name = column.name
        if name in declared or name in {"id", "uid"}:
            continue
        if not isinstance(column.type, Integer):
            continue
        if name in USER_COLUMNS:
            remote = table.metadata.tables.get("users")
        elif name.endswith("_id"):
            remote = infer_target(name, table, groups)
        else:
            continue
        if remote is None:
            continue
        ref_name = f"infer_{table.name}_{name}"
        refs.append(
            f"Ref {ident(ref_name)}: {ident(table.name)}.{ident(name)}"
            f" {ref_operator(column, primary)}"
            f" {ident(remote.name)}.{ident('id')}"
        )
    return sorted(refs)


def main() -> None:
    args = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    infer = "--no-infer" not in sys.argv[1:]
    target = Path(args[0]) if args else ROOT / "docs" / "backend" / "database.dbml"
    import_models()
    classes = model_classes()
    tables = sorted(VanillaBaseAsync.metadata.tables.values(), key=lambda t: t.name)

    out: list[str] = [
        "// Esquema de base de datos generado desde los modelos SQLAlchemy.",
        "// Regenerar con: python scripts/export_dbml.py",
        "",
        "Project bahia {",
        "  database_type: 'SQLite'",
        "  Note: 'Turso/libSQL (SQLite-compatible) y PostgreSQL comparten el mismo metadata'",
        "}",
        "",
    ]

    groups: dict[str, list[str]] = {}
    group_of: dict[str, str] = {}
    for table in tables:
        out.extend(render_table(table, classes))
        out.append("")
        group = table_group(table, classes)
        if group:
            groups.setdefault(group, []).append(table.name)
            group_of[table.name] = group

    out.extend(["// --- Relaciones declaradas (ForeignKey) ---", ""])
    for table in tables:
        refs = render_refs(table)
        if refs:
            out.extend(refs)
            out.append("")

    inferred_table = 0
    if infer:
        inferred_lines: list[str] = []
        for table in tables:
            refs = render_inferred_refs(table, group_of)
            if refs:
                inferred_table += len(refs)
                inferred_lines.extend(refs)
        if inferred_lines:
            out.extend(
                [
                    "// --- Relaciones inferidas por convención (<tabla>_id sin FK) ---",
                    "// Deducidas del nombre de la columna; no existen constraints en la base.",
                    "",
                ]
            )
            out.extend(inferred_lines)
            out.append("")

    if groups:
        out.append("// --- Grupos por módulo ---")
        out.append("")
        for group, names in sorted(groups.items()):
            out.append(f"TableGroup {ident(group)} {{")
            out.extend(f"  {ident(name)}" for name in names)
            out.extend(["}", ""])

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    print(
        f"DBML escrito en {target} ({len(tables)} tablas, {len(groups)} grupos, "
        f"{inferred_table} relaciones inferidas)"
    )


if __name__ == "__main__":
    main()
