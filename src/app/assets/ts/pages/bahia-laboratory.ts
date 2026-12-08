/**
 * Laboratorio de comandos del panel de bah-ia.
 *
 * Alpine posee el estado reactivo; el modelo puro de `lab-model.ts` conserva
 * chats, runs y trazas. Las peticiones usan la sesión por cookie del panel y
 * el mismo contrato de comandos y de traza que la extensión.
 */

import { io, type Socket } from "socket.io-client";
import {
  asObject,
  commitIsReady,
  completedRunStatus,
  createLabModel,
  formatTestCommand,
  type CommandKind,
  type KnowledgeOutputFormat,
  type LabRun,
  type LabTraceEvent,
} from "./lab-model";

const TRACE_TIMEOUT_MS = 10_000;

interface TraceHandler {
  ready: boolean;
  timer: number;
  onEvent: (event: TraceEvent) => void;
  onError: (error: { code: string; message?: string }) => void;
  resolve: () => void;
  reject: (error: { code: string; message?: string }) => void;
}

interface TraceEvent {
  run_id: string;
  sequence: number;
  occurred_at: string;
  event: string;
  data: Record<string, unknown>;
}

const handlers = new Map<string, TraceHandler>();
let socket: Socket | null = null;

function failPending(error: { code: string; message?: string }): void {
  for (const [runId, handler] of handlers) {
    window.clearTimeout(handler.timer);
    if (handler.ready) {
      handler.onError(error);
      continue;
    }
    handlers.delete(runId);
    handler.reject(error);
  }
}

function ensureSocket(): Socket {
  if (socket) return socket;
  socket = io("/knowledge_traces", {
    path: "/sio/",
    transports: ["websocket"],
    withCredentials: true,
    autoConnect: true,
  });
  socket.on("connect", () => {
    for (const runId of handlers.keys()) {
      socket?.emit("trace.subscribe", { run_id: runId });
    }
  });
  socket.on("trace.subscribed", (payload: { run_id?: unknown } | null) => {
    const handler = handlers.get(String(payload?.run_id ?? ""));
    if (!handler || handler.ready) return;
    window.clearTimeout(handler.timer);
    handler.ready = true;
    handler.resolve();
  });
  socket.on("trace.event", (payload: TraceEvent | null) => {
    const handler = handlers.get(
      typeof payload?.run_id === "string" ? payload.run_id : "",
    );
    if (handler?.ready) handler.onEvent(payload as TraceEvent);
  });
  socket.on("socket_error", (payload: { code?: unknown; name?: unknown } | null) => {
    failPending({
      code: String(payload?.code ?? "TRACE_SOCKET_ERROR"),
      message: typeof payload?.name === "string" ? payload.name : undefined,
    });
  });
  socket.on("connect_error", (error: Error) => {
    failPending({ code: "TRACE_CONNECT_FAILED", message: error.message });
  });
  socket.on("disconnect", (reason: string) => {
    if (reason === "io client disconnect") return;
    for (const handler of handlers.values()) {
      if (handler.ready) {
        handler.onError({ code: "TRACE_DISCONNECTED", message: reason });
      }
    }
  });
  return socket;
}

function subscribeTrace(
  runId: string,
  onEvent: (event: TraceEvent) => void,
  onError: (error: { code: string; message?: string }) => void,
): Promise<void> {
  const connection = ensureSocket();
  return new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      if (handlers.get(runId)?.timer !== timer) return;
      handlers.delete(runId);
      reject({
        code: "TRACE_SUBSCRIBE_TIMEOUT",
        message: "El backend no confirmó la traza.",
      });
    }, TRACE_TIMEOUT_MS);

    handlers.set(runId, {
      ready: false,
      timer,
      onEvent,
      onError,
      resolve,
      reject,
    });
    if (connection.connected) {
      connection.emit("trace.subscribe", { run_id: runId });
    }
  });
}

function unsubscribeTrace(runId: string): void {
  const handler = handlers.get(runId);
  if (!handler) return;
  window.clearTimeout(handler.timer);
  handlers.delete(runId);
  if (!handler.ready) {
    handler.reject({
      code: "TRACE_UNSUBSCRIBED",
      message: "La suscripción se retiró antes de confirmarse.",
    });
  }
}

function csrfToken(): string {
  return (
    document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ??
    ""
  );
}

function errorCode(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value !== "object" || value === null) return "";
  const record = value as {
    code?: unknown;
    detail?: unknown;
    error?: unknown;
  };
  if (typeof record.code === "string") return record.code;
  if (typeof record.detail === "string") return record.detail;
  if (typeof record.error === "string") return record.error;
  if (typeof record.error === "object" && record.error !== null) {
    const nested = (record.error as { code?: unknown }).code;
    if (typeof nested === "string") return nested;
  }
  return "";
}

async function postJson<T>(
  path: string,
  body: unknown,
  traceRunId?: string,
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken(),
  };
  if (traceRunId) headers["X-Bahia-Trace-Run"] = traceRunId;

  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers,
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw {
      code: errorCode(payload) || `HTTP_${response.status}`,
      message: `La petición falló (${response.status}).`,
    };
  }
  return payload as T;
}

async function executeCommand(
  kind: CommandKind,
  content: string,
  operationId: string,
  traceRunId: string,
  outputFormat: KnowledgeOutputFormat,
): Promise<unknown> {
  if (kind === "search" || kind === "search:one") {
    return postJson(
      "/api/v1/knowledge/search",
      { content, limit: 10, mode: kind, output_format: outputFormat },
      traceRunId,
    );
  }
  if (kind === "find") {
    return postJson(
      "/api/v1/knowledge/find",
      { content, output_format: outputFormat },
      traceRunId,
    );
  }
  if (kind === "get") {
    return postJson(
      "/api/v1/knowledge/get",
      JSON.parse(content) as { items: unknown[] },
      traceRunId,
    );
  }
  if (kind === "query") {
    return postJson(
      "/api/v1/knowledge/query-operations",
      { instruction: content, operation_id: operationId },
      traceRunId,
    );
  }
  return postJson(
    "/api/v1/knowledge/commit",
    { content, operation_id: operationId },
    traceRunId,
  );
}

function summaryFor(kind: CommandKind, result: unknown): string {
  const value = asObject(result);
  if (!value) return "El comando terminó sin resultado.";
  if (kind === "query" && typeof value.answer === "string" && value.answer.trim()) {
    return value.answer;
  }
  if (kind === "find") {
    const content = value.content ?? value.summary;
    if (typeof content === "string" && content.trim()) return content;
  }
  if (kind === "search" || kind === "search:one") {
    if (typeof value.content === "string" && value.content.trim()) return value.content;
    const documents = Array.isArray(value.documents)
      ? value.documents.filter((item) => asObject(item)?.status === "ok").length
      : 0;
    const hits = Array.isArray(value.hits) ? value.hits.length : 0;
    return documents
      ? `${documents} documentos recuperados.`
      : `${hits} resultados recuperados.`;
  }
  if (kind === "get") {
    const items = Array.isArray(value.items) ? value.items : [];
    const found = items.filter(
      (item) => asObject(item)?.status === "ok",
    ).length;
    return `${found} de ${items.length} documentos recuperados.`;
  }
  if (kind === "commit") {
    if (value.status === "ready") {
      return `Preparado para ${String(value.category ?? "")}/${String(value.area ?? "")}.`;
    }
    if (value.status === "committed") return "Commit confirmado.";
    if (value.status === "rejected") return "Preparación rechazada.";
    if (value.status === "needs_clarification") {
      return "La preparación necesita una aclaración.";
    }
  }
  return "Comando completado.";
}

function downloadSnapshot(json: string): void {
  const blob = new Blob([json], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `bahia-command-lab-${new Date()
    .toISOString()
    .replace(/[:.]/g, "-")}.json`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function laboratoryPage() {
  const model = createLabModel();
  const state = {
    model,
    revision: 0,
    kind: "search" as CommandKind,
    outputFormat: "" as KnowledgeOutputFormat | "",
    input: "",
    busy: false,
    error: "",
    traceAvailable: null as boolean | null,
    exported: false,
    exportAcknowledged: false,
    confirmingClear: false,
    newChatTitle: "",
    handoffDestination: "",
    handoffText: "",
    selectedRunId: null as string | null,

    init(): void {
      this.syncDestination();
    },

    bump(): void {
      this.revision += 1;
      this.syncDestination();
    },

    get chats() {
      void this.revision;
      return this.model.chats.map((chat) => ({
        ...chat,
        messages: [...chat.messages],
      }));
    },

    get runs() {
      void this.revision;
      return this.model.runs.map((run) => ({ ...run, trace: [...run.trace] }));
    },

    get activeChatId() {
      void this.revision;
      return this.model.activeChatId;
    },

    get activeChat() {
      void this.revision;
      const chat = this.model.getChat(this.model.activeChatId ?? "");
      return chat ? { ...chat, messages: [...chat.messages] } : null;
    },

    get activeRuns() {
      void this.revision;
      return this.model.runs
        .filter((run) => run.chatId === this.model.activeChatId)
        .map((run) => ({ ...run, trace: [...run.trace] }));
    },

    get otherChats() {
      void this.revision;
      return this.model.chats
        .filter((chat) => chat.id !== this.model.activeChatId)
        .map((chat) => ({ ...chat, messages: [...chat.messages] }));
    },

    get preview() {
      if (!this.input.trim()) {
        return { instruction: "", error: "Escribe una instrucción para ver el comando." };
      }
      try {
        return {
          instruction: formatTestCommand(
            this.kind,
            this.input,
            this.effectiveOutputFormat,
          ).instruction,
          error: "",
        };
      } catch (error) {
        return {
          instruction: "",
          error:
            errorCode(error) === "COMMAND_INPUT_REQUIRED"
              ? "Escribe una instrucción para ver el comando."
              : "La instrucción no se puede formatear.",
        };
      }
    },

    get canRun() {
      return Boolean(this.preview.instruction && !this.busy && this.model.activeChatId);
    },

    get effectiveOutputFormat(): KnowledgeOutputFormat {
      return (
        this.outputFormat ||
        (this.kind === "find" ? "synthesis" : "references")
      );
    },

    get canHandoff() {
      return Boolean(
        this.model.activeChatId &&
          this.handoffDestination &&
          this.handoffText.trim() &&
          !this.busy,
      );
    },

    get traceLabel() {
      if (this.traceAvailable === true) return "Traza activa";
      if (this.traceAvailable === false) return "Traza desactivada";
      return "Traza sin verificar";
    },

    get traceClass() {
      if (this.traceAvailable === true) return "badge-success";
      if (this.traceAvailable === false) return "badge-error";
      return "badge-ghost";
    },

    get selectedRun() {
      void this.revision;
      const run = this.model.getRun(this.selectedRunId ?? "");
      return run ? { ...run, trace: [...run.trace] } : null;
    },

    get orderedEvents() {
      return [...(this.selectedRun?.trace ?? [])].sort(
        (left, right) => left.sequence - right.sequence,
      );
    },

    get commitReady(): boolean {
      return Boolean(this.selectedRun && commitIsReady(this.selectedRun));
    },

    syncDestination(): void {
      if (
        !this.model.chats.some(
          (chat) =>
            chat.id === this.handoffDestination &&
            chat.id !== this.model.activeChatId,
        )
      ) {
        this.handoffDestination = this.otherChats[0]?.id ?? "";
      }
    },

    createChat(): void {
      const title = this.newChatTitle.trim();
      if (!title || this.busy) return;
      this.model.createChat(title);
      this.newChatTitle = "";
      this.bump();
    },

    selectChat(chatId: string): void {
      this.model.selectChat(chatId);
      this.selectedRunId = null;
      this.bump();
    },

    sendHandoff(): void {
      if (!this.canHandoff || !this.model.activeChatId) return;
      try {
        this.model.routeSimulatedMessage(
          this.model.activeChatId,
          this.handoffDestination,
          this.handoffText,
        );
        this.handoffText = "";
      } catch {
        this.error = "No se pudo enviar el mensaje simulado.";
      } finally {
        this.bump();
      }
    },

    async run(): Promise<void> {
      if (!this.canRun || !this.model.activeChatId) return;
      const command = formatTestCommand(
        this.kind,
        this.input,
        this.effectiveOutputFormat,
      );
      const run = this.model.startRun(
        this.model.activeChatId,
        this.kind,
        command,
      );
      this.model.appendMessage(this.model.activeChatId, {
        role: "user",
        text: command.instruction,
        runId: run.id,
      });
      this.selectedRunId = run.id;
      this.busy = true;
      this.error = "";
      this.bump();

      let traceError = "";
      try {
        await subscribeTrace(
          run.id,
          (event) => {
            this.model.appendTraceEvent(run.id, {
              sequence: event.sequence,
              occurredAt: event.occurred_at,
              event: event.event,
              data: event.data ?? {},
            });
            this.bump();
          },
          (error) => {
            traceError = error.code || "TRACE_DISCONNECTED";
          },
        );
      } catch (error) {
        const code = errorCode(error) || "TRACE_UNAVAILABLE";
        this.model.finishRun(run.id, "failed", null, code);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text: `No se ejecutó el comando: ${code}.`,
          runId: run.id,
        });
        if (code === "trace_disabled") this.traceAvailable = false;
        this.error =
          code === "trace_disabled"
            ? "La captura de trazas está desactivada en el backend. No se ejecutó el comando."
            : `No se pudo abrir la traza: ${code}.`;
        this.busy = false;
        this.bump();
        return;
      }

      let result: unknown = null;
      try {
        result = await executeCommand(
          this.kind,
          command.content,
          run.id,
          run.id,
          this.effectiveOutputFormat,
        );
      } catch (error) {
        const code = errorCode(error) || "COMMAND_FAILED";
        this.model.finishRun(run.id, "failed", null, code);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text: `No se pudo completar: ${code}.`,
          runId: run.id,
        });
        this.busy = false;
        this.bump();
        return;
      } finally {
        unsubscribeTrace(run.id);
      }

      if (asObject(result)?.error_code || asObject(result)?.error) {
        const code =
          errorCode(asObject(result)?.error_code ?? asObject(result)?.error) ||
          "COMMAND_FAILED";
        this.model.finishRun(run.id, "failed", result, code);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text: `No se pudo completar: ${code}.`,
          runId: run.id,
        });
      } else {
        const stored = this.model.getRun(run.id);
        const resultStatus =
          asObject(result)?.partial_coverage === true ? "partial" : "succeeded";
        const completion = completedRunStatus(
          resultStatus,
          stored?.trace.length ?? 0,
          traceError,
        );
        this.model.finishRun(
          run.id,
          completion.status,
          result,
          completion.errorCode,
        );
        const summary = summaryFor(this.kind, result);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text:
            completion.status === "partial"
              ? `${summary} La traza quedó incompleta.`
              : summary,
          runId: run.id,
        });
        this.traceAvailable = true;
      }
      this.exported = false;
      this.busy = false;
      this.bump();
    },

    async approve(runId: string): Promise<void> {
      const run = this.model.getRun(runId);
      if (!run || !commitIsReady(run) || this.busy) return;
      this.busy = true;
      this.error = "";
      try {
        const result = await postJson("/api/v1/knowledge/commit", {
          operation_id: run.id,
          action: "approve",
        });
        this.model.finishRun(run.id, "succeeded", result);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text: "Commit confirmado.",
          runId: run.id,
        });
      } catch (error) {
        this.model.finishRun(run.id, "failed", run.result, errorCode(error));
        this.error = "No se pudo confirmar el commit.";
      } finally {
        this.busy = false;
        this.bump();
      }
    },

    async reject(runId: string): Promise<void> {
      const run = this.model.getRun(runId);
      if (!run || !commitIsReady(run) || this.busy) return;
      this.busy = true;
      this.error = "";
      try {
        const result = await postJson("/api/v1/knowledge/commit", {
          operation_id: run.id,
          action: "reject",
        });
        this.model.finishRun(run.id, "succeeded", result);
        this.model.appendMessage(run.chatId, {
          role: "assistant",
          text: "Preparación rechazada.",
          runId: run.id,
        });
      } catch (error) {
        this.model.finishRun(run.id, "failed", run.result, errorCode(error));
        this.error = "No se pudo rechazar la preparación.";
      } finally {
        this.busy = false;
        this.bump();
      }
    },

    exportSnapshot(): void {
      if (!this.exportAcknowledged) return;
      downloadSnapshot(JSON.stringify(this.model.snapshotForExport(), null, 2));
      this.exported = true;
    },

    clear(): void {
      model.clear();
      this.selectedRunId = null;
      this.handoffDestination = "";
      this.handoffText = "";
      this.newChatTitle = "";
      this.traceAvailable = null;
      this.exported = false;
      this.exportAcknowledged = false;
      this.confirmingClear = false;
      this.error = "";
      this.bump();
    },

    kindLabel(kind: CommandKind): string {
      return (
        {
          search: "Búsqueda",
          "search:one": "Búsqueda puntual",
          find: "Búsqueda y síntesis",
          get: "Lectura por referencias",
          query: "Consulta",
          commit: "Commit",
        } as Record<CommandKind, string>
      )[kind];
    },

    statusLabel(status: string): string {
      return (
        {
          running: "Ejecutando",
          succeeded: "Completada",
          partial: "Cobertura parcial",
          failed: "Fallida",
        } as Record<string, string>
      )[status] ?? status;
    },

    roleLabel(role: string): string {
      return (
        {
          user: "Tú",
          assistant: "Bahía",
          system: "Sistema",
          handoff: "Handoff local",
        } as Record<string, string>
      )[role] ?? role;
    },

    shortId(value: string): string {
      return value.slice(0, 8);
    },

    resultObject(run: LabRun): Record<string, unknown> | null {
      return asObject(run.result);
    },

    resultPreview(run: LabRun): string {
      const value = this.resultObject(run);
      if (!value) return "";
      if (typeof value.content === "string") return value.content;
      if (typeof value.summary === "string") return value.summary;
      if (typeof value.answer === "string") return value.answer;
      if (Array.isArray(value.items)) {
        return `${value.items.filter((item) => asObject(item)?.status === "ok").length} documentos`;
      }
      if (Array.isArray(value.documents)) {
        return `${value.documents.filter((item) => asObject(item)?.status === "ok").length} documentos`;
      }
      if (Array.isArray(value.hits)) return `${value.hits.length} resultados`;
      if (run.kind === "commit" && typeof value.status === "string") {
        const destination = [value.category, value.area]
          .filter(Boolean)
          .join("/");
        return destination
          ? `${value.status} · ${destination}`
          : String(value.status);
      }
      return "";
    },

    formatResult(result: unknown): string {
      try {
        return JSON.stringify(result, null, 2);
      } catch {
        return String(result);
      }
    },

    formatData(data: Record<string, unknown>): string {
      try {
        return JSON.stringify(data, null, 2);
      } catch {
        return String(data);
      }
    },

    sourceTitle(message: { sourceChatId: string | null }): string {
      return (
        this.model.chats.find((chat) => chat.id === message.sourceChatId)
          ?.title ??
        message.sourceChatId ??
        ""
      );
    },

    eventLabel(event: LabTraceEvent): string {
      return `#${event.sequence} · ${event.event}`;
    },
  };
  return state;
}

const register = () => window.Alpine.data("laboratoryPage", laboratoryPage);
if (window.Alpine) {
  register();
} else {
  document.addEventListener("alpine:init", register);
}

export {};
