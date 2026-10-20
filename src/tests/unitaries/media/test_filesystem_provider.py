import pytest
from pathlib import Path
from plugins.media.includes.provider import FilesystemProvider


class TestFilesystemProviderSave:
    def test_save_writes_file(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        key = "avatars/abc.jpg"
        data = b"fake-jpeg-data"
        provider.save(key, data)
        full_path = tmp_path / key
        assert full_path.exists()
        assert full_path.read_bytes() == data

    def test_save_creates_parent_dirs(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        key = "nested/deep/avatars/x.png"
        provider.save(key, b"png-data")
        assert (tmp_path / key).exists()

    def test_save_overwrites_existing(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        key = "avatars/dup.jpg"
        provider.save(key, b"old")
        provider.save(key, b"new")
        assert (tmp_path / key).read_bytes() == b"new"


class TestFilesystemProviderRead:
    def test_read_returns_bytes(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        provider.save("readme.txt", b"hello")
        assert provider.read("readme.txt") == b"hello"

    def test_read_missing_returns_none(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        assert provider.read("does-not-exist") is None


class TestFilesystemProviderDelete:
    def test_delete_removes_file(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        provider.save("del.txt", b"bye")
        provider.delete("del.txt")
        assert not (tmp_path / "del.txt").exists()

    def test_delete_missing_no_error(self, tmp_path):
        provider = FilesystemProvider(tmp_path)
        provider.delete("no-file")


class TestFilesystemProviderUrl:
    def test_url_prepends_media_prefix(self):
        provider = FilesystemProvider(Path("/any/root"))
        assert provider.url("avatars/uuid.jpg") == "/media/avatars/uuid.jpg"

    def test_url_normalizes_relative_key(self):
        provider = FilesystemProvider(Path("/root"))
        assert provider.url("docs/report.pdf") == "/media/docs/report.pdf"
