from pathlib import Path


class FilesystemProvider:
    def __init__(self, root: Path):
        self.root = Path(root)

    def save(self, key: str, data: bytes) -> None:
        full_path = self.root / key
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(data)

    def read(self, key: str) -> bytes | None:
        full_path = self.root / key
        if not full_path.is_file():
            return None
        return full_path.read_bytes()

    def delete(self, key: str) -> None:
        full_path = self.root / key
        try:
            full_path.unlink(missing_ok=True)
        except OSError:
            pass

    def url(self, key: str) -> str:
        return "/media/" + key.lstrip("/")
