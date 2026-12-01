# Universal Streaming Runtime Verification

Date: 2026-11-14

## Root causes found

The earlier report was incomplete in two ways:

1. The renderer used character-rate animation. It could reveal arbitrary fragments and did not provide a clear word-aware contract for provider deltas.
2. A provider callback could be partial or arrive in an order different from the normalized final answer. The wire stream could then omit or reorder the opening text, causing a client integrity mismatch.

The runtime fix adds a common lexical-unit renderer and an authoritative `reset` SSE frame for an in-flight mismatch. The reset replaces the in-flight buffer before completion; it never appends a guessed prefix or suffix.

## Files modified for this verification

- `backend/main.py` — records delivered stream text and emits lossless reconciliation/reset frames.
- `src/api.js` — lifecycle timestamps and reset-frame handling.
- `src/App.jsx` — applies reset frames to the active turn without duplication.
- `src/components/ProgressiveMarkdown.jsx` — shared word-aware rendering cadence.

Earlier composer changes remain in `src/components/AtlasLanding.jsx` and `src/components/NormalAnswerView.jsx`.

## Browser evidence

The local browser run used `Hello` through the Vite UI and captured these `performance.now()` values:

| Lifecycle event | Timestamp | Evidence |
|---|---:|---|
| Request sent | 11,521.5 ms | `[Atlas stream request]` |
| First delta received | 32,299.2 ms | `[Atlas stream first delta]` |
| First renderer update | 32,652.0 ms | `[Atlas stream render]` |
| Completion event received | 41,280.2 ms | `[Atlas stream message complete]` |

The first renderer update occurred approximately 8.6 seconds before completion. This is browser-visible progressive rendering, not only post-completion animation. The final browser text was `Hello! 👋 I'm Atlas. How can I help you today?`, and no integrity mismatch was logged after the reset fix.

The local runtime was slow because its configured local inference endpoint was unavailable and the request eventually used a cloud fallback. This proves UI timing and transport behavior, not local Gen-4 inference.

## Upstream provider status

The provider adapters use native streaming requests:

- OpenAI: chat completions with `stream: true`.
- Gemini: `streamGenerateContent?alt=sse`.
- Anthropic: Messages API with `stream: true` and `content_block_delta` parsing.
- Mistral: streaming adapter wired through `query_llm_stream`.

Focused adapter and SSE tests passed. Provider-specific live credentials were not independently exercised in this verification, so no unavailable provider is claimed as live-tested. The local Qwen Gen-3/Gen-4 inference server was not running during the browser trace; the browser result therefore must not be called production Gen-4 inference.

## Regression results

- Focused streaming/regression tests: **39 passed**.
- Frontend build: **passed**.
- npm audit: **0 vulnerabilities**.
- Full Python suite from the previous run: **883 passed, 5 failed, 21 skipped**.

The five failures are identity-contract mismatches in user-modified identity configuration and tests: configured product branding is `Atlas AI`, while one test expects `Atlas`; other tests expect a different model-power disclosure. No identity file or test was overwritten. This requires a product decision about canonical branding and disclosure wording before it can honestly be resolved.

## Composer and activity behavior

Composer height is published through `ResizeObserver` and used as dynamic bottom padding by the normal answer scroller. The existing scroll logic only follows new content when the user is near the bottom and exposes a “Jump to latest” control after intentional upward scrolling.

Ordinary answers retain `activityTier: none`; tool and research stages are forwarded from real callbacks. No private chain-of-thought is exposed.

## Production status

Local runtime verification is improved but production is **NOT READY** to certify. Production still requires non-secret configuration checks for `SESSION_SIGNING_SECRET`, `DATABASE_URL`, `BLOB_READ_WRITE_TOKEN`, enabled provider credentials, and the actual local inference endpoint/model-adapter deployment. No secrets were printed and no deployment was performed.

Remaining limitations: a complete 12-scenario browser suite and live per-provider credential matrix were not available in the repository, and the local browser run demonstrated fallback routing rather than executing local Gen-4 inference.
