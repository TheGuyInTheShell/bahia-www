import "../css/app.css";
import Alpine from "alpinejs";
import mask from '@alpinejs/mask';
import focus from '@alpinejs/focus';
import collapse from '@alpinejs/collapse';
import "htmx.org";

// Register Alpine.js plugins
Alpine.plugin(mask);
Alpine.plugin(focus);
Alpine.plugin(collapse);

// Publish the instance: layouts (panel.html) and pages that don't own an Alpine
// instance —like addons— register their components against this global.
window.Alpine = Alpine;

document.addEventListener('alpine:init', () => {
    Alpine.data('socket', () => ({
        message: '',
        show() {
            (this as any).message = 'Hello!';
        },
        hide() {
            (this as any).message = '';
        }
    }));
});

// ── HTMX 401 interceptor ─────────────────────────────────────────────────────
// When an HTMX partial returns 401 (access_token expired), silently attempt
// a token refresh and replay the failed request. Redirect to /sign/in/ only
// when the refresh token is also expired.
let _htmxRefreshing = false;

document.body.addEventListener('htmx:responseError', async (evt: Event) => {
    const detail = (evt as CustomEvent).detail;
    if (detail?.xhr?.status !== 401) return;
    if (_htmxRefreshing) return; // avoid refresh storm from multiple concurrent HTMX calls

    _htmxRefreshing = true;
    try {
        const res = await fetch('/api/v1/auth/refresh', { method: 'POST', credentials: 'same-origin' });
        if (res.ok) {
            // Replay the exact HTMX request that failed
            const cfg = detail.requestConfig;
            if (cfg?.verb && cfg?.path && detail.elt) {
                (window as any).htmx?.ajax(cfg.verb.toUpperCase(), cfg.path, {
                    target: detail.elt,
                    swap: cfg.swap ?? 'innerHTML',
                });
            }
        } else {
            window.location.href = '/sign/in/';
        }
    } catch {
        window.location.href = '/sign/in/';
    } finally {
        _htmxRefreshing = false;
    }
});

// Start the Alpine.js framework
Alpine.start();
