# Classifier Null-Safety Implementation Plan

> **For agentic workers:** Implement this plan natively in the current session. Do not use worktrees or touch unrelated dirty files.

**Goal:** Prevent incidental `classifier_model: null` updates from erasing the saved classifier, while retaining explicit user-initiated clearing.

**Architecture:** The backend treats `classifier_model: null` as omitted and accepts `clear_classifier_model: true` as the sole explicit clear signal. The Options form emits that signal only when the user clears the selector. Tests cover API/service persistence and form payloads.

**Tech Stack:** Python, Pydantic, pytest; TypeScript, Node test runner, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-12-classifier-null-safety-design.md`

## Global Constraints

- Keep the existing controller → service → repository boundaries.
- A partial settings update must preserve fields it does not change.
- Preserve intentional classifier clearing via an explicit user action.
- Never commit unrelated working-tree changes.
- Do not create a worktree.

## Review Focus

- A legacy request with `classifier_model: null` must preserve the stored model; test this in the service update tests.
- An unrelated partial update must preserve the stored model; keep the existing regression test and test it alongside the new cases.
- An explicit clear must store `null`; test the backend and form helper.
- A request that both selects a model and asks to clear it must fail validation; add an API/service test.
- Selecting a replacement classifier must continue to send and persist its model ID; retain the existing frontend and backend coverage.

---

### Task 1: Make classifier clearing explicit end-to-end

**Files:**
- Modify: `src/api/options/types.py`
- Modify: `src/modules/ai/configuration.py`
- Modify: `src/app/assets/ts/pages/options-form.ts`
- Modify: `src/tests/integration/options/test_options_page.py`
- Modify: `src/tests/unitaries/ai/test_configuration.py`
- Modify: `src/tests/frontend/options-form.test.ts`
- Modify: `src/tests/e2e/options.spec.ts`
- Include: `docs/superpowers/specs/2026-11-12-classifier-null-safety-design.md`
- Include: `docs/superpowers/plans/2026-11-12-classifier-null-safety.md`

**Interfaces:**
- Request field: `clear_classifier_model: bool = False`.
- `classifier_model: null` is a no-op; a non-null string selects a model.
- `clear_classifier_model: true` clears the value; it conflicts with a non-null `classifier_model` and must be rejected.

- [x] **Step 1: Add failing backend tests** for legacy null preservation, explicit clear, conflicting selection-and-clear rejection, and model selection; add an integration assertion that the API accepts and forwards the explicit clear flag.
- [x] **Step 2: Run the focused backend tests** with `.\.venv\Scripts\python.exe -m pytest src/tests/unitaries/ai/test_configuration.py -q`; verify the legacy-null and explicit-clear cases fail for the expected behavior.
- [x] **Step 3: Add failing frontend tests** proving explicit empty selection emits `clear_classifier_model: true` and never emits `classifier_model: null`.
- [x] **Step 4: Run the focused frontend test** with `node --test src/tests/frontend/options-form.test.ts`; verify the new clear-payload assertion fails.
- [x] **Step 5: Implement the request contract and service normalization** in `src/api/options/types.py` and `src/modules/ai/configuration.py`; ignore null classifier values, map the clear flag to a persisted null, and reject conflicting fields.
- [x] **Step 6: Update the Options form helper and end-to-end assertion** to send the explicit clear flag only after the user clears the selector.
- [x] **Step 7: Run focused backend, frontend, and Options e2e tests** with `.\.venv\Scripts\python.exe -m pytest src/tests/unitaries/ai -q`, `npm.cmd run test:frontend`, `.\.venv\Scripts\python.exe -m pytest src/tests/integration/options/test_options_page.py -q`, `node.exe --env-file=.env.e2e ./node_modules/@playwright/test/cli.js test src/tests/e2e/options.spec.ts`, and `npm.cmd run typecheck`; confirm they pass.
- [x] **Step 8: Review the scoped diff, stage only this plan's files, and create one commit** named `fix(ai): make classifier clearing explicit`.
