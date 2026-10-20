import importlib
import sys
from pathlib import Path


def import_models() -> None:
    """Importa modelos de módulos y addons para el metadata de Alembic."""
    root_path = str(Path(__file__).parent.parent.parent.resolve())
    src_path = str((Path(__file__).parent.parent.parent / "src").resolve())

    if root_path not in sys.path:
        sys.path.append(root_path)
    if src_path not in sys.path:
        sys.path.append(src_path)

    base_path = Path(root_path) / "src" / "modules"
    if base_path.exists():
        print(f"[*] Discovering models in {base_path}...")
        for path in base_path.rglob("models.py"):
            try:
                relative_path = path.relative_to(base_path.parent.parent)
                module_name = str(relative_path.with_suffix("")).replace("\\", ".").replace("/", ".")
                print(f"[*] Importing model module: {module_name}")
                importlib.import_module(module_name)
            except Exception as exc:
                print(f"[!] Error importing model {path}: {exc}")

    from core.lib.register.addon_loader import discover, register_model_modules

    for manifest in discover():
        register_model_modules(manifest)


if __name__ == "__main__":
    import_models()
