"""Validador de conformidad OKF v0.2 para el bundle de bah-ia.

Implementa las tres reglas de §11 (conformidad) más las comprobaciones de
estructura de §8 (index.md) y §9 (log.md), y un chequeo de enlaces internos.

Uso:
    python scripts/okf_validate.py docs/okf [--strict]

Códigos de salida:
    0  sin errores (y sin warnings si --strict)
    1  se encontraron errores, o warnings con --strict
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.stderr.write("Falta 'pyyaml'. Instálala con: pip install pyyaml\n")
    raise SystemExit(2)

RESERVED = {"index.md", "log.md"}
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


class Report:
    """Acumula errores y warnings del validador."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)

    def report(self, bundle: Path) -> int:
        for message in self.errors:
            print(f"ERROR  {message}")
        for message in self.warnings:
            print(f"WARN   {message}")
        print()
        print(f"{bundle}: {len(self.errors)} error(s), {len(self.warnings)} warning(s)")
        return 1 if self.errors else 0


def split_frontmatter(path: Path, report: Report):
    """Devuelve (frontmatter, body) o None si el bloque no es parseable."""
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    if not match:
        report.error(f"{path}: falta el bloque de frontmatter YAML")
        return None
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        report.error(f"{path}: frontmatter no parseable ({exc})")
        return None
    if not isinstance(meta, dict):
        report.error(f"{path}: el frontmatter no es un mapeo")
        return None
    return meta, text[match.end():]


def check_concept(path: Path, report: Report) -> None:
    """Aplica §11.1 y §11.2: frontmatter parseable y 'type' no vacío."""
    parsed = split_frontmatter(path, report)
    if parsed is None:
        return
    meta = parsed[0]
    type_value = meta.get("type")
    if type_value is None:
        report.error(f"{path}: falta el campo obligatorio 'type'")
    elif not isinstance(type_value, str) or not type_value.strip():
        report.error(f"{path}: el campo 'type' debe ser una cadena no vacía")


def check_index(path: Path, report: Report) -> None:
    """Aplica §8: un index.md no lleva frontmatter salvo okf_version en la raíz."""
    text = path.read_text(encoding="utf-8")
    if text.startswith("---\n"):
        report.warn(f"{path}: index.md no debería llevar frontmatter (§8)")
    if not text.lstrip().startswith("#"):
        report.warn(f"{path}: index.md debería empezar con un encabezado (§8)")


def check_log(path: Path, report: Report) -> None:
    """Aplica §9: fechas ISO agrupadas, de la más reciente a la más antigua."""
    text = path.read_text(encoding="utf-8")
    dates = re.findall(r"^##\s+(\d{4}-\d{2}-\d{2})\s*$", text, re.MULTILINE)
    if not dates:
        report.warn(f"{path}: log.md no tiene entradas de fecha ISO (§9)")
        return
    for earlier, later in zip(dates, dates[1:]):
        if earlier < later:
            report.error(
                f"{path}: las entradas van de la más reciente a la más antigua "
                f"({earlier} antes que {later})"
            )


def check_links(path: Path, bundle: Path, report: Report) -> None:
    """Comprueba que los enlaces markdown relativos apunten a ficheros del bundle."""
    text = path.read_text(encoding="utf-8")
    for target in LINK_RE.findall(text):
        target = target.split("#", 1)[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        if target.startswith("/"):
            resolved = bundle / target.lstrip("/")
        else:
            resolved = (path.parent / target).resolve()
        if resolved.is_dir():
            continue
        if not resolved.exists():
            report.warn(f"{path}: enlace roto -> {target}")


def validate(bundle: Path, strict: bool) -> int:
    report = Report()
    markdown = sorted(bundle.rglob("*.md"))
    if not markdown:
        report.error(f"{bundle}: el bundle no contiene ficheros .md")

    concepts = 0
    for path in markdown:
        if path.name in RESERVED:
            continue
        concepts += 1
        check_concept(path, report)

    for path in markdown:
        if path.name == "index.md":
            check_index(path, report)
        elif path.name == "log.md":
            check_log(path, report)

    for path in markdown:
        check_links(path, bundle, report)

    print(f"Conceptos validados: {concepts}")
    print(f"Ficheros markdown: {len(markdown)}")
    print()
    code = report.report(bundle)
    if strict and report.warnings and code == 0:
        return 1
    return code


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida un bundle OKF v0.2.")
    parser.add_argument("bundle", type=Path, help="directorio del bundle")
    parser.add_argument(
        "--strict", action="store_true", help="tratar los warnings como fallo"
    )
    args = parser.parse_args()
    if not args.bundle.is_dir():
        sys.stderr.write(f"No es un directorio: {args.bundle}\n")
        return 2
    return validate(args.bundle.resolve(), args.strict)


if __name__ == "__main__":
    raise SystemExit(main())
