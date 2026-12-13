# Atlas AI — Codex Production-Reproduction Issues Remediation Report

**Date:** 2026-12-13  
**Audited Baseline Commit:** `dd323f8`  
**Deployment Status:** **Not deployed to production** (local code fixes & tests only, per stop conditions)

---

## Summary Table

| # | Issue | Status | Modified Files |
|---|---|---|---|
| 1 | Weather tool hijacking unrelated prompts | **FIXED BUT LIVE TEST PENDING** | `backend/weather.py` |
| 2 | Weather verification falsely succeeding on empty/no data | **FIXED BUT LIVE TEST PENDING** | `backend/weather.py`, `backend/main.py` |
| 3 | Missing attachment returning `"I couldn't reach the AI service."` | **FIXED BUT LIVE TEST PENDING** | `backend/intent_router.py` |
| 4 | Missing Qwen model manifest in clean checkout | **FIXED AND VERIFIED** *(locally unignored; pending `git commit`/push)* | `.gitignore`, `models/atlas-qwen/manifest.json` (already present locally) |

---

## 1. Weather Tool Hijacking Unrelated Prompts

- **Root Cause:** `backend/weather.py::is_weather_query()` used a bare keyword regex: `\b(weather|temperature|forecast|rain|humidity|wind)\b`, matching creative writing (`"rain in Hyderabad"`) and educational energy prompts (`"wind and solar power"`).
- **Fix:** Replaced with intent-aware classification:
  - Explicit exclusion regex (`_CREATIVE_OR_EDU_EXCLUSION_RE`) for creative writing (`poem`, `story`, `haiku`, etc.) and educational/energy queries (`wind power`, `wind turbine`, `solar power`, `difference between`, `how does ... generate`).
  - Explicit weather intent regex (`_EXPLICIT_WEATHER_INTENT_RE`) requiring weather/forecast terms or explicit forecast/condition questions (`"Will it rain..."`, `"What is the weather..."`, `"temperature in ..."`).
  - Updated `city_from_question()` to trim trailing `"right now"`, `"now"`, `"tonight"`, `"this week"`.
- **Mocked / Unit Verification:** All `6` required prompts passed in `tests/test_codex_four_bugs.py::test_weather_intent_routing`.

---

## 2. Weather Verification Falsely Succeeding on Empty/No Data

- **Root Cause:** `backend/main.py` (lines 1188–1192) unconditionally returned `sources: [{"title": "Open-Meteo", ...}]` and `verification: {"available": True, "failed": False}` even when `weather_forecast(city)` returned `status="not_found"` or empty `current`/`daily` data.
- **Fix:**
  - `backend/weather.py::forecast()` now validates geocoding results, numeric coordinates, location match (`_locations_match`), numeric temperature/daily forecast values, and freshness (`_STALE_HOURS = 24`), returning explicit states: **`verified`**, **`no_data`**, **`provider_error`**, **`stale_data`**, **`invalid_response`**, **`location_mismatch`**.
  - `backend/weather.py::format_answer()` omits `"Source: Open-Meteo"` and never invents values unless `state == "verified"`.
  - `backend/main.py` checks `weather_result.get("state") == "verified"` before setting `sources=[Open-Meteo]` and `verification.available=True`; otherwise returns `sources=[]`, `verification={"available": False, "failed": True, "state": w_state}`, and `weatherState`.
- **Mocked / Unit Verification:** Passed `test_weather_forecast_verification_states` (valid, null, empty geo, missing temp/daily, malformed JSON, timeout, location mismatch, stale data) and `test_main_weather_endpoint_does_not_attribute_open_meteo_on_no_data`.

---

## 3. Missing Attachment Returning Wrong Error

- **Root Cause:** `backend/intent_router.py` line 2298 gated document handling behind `if (user_has_docs or (attachments and len(attachments) > 0)) and not is_utility:`. When a user asked `"Summarize the attached PDF."` with no file attached and no workspace docs, it bypassed document handling and fell through to the LLM provider (`"I couldn't reach the AI service just now."`).
- **Fix:** Added a pre-LLM check detecting explicit attachment references (`"the attached PDF"`, `"the attached image"`, `"uploaded document"`, etc.) when `not user_has_docs` and `not attachments`, returning a clear upload prompt (`"Please upload the PDF you want me to summarize, and I'll analyze it for you."`), `intent="DOCUMENT_QA"`, `missingAttachment=True`, `sources=[]`, `verification={"available": False, "failed": False}` without calling any external LLM or exposing paths/internals.
- **Mocked / Unit Verification:** Passed `test_missing_attachment_prompts_upload_without_llm_call` for both PDF and image prompts (asserting `query_llm` is never called).

---

## 4. Missing Qwen Model Manifest in Clean Checkout

- **Root Cause:** `.gitignore` line 29 contained `models/`, ignoring `models/atlas-qwen/manifest.json` so clean clones lacked the manifest required by `backend/model_manifest.py` and foundation tests.
- **Fix:** Updated `.gitignore` to:
  ```gitignore
  models/*
  !models/atlas-qwen/
  models/atlas-qwen/*
  !models/atlas-qwen/manifest.json
  ```
  All model weights under `models/` remain ignored. `models/atlas-qwen/manifest.json` contains no API keys, secrets, or Windows absolute paths (`base_model_id: "Qwen/Qwen3-1.7B"`, `provider_family: "qwen"`, `api_model_alias: "qwen3-1.7b-gen4"`).
- **Verification:** `git check-ignore models/atlas-qwen/manifest.json` returns non-zero (not ignored), and `test_model_manifest_is_not_gitignored_and_valid` passes (`load_model_manifest()` + missing-manifest `ModelIdentityError`).
- **Note:** This fixes repository packaging only; it does **not** prove which model serves live production requests, and `manifest.json` still needs to be committed/pushed to appear in a fresh GitHub clone.

---

## 5. Test & Build Results

- **Mocked / Unit Test Suites (`training_env\Scripts\python.exe -m pytest`):**
  - `tests/test_codex_four_bugs.py` — **`11 passed in 0.54s`** (after `.gitignore` nested-wildcard fix).
  - `tests/test_gen44_foundation_repair.py` + `tests/test_safety_guards.py` — **`16 passed`** (run together with `test_codex_four_bugs.py`: **`27/27`** passing after fixing `.gitignore`).
- **Frontend Production Build (`npm run build`):** **`vite build` succeeded in `5.08s`** (`dist/` built cleanly, `0` errors).
- **Live Provider Integration Status:** **BLOCKED / NOT RUN** in this task (no production deploy authorized; mocked tests are not reported as live provider tests).

---

## 6. Signed-In Preview QA Plan (13 Prompt Categories)

Before promoting to production, deploy an isolated Vercel Preview (with test-only env vars and dummy non-sensitive PDFs/images) and verify:
1. Weather intent (`"Write a two-line poem about the rain in Hyderabad."` -> creative route; `"Explain the difference between wind and solar power."` -> edu route; `"What is the weather in Hyderabad right now?"` -> weather route).
2. Weather verification (Open-Meteo shown only when `weatherState == "verified"`).
3. Missing attachment (`"Summarize the attached PDF."` -> asks to upload, no AI-service error).
4. PDF summarization (dummy PDF).
5. Coding (Python function + syntax check).
6. Reasoning (logic puzzle).
7. Telugu response quality.
8. Structured JSON output.
9. Current web citations.
10. File Q&A (dummy doc + absent-attribute check).
11. Follow-up context retention.
12. Streaming integrity (mid-stream disconnect handling).
13. Basic factual questions.

---

## 7. Files Modified / Added

- **Modified:** `backend/weather.py`, `backend/main.py`, `backend/intent_router.py`, `.gitignore`
- **Added:** `tests/test_codex_four_bugs.py`, `reports/ATLAS_CODEX_ISSUES_REMEDIATION_REPORT.md`
- **Untouched:** Gen-4.5 SFT/DPO weights, approved datasets, independent safety benchmarks, production deployment.
