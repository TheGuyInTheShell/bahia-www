import assert from "node:assert/strict";
import test from "node:test";

import {
  commitIsReady,
  completedRunStatus,
  createLabModel,
  formatTestCommand,
} from "../../app/assets/ts/pages/lab-model.ts";

function lab() {
  let runs = 0;
  return createLabModel({
    newRunId: () =>
      `00000000-0000-4000-8000-${String(++runs).padStart(12, "0")}`,
    now: () => 1_700_000_000_000 + runs,
  });
}

test("formats search commands with escaped query blocks", () => {
  const result = formatTestCommand("search", 'índices & <commit> "x"');

  assert.equal(
    result.instruction,
    '$[search]\n<query format="references">índices &amp; &lt;commit&gt; &quot;x&quot;</query>',
  );
  assert.equal(result.content, result.instruction);
});

test("formats search and find with the requested Knowledge output format", () => {
  assert.equal(
    formatTestCommand("search:one", "documento de prueba", "mixed").content,
    '$[search:one]\n<query format="mixed">documento de prueba</query>',
  );
  assert.equal(
    formatTestCommand("find", "investiga el documento").instruction,
    '$[find]\n<query format="synthesis">investiga el documento</query>',
  );
});

test("formats get batches as the API JSON contract and enforces line bounds", () => {
  const result = formatTestCommand(
    "get",
    '<items><item reference="definitions/tests/example.md@0123456789ab"/><item reference="workflows/tests/example.md@abcdef012345" start_line="4" end_line="12"/></items>',
  );

  assert.deepEqual(JSON.parse(result.content), {
    items: [
      { reference: "definitions/tests/example.md@0123456789ab" },
      {
        reference: "workflows/tests/example.md@abcdef012345",
        start_line: 4,
        end_line: 12,
      },
    ],
  });
  assert.equal(result.instruction.startsWith("$[get]\n<items>"), true);
  assert.throws(
    () =>
      formatTestCommand(
        "get",
        '<items><item reference="definitions/tests/example.md@0123456789ab" start_line="1" end_line="501"/></items>',
      ),
    { code: "COMMAND_INVALID" },
  );
});

test("separates the executable query instruction from the visible command", () => {
  const result = formatTestCommand(
    "query",
    "¿Qué decidimos sobre <índice> & SQLite?",
  );

  assert.equal(
    result.instruction,
    "$[query]\n<query>¿Qué decidimos sobre &lt;índice&gt; &amp; SQLite?</query>",
  );
  assert.equal(result.content, "¿Qué decidimos sobre <índice> & SQLite?");
});

test("normalizes an OKF commit document and aliases the folder type", () => {
  const result = formatTestCommand(
    "commit",
    "type: decisions\ntitle: Índice\ndescription: Decisión.\n\n# Índice",
  );

  assert.equal(
    result.content,
    "---\ntype: decision\ntitle: Índice\ndescription: Decisión.\n---\n\n# Índice",
  );
  assert.equal(result.instruction, `$[commit]\n${result.content}`);
});

test("rejects an empty instruction", () => {
  assert.throws(() => formatTestCommand("find", "   "), {
    code: "COMMAND_INPUT_REQUIRED",
  });
});

test("keeps independent chat histories and routes a handoff only to its destination", () => {
  const model = lab();
  const first = model.createChat("Chat A");
  const second = model.createChat("Chat B");

  model.appendMessage(first.id, { role: "user", text: "hola A" });
  model.routeSimulatedMessage(first.id, second.id, "¿Qué sabes del índice?");

  assert.deepEqual(
    model.getChat(first.id)?.messages.map((message) => message.text),
    ["hola A"],
  );
  assert.deepEqual(
    model.getChat(second.id)?.messages.map((message) => message.text),
    ["¿Qué sabes del índice?"],
  );
  assert.equal(model.getChat(second.id)?.messages[0]?.role, "handoff");
});

test("rejects a handoff to the same chat", () => {
  const model = lab();
  const first = model.createChat("Chat A");

  assert.throws(() => model.routeSimulatedMessage(first.id, first.id, "x"), {
    code: "TEST_HANDOFF_INVALID",
  });
});

test("stores trace events with stable order and sequence", () => {
  const model = lab();
  const chat = model.createChat("Chat A");
  const run = model.startRun(chat.id, "find", formatTestCommand("find", "q"));

  model.appendTraceEvent(run.id, { event: "research.plan.request", data: {} });
  model.appendTraceEvent(run.id, {
    event: "research.plan.response",
    data: { status: "ok" },
  });

  assert.deepEqual(
    model.getRun(run.id)?.trace.map((event) => event.event),
    ["research.plan.request", "research.plan.response"],
  );
  assert.deepEqual(
    model.getRun(run.id)?.trace.map((event) => event.sequence),
    [1, 2],
  );
});

test("keeps a prepared commit awaiting a separate approval", () => {
  const model = lab();
  const chat = model.createChat("Chat A");
  const run = model.startRun(
    chat.id,
    "commit",
    formatTestCommand("commit", "---\ntype: decision\n---\nCuerpo."),
  );
  model.finishRun(run.id, "succeeded", {
    status: "ready",
    operation_id: run.id,
  });

  assert.equal(commitIsReady(model.getRun(run.id)!), true);
  assert.equal(JSON.stringify(model.snapshotForExport()).includes("approve"), false);
});

test("never marks a run complete without delivered trace events", () => {
  assert.deepEqual(completedRunStatus("succeeded", 2, ""), {
    status: "succeeded",
    errorCode: "",
  });
  assert.deepEqual(completedRunStatus("succeeded", 1, "TRACE_DISCONNECTED"), {
    status: "partial",
    errorCode: "TRACE_DISCONNECTED",
  });
  assert.deepEqual(completedRunStatus("succeeded", 0, ""), {
    status: "partial",
    errorCode: "TRACE_INCOMPLETE",
  });
  assert.deepEqual(completedRunStatus("failed", 1, ""), {
    status: "failed",
    errorCode: "",
  });
  assert.deepEqual(completedRunStatus("partial", 2, ""), {
    status: "partial",
    errorCode: "",
  });
});

test("exports a versioned, credential-free snapshot", () => {
  const model = lab();
  const chat = model.createChat("Chat A");
  const run = model.startRun(chat.id, "search", formatTestCommand("search", "índice"));
  model.appendMessage(chat.id, { role: "user", text: "hola" });
  model.appendTraceEvent(run.id, {
    event: "retrieval.search.result",
    data: { references: ["definitions/a.md@abc"] },
  });
  model.finishRun(run.id, "succeeded", { hits: [] });

  const snapshot = model.snapshotForExport();
  const serialized = JSON.stringify(snapshot);

  assert.equal(snapshot.schema_version, 1);
  assert.equal(snapshot.chats[0]?.messages[0]?.text, "hola");
  assert.equal(snapshot.runs[0]?.trace[0]?.event, "retrieval.search.result");
  assert.equal(serialized.includes("Bearer"), false);
  assert.equal(serialized.includes("Authorization"), false);
  assert.equal(serialized.includes("access_token"), false);
});
