/**
 * Must be the first import of the app entry.
 *
 * In development (`NODE_ENV === "development"`), @openuidev/react-lang 1.3.0 auto-mounts the
 * OpenUI devtools widget, and @openuidev/devtools 0.3.2 loads that widget by dynamic import from
 * `https://cdn.jsdelivr.net/npm/@openuidev/devtools@0/...` (a floating major version), i.e. remote
 * code in our origin. Production builds drop the block (NODE_ENV folds to "production").
 *
 * Setting the auto-mount flag before react-lang evaluates makes its bootstrap skip the mount, so the
 * dev server also stays local-only. The key is the one react-lang checks: Symbol.for(...).
 */
(globalThis as Record<symbol, unknown>)[Symbol.for("openui.devtools.autoMount")] = true;

export {};
