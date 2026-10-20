/**
 * Session heartbeat — mantiene la sesión viva mientras la pestaña está
 * abierta, incluso sin actividad (idle).
 *
 * 1. `GET /api/v1/auth/session` → información temporal de la sesión abierta
 *    (claims + TTLs del JWT): `seconds_remaining` programa el refresh con
 *    precisión, sin hardcodear la vida del token en el cliente.
 * 2. `POST /api/v1/auth/refresh` → rota el par de cookies (access + refresh).
 * 3. Si el refresh responde 401 → la sesión murió de verdad: sign-in.
 *
 * Server-side, `SessionRefreshMiddleware` (src/addons/session/) cubre la
 * navegación entre vistas; este heartbeat cubre el resto del tiempo idle.
 *
 * Bundle global (rolldown): incluido en base.html — hace early-exit en /sign.
 *
 * Tipado (skill typescript-advanced-types):
 * - `satisfies` + template literal types para la configuración.
 * - `SessionTtl`: unión discriminada — elimina el sentinel `Infinity`.
 * - `FetchOutcome<T>`: unión discriminada del resultado de fetch (el flujo
 *   de control no usa excepciones).
 * - `isSessionPayload`: type guard para validar el JSON de /auth/session.
 */

// ── Configuración ───────────────────────────────────────────────────────────

interface HeartbeatConfig {
    readonly SESSION_ENDPOINT: string;
    readonly REFRESH_ENDPOINT: string;
    readonly SIGN_IN_URL: `/${string}`;
    readonly CHECK_INTERVAL_MS: number;
    readonly REFRESH_MARGIN_S: number;
}

const HEARTBEAT_CONFIG = {
    SESSION_ENDPOINT: '/api/v1/auth/session',
    REFRESH_ENDPOINT: '/api/v1/auth/refresh',
    SIGN_IN_URL: '/sign/in/',
    CHECK_INTERVAL_MS: 60_000, // chequeo por minuto
    REFRESH_MARGIN_S: 300, // refrescar cuando queden ≤ 5 min de vida
} as const satisfies HeartbeatConfig;

// ── Contratos ───────────────────────────────────────────────────────────────

interface SessionPayload {
    readonly sub: string;
    readonly email?: string | null;
    readonly role?: number | string | null;
    readonly full_name?: string | null;
    readonly issued_at?: number | null;
    readonly expires_at?: number | null;
    readonly seconds_remaining: number;
    readonly has_refresh_cookie?: boolean;
}

/** TTL de la sesión: conocido (countdown local) o desconocido (re-sync). */
type SessionTtl =
    | { readonly kind: 'known'; readonly seconds: number }
    | { readonly kind: 'unknown' };

/** Resultado tipado de fetch — nunca lanza para flujo de control. */
type FetchOutcome<T> =
    | { readonly ok: true; readonly data: T }
    | { readonly ok: false; readonly status: number | null };

// ── Helpers tipados ─────────────────────────────────────────────────────────

function onSignPage(): boolean {
    return window.location.pathname.startsWith('/sign');
}

/** Type guard: `res.json()` devuelve `any` — validar antes de usar. */
function isSessionPayload(value: unknown): value is SessionPayload {
    if (typeof value !== 'object' || value === null) return false;
    const candidate = value as Record<string, unknown>;
    return (
        typeof candidate['sub'] === 'string' &&
        typeof candidate['seconds_remaining'] === 'number' &&
        Number.isFinite(candidate['seconds_remaining'])
    );
}

/** GET JSON tipado; devuelve Outcome discriminado en vez de lanzar. */
async function getJson(url: string): Promise<FetchOutcome<unknown>> {
    try {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) {
            return { ok: false, status: res.status };
        }
        return { ok: true, data: (await res.json()) as unknown };
    } catch {
        // offline / red caída
        return { ok: false, status: null };
    }
}

// ── Estado ──────────────────────────────────────────────────────────────────

let ttl: SessionTtl = { kind: 'unknown' };
let refreshing = false;

async function fetchSession(): Promise<void> {
    const outcome = await getJson(HEARTBEAT_CONFIG.SESSION_ENDPOINT);
    if (!outcome.ok) {
        // 401 (sin access válido), error u offline: no hay info temporal
        // fiable — fuerza la evaluación de refresh en este mismo tick.
        ttl = { kind: 'unknown' };
        return;
    }
    ttl = isSessionPayload(outcome.data) && outcome.data.seconds_remaining >= 0
        ? { kind: 'known', seconds: outcome.data.seconds_remaining }
        : { kind: 'unknown' };
}

// ── Lógica del heartbeat ────────────────────────────────────────────────────

async function refreshSession(): Promise<void> {
    if (refreshing) return;
    refreshing = true;
    try {
        const res = await fetch(HEARTBEAT_CONFIG.REFRESH_ENDPOINT, {
            method: 'POST',
            credentials: 'same-origin',
        });
        if (res.status === 401) {
            // Refresh token expirado/inválido → sesión irrecuperable.
            window.location.href = HEARTBEAT_CONFIG.SIGN_IN_URL;
            return;
        }
        // Par rotado: re-sync del TTL en el próximo tick.
        ttl = { kind: 'unknown' };
    } catch {
        // offline: reintenta en el próximo tick
    } finally {
        refreshing = false;
    }
}

async function tick(): Promise<void> {
    if (refreshing) return;

    // Countdown local entre chequeos (evita re-fetch de /session cada minuto).
    if (ttl.kind === 'known') {
        ttl = { kind: 'known', seconds: ttl.seconds - HEARTBEAT_CONFIG.CHECK_INTERVAL_MS / 1000 };
    }

    // TTL desconocido (arranque, tras refresh, o error previo) → re-sync.
    if (ttl.kind === 'unknown') {
        await fetchSession();
    }

    if (ttl.kind === 'known' && ttl.seconds <= HEARTBEAT_CONFIG.REFRESH_MARGIN_S) {
        await refreshSession();
    }
}

function start(): void {
    if (onSignPage()) return;

    // Al volver a la pestaña tras un idle largo (o despertar del SO),
    // evalúa de inmediato: es el caso exacto que dispara el sign-out.
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) void tick();
    });

    window.setInterval(() => void tick(), HEARTBEAT_CONFIG.CHECK_INTERVAL_MS);
    void tick();
}

start();