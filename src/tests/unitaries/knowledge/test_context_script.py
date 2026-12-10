import importlib.util
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[5]
    / ".opencode"
    / "agents"
    / "bahia_context.py"
)
SPEC = importlib.util.spec_from_file_location("bahia_context", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
bahia_context = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bahia_context)


class FakeResponse:
    status = 200

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def read(self):
        return self._body


def test_context_check_returns_cached_context_when_version_matches(tmp_path):
    url = "https://bahia.test/api/v1/knowledge/context/version"
    context = {
        "version": "v1",
        "areas": [
            {
                "category": "definitions",
                "slug": "sistemas",
                "title": "Sistemas",
                "description": "Procesos de sistemas.",
            }
        ],
    }
    cache = tmp_path / "context.json"
    cache.write_text(json.dumps({"url": url, "context": context}), encoding="utf-8")
    request_seen = []

    def open_url(request, timeout):
        request_seen.append(request)
        return FakeResponse({"version": "v1"})

    with patch.object(bahia_context.urllib.request, "urlopen", open_url):
        result = bahia_context.check_context(url, cache)

    assert result == {"status": "current", "context": context}
    assert request_seen[0].get_header("Authorization") is None


def test_context_check_marks_cached_context_stale_when_version_changes(tmp_path):
    url = "https://bahia.test/api/v1/knowledge/context/version"
    old_context = {
        "version": "v1",
        "areas": [
            {
                "category": "definitions",
                "slug": "sistemas",
                "title": "Sistemas",
                "description": "Procesos de sistemas.",
            }
        ],
    }
    cache = tmp_path / "context.json"
    cache.write_text(
        json.dumps({"url": url, "context": old_context}),
        encoding="utf-8",
    )

    with patch.object(
        bahia_context.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse({"version": "v2"}),
    ):
        result = bahia_context.check_context(url, cache)

    assert result == {"status": "stale", "version": "v2"}
    assert json.loads(cache.read_text(encoding="utf-8"))["context"] == old_context


def test_context_save_accepts_only_the_current_version(tmp_path):
    url = "https://bahia.test/api/v1/knowledge/context/version"
    cache = tmp_path / "context.json"
    context = {
        "version": "v2",
        "areas": [
            {
                "category": "workflows",
                "slug": "sistemas",
                "title": "Sistemas",
                "description": "Procesos de sistemas.",
            }
        ],
    }

    with patch.object(
        bahia_context.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse({"version": "v2"}),
    ):
        result = bahia_context.save_context(url, cache, context)

    assert result == {"status": "saved", "version": "v2"}
    assert json.loads(cache.read_text(encoding="utf-8")) == {
        "url": url,
        "context": context,
    }


def test_context_save_rejects_an_obsolete_mcp_snapshot(tmp_path):
    url = "https://bahia.test/api/v1/knowledge/context/version"
    context = {"version": "v1", "areas": []}

    with patch.object(
        bahia_context.urllib.request,
        "urlopen",
        lambda request, timeout: FakeResponse({"version": "v2"}),
    ):
        try:
            bahia_context.save_context(url, tmp_path / "context.json", context)
        except ValueError as error:
            assert "changed while it was being saved" in str(error)
        else:
            raise AssertionError("An obsolete context snapshot must not be cached.")

    assert not (tmp_path / "context.json").exists()


def test_context_url_uses_merged_opencode_mcp_configuration(tmp_path):
    project = tmp_path / "project"
    config_home = tmp_path / "user-config" / "opencode"
    project.mkdir()
    config_home.mkdir(parents=True)
    (config_home / "opencode.json").write_text(
        json.dumps(
            {
                "mcp": {
                    "servers": {
                        "bahia-knowledge": {
                            "url": "https://global.example/mcp/"
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (project / "opencode.json").write_text(
        json.dumps(
            {
                "mcp": {
                    "servers": {
                        "bahia-knowledge": {
                            "url": "http://127.0.0.1:8001/mcp/"
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    hidden_config = project / ".opencode"
    hidden_config.mkdir()
    (hidden_config / "opencode.jsonc").write_text(
        """
        {
          // The nearest project config takes precedence.
          "mcp": {
            "servers": {
              "bahia-knowledge": {
                "url": "https://bahia.example/mcp/",
              },
            },
          },
        }
        """,
        encoding="utf-8",
    )

    result = bahia_context.resolve_context_url(
        cwd=project,
        config_home=config_home,
    )

    assert result == "https://bahia.example/api/v1/knowledge/context/version"


def test_context_url_accepts_an_explicit_override(tmp_path):
    result = bahia_context.resolve_context_url(
        cwd=tmp_path,
        config_home=tmp_path / "missing",
        override="https://override.example/api/v1/knowledge/context/version",
    )

    assert result == "https://override.example/api/v1/knowledge/context/version"
