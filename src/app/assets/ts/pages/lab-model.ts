/**
 * Modelo puro del Laboratorio de comandos del panel de bah-ia.
 *
 * No toca el DOM ni la red: el componente Alpine consume estas funciones y
 * las pruebas de `src/tests/frontend` validan el mismo contrato sin navegador.
 */

export type CommandKind = "search" | "search:one" | "find" | "get" | "query" | "commit";
export type KnowledgeOutputFormat = "references" | "raw" | "summary" | "synthesis" | "mixed";

export interface KnowledgeGetItem {
  reference: string;
  start_line?: number;
  end_line?: number;
}

export interface FormattedCommand {
  /** Texto exacto que se envía al backend. */
  content: string;
  /** Comando visible en el chat de prueba. */
  instruction: string;
}

export class LabModelError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "LabModelError";
    this.code = code;
  }
}

const SEARCH_MARKERS: Record<"search" | "search:one" | "find", string> = {
  search: "$[search]",
  "search:one": "$[search:one]",
  find: "$[find]",
};

//: Los nombres de carpeta no son tipos OKF: el backend espera el singular.
const TYPE_ALIASES: Record<string, string> = {
  definitions: "definition",
  workflows: "workflow",
  jobs: "job",
  reports: "report",
  decisions: "decision",
  artifacts: "artifact",
};

const FRONTMATTER_KEY = /^[a-z][a-z0-9_-]*\s*:\s*\S/i;

export function escapeXmlText(value: string): string {
  return value.replace(/[&<>"']/g, (character) => {
    switch (character) {
      case "&":
        return "&amp;";
      case "<":
        return "&lt;";
      case ">":
        return "&gt;";
      case '"':
        return "&quot;";
      default:
        return "&apos;";
    }
  });
}

function normalizeDocumentType(document: string): string {
  const lines = document.split(/\r?\n/);
  if (lines[0]?.trim() !== "---") return document;
  const closing = lines.findIndex((line, index) => index > 0 && line.trim() === "---");
  if (closing < 0) return document;

  for (let index = 1; index < closing; index += 1) {
    const match = lines[index]?.match(/^(\s*type\s*:\s*)(.*)$/i);
    if (!match) continue;
    const key = (match[1] ?? "type:").replace(/\s*$/, "");
    const value = (match[2] ?? "").trim().toLowerCase();
    lines[index] = `${key} ${TYPE_ALIASES[value] ?? value}`;
    break;
  }
  return lines.join("\n");
}

/**
 * Garantiza el frontmatter OKF del documento del laboratorio.
 *
 * Acepta un documento ya cercado o las claves directas que Gemini a veces
 * entrega sin las líneas `---`.
 */
export function normalizeOkfDocument(content: string): string {
  const trimmed = content
    .replace(/^\s*\$\[commit\][ \t]*\r?\n/i, "")
    .replace(/\s*(?:plot!|\[\/commit\]|<\/commit>)[\s\u200B-\u200D\uFEFF]*$/i, "")
    .trim();
  if (!trimmed) return trimmed;
  if (trimmed.startsWith("---")) return normalizeDocumentType(trimmed);

  const lines = trimmed.split(/\r?\n/);
  if (!/^type\s*:/i.test(lines[0] ?? "")) return trimmed;

  let end = 0;
  while (end < lines.length && FRONTMATTER_KEY.test(lines[end] ?? "")) end += 1;
  if (end === 0) return trimmed;

  const frontmatter = lines.slice(0, end);
  const body = lines.slice(end).join("\n").trim();
  const document = body
    ? ["---", ...frontmatter, "---", "", body].join("\n")
    : ["---", ...frontmatter, "---"].join("\n");
  return normalizeDocumentType(document);
}

/**
 * Formatea una instrucción con el mismo contrato que el chat de producción.
 *
 * `content` es lo que el backend recibe: para búsquedas conserva el marcador;
 * para `$[query]` y `$[commit]` recibe solo la instrucción o el documento
 * normalizado. `instruction` es el comando visible en el chat de prueba.
 */
export function formatTestCommand(
  kind: CommandKind,
  input: string,
  outputFormat?: KnowledgeOutputFormat,
): FormattedCommand {
  const text = input.trim();
  if (!text) {
    throw new LabModelError(
      "COMMAND_INPUT_REQUIRED",
      "Escribe una instrucción antes de formatear el comando.",
    );
  }

  if (kind === "query") {
    if (text.length > 4000) {
      throw new LabModelError(
        "COMMAND_INVALID",
        "La instrucción supera el máximo aceptado.",
      );
    }
    return {
      content: text,
      instruction: `$[query]\n<query>${escapeXmlText(text)}</query>`,
    };
  }

  if (kind === "commit") {
    const content = normalizeOkfDocument(text);
    if (!content || content.length > 200_000) {
      throw new LabModelError(
        "COMMAND_INVALID",
        "El documento no es un commit OKF válido.",
      );
    }
    return { content, instruction: `$[commit]\n${content}` };
  }

  if (kind === "get") {
    const body = text.replace(/^\$\[get\]\s*\r?\n/i, "").trim();
    const match = body.match(/^<items>([\s\S]*?)<\/items>$/);
    if (!match) throw invalidGetCommand();

    const rawItems = match[1] ?? "";
    const items: KnowledgeGetItem[] = [];
    const itemPattern =
      /<item reference="([^"]+)"(?: start_line="(\d+)" end_line="(\d+)")?\s*\/>/g;
    let cursor = 0;
    for (const matchItem of rawItems.matchAll(itemPattern)) {
      const start = matchItem.index ?? 0;
      if (rawItems.slice(cursor, start).trim()) throw invalidGetCommand();
      const reference = decodeXmlAttribute(matchItem[1] ?? "").trim();
      if (!reference || reference.length > 300) throw invalidGetCommand();
      const startLine = matchItem[2] ? Number(matchItem[2]) : undefined;
      const endLine = matchItem[3] ? Number(matchItem[3]) : undefined;
      if (
        startLine !== undefined &&
        (!Number.isSafeInteger(startLine) ||
          !Number.isSafeInteger(endLine) ||
          startLine < 1 ||
          endLine! < startLine ||
          endLine! - startLine + 1 > 500)
      ) {
        throw invalidGetCommand();
      }
      items.push({
        reference,
        ...(startLine !== undefined ? { start_line: startLine, end_line: endLine } : {}),
      });
      cursor = start + matchItem[0].length;
    }
    if (rawItems.slice(cursor).trim() || items.length === 0 || items.length > 50) {
      throw invalidGetCommand();
    }
    return {
      content: JSON.stringify({ items }),
      instruction: `$[get]\n${body}`,
    };
  }

  const marker = SEARCH_MARKERS[kind];
  const format = outputFormat ?? (kind === "find" ? "synthesis" : "references");
  const instruction = `${marker}\n<query format="${format}">${escapeXmlText(text)}</query>`;
  return { content: instruction, instruction };
}

function decodeXmlAttribute(value: string): string {
  return value.replace(/&(amp|lt|gt|quot|apos);/g, (_match, entity: string) => ({
    amp: "&",
    lt: "<",
    gt: ">",
    quot: '"',
    apos: "'",
  })[entity] ?? "");
}

function invalidGetCommand(): LabModelError {
  return new LabModelError("COMMAND_INVALID", "El lote de referencias no es válido.");
}

export type ChatRole = "user" | "assistant" | "system" | "handoff";

export interface LabMessage {
  id: string;
  role: ChatRole;
  text: string;
  createdAt: number;
  runId: string | null;
  sourceChatId: string | null;
  destinationChatId: string | null;
}

export interface LabChat {
  id: string;
  title: string;
  createdAt: number;
  messages: LabMessage[];
}

export type RunStatus = "running" | "succeeded" | "partial" | "failed";

export interface LabTraceEvent {
  sequence: number;
  occurredAt: string;
  event: string;
  data: Record<string, unknown>;
}

export interface LabTraceEventInput {
  sequence?: number;
  occurredAt?: string;
  event: string;
  data?: Record<string, unknown>;
}

export interface LabRun {
  id: string;
  chatId: string;
  kind: CommandKind;
  content: string;
  instruction: string;
  status: RunStatus;
  result: unknown | null;
  errorCode: string;
  createdAt: number;
  finishedAt: number | null;
  trace: LabTraceEvent[];
}

export interface LabSnapshot {
  schema_version: 1;
  exported_at: string;
  chats: Array<{
    id: string;
    title: string;
    created_at: number;
    messages: Array<{
      id: string;
      role: ChatRole;
      text: string;
      created_at: number;
      run_id: string | null;
      source_chat_id: string | null;
      destination_chat_id: string | null;
    }>;
  }>;
  runs: Array<{
    id: string;
    chat_id: string;
    kind: CommandKind;
    content: string;
    instruction: string;
    status: RunStatus;
    result: unknown | null;
    error_code: string;
    created_at: number;
    finished_at: number | null;
    trace: Array<{
      sequence: number;
      occurred_at: string;
      event: string;
      data: Record<string, unknown>;
    }>;
  }>;
}

export interface LabModelDeps {
  now?: () => number;
  newRunId?: () => string;
}

export interface LabModel {
  readonly chats: readonly LabChat[];
  readonly runs: readonly LabRun[];
  readonly activeChatId: string | null;
  createChat(title: string): LabChat;
  selectChat(chatId: string): void;
  getChat(chatId: string): LabChat | undefined;
  getRun(runId: string): LabRun | undefined;
  appendMessage(
    chatId: string,
    input: { role: Exclude<ChatRole, "handoff">; text: string; runId?: string },
  ): LabMessage;
  routeSimulatedMessage(
    sourceChatId: string,
    destinationChatId: string,
    text: string,
  ): LabMessage;
  startRun(chatId: string, kind: CommandKind, command: FormattedCommand): LabRun;
  finishRun(
    runId: string,
    status: Exclude<RunStatus, "running">,
    result?: unknown,
    errorCode?: string,
  ): LabRun | null;
  appendTraceEvent(runId: string, event: LabTraceEventInput): LabTraceEvent | null;
  clear(): void;
  snapshotForExport(): LabSnapshot;
}

function defaultRunId(): string {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (character) => {
    const value = Math.floor(Math.random() * 16);
    return (character === "x" ? value : (value & 0x3) | 0x8).toString(16);
  });
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function createLabModel(deps: LabModelDeps = {}): LabModel {
  const now = deps.now ?? (() => Date.now());
  const newRunId = deps.newRunId ?? defaultRunId;
  const chats: LabChat[] = [];
  const runs: LabRun[] = [];
  let activeChatId: string | null = null;
  let chatCounter = 0;
  let messageCounter = 0;

  function requireChat(chatId: string): LabChat {
    const chat = chats.find((candidate) => candidate.id === chatId);
    if (!chat) {
      throw new LabModelError(
        "TEST_CHAT_NOT_FOUND",
        "El chat de prueba no existe en esta sesión.",
      );
    }
    return chat;
  }

  function append(
    chat: LabChat,
    input: {
      role: ChatRole;
      text: string;
      runId?: string;
      sourceChatId?: string;
      destinationChatId?: string;
    },
  ): LabMessage {
    const text = input.text.trim();
    if (!text) {
      throw new LabModelError(
        "TEST_MESSAGE_REQUIRED",
        "El mensaje del chat de prueba necesita texto.",
      );
    }
    const message: LabMessage = {
      id: `message-${++messageCounter}`,
      role: input.role,
      text,
      createdAt: now(),
      runId: input.runId ?? null,
      sourceChatId: input.sourceChatId ?? null,
      destinationChatId: input.destinationChatId ?? null,
    };
    chat.messages.push(message);
    return message;
  }

  return {
    get chats() {
      return chats;
    },

    get runs() {
      return runs;
    },

    get activeChatId() {
      return activeChatId;
    },

    createChat(title) {
      const chat: LabChat = {
        id: `chat-${++chatCounter}`,
        title: title.trim() || `Chat ${chatCounter}`,
        createdAt: now(),
        messages: [],
      };
      chats.push(chat);
      activeChatId = chat.id;
      return chat;
    },

    selectChat(chatId) {
      requireChat(chatId);
      activeChatId = chatId;
    },

    getChat(chatId) {
      return chats.find((candidate) => candidate.id === chatId);
    },

    getRun(runId) {
      return runs.find((candidate) => candidate.id === runId);
    },

    appendMessage(chatId, input) {
      return append(requireChat(chatId), input);
    },

    routeSimulatedMessage(sourceChatId, destinationChatId, text) {
      requireChat(sourceChatId);
      const destination = requireChat(destinationChatId);
      if (sourceChatId === destinationChatId) {
        throw new LabModelError(
          "TEST_HANDOFF_INVALID",
          "El handoff necesita dos chats de prueba distintos.",
        );
      }
      return append(destination, {
        role: "handoff",
        text,
        sourceChatId,
        destinationChatId,
      });
    },

    startRun(chatId, kind, command) {
      requireChat(chatId);
      const run: LabRun = {
        id: newRunId(),
        chatId,
        kind,
        content: command.content,
        instruction: command.instruction,
        status: "running",
        result: null,
        errorCode: "",
        createdAt: now(),
        finishedAt: null,
        trace: [],
      };
      runs.push(run);
      return run;
    },

    finishRun(runId, status, result = null, errorCode = "") {
      const run = runs.find((candidate) => candidate.id === runId);
      if (!run) return null;
      run.status = status;
      run.result = result;
      run.errorCode = errorCode;
      run.finishedAt = now();
      return run;
    },

    appendTraceEvent(runId, event) {
      const run = runs.find((candidate) => candidate.id === runId);
      if (!run) return null;
      const previous = run.trace[run.trace.length - 1];
      const stored: LabTraceEvent = {
        sequence: event.sequence ?? (previous?.sequence ?? 0) + 1,
        occurredAt: event.occurredAt ?? new Date(now()).toISOString(),
        event: event.event,
        data: event.data ?? {},
      };
      run.trace.push(stored);
      return stored;
    },

    clear() {
      chats.length = 0;
      runs.length = 0;
      activeChatId = null;
      chatCounter = 0;
      messageCounter = 0;
    },

    snapshotForExport() {
      return {
        schema_version: 1,
        exported_at: new Date(now()).toISOString(),
        chats: chats.map((chat) => ({
          id: chat.id,
          title: chat.title,
          created_at: chat.createdAt,
          messages: chat.messages.map((message) => ({
            id: message.id,
            role: message.role,
            text: message.text,
            created_at: message.createdAt,
            run_id: message.runId,
            source_chat_id: message.sourceChatId,
            destination_chat_id: message.destinationChatId,
          })),
        })),
        runs: runs.map((run) => ({
          id: run.id,
          chat_id: run.chatId,
          kind: run.kind,
          content: run.content,
          instruction: run.instruction,
          status: run.status,
          result: run.result === null ? null : cloneJson(run.result),
          error_code: run.errorCode,
          created_at: run.createdAt,
          finished_at: run.finishedAt,
          trace: run.trace.map((event) => ({
            sequence: event.sequence,
            occurred_at: event.occurredAt,
            event: event.event,
            data: cloneJson(event.data),
          })),
        })),
      };
    },
  };
}

export function asObject(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null
    ? (value as Record<string, unknown>)
    : null;
}

export function commitIsReady(run: LabRun): boolean {
  return run.kind === "commit" && asObject(run.result)?.status === "ready";
}

/** Un run solo es completo si llegó al menos un evento y no se perdió el socket. */
export function completedRunStatus(
  resultStatus: RunStatus | "detected",
  traceEvents: number,
  traceError: string,
): { status: Exclude<RunStatus, "running">; errorCode: string } {
  if (resultStatus === "failed") return { status: "failed", errorCode: "" };
  if (traceError) return { status: "partial", errorCode: traceError };
  if (traceEvents === 0) {
    return { status: "partial", errorCode: "TRACE_INCOMPLETE" };
  }
  if (resultStatus === "partial") return { status: "partial", errorCode: "" };
  return { status: "succeeded", errorCode: "" };
}
