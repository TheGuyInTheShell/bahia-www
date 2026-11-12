# Classifier setting null-safety

## Intent

Prevent a stale or legacy backend client from erasing the saved classifier when it sends `classifier_model: null`, while preserving the user's ability to intentionally clear the selection.

## Current behavior

The OpenRouter option is persisted as one JSON value. Partial updates merge into the database value, but an explicit `classifier_model: null` is currently treated as a real clear and written back. The current Options UI can also produce that null when the user intentionally empties the selector.

## Chosen approach

Treat `classifier_model: null` as “not supplied” in backend updates. Add a dedicated `clear_classifier_model: true` request flag for intentional deletion. The Options UI sends this flag only when the user explicitly clears the selector. A request that both selects a model and asks to clear it is invalid.

This keeps intentional clearing available and makes accidental nulls harmless, including those from older clients. It is preferred over ignoring all nulls (which removes the clear action) or adding logging only (which does not prevent data loss).

## Scope and verification

- Update the Options API request contract and service normalization.
- Update the Options form payload to use the explicit clear flag.
- Test that unrelated partial updates and legacy `classifier_model: null` preserve the persisted model, while the explicit clear flag stores null.
- Test that explicitly selecting a model continues to save it.

Startup seeding, the model catalog, and other OpenRouter settings are out of scope. No automatic restoration is attempted when the stored classifier is already null.
