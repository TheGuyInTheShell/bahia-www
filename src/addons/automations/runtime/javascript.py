"""Runner JavaScript aislado basado en el ejecutable Node y node:vm."""

from __future__ import annotations

import asyncio
import json
from typing import Protocol, cast

from src.addons.automations.domain.types import JsonObject, NodeEnvelope, validate_envelope

_BOOTSTRAP = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
try {
  const sandbox = Object.create(null);
  sandbox.input = input.envelope;
  const context = vm.createContext(sandbox, {
    codeGeneration: { strings: false, wasm: false }
  });
  const result = new vm.Script('(function(){\n' + input.code + '\n})()', { filename: 'automation.js' }).runInContext(
    context,
    { timeout: input.timeout_ms }
  );
  const encoded = JSON.stringify(result);
  if (encoded === undefined) throw new Error('result is not JSON serializable');
  process.stdout.write(JSON.stringify({ ok: true, envelope: JSON.parse(encoded) }));
} catch (error) {
  const message = String(error && error.message ? error.message : error).slice(0, 200);
  const code = error && error.code ? String(error.code) : 'javascript_execution_failed';
  process.stdout.write(JSON.stringify({ ok: false, code, message }));
}
"""


class JavascriptExecutionError(RuntimeError):
    pass


class JavascriptRunner(Protocol):
    async def run(
        self,
        code: str,
        envelope: NodeEnvelope,
        timeout_ms: int,
        max_output_bytes: int | None = None,
    ) -> NodeEnvelope:
        ...


class NodeJavascriptRunner:
    def __init__(
        self,
        executable: str = "node",
        max_input_bytes: int = 64 * 1024,
        max_output_bytes: int = 64 * 1024,
    ) -> None:
        self.executable = executable
        self.max_input_bytes = max_input_bytes
        self.max_output_bytes = max_output_bytes

    async def run(
        self,
        code: str,
        envelope: NodeEnvelope,
        timeout_ms: int,
        max_output_bytes: int | None = None,
    ) -> NodeEnvelope:
        output_limit = max_output_bytes or self.max_output_bytes
        payload = json.dumps(
            {"code": code, "envelope": envelope, "timeout_ms": timeout_ms},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        if len(payload.encode("utf-8")) > self.max_input_bytes:
            raise JavascriptExecutionError("javascript_input_limit")

        try:
            process = await asyncio.create_subprocess_exec(
                self.executable,
                "-e",
                _BOOTSTRAP,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise JavascriptExecutionError("javascript_runtime_unavailable") from exc

        try:
            stdout, _stderr = await asyncio.wait_for(
                process.communicate(payload.encode("utf-8")),
                timeout=timeout_ms / 1000 + 0.5,
            )
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.wait()
            raise JavascriptExecutionError("javascript_timeout") from exc

        if len(stdout) > output_limit:
            raise JavascriptExecutionError("javascript_output_limit")
        try:
            result = cast(dict[str, object], json.loads(stdout))
        except (TypeError, ValueError) as exc:
            raise JavascriptExecutionError("javascript_invalid_result") from exc
        if not result.get("ok"):
            error_code = result.get("code")
            if error_code == "ERR_SCRIPT_EXECUTION_TIMEOUT":
                raise JavascriptExecutionError("javascript_timeout")
            raise JavascriptExecutionError("javascript_execution_failed")
        try:
            return validate_envelope(cast(JsonObject, result.get("envelope")))
        except ValueError as exc:
            raise JavascriptExecutionError("javascript_invalid_envelope") from exc


__all__ = [
    "JavascriptExecutionError",
    "JavascriptRunner",
    "NodeJavascriptRunner",
]
