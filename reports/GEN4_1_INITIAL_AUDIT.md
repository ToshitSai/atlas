# Atlas AI Gen-4.1 — Initial Architecture and Reliability Audit

**Date:** November 14, 2026  
**Auditor:** Senior AI Research Engineer & Systems Architect  
**Branch:** `fix/atlas-gen4-1-reliability`  
**Base Commit (HEAD):** `7ab65e4b9b8a2b23fbc5154d75f7476b3d113f28`  
**Target Upstream:** `origin/main` (Clean sync verified)  
**Hardware Environment:**  
- GPU: NVIDIA GeForce RTX 5050 Laptop GPU (8 GB VRAM, Compute Capability sm_120 / Ada/Blackwell architecture)  
- Host: Intel Core i7-13700HX, 16 GB RAM, Windows 11  
- CUDA / Runtime: CUDA 12.8, PyTorch 2.10.0+cu128, Python 3.12 / 3.14  

---

## 1. Executive Summary & Audit Objectives

The purpose of this audit is to thoroughly inspect Atlas AI's architecture, identify concrete root causes behind observed deficiencies in Gen-4, and establish a rigorous foundation for the **Gen-4.1 Complete Model Intelligence and Reliability Upgrade**.

This audit covers:
1. Model training and inference architecture.
2. Scientific accuracy and entity disambiguation (Project Orion propulsion failure).
3. Project identity and continuity (creator vs. product conflation).
4. Hallucination resistance and document grounding.
5. Benchmark dataset composition and evaluation methodology.
6. Local vs. hybrid production inference routing.
7. Layer 3 persistent research memory.
8. Security, cross-session isolation, and provenance telemetry.

---

## 2. Repository & Architecture Inspection

### 2.1 Codebase Structure
- **Production Frontend:** React 18, Vite, Tailwind CSS, Lucide icons (hosted on Vercel).
- **Backend API & Orchestration:** FastAPI application (`backend/main.py`), Modular Intent Router (`backend/intent_router.py`), Capability-based Model Router (`backend/model_router.py`), Multi-Provider LLM Gateway (`backend/llm.py`).
- **Database & Vector Store:** Neon Serverless PostgreSQL with `pgvector` enabled for 1536-dim embeddings; SQLite fallback for local development.
- **Storage Subsystem:** Vercel Blob private storage (`@vercel/blob` via serverless API routes); local filesystem fallback.
- **Unified RAG Service:** `backend/rag_service.py` and `backend/rag_storage.py` providing lexical BM25 + dense semantic retrieval + Corrective RAG (CRAG) filtering.
- **Research Memory (Layer 3):** Dedicated `research_memory` table in PostgreSQL with session ownership, query filtering, and confidence thresholds.
- **Model Training & Fine-Tuning:** `finetuning/` and `scripts/` supporting QLoRA fine-tuning of `Qwen/Qwen3-1.7B` using 4-bit NF4 double quantization on the RTX 5050 GPU.

---

## 3. Discovered Defects & Detailed Root Cause Analysis

### Issue 1: Scientific Inaccuracy & Entity Ambiguity (Project Orion)
- **Observed Behavior:** When queried *"Explain the primary propulsion technology used in Project Orion"*, the model hallucinated *"Electromagnetic Acceleration (EMA)"* involving aluminum projectiles and coilguns.
- **Root Cause:**
  1. **Entity Collision:** In the aerospace and engineering literature, there are at least three distinct entities named "Orion":
     - *Historical Aerospace Project Orion (General Atomics / ARPA / USAF, 1958–1965):* Nuclear Pulse Propulsion (external shaped nuclear explosive charges detonated behind a heavy pusher plate with dual-stage shock absorbers).
     - *NASA Orion Multi-Purpose Crew Vehicle (MPCV):* Modern human spaceflight capsule powered by hypergolic service module engines.
     - *Atlas Synthetic RAG Test Documents:* In `tests/test_gen33_hardening.py` and `scripts/live_section8_benchmark.py`, synthetic test documents named `atlas_orion.txt` and `project_orion.txt` were used for RAG verification (referencing Dr. Elena Vance and exoplanet probes).
  2. **Unconditioned Knowledge Retrieval:** Without explicit entity-aware disambiguation or historical reference grounding, small language models confuse generic sci-fi or railgun concepts with historical aerospace initiatives.
- **Remediation Plan:**
  - Implement an **Entity Disambiguation & Scientific Grounding Engine** (`backend/scientific_grounding.py`).
  - Prioritize user-uploaded RAG documents when the query explicitly references uploaded files.
  - When referencing historical aerospace engineering, deterministically ground the answer in historical nuclear pulse propulsion (General Atomics, Stanislaw Ulam, Freeman Dyson).
  - Explicitly state uncertainty or request clarification when ambiguous context is detected.
  - Build a comprehensive scientific propulsion test suite.

### Issue 2: Creator & Product Identity Conflation
- **Observed Behavior:** When queried *"Who created Atlas?"*, the local Gen-4 model produced:  
  `"Atlas was created by Toshit (also known as Toshit the AI Research Intelligence Assistant)."`
- **Root Cause:**
  1. **Token Conflation in Training Data:** During QLoRA fine-tuning in `scripts/curate_training_mixture_gen4.py`, samples contained both "Atlas is an AI Research Intelligence Assistant" and "created by Toshit Sai Galam". In zero-shot generation without an explicit ChatML system prompt, the model compressed the two noun phrases into one entity.
  2. **Lack of Enforced System Prompt Conditioning:** `finetuning/inference.py` did not inject the canonical system prompt by default, leaving the transformer unanchored.
  3. **Dispersed Identity Logic:** While `configs/project_identity.json` and `backend/project_identity.py` exist, identity handling was fragmented between regex-based fallback interception and model generation.
- **Remediation Plan:**
  - Centralize canonical project metadata in `backend/project_identity.py` as the single authoritative source of truth.
  - Enforce system prompt injection across all local and remote inference calls (`finetuning/inference.py`, `backend/llm.py`).
  - Add strict anti-conflation assertions separating Creator (`Toshit Sai Galam`) and Product (`Atlas AI`).
  - Develop a 20-question identity invariance test suite.

### Issue 3: Hallucination & Evidence Grounding Gaps
- **Observed Behavior:** Gen-4 achieved a reported 70% hallucination resistance, but still permitted speculative extrapolation on unsupported facts when documents lacked relevant chunks.
- **Root Cause:**
  - Retrieval filtering lacked strict post-generation citation validation.
  - Absence of a dedicated validation layer that cross-checks LLM claims against retrieved evidence spans before returning the response to the user.
- **Remediation Plan:**
  - Implement **Grounding Verification & Fact-Checking** in `backend/rag_service.py` to cross-validate returned claims against actual chunk contents.
  - Enforce honest refusals when query terms are missing from retrieved evidence.
  - Construct adversarial test suites containing false premises, non-existent papers, and contradictory documents.

### Issue 4: Benchmark Dataset Limitations & Perplexity Discrepancies
- **Observed Behavior:** `scripts/benchmark_gen4.py` contained only 14 hand-crafted test prompts. Scoring relied on keyword presence heuristics (`pct * 60`). Perplexity between Gen-3 (2.506) and Gen-4 (3.238) was evaluated on distinct, non-identical JSONL splits with full-sequence loss (unmasked system/prompt tokens).
- **Root Cause:**
  - 14 test cases is statistically insufficient to characterize model capabilities across broad domains.
  - Evaluating perplexity on non-held-out or differing validation sets created an incomparable metric.
  - Including prompt and system tokens in cross-entropy loss distorted completion evaluation.
- **Remediation Plan:**
  - Build an expanded, diverse benchmark dataset of **200+ structured test cases** across 10 core capability domains (`evaluation/benchmark_gen4_1.json`).
  - Implement a standardized evaluation engine with exact-match, rubric scoring, partial credit, and citation precision.
  - Calculate true completion perplexity using prompt token masking (`labels = -100` for prompt tokens) across a shared, held-out evaluation dataset.

### Issue 5: Local Gen-4 Inference Telemetry & Parameter Hygiene
- **Observed Behavior:** `finetuning/inference.py` lacked token-level accounting, GPU VRAM monitoring, execution timeouts, and adapter revision validation.
- **Remediation Plan:**
  - Update `finetuning/inference.py` with GPU memory tracking (`torch.cuda.memory_allocated`), token counters, latency measurement, and explicit adapter metadata validation.
  - Support configurable decoding parameters (temperature, top_p, repetition penalty, max_tokens).

### Issue 6: Hybrid Production Inference & Provenance Tracking
- **Observed Behavior:** In production (Vercel serverless), the local model is physically unavailable. The model router routed to cloud models, but the UI and backend did not clearly report fallback provenance or distinguish between local GPU, remote endpoint, and cloud execution.
- **Remediation Plan:**
  - Establish a formal hybrid inference architecture with `GEN4_INFERENCE_BASE_URL`, `GEN4_INFERENCE_API_KEY`, and `GEN4_MODEL_ENABLED`.
  - Add complete provenance metadata to every API response (`provider`, `model_id`, `adapter_revision`, `execution_location`, `fallback_used`, `fallback_reason`).
  - Honestly report `NOT CONFIGURED` when no remote GPU inference endpoint is configured in production, rather than masking fallback.

### Issue 7: Research Memory Cross-Session Verification
- **Observed Behavior:** Layer 3 research memory was implemented in `backend/rag_storage.py`, but lacked automated multi-session isolation tests verifying that authorized users retain research context while unauthorized users are completely isolated.
- **Remediation Plan:**
  - Build a comprehensive multi-session test suite verifying database persistence, authorized cross-turn retrieval, and cross-session isolation.

---

## 4. Git Branching Strategy & Safety Protocol

1. Working branch: `fix/atlas-gen4-1-reliability`.
2. All modifications will remain atomic, fully tested, and committed with conventional commits.
3. Production `main` remains untouched until all local verification gates, regression suites, and documentation are complete.

*Initial audit concluded. Proceeding to Phase 2: Scientific Accuracy and Identity Corrections.*
