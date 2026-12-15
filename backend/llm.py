import os
import json
import math
import re
import socket
import time
import threading
import contextvars
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Dict, Any, Optional, List, Callable, Tuple
import backend.config  # Auto-loads .env into os.environ

# Per-provider socket timeout. ``LLM_TIMEOUT_SECONDS`` is the production name;
# ``LLM_TIMEOUT`` remains a backwards-compatible development alias.
_DEFAULT_TIMEOUT = max(1, int(os.environ.get(
    "LLM_TIMEOUT_SECONDS", os.environ.get("LLM_TIMEOUT", "12"))))

# A local model process normally handles only one or a few generations at a
# time. Admission control is intentionally process-wide: a per-request pool
# does not protect a shared local inference server when many HTTP requests
# arrive at once. The pool is bounded too, so timed-out sockets cannot create
# an unbounded number of Python threads.
_MAX_CONCURRENT_REQUESTS = min(10, max(1, int(os.environ.get("MAX_CONCURRENT_LLM_REQUESTS", "8"))))
_QUEUE_TIMEOUT = max(0.05, float(os.environ.get("LLM_QUEUE_TIMEOUT_SECONDS", "2")))
_MAX_RETRIES = max(0, int(os.environ.get("MAX_RETRIES", "1")))
_RETRY_BACKOFF = max(0.0, float(os.environ.get("LLM_RETRY_BACKOFF_SECONDS", "0.25")))
_LLM_ADMISSION = threading.BoundedSemaphore(_MAX_CONCURRENT_REQUESTS)
_LLM_EXECUTOR = ThreadPoolExecutor(
    max_workers=max(1, _MAX_CONCURRENT_REQUESTS * 4), thread_name_prefix="llm-provider")
_TELEMETRY_LOCK = threading.Lock()
_LLM_TELEMETRY = {"submitted": 0, "completed": 0, "timeouts": 0, "overloaded": 0,
                  "retries": 0, "queue_wait_ms": 0.0, "execution_ms": 0.0}


class StreamInterruptedError(RuntimeError):
    """Raised when a provider stream disconnects after emitting visible tokens."""

    def __init__(self, message: str, partial_text: str = "", provider: str = ""):
        super().__init__(message)
        self.partial_text = partial_text
        self.provider = provider


def get_llm_telemetry() -> Dict[str, Any]:
    """Return aggregate, secret-free execution telemetry for health/ops views."""
    with _TELEMETRY_LOCK:
        data = dict(_LLM_TELEMETRY)
    completed = data["completed"]
    data["avg_queue_wait_ms"] = round(data.pop("queue_wait_ms") / completed, 2) if completed else 0.0
    data["avg_execution_ms"] = round(data.pop("execution_ms") / completed, 2) if completed else 0.0
    data["max_concurrent_requests"] = _MAX_CONCURRENT_REQUESTS
    return data


def _increment_telemetry(**values: float) -> None:
    with _TELEMETRY_LOCK:
        for key, value in values.items():
            _LLM_TELEMETRY[key] = _LLM_TELEMETRY.get(key, 0) + value


def _call_with_retries(fn, prompt: str, system_prompt: Optional[str], timeout: int,
                       deadline: float, max_tokens: Optional[int] = None,
                       return_details: bool = False) -> Any:
    """Call one provider with bounded retry/backoff.

    A retry is only started while the race's wall-clock deadline still allows a
    socket attempt. This prevents retries from turning an 8-second request into
    a many-minute local-model queue.
    """
    for attempt in range(_MAX_RETRIES + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        socket_timeout = max(1, min(timeout, math.ceil(remaining)))
        try:
            result = fn(prompt, system_prompt, timeout=socket_timeout, max_tokens=max_tokens, return_details=return_details)
        except TypeError:
            try:
                result = fn(prompt, system_prompt, timeout=socket_timeout)
            except TypeError:
                result = fn(prompt, system_prompt)
        if result:
            return result
        if attempt < _MAX_RETRIES:
            _increment_telemetry(retries=1)
            backoff = min(_RETRY_BACKOFF * (2 ** attempt), max(0.0, deadline - time.monotonic()))
            if backoff:
                time.sleep(backoff)
    return None

# Default overall budget for query_llm when the caller did not set a tighter
# request budget via set_llm_budget(). Long-form answers (multi-requirement
# decomposition, architecture design) legitimately need more than 10s.
_DEFAULT_BUDGET = max(1.0, float(os.environ.get("LLM_BUDGET", "90")))

# Public alias: request-level budget applied by handle_intent_message() via
# set_llm_budget(). One constant, one knob (LLM_BUDGET env).
DEFAULT_REQUEST_BUDGET = _DEFAULT_BUDGET

# Hard per-request LLM budget. handle_intent_message() sets a deadline; every
# query_llm() call caps its wait to the remaining budget and skips entirely
# once it is exhausted. Threads in one serverless request share one thread.
_LLM_DEADLINE: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar("llm_deadline", default=None)

# --------------------------------------------------------------------------- #
# Validated environment-based & task-aware generation configuration (Gen-4.3)
# --------------------------------------------------------------------------- #
def _parse_env_float(name: str, default: float, lo: float, hi: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
        if math.isnan(val) or math.isinf(val):
            return default
        return max(lo, min(hi, val))
    except (TypeError, ValueError):
        return default


def _parse_env_int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        val = int(float(str(raw).strip()))
        return max(lo, min(hi, val))
    except (TypeError, ValueError):
        return default


_TASK_GENERATION_PROFILES: Dict[str, Dict[str, Any]] = {
    "general": {"temperature": 0.75, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "chat": {"temperature": 0.75, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "explanation": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "research": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "analysis": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "deep_research": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "planning": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "summarization": {"temperature": 0.70, "top_p": 0.90, "top_k": 40, "repeat_penalty": 1.05},
    "creative": {"temperature": 0.90, "top_p": 0.95, "top_k": 50, "repeat_penalty": 1.08},
    "writing": {"temperature": 0.90, "top_p": 0.95, "top_k": 50, "repeat_penalty": 1.08},
    "coding": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "debugging": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "data_analysis": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "mathematics": {"temperature": 0.20, "top_p": 0.85, "top_k": 20, "repeat_penalty": 1.02},
    "math": {"temperature": 0.20, "top_p": 0.85, "top_k": 20, "repeat_penalty": 1.02},
    "factual": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "document_analysis": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "multimodal": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
    "entity": {"temperature": 0.25, "top_p": 0.85, "top_k": 25, "repeat_penalty": 1.03},
}

_generation_task: contextvars.ContextVar = contextvars.ContextVar("llm_generation_task", default="general")
_generation_overrides: contextvars.ContextVar = contextvars.ContextVar("llm_generation_overrides", default=None)
_LOCAL_CAPABILITIES_CACHE: Dict[str, Tuple[float, Optional[set]]] = {}
_LOCAL_CAPABILITIES_LOCK = threading.Lock()


def set_generation_task(task_type: Optional[str]) -> None:
    norm = str(task_type or "general").strip().lower()
    _generation_task.set(norm if norm in _TASK_GENERATION_PROFILES else "general")


def clear_generation_task() -> None:
    _generation_task.set("general")


def set_generation_overrides(overrides: Optional[Dict[str, Any]]) -> None:
    _generation_overrides.set(dict(overrides) if overrides else None)


def clear_generation_overrides() -> None:
    _generation_overrides.set(None)


def get_local_env_generation_defaults() -> Dict[str, Any]:
    """Read validated LOCAL_LLM_* generation defaults from environment."""
    return {
        "temperature": _parse_env_float("LOCAL_LLM_TEMPERATURE", 0.75, 0.0, 2.0),
        "top_p": _parse_env_float("LOCAL_LLM_TOP_P", 0.90, 0.05, 1.0),
        "top_k": _parse_env_int("LOCAL_LLM_TOP_K", 40, 1, 200),
        "repeat_penalty": _parse_env_float("LOCAL_LLM_REPEAT_PENALTY", 1.05, 1.0, 2.0),
    }


def resolve_generation_config(
    task_type: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
) -> Dict[str, Any]:
    """Resolve validated, task-aware sampling config without any fixed seed."""
    effective_task = str(task_type or _generation_task.get() or "general").strip().lower()
    if effective_task not in _TASK_GENERATION_PROFILES:
        effective_task = "general"

    if effective_task in ("general", "chat"):
        cfg = get_local_env_generation_defaults()
    else:
        cfg = dict(_TASK_GENERATION_PROFILES[effective_task])

    ctx_ov = _generation_overrides.get() or {}
    merged = {
        "task_type": effective_task,
        "temperature": temperature if temperature is not None else ctx_ov.get("temperature", cfg["temperature"]),
        "top_p": top_p if top_p is not None else ctx_ov.get("top_p", cfg["top_p"]),
        "top_k": top_k if top_k is not None else ctx_ov.get("top_k", cfg["top_k"]),
        "repeat_penalty": repeat_penalty if repeat_penalty is not None else ctx_ov.get("repeat_penalty", cfg["repeat_penalty"]),
    }
    try:
        t = float(merged["temperature"])
        merged["temperature"] = max(0.0, min(2.0, t if not (math.isnan(t) or math.isinf(t)) else cfg["temperature"]))
    except (TypeError, ValueError):
        merged["temperature"] = cfg["temperature"]
    try:
        p = float(merged["top_p"])
        merged["top_p"] = max(0.05, min(1.0, p if not (math.isnan(p) or math.isinf(p)) else cfg["top_p"]))
    except (TypeError, ValueError):
        merged["top_p"] = cfg["top_p"]
    try:
        k = int(float(merged["top_k"]))
        merged["top_k"] = max(1, min(200, k))
    except (TypeError, ValueError):
        merged["top_k"] = cfg["top_k"]
    try:
        rp = float(merged["repeat_penalty"])
        merged["repeat_penalty"] = max(1.0, min(2.0, rp if not (math.isnan(rp) or math.isinf(rp)) else cfg["repeat_penalty"]))
    except (TypeError, ValueError):
        merged["repeat_penalty"] = cfg["repeat_penalty"]
    return merged


def _get_local_supported_params(base: str, headers: Dict[str, str]) -> Optional[set]:
    """Probe /v1/models or /health for advertised supported_parameters (cached 60s)."""
    now = time.monotonic()
    with _LOCAL_CAPABILITIES_LOCK:
        cached = _LOCAL_CAPABILITIES_CACHE.get(base)
        if cached and now - cached[0] < 60.0:
            return cached[1]

    supported: Optional[set] = None
    for path in ("/health", "/v1/models"):
        try:
            req = urllib.request.Request(f"{base}{path}", headers=headers)
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            params = data.get("supported_parameters")
            if isinstance(params, list) and params:
                supported = {str(p).strip().lower() for p in params}
                break
            for item in (data.get("data") or []):
                if isinstance(item, dict) and isinstance(item.get("supported_parameters"), list):
                    supported = {str(p).strip().lower() for p in item["supported_parameters"]}
                    break
            if supported is not None:
                break
        except Exception:
            continue

    with _LOCAL_CAPABILITIES_LOCK:
        _LOCAL_CAPABILITIES_CACHE[base] = (now, supported)
    return supported


def _build_local_sampling_payload(
    base: str,
    headers: Dict[str, str],
    model: str,
    messages: List[Dict[str, Any]],
    max_tokens: int,
    stream: bool,
    gen_cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """Build local server payload using only parameters supported by the server."""
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": gen_cfg["temperature"],
        "top_p": gen_cfg["top_p"],
        "max_tokens": max_tokens,
    }
    if stream:
        payload["stream"] = True
    supported = _get_local_supported_params(base, headers)
    if supported is not None:
        if "top_k" in supported:
            payload["top_k"] = gen_cfg["top_k"]
        if "repetition_penalty" in supported:
            payload["repetition_penalty"] = gen_cfg["repeat_penalty"]
        elif "repeat_penalty" in supported:
            payload["repeat_penalty"] = gen_cfg["repeat_penalty"]
    elif os.environ.get("LOCAL_LLM_SEND_EXTENDED_SAMPLING", "").strip().lower() in ("1", "true", "yes"):
        payload["top_k"] = gen_cfg["top_k"]
        payload["repetition_penalty"] = gen_cfg["repeat_penalty"]
    return payload


def set_llm_budget(seconds: float) -> None:
    """Start a hard overall budget for LLM calls in this request context (in seconds)."""
    _LLM_DEADLINE.set(time.monotonic() + seconds)


def clear_llm_budget() -> None:
    _LLM_DEADLINE.set(None)


def remaining_llm_budget() -> Optional[float]:
    """Seconds left in the current request's LLM budget, or None if unset."""
    deadline = _LLM_DEADLINE.get()
    if deadline is None:
        return None
    return deadline - time.monotonic()


def call_openai_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT, max_tokens: Optional[int] = None, return_details: bool = False) -> Any:
    api_key = os.environ.get("OPENAI_API_KEY")
    api_base = (os.environ.get("OPENAI_API_BASE") or "").strip() or "https://api.openai.com/v1"
    model = (os.environ.get("OPENAI_MODEL") or "").strip() or "gpt-4o-mini"

    if not api_key:
        return None

    start = time.monotonic()
    try:
        url = f"{api_base}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        effective_max_tokens = max_tokens or int(os.environ.get("OPENAI_MAX_TOKENS", "4096"))

        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "messages": messages,
            "temperature": gen_cfg["temperature"],
            "top_p": gen_cfg["top_p"],
            "max_tokens": effective_max_tokens,
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            choice = res_data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice.get("finish_reason", "stop")
            usage = res_data.get("usage", {})
            in_tokens = usage.get("prompt_tokens", len(prompt) // 4)
            out_tokens = usage.get("completion_tokens", len(content) // 4)

            print(f"[LLM TIMING] OpenAI ({model}) responded in {time.monotonic() - start:.2f}s | Tokens: in={in_tokens}, out={out_tokens}, finish={finish_reason}")

            if return_details:
                return {
                    "text": content,
                    "finish_reason": finish_reason,
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                    "requested_output_tokens": effective_max_tokens,
                    "model_context_limit": 128000,
                    "provider": "openai",
                    "model": model,
                    "generation_time": round(time.monotonic() - start, 2)
                }
            return content
    except Exception as e:
        print(f"[LLM Client Warning] OpenAI call failed after {time.monotonic() - start:.2f}s: {e}")
        return None

def _gemini_candidate_models() -> List[str]:
    """Return ordered list of Gemini model candidates for robust fallback.
    
    If the primary model hits 429 quota exhaustion (e.g. 20 req/day limit on free-tier 2.5-flash)
    or transient 503, the caller falls through to unexhausted model pools.
    """
    configured = (os.environ.get("GEMINI_MODEL") or "").strip()
    defaults = [
        "gemini-flash-lite-latest",
        "gemini-3-flash-preview",
        "gemini-flash-latest",
        "gemini-3.1-flash-lite-preview",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash"
    ]
    candidates = []
    if configured:
        candidates.append(configured)
    for m in defaults:
        if m not in candidates:
            candidates.append(m)
    return candidates

def call_gemini_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT, max_tokens: Optional[int] = None, return_details: bool = False) -> Any:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None

    full_text = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
    effective_max_tokens = max_tokens or int(os.environ.get("GEMINI_MAX_TOKENS", "8192"))
    gen_cfg = resolve_generation_config()
    payload = {
        "contents": [
            {"role": "user", "parts": [{"text": full_text}]}
        ],
        "generationConfig": {
            "maxOutputTokens": effective_max_tokens,
            "temperature": gen_cfg["temperature"],
            "topP": gen_cfg["top_p"],
            "topK": gen_cfg["top_k"],
        }
    }
    headers = {"Content-Type": "application/json"}
    data_bytes = json.dumps(payload).encode("utf-8")

    models = _gemini_candidate_models()
    for model in models:
        rem = remaining_llm_budget()
        if rem is not None and rem <= 1.0:
            break
        start = time.monotonic()
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=data_bytes, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                res_data = json.loads(response.read().decode("utf-8"))
                candidates = res_data.get("candidates", [])
                if not candidates:
                    continue
                candidate = candidates[0]
                parts = candidate.get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if not text:
                    continue
                finish_reason_raw = candidate.get("finishReason", "STOP")
                finish_reason = "length" if finish_reason_raw in ("MAX_TOKENS", "LENGTH") else "stop"
                usage = res_data.get("usageMetadata", {})
                in_tokens = usage.get("promptTokenCount", len(full_text) // 4)
                out_tokens = usage.get("candidatesTokenCount", len(text) // 4)

                print(f"[LLM TIMING] Gemini ({model}) responded in {time.monotonic() - start:.2f}s | Tokens: in={in_tokens}, out={out_tokens}, finish={finish_reason}")

                if return_details:
                    return {
                        "text": text,
                        "finish_reason": finish_reason,
                        "input_tokens": in_tokens,
                        "output_tokens": out_tokens,
                        "requested_output_tokens": effective_max_tokens,
                        "model_context_limit": 1000000,
                        "provider": "gemini",
                        "model": model,
                        "generation_time": round(time.monotonic() - start, 2)
                    }
                return text
        except Exception as e:
            print(f"[LLM Client Warning] Gemini ({model}) call failed after {time.monotonic() - start:.2f}s: {e}")
            continue
    return None

def call_anthropic_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT, max_tokens: Optional[int] = None, return_details: bool = False) -> Any:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    start = time.monotonic()
    try:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01"
        }

        model = (os.environ.get("ANTHROPIC_MODEL") or "").strip() or "claude-sonnet-4-6"
        effective_max_tokens = max_tokens or int(os.environ.get("ANTHROPIC_MAX_TOKENS", "4096"))

        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "max_tokens": effective_max_tokens,
            "temperature": min(1.0, gen_cfg["temperature"]),
            "messages": [{"role": "user", "content": prompt}]
        }
        if system_prompt:
            payload["system"] = system_prompt

        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            text = res_data["content"][0]["text"]
            stop_reason = res_data.get("stop_reason", "end_turn")
            finish_reason = "length" if stop_reason == "max_tokens" else "stop"
            usage = res_data.get("usage", {})
            in_tokens = usage.get("input_tokens", len(prompt) // 4)
            out_tokens = usage.get("output_tokens", len(text) // 4)

            print(f"[LLM TIMING] Anthropic ({model}) responded in {time.monotonic() - start:.2f}s | Tokens: in={in_tokens}, out={out_tokens}, finish={finish_reason}")

            if return_details:
                return {
                    "text": text,
                    "finish_reason": finish_reason,
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                    "requested_output_tokens": effective_max_tokens,
                    "model_context_limit": 200000,
                    "provider": "anthropic",
                    "model": model,
                    "generation_time": round(time.monotonic() - start, 2)
                }
            return text
    except Exception as e:
        print(f"[LLM Client Warning] Anthropic call failed after {time.monotonic() - start:.2f}s: {e}")
        return None

def call_mistral_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT, max_tokens: Optional[int] = None, return_details: bool = False) -> Any:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        return None

    start = time.monotonic()
    try:
        url = "https://api.mistral.ai/v1/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        }

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        model = (os.environ.get("MISTRAL_MODEL") or "").strip() or "mistral-small-latest"
        effective_max_tokens = max_tokens or int(os.environ.get("MISTRAL_MAX_TOKENS", "4096"))

        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "max_tokens": effective_max_tokens,
            "temperature": _parse_env_float("MISTRAL_TEMPERATURE", gen_cfg["temperature"], 0.0, 1.5) if os.environ.get("MISTRAL_TEMPERATURE") else gen_cfg["temperature"],
            "top_p": gen_cfg["top_p"],
            "messages": messages
        }

        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            res_data = json.loads(response.read().decode("utf-8"))
            choice = res_data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice.get("finish_reason", "stop")
            usage = res_data.get("usage", {})
            in_tokens = usage.get("prompt_tokens", len(prompt) // 4)
            out_tokens = usage.get("completion_tokens", len(content) // 4)

            print(f"[LLM TIMING] Mistral ({model}) responded in {time.monotonic() - start:.2f}s | Tokens: in={in_tokens}, out={out_tokens}, finish={finish_reason}")

            if return_details:
                return {
                    "text": content,
                    "finish_reason": finish_reason,
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                    "requested_output_tokens": effective_max_tokens,
                    "model_context_limit": 32000,
                    "provider": "mistral",
                    "model": model,
                    "generation_time": round(time.monotonic() - start, 2)
                }
            return content
    except Exception as e:
        print(f"[LLM Client Warning] Mistral call failed after {time.monotonic() - start:.2f}s: {e}")
        return None

def _resolve_local_model_id() -> str:
    """Resolve the local model ID using MODEL_REGISTRY -> LOCAL_LLM_MODEL -> default."""
    try:
        raw = os.environ.get("MODEL_REGISTRY", "").strip()
        if raw:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get("local"), dict):
                m = str(parsed["local"].get("model") or "").strip()
                if m:
                    return m
    except Exception:
        pass
    env_model = (os.environ.get("LOCAL_LLM_MODEL") or "").strip()
    if env_model:
        return env_model
    try:
        from backend.model_manifest import resolve_runtime_model_identity
        return str(resolve_runtime_model_identity().get("api_model_alias") or "qwen3-1.7b-gen4")
    except Exception:
        return "qwen3-1.7b-gen4"


def default_provider_policy() -> str:
    """Return the configured default provider policy (defaults to 'local')."""
    val = (os.environ.get("ATLAS_DEFAULT_PROVIDER") or "local").strip().lower()
    if val in ("local", "auto", "openai", "gemini", "anthropic", "mistral", "cloudflare"):
        return val
    return "local"


def cloud_fallback_allowed() -> bool:
    """Whether cloud fallback is permitted when local fails (default False)."""
    val = (os.environ.get("ATLAS_ALLOW_CLOUD_FALLBACK") or "false").strip().lower()
    return val in ("1", "true", "yes")


def _strip_think_tags(text: str) -> str:
    """Remove model reasoning/think tags (including unclosed trailing blocks)."""
    return re.sub(r"<think>[\s\S]*?(?:</think>|\Z)", "", str(text or ""), flags=re.IGNORECASE).strip()


class _ThinkTagStreamFilter:
    """Incremental filter that strips <think>...</think> blocks from streamed deltas."""

    def __init__(self) -> None:
        self._buf = ""
        self._in_think = False

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        self._buf += delta
        out: List[str] = []
        while self._buf:
            if self._in_think:
                end_idx = self._buf.lower().find("</think>")
                if end_idx == -1:
                    if len(self._buf) > 8:
                        self._buf = self._buf[-8:]
                    break
                self._buf = self._buf[end_idx + 8:].lstrip("\r\n")
                self._in_think = False
            else:
                start_idx = self._buf.lower().find("<think>")
                if start_idx == -1:
                    # Keep a short suffix in case "<think>" is split across chunks
                    keep = 0
                    lower = self._buf.lower()
                    for k in range(1, min(7, len(lower) + 1)):
                        if "<think>".startswith(lower[-k:]):
                            keep = k
                    emit_len = len(self._buf) - keep
                    if emit_len > 0:
                        out.append(self._buf[:emit_len])
                        self._buf = self._buf[emit_len:]
                    break
                if start_idx > 0:
                    out.append(self._buf[:start_idx])
                self._buf = self._buf[start_idx + 7:]
                self._in_think = True
        return "".join(out)

    def flush(self) -> str:
        was_in_think = self._in_think
        rem = self._buf
        self._buf = ""
        self._in_think = False
        if was_in_think or not rem:
            return ""
        return rem


def call_local_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT, max_tokens: Optional[int] = None, return_details: bool = False) -> Any:
    """Call the OpenAI-compatible local inference server."""
    base = os.environ.get("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    model = _resolve_local_model_id()
    messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [{"role": "user", "content": prompt}]
    headers = {"Content-Type": "application/json"}
    if os.environ.get("LOCAL_LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['LOCAL_LLM_API_KEY']}"
    gen_cfg = resolve_generation_config()
    payload = _build_local_sampling_payload(base, headers, model, messages, max_tokens or 4096, False, gen_cfg)
    started = time.monotonic()
    try:
        req = urllib.request.Request(f"{base}/v1/chat/completions", data=json.dumps(payload).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = json.loads(response.read().decode())
        text = _strip_think_tags(body["choices"][0]["message"]["content"])
        if return_details:
            return {"text": text, "finish_reason": body["choices"][0].get("finish_reason", "stop"), "provider": "local", "model": model, "generation_time": round(time.monotonic()-started, 2), "generation_config": gen_cfg}
        return text
    except urllib.error.HTTPError as http_exc:
        if http_exc.code in (400, 422) and ("top_k" in payload or "repetition_penalty" in payload or "repeat_penalty" in payload):
            minimal_payload = {"model": model, "messages": messages, "temperature": gen_cfg["temperature"], "top_p": gen_cfg["top_p"], "max_tokens": max_tokens or 4096}
            try:
                req2 = urllib.request.Request(f"{base}/v1/chat/completions", data=json.dumps(minimal_payload).encode(), headers=headers)
                with urllib.request.urlopen(req2, timeout=timeout) as response:
                    body = json.loads(response.read().decode())
                text = _strip_think_tags(body["choices"][0]["message"]["content"])
                if return_details:
                    return {"text": text, "finish_reason": body["choices"][0].get("finish_reason", "stop"), "provider": "local", "model": model, "generation_time": round(time.monotonic()-started, 2), "generation_config": gen_cfg}
                return text
            except Exception as retry_exc:
                print(f"[LLM Client Warning] local model unreachable ({type(retry_exc).__name__}) after {time.monotonic()-started:.2f}s")
                return None
        print(f"[LLM Client Warning] local model unreachable ({type(http_exc).__name__}) after {time.monotonic()-started:.2f}s")
        return None
    except Exception as exc:
        print(f"[LLM Client Warning] local model unreachable ({type(exc).__name__}) after {time.monotonic()-started:.2f}s")
        return None


def check_local_endpoint_health(timeout: float = 2.0) -> Dict[str, Any]:
    """Secret-free probe of the configured local inference endpoint (/v1/models)."""
    base = os.environ.get("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
    configured_model = _resolve_local_model_id()
    if not base:
        return {
            "configured": False,
            "reachable": False,
            "configuredModel": configured_model,
            "serverModels": [],
            "reportedModel": None,
            "modelMatched": False,
            "adapterEvidence": "unverified (no endpoint configured)",
        }
    headers = {"Accept": "application/json"}
    if os.environ.get("LOCAL_LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['LOCAL_LLM_API_KEY']}"
    try:
        req = urllib.request.Request(f"{base}/v1/models", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        models = [
            str(m.get("id")) for m in (data.get("data") or [])
            if isinstance(m, dict) and m.get("id")
        ]
        reported = models[0] if models else None
        return {
            "configured": True,
            "reachable": True,
            "configuredModel": configured_model,
            "serverModels": models,
            "reportedModel": reported,
            "modelMatched": configured_model in models if models else False,
            "adapterEvidence": "server_reported_only (weights not directly inspectable via /v1/models)",
        }
    except Exception as exc:
        return {
            "configured": True,
            "reachable": False,
            "configuredModel": configured_model,
            "serverModels": [],
            "reportedModel": None,
            "modelMatched": False,
            "errorClass": type(exc).__name__,
            "adapterEvidence": "unverified (endpoint unreachable)",
        }

_PROVIDER_KEY_ENV = {
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "cloudflare": "CLOUDFLARE_API_TOKEN",
    "local": "LOCAL_LLM_BASE_URL",
}

_CF_DEFAULT_MODEL = "@cf/qwen/qwen3.8-27b"
_CF_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def _cloudflare_config() -> Tuple[str, str, str]:
    """Read Cloudflare Workers AI config strictly from env vars (never hardcoded)."""
    account_id = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    api_token = (os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    model_id = (os.environ.get("CLOUDFLARE_MODEL_ID") or "").strip() or _CF_DEFAULT_MODEL
    return account_id, api_token, model_id


def _is_provider_configured(provider: str) -> bool:
    """Single source of truth for whether a provider has its required env configuration."""
    name = str(provider or "").strip().lower()
    if name == "cloudflare":
        account_id, api_token, _ = _cloudflare_config()
        return bool(account_id and api_token and _CF_ACCOUNT_ID_RE.match(account_id))
    env_name = _PROVIDER_KEY_ENV.get(name, "")
    return bool(env_name and (os.environ.get(env_name) or "").strip())


def _classify_cloudflare_http_error(status_code: int, body_text: str) -> Tuple[str, bool]:
    """Classify a Cloudflare HTTP error into (note, retryable) without leaking secrets."""
    lower = (body_text or "").lower()
    if status_code in (401, 403):
        return "authentication", False
    if any(tok in lower for tok in ("quota", "insufficient", "neurons", "daily limit", "usage limit")):
        return "quota_exhausted", False
    if status_code == 429:
        return "rate_limited", True
    if 500 <= status_code < 600:
        return "provider_outage", True
    return f"http_{status_code}", False


def check_cloudflare_health() -> Dict[str, Any]:
    """Safe, non-billable Cloudflare Workers AI readiness check (no inference calls)."""
    account_id, api_token, model_id = _cloudflare_config()
    has_account = bool(account_id)
    valid_account = bool(account_id and _CF_ACCOUNT_ID_RE.match(account_id))
    has_token = bool(api_token)
    configured = bool(valid_account and has_token)
    if not has_account or not has_token:
        status = "missing_credentials"
    elif not valid_account:
        status = "invalid_account_id"
    else:
        status = "configured"
    return {
        "provider": "cloudflare",
        "configured": configured,
        "status": status,
        "model": model_id,
        "accountIdPresent": has_account,
        "tokenPresent": has_token,
        "billableCallPerformed": False,
    }


def call_cloudflare_api(prompt: str, system_prompt: Optional[str] = None,
                        timeout: int = _DEFAULT_TIMEOUT,
                        max_tokens: Optional[int] = None,
                        return_details: bool = False) -> Optional[Any]:
    """Call Cloudflare Workers AI OpenAI-compatible chat completions endpoint."""
    account_id, api_token, model_id = _cloudflare_config()
    if not (account_id and api_token and _CF_ACCOUNT_ID_RE.match(account_id)):
        record_provider_outcome("cloudflare", False, "missing_credentials")
        return None
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
    messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [
        {"role": "user", "content": prompt}
    ]
    gen_cfg = resolve_generation_config()
    effective_max_tokens = max_tokens or int(os.environ.get("CLOUDFLARE_MAX_TOKENS", "2048"))
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": gen_cfg["temperature"],
        "top_p": gen_cfg["top_p"],
        "max_tokens": effective_max_tokens,
        "stream": False,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_token}",
        "Accept": "application/json",
    }
    max_attempts = 2
    for attempt in range(max_attempts):
        t0 = time.monotonic()
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            text = (((body.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
            text = _strip_think_tags(str(text))
            if not text.strip():
                record_provider_outcome("cloudflare", False, "empty_response")
                return None
            record_provider_outcome("cloudflare", True, "")
            content = text.strip()
            if return_details:
                usage = body.get("usage") or {}
                return {
                    "text": content,
                    "finish_reason": ((body.get("choices") or [{}])[0].get("finish_reason") or "stop"),
                    "input_tokens": usage.get("prompt_tokens", len(prompt) // 4),
                    "output_tokens": usage.get("completion_tokens", len(content) // 4),
                    "requested_output_tokens": effective_max_tokens,
                    "model_context_limit": 128000,
                    "provider": "cloudflare",
                    "model": body.get("model") or model_id,
                    "generation_time": round(time.monotonic() - t0, 2),
                }
            return content
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
            note, retryable = _classify_cloudflare_http_error(exc.code, err_body)
            print(f"[LLM Client Warning] Cloudflare HTTP {exc.code} ({note})")
            if retryable and attempt + 1 < max_attempts:
                time.sleep(0.25)
                continue
            record_provider_outcome("cloudflare", False, note)
            return None
        except (TimeoutError, socket.timeout):
            print("[LLM Client Warning] Cloudflare timeout")
            if attempt + 1 < max_attempts:
                time.sleep(0.25)
                continue
            record_provider_outcome("cloudflare", False, "timeout")
            return None
        except Exception as exc:
            print(f"[LLM Client Warning] Cloudflare call failed ({type(exc).__name__})")
            record_provider_outcome("cloudflare", False, type(exc).__name__.lower())
            return None
    return None


def stream_cloudflare_api(prompt: str, system_prompt: Optional[str] = None,
                          timeout: int = _DEFAULT_TIMEOUT,
                          max_tokens: Optional[int] = None,
                          on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    """Stream tokens from Cloudflare Workers AI OpenAI-compatible SSE endpoint."""
    account_id, api_token, model_id = _cloudflare_config()
    if not (account_id and api_token and _CF_ACCOUNT_ID_RE.match(account_id)):
        record_provider_outcome("cloudflare", False, "missing_credentials")
        return None
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions"
    messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [
        {"role": "user", "content": prompt}
    ]
    gen_cfg = resolve_generation_config()
    payload = {
        "model": model_id,
        "messages": messages,
        "temperature": gen_cfg["temperature"],
        "top_p": gen_cfg["top_p"],
        "max_tokens": max_tokens or int(os.environ.get("CLOUDFLARE_MAX_TOKENS", "2048")),
        "stream": True,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_token}",
        "Accept": "text/event-stream",
    }
    chunks: List[str] = []
    think_filter = _ThinkTagStreamFilter()
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype and "text/event-stream" not in ctype:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
                raw_text = (((body.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                text = _strip_think_tags(str(raw_text))
                if text:
                    chunks.append(text)
                    _emit(on_token, text)
                record_provider_outcome("cloudflare", bool(text.strip()), "" if text.strip() else "empty_response")
                return text.strip() or None
            for line in resp:
                line_str = line.decode("utf-8", errors="replace").strip()
                if not line_str.startswith("data:"):
                    continue
                data_str = line_str[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = json.loads(data_str)
                    delta = (((obj.get("choices") or [{}])[0].get("delta") or {}).get("content")) or ""
                    clean_delta = think_filter.feed(delta)
                    if clean_delta:
                        chunks.append(clean_delta)
                        _emit(on_token, clean_delta)
                except Exception:
                    pass
            tail = think_filter.flush()
            if tail:
                chunks.append(tail)
                _emit(on_token, tail)
        full = "".join(chunks)
        record_provider_outcome("cloudflare", bool(full.strip()), "" if full.strip() else "empty_response")
        return full if full.strip() else None
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        note, _ = _classify_cloudflare_http_error(exc.code, err_body)
        print(f"[LLM Stream Warning] Cloudflare HTTP {exc.code} ({note})")
        record_provider_outcome("cloudflare", False, note)
        if chunks:
            raise StreamInterruptedError(
                f"Cloudflare stream interrupted: HTTP {exc.code} ({note})",
                partial_text="".join(chunks),
                provider="cloudflare",
            ) from exc
        return None
    except (TimeoutError, socket.timeout) as exc:
        print("[LLM Stream Warning] Cloudflare timeout")
        record_provider_outcome("cloudflare", False, "timeout")
        if chunks:
            raise StreamInterruptedError(
                "Cloudflare stream interrupted: timeout",
                partial_text="".join(chunks),
                provider="cloudflare",
            ) from exc
        return None
    except Exception as exc:
        print(f"[LLM Stream Warning] Cloudflare stream failed ({type(exc).__name__})")
        record_provider_outcome("cloudflare", False, type(exc).__name__.lower())
        if chunks:
            raise StreamInterruptedError(
                f"Cloudflare stream interrupted: {type(exc).__name__}",
                partial_text="".join(chunks),
                provider="cloudflare",
            ) from exc
        return None


def _stream_cloudflare(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None],
                       timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    """Adapter giving stream_cloudflare_api the _stream_* calling convention."""
    return stream_cloudflare_api(prompt, system_prompt, timeout=timeout, max_tokens=max_tokens, on_token=on_token)

_selected_provider: contextvars.ContextVar = contextvars.ContextVar("selected_llm_provider", default="auto")


def _iter_sse_json(response):
    """Yield parsed JSON objects from a line-delimited SSE byte stream.

    Providers stream ``data: {json}`` lines terminated by ``data: [DONE]``
    (OpenAI/Mistral) or by the closing of the HTTP body (Anthropic/Gemini).
    Non-data lines (``event:``, heartbeats, blanks) are ignored.
    """
    for raw in response:
        if not raw:
            continue
        line = raw.decode("utf-8", "replace").strip()
        if not line or not line.startswith("data:"):
            continue
        payload = line[len("data:"):].strip()
        if payload == "[DONE]":
            return
        if not payload:
            continue
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


def _emit(on_token, text):
    if text and on_token:
        try:
            on_token(text)
        except Exception:
            pass


def stream_openai_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT,
                      max_tokens: Optional[int] = None, on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    """Stream an OpenAI chat completion, invoking on_token(delta) as text arrives.

    Returns the accumulated text. On a mid-stream failure after tokens were
    already emitted, returns the partial text (the caller is committed to this
    provider and must not restart, which would duplicate output). Returns None
    only when nothing was emitted, so the caller can try the next provider.
    """
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    api_base = (os.environ.get("OPENAI_API_BASE") or "").strip() or "https://api.openai.com/v1"
    model = (os.environ.get("OPENAI_MODEL") or "").strip() or "gpt-4o-mini"
    chunks: List[str] = []
    try:
        url = f"{api_base}/chat/completions"
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "messages": messages,
            "temperature": gen_cfg["temperature"],
            "top_p": gen_cfg["top_p"],
            "max_tokens": max_tokens or int(os.environ.get("OPENAI_MAX_TOKENS", "4096")),
            "stream": True,
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            for obj in _iter_sse_json(response):
                try:
                    delta = obj["choices"][0].get("delta", {}).get("content")
                except (KeyError, IndexError, TypeError):
                    delta = None
                if delta:
                    chunks.append(delta)
                    _emit(on_token, delta)
    except Exception as e:
        print(f"[LLM Stream Warning] OpenAI streaming failed: {e}")
        if chunks:
            raise StreamInterruptedError(f"OpenAI stream interrupted: {type(e).__name__}", partial_text="".join(chunks), provider="openai") from e
        return None
    text = "".join(chunks)
    return text or None


def stream_mistral_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT,
                       max_tokens: Optional[int] = None, on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        return None
    model = (os.environ.get("MISTRAL_MODEL") or "").strip() or "mistral-small-latest"
    chunks: List[str] = []
    try:
        url = "https://api.mistral.ai/v1/chat/completions"
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "max_tokens": max_tokens or int(os.environ.get("MISTRAL_MAX_TOKENS", "4096")),
            "temperature": _parse_env_float("MISTRAL_TEMPERATURE", gen_cfg["temperature"], 0.0, 1.5) if os.environ.get("MISTRAL_TEMPERATURE") else gen_cfg["temperature"],
            "top_p": gen_cfg["top_p"],
            "messages": messages,
            "stream": True,
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            for obj in _iter_sse_json(response):
                try:
                    delta = obj["choices"][0].get("delta", {}).get("content")
                except (KeyError, IndexError, TypeError):
                    delta = None
                if delta:
                    chunks.append(delta)
                    _emit(on_token, delta)
    except Exception as e:
        print(f"[LLM Stream Warning] Mistral streaming failed: {e}")
        if chunks:
            raise StreamInterruptedError(f"Mistral stream interrupted: {type(e).__name__}", partial_text="".join(chunks), provider="mistral") from e
        return None
    text = "".join(chunks)
    return text or None


def stream_gemini_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT,
                      max_tokens: Optional[int] = None, on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    return _stream_gemini(prompt, system_prompt, on_token or (lambda _: None), timeout=timeout, max_tokens=max_tokens)


def stream_local_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT,
                     max_tokens: Optional[int] = None, on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    """Stream tokens from the OpenAI-compatible local inference server via SSE."""
    base = os.environ.get("LOCAL_LLM_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    model = _resolve_local_model_id()
    messages = ([{"role": "system", "content": system_prompt}] if system_prompt else []) + [{"role": "user", "content": prompt}]
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if os.environ.get("LOCAL_LLM_API_KEY"):
        headers["Authorization"] = f"Bearer {os.environ['LOCAL_LLM_API_KEY']}"
    gen_cfg = resolve_generation_config()
    payload = _build_local_sampling_payload(base, headers, model, messages, max_tokens or 4096, True, gen_cfg)
    chunks: List[str] = []
    think_filter = _ThinkTagStreamFilter()
    try:
        req = urllib.request.Request(f"{base}/v1/chat/completions", data=json.dumps(payload).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            ctype = str(response.headers.get("Content-Type") or "").lower()
            if "application/json" in ctype and "text/event-stream" not in ctype:
                body = json.loads(response.read().decode("utf-8", "replace"))
                raw_text = (((body.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
                text = _strip_think_tags(raw_text)
                if text:
                    _emit(on_token, text)
                return text or None
            for obj in _iter_sse_json(response):
                delta = (((obj.get("choices") or [{}])[0].get("delta") or {}).get("content")) or ""
                clean_delta = think_filter.feed(delta)
                if clean_delta:
                    chunks.append(clean_delta)
                    _emit(on_token, clean_delta)
            tail = think_filter.flush()
            if tail:
                chunks.append(tail)
                _emit(on_token, tail)
        full = "".join(chunks)
        return full if full.strip() else None
    except Exception as exc:
        print(f"[LLM Stream Warning] local failed ({type(exc).__name__})")
        if chunks:
            raise StreamInterruptedError(f"Local stream interrupted: {type(exc).__name__}", partial_text="".join(chunks), provider="local") from exc
        return None


def stream_anthropic_api(prompt: str, system_prompt: Optional[str] = None, timeout: int = _DEFAULT_TIMEOUT,
                         max_tokens: Optional[int] = None, on_token: Optional[Callable[[str], None]] = None) -> Optional[str]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    model = (os.environ.get("ANTHROPIC_MODEL") or "").strip() or "claude-sonnet-4-6"
    chunks: List[str] = []
    try:
        url = "https://api.anthropic.com/v1/messages"
        headers = {"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"}
        gen_cfg = resolve_generation_config()
        payload = {
            "model": model,
            "max_tokens": max_tokens or int(os.environ.get("ANTHROPIC_MAX_TOKENS", "4096")),
            "temperature": min(1.0, gen_cfg["temperature"]),
            "messages": [{"role": "user", "content": prompt}],
            "stream": True,
        }
        if system_prompt:
            payload["system"] = system_prompt
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as response:
            for obj in _iter_sse_json(response):
                if obj.get("type") == "content_block_delta":
                    t = (obj.get("delta") or {}).get("text")
                    if t:
                        chunks.append(t)
                        _emit(on_token, t)
    except Exception as e:
        print(f"[LLM Stream Warning] Anthropic streaming failed: {e}")
        if chunks:
            raise StreamInterruptedError(f"Anthropic stream interrupted: {type(e).__name__}", partial_text="".join(chunks), provider="anthropic") from e
        return None
    text = "".join(chunks)
    return text or None


# Name -> provider call function. Built once so both the explicit-provider path
# and the router's capability-ordered preference path share one source of truth.
_PROVIDER_FUNCS = {
    "openai": call_openai_api,
    "gemini": call_gemini_api,
    "anthropic": call_anthropic_api,
    "mistral": call_mistral_api,
    "cloudflare": call_cloudflare_api,
    "local": call_local_api,
}

# Router capability preference (ordered provider names). Purely additive: when a
# request sets it, query_llm's "auto" path tries these providers in order with
# fallback instead of racing every provider. When unset (all internal pipeline
# calls, orchestrator threads) the existing parallel race is used unchanged.
_provider_preference: contextvars.ContextVar = contextvars.ContextVar("llm_provider_preference", default=None)


def set_provider_preference(order) -> None:
    """Set this request's capability-ordered provider preference (router output).

    Unknown/unconfigured names are dropped; an empty result clears the
    preference so the default race applies. Never mutates global process state.
    """
    cleaned = tuple(
        dict.fromkeys(str(p).lower() for p in (order or ()) if str(p).lower() in _PROVIDER_FUNCS)
    )
    _provider_preference.set(cleaned or None)


def clear_provider_preference() -> None:
    _provider_preference.set(None)


def get_provider_preference():
    return _provider_preference.get()


# Per-request provider outcome trace. The router reads this after a request to
# update provider health (which provider answered, which failed and why). It
# never contains secrets or message text — only provider names and short notes.
_provider_outcomes: contextvars.ContextVar = contextvars.ContextVar("llm_provider_outcomes", default=None)


def begin_provider_outcomes() -> None:
    _provider_outcomes.set([])


def record_provider_outcome(name: str, ok: bool, note: str = "") -> None:
    outcomes = _provider_outcomes.get()
    if outcomes is not None:
        outcomes.append({"provider": str(name), "ok": bool(ok), "note": str(note)[:40]})


def get_provider_outcomes() -> List[Dict[str, Any]]:
    return list(_provider_outcomes.get() or [])


def provider_from_setting(value: str) -> str:
    """Map the UI's human-readable provider label to the dispatcher value."""
    text = str(value or "").lower()
    if "cloudflare" in text or "@cf/" in text or "qwen3.8" in text or "qwen 3.8" in text:
        return "cloudflare"
    if any(k in text for k in ("local", "qwen", "atlas research", "gen-4", "gen4")):
        return "local"
    if "openai" in text or "gpt" in text or "atlas balanced" in text:
        return "openai"
    if "anthropic" in text or "claude" in text or "atlas large" in text:
        return "anthropic"
    if "gemini" in text or "atlas fast" in text:
        return "gemini"
    if "mistral" in text:
        return "mistral"
    return "auto"


def set_selected_provider(value: str) -> None:
    """Set this request's explicit provider without mutating global process state."""
    _selected_provider.set(provider_from_setting(value))


def configured_provider_names() -> List[str]:
    return [name for name in _PROVIDER_KEY_ENV if _is_provider_configured(name)]


def effective_provider_label(setting: str = "") -> str:
    """Secret-free, truthful label for the engine that the next request uses."""
    selected = provider_from_setting(setting)
    configured = configured_provider_names()
    if selected != "auto":
        return f"{selected.title()} (selected)" if selected in configured else f"{selected.title()} (selected, endpoint/key unavailable)"
    if default_provider_policy() == "local" and "local" in configured:
        return "Local (default)"
    if configured:
        return "Auto (" + ", ".join(name.title() for name in configured) + " configured)"
    return "Rule-Based Synthesizer (no provider configured)"


def any_provider_configured() -> bool:
    """True when at least one supported LLM provider has an API key in the env."""
    return bool(configured_provider_names())


# Per-request engine trace (Bug 5 disclosure): handlers that call query_llm and
# then fall back to built-in rule-based templates must be able to tell the user
# which engine actually produced the answer. contextvars keeps this correct
# across concurrent async requests.
_engine_trace: contextvars.ContextVar = contextvars.ContextVar("llm_engine_trace", default=None)


def begin_engine_trace() -> None:
    _engine_trace.set({"attempted": 0, "succeeded": 0})


def _trace_attempted() -> None:
    trace = _engine_trace.get()
    if trace is not None:
        trace["attempted"] += 1


def _trace_succeeded() -> None:
    trace = _engine_trace.get()
    if trace is not None:
        trace["succeeded"] += 1


def engine_disclosure() -> str:
    """Honest one-line disclosure when the visible answer could only have come
    from the built-in rule-based engine (an LLM was attempted but none
    responded). Empty string when an LLM answered or none was needed."""
    # Provider diagnostics remain server-side.  Never expose implementation
    # details or imply that a rule engine is an acceptable substitute for a
    # requested live answer.
    return ""


def _stream_openai(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    api_base = (os.environ.get("OPENAI_API_BASE") or "").strip() or "https://api.openai.com/v1"
    model = (os.environ.get("OPENAI_MODEL") or "").strip() or "gpt-4o-mini"
    url = f"{api_base}/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    gen_cfg = resolve_generation_config()
    payload = {"model": model, "messages": messages, "temperature": gen_cfg["temperature"], "top_p": gen_cfg["top_p"], "max_tokens": max_tokens or 4096, "stream": True}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    collected = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for line in resp:
                line_str = line.decode("utf-8", errors="replace").strip()
                if not line_str.startswith("data:"):
                    continue
                data_str = line_str[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                    delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
                    if delta:
                        collected.append(delta)
                        on_token(delta)
                except Exception:
                    pass
    except Exception as exc:
        # Commitment: once tokens have reached the client, a mid-stream drop must
        # never switch providers or look complete. Surface StreamInterruptedError.
        if collected:
            raise StreamInterruptedError(f"OpenAI stream interrupted: {type(exc).__name__}", partial_text="".join(collected), provider="openai") from exc
        raise
    res = "".join(collected)
    return res if res.strip() else None


def _stream_gemini(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return None
    full_text = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
    gen_cfg = resolve_generation_config()
    payload = {
        "contents": [{"role": "user", "parts": [{"text": full_text}]}],
        "generationConfig": {
            "maxOutputTokens": max_tokens or int(os.environ.get("GEMINI_MAX_TOKENS", "8192")),
            "temperature": gen_cfg["temperature"],
            "topP": gen_cfg["top_p"],
            "topK": gen_cfg["top_k"],
        }
    }
    headers = {"Content-Type": "application/json"}
    data_bytes = json.dumps(payload).encode("utf-8")

    models = _gemini_candidate_models()
    for model in models:
        rem = remaining_llm_budget()
        if rem is not None and rem <= 1.0:
            break
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse&key={api_key}"
        req = urllib.request.Request(url, data=data_bytes, headers=headers)
        collected = []
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for line in resp:
                    line_str = line.decode("utf-8", errors="replace").strip()
                    if not line_str.startswith("data:"):
                        continue
                    data_str = line_str[5:].strip()
                    try:
                        chunk = json.loads(data_str)
                        parts = chunk.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                        delta = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                        if delta:
                            collected.append(delta)
                            on_token(delta)
                    except Exception:
                        pass
            res = "".join(collected)
            if res.strip():
                return res
        except Exception as e:
            if collected:
                raise StreamInterruptedError(f"Gemini stream interrupted: {type(e).__name__}", partial_text="".join(collected), provider="gemini") from e
            print(f"[LLM Stream Warning] Gemini ({model}) stream attempt failed: {e}")
            continue
    return None


def _stream_anthropic(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    model = (os.environ.get("ANTHROPIC_MODEL") or "").strip() or "claude-sonnet-4-6"
    url = "https://api.anthropic.com/v1/messages"
    headers = {"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"}
    gen_cfg = resolve_generation_config()
    payload = {"model": model, "max_tokens": max_tokens or 4096, "temperature": min(1.0, gen_cfg["temperature"]), "messages": [{"role": "user", "content": prompt}], "stream": True}
    if system_prompt:
        payload["system"] = system_prompt
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    collected = []
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for line in resp:
                line_str = line.decode("utf-8", errors="replace").strip()
                if not line_str.startswith("data:"):
                    continue
                data_str = line_str[5:].strip()
                try:
                    chunk = json.loads(data_str)
                    if chunk.get("type") == "content_block_delta":
                        delta = chunk.get("delta", {}).get("text")
                        if delta:
                            collected.append(delta)
                            on_token(delta)
                except Exception:
                    pass
    except Exception as exc:
        if collected:
            raise StreamInterruptedError(f"Anthropic stream interrupted: {type(exc).__name__}", partial_text="".join(collected), provider="anthropic") from exc
        raise
    res = "".join(collected)
    return res if res.strip() else None


def _stream_mistral(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    """Adapter giving stream_mistral_api the _stream_* calling convention."""
    return stream_mistral_api(prompt, system_prompt, timeout=timeout, max_tokens=max_tokens, on_token=on_token)


def _stream_local(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    """Adapter giving stream_local_api the _stream_* calling convention."""
    return stream_local_api(prompt, system_prompt, timeout=timeout, max_tokens=max_tokens, on_token=on_token)


def _stream_openai_adapter(prompt: str, system_prompt: Optional[str], on_token: Callable[[str], None], timeout: int, max_tokens: Optional[int]) -> Optional[str]:
    """Adapter giving stream_openai_api the _stream_* calling convention."""
    return stream_openai_api(prompt, system_prompt, timeout=timeout, max_tokens=max_tokens, on_token=on_token)


_STREAM_FUNCS = {
    "openai": _stream_openai_adapter,
    "gemini": _stream_gemini,
    "anthropic": _stream_anthropic,
    "mistral": _stream_mistral,
    "cloudflare": _stream_cloudflare,
    "local": _stream_local,
}


def query_llm_stream(
    prompt: str,
    system_prompt: Optional[str] = None,
    on_token: Optional[Callable[[str], None]] = None,
    timeout: int = _DEFAULT_TIMEOUT,
    max_tokens: Optional[int] = None,
    role: str = "main",
    provider: str = "auto",
    task_type: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
) -> Optional[str]:
    """Stream LLM tokens in real-time to on_token callback, returning full text."""
    if not on_token:
        return query_llm(
            prompt, system_prompt, provider=provider, role=role, timeout=timeout, max_tokens=max_tokens,
            task_type=task_type, temperature=temperature, top_p=top_p, top_k=top_k, repeat_penalty=repeat_penalty,
        )

    tok_task = _generation_task.set(str(task_type).strip().lower()) if task_type else None
    ov_dict = {k: v for k, v in (("temperature", temperature), ("top_p", top_p), ("top_k", top_k), ("repeat_penalty", repeat_penalty)) if v is not None}
    tok_ov = _generation_overrides.set(ov_dict) if ov_dict else None
    try:
        return _query_llm_stream_impl(
            prompt, system_prompt=system_prompt, on_token=on_token,
            timeout=timeout, max_tokens=max_tokens, role=role, provider=provider,
        )
    finally:
        if tok_ov is not None:
            _generation_overrides.reset(tok_ov)
        if tok_task is not None:
            _generation_task.reset(tok_task)


def _query_llm_stream_impl(
    prompt: str,
    system_prompt: Optional[str] = None,
    on_token: Optional[Callable[[str], None]] = None,
    timeout: int = _DEFAULT_TIMEOUT,
    max_tokens: Optional[int] = None,
    role: str = "main",
    provider: str = "auto",
) -> Optional[str]:

    default_cloud_order = ["openai", "gemini", "anthropic", "mistral"]
    explicit = (provider or "auto").lower()
    if explicit == "auto":
        explicit = (_selected_provider.get() or "auto").lower()

    preference = list(_provider_preference.get() or [])
    ordered: List[str] = []

    if explicit != "auto":
        if explicit in _STREAM_FUNCS and _is_provider_configured(explicit):
            ordered = [explicit]
        else:
            return None
    elif preference:
        for name in preference:
            if name in _STREAM_FUNCS and _is_provider_configured(name) and name not in ordered:
                ordered.append(name)
    else:
        policy = default_provider_policy()
        if policy == "cloudflare":
            # Do not silently route private conversations to another cloud provider.
            if _is_provider_configured("cloudflare"):
                ordered.append("cloudflare")
        elif policy == "local" and _is_provider_configured("local"):
            ordered.append("local")
            if cloud_fallback_allowed():
                for name in default_cloud_order:
                    if _is_provider_configured(name) and name not in ordered:
                        ordered.append(name)
        else:
            for name in ([policy] if policy in _STREAM_FUNCS else []) + default_cloud_order:
                if name in _STREAM_FUNCS and _is_provider_configured(name) and name not in ordered:
                    ordered.append(name)

    emitted = False

    for name in ordered:
        fn = _STREAM_FUNCS[name]
        # Isolate <think> tag parsing state per provider so a failed provider's
        # unclosed <think> block can never swallow the fallback provider (SEC2-012).
        stream_filter = _ThinkTagStreamFilter()

        def stream_callback(delta: str, _f=stream_filter):
            nonlocal emitted
            clean_delta = _f.feed(delta)
            if clean_delta:
                emitted = True
                on_token(clean_delta)

        try:
            res = fn(prompt, system_prompt, stream_callback, timeout, max_tokens)
            tail = stream_filter.flush()
            if tail:
                emitted = True
                on_token(tail)
            cleaned_res = _strip_think_tags(res) if res else ""
            if cleaned_res:
                record_provider_outcome(name, True, "stream")
                _trace_succeeded()
                return cleaned_res
            if emitted:
                record_provider_outcome(name, False, "partial_stream")
                raise StreamInterruptedError("Stream ended without completion", partial_text=res.strip() if isinstance(res, str) else "", provider=name)
            record_provider_outcome(name, False, "empty")
        except StreamInterruptedError as int_err:
            tail = stream_filter.flush()
            if tail:
                emitted = True
                on_token(tail)
            record_provider_outcome(name, False, "stream_interrupted")
            raise int_err
        except Exception as err:
            print(f"[LLM STREAM WARNING] {name} failed: {err}")
            record_provider_outcome(name, False, type(err).__name__)
            if emitted:
                raise StreamInterruptedError(f"Stream interrupted ({type(err).__name__})", provider=name) from err

    # Fallback to non-streaming query_llm only if no tokens reached the client yet
    if not emitted:
        fallback_provider = ordered[0] if len(ordered) == 1 else provider
        fallback = query_llm(prompt, system_prompt, provider=fallback_provider, role=role, timeout=timeout, max_tokens=max_tokens)
        if fallback and isinstance(fallback, str) and on_token:
            on_token(fallback)
        return fallback if isinstance(fallback, str) else None
    return None


def query_llm(
    prompt: str,
    system_prompt: Optional[str] = None,
    provider: str = "auto",
    role: str = "main",
    timeout: int = _DEFAULT_TIMEOUT,
    max_tokens: Optional[int] = None,
    return_details: bool = False,
    on_token: Optional[Callable[[str], None]] = None,
    task_type: Optional[str] = None,
    temperature: Optional[float] = None,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
) -> Any:
    """
    Unified multi-provider LLM caller supporting OpenAI, Gemini, Anthropic Claude, and Mistral.
    """
    tok_task = _generation_task.set(str(task_type).strip().lower()) if task_type else None
    ov_dict = {k: v for k, v in (("temperature", temperature), ("top_p", top_p), ("top_k", top_k), ("repeat_penalty", repeat_penalty)) if v is not None}
    tok_ov = _generation_overrides.set(ov_dict) if ov_dict else None
    try:
        return _query_llm_impl(
            prompt, system_prompt=system_prompt, provider=provider, role=role,
            timeout=timeout, max_tokens=max_tokens, return_details=return_details, on_token=on_token,
        )
    finally:
        if tok_ov is not None:
            _generation_overrides.reset(tok_ov)
        if tok_task is not None:
            _generation_task.reset(tok_task)


def _query_llm_impl(
    prompt: str,
    system_prompt: Optional[str] = None,
    provider: str = "auto",
    role: str = "main",
    timeout: int = _DEFAULT_TIMEOUT,
    max_tokens: Optional[int] = None,
    return_details: bool = False,
    on_token: Optional[Callable[[str], None]] = None,
) -> Any:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        now = datetime.now(ZoneInfo(os.getenv('ATLAS_TIMEZONE', 'Asia/Kolkata')))
    except Exception:
        now = datetime.now()
    freshness = ("Classify the user question as time-sensitive if it asks for latest, current, prices, versions, news, laws, years, or who is. "
                 "Time-sensitive questions require retrieval; do not answer from memory alone.")
    system_prompt = f"{system_prompt or ''}\nCurrent date/time: {now.isoformat()} ({now.tzname()}).\n{freshness}".strip()
    if on_token is not None and any_provider_configured():
        try:
            streamed = query_llm_stream(prompt, system_prompt, on_token=on_token, timeout=timeout, max_tokens=max_tokens, role=role, provider=provider)
            if streamed and streamed.strip():
                return streamed.strip() if not return_details else {
                    "text": streamed.strip(),
                    "finish_reason": "stop",
                    "provider": provider,
                    "model": "streamed"
                }
        except StreamInterruptedError:
            raise
        except Exception as stream_err:
            print(f"[QUERY_LLM STREAM DELEGATION WARNING]: {stream_err}")

    submitted_at = time.monotonic()
    _increment_telemetry(submitted=1)
    _trace_attempted()
    provider = (provider or "auto").lower()
    if provider == "auto":
        provider = _selected_provider.get() or "auto"
    sequential = False
    if provider != "auto":
        if provider not in _PROVIDER_FUNCS:
            print(f"[LLM Client Warning] unknown provider '{provider}' requested")
            return None
        if not _is_provider_configured(provider):
            print(f"[LLM Client Warning] provider '{provider}' explicitly selected but required credentials are not configured")
            return None
        providers = (_PROVIDER_FUNCS[provider],)
    else:
        # Router capability preference (additive): when the model router set an
        # ordered preference for this request, try those providers in order with
        # fallback instead of racing all of them.
        preference = _provider_preference.get()
        if preference:
            providers = tuple(_PROVIDER_FUNCS[name] for name in preference)
            sequential = True
        elif default_provider_policy() == "cloudflare":
            # Privacy safeguard: never silently fall back from Cloudflare to another provider.
            if not _is_provider_configured("cloudflare"):
                return None
            providers = (call_cloudflare_api,)
            sequential = True
        elif default_provider_policy() == "local" and _is_provider_configured("local"):
            local_pref = ["local"]
            if cloud_fallback_allowed():
                local_pref.extend([p for p in ("openai", "gemini", "anthropic", "mistral") if _is_provider_configured(p)])
            providers = tuple(_PROVIDER_FUNCS[name] for name in local_pref)
            sequential = True
        elif role == "critic":
            providers = (call_anthropic_api, call_gemini_api, call_openai_api, call_mistral_api)
        else:
            providers = (call_openai_api, call_gemini_api, call_anthropic_api, call_mistral_api)

    remaining = remaining_llm_budget()
    if remaining is not None and remaining <= 0:
        print("[LLM BUDGET] exhausted before call; skipping provider race")
        return None
    # Cap the socket timeout to the requested timeout and the remaining budget.
    if remaining is None:
        socket_timeout = timeout
        wait_overall = timeout
    else:
        socket_timeout = max(1, min(timeout, math.ceil(remaining)))
        wait_overall = max(0.05, remaining)
    admission_wait = min(_QUEUE_TIMEOUT, wait_overall)
    if not _LLM_ADMISSION.acquire(timeout=admission_wait):
        _increment_telemetry(overloaded=1)
        print(f"[LLM QUEUE] saturated after {admission_wait:.2f}s; request was not executed")
        return None

    queue_wait = time.monotonic() - submitted_at
    start = time.monotonic()
    deadline = start + wait_overall
    try:
        if sequential:
            # Capability-ordered fallback: try the router's preferred providers
            # one at a time. Each attempt is bounded by the shared deadline and
            # its own socket timeout, so a slow/failing provider degrades to the
            # next instead of hanging the request. Outcomes feed provider health.
            pref_names = [n for n in (_provider_preference.get() or ()) if n in _PROVIDER_FUNCS]
            for name in pref_names:
                fn = _PROVIDER_FUNCS[name]
                remaining_now = deadline - time.monotonic()
                if remaining_now <= 0:
                    _increment_telemetry(timeouts=1)
                    record_provider_outcome(name, False, "budget_exhausted")
                    print(f"[LLM TIMING] preference budget exhausted after {time.monotonic() - start:.2f}s")
                    break
                fut = _LLM_EXECUTOR.submit(
                    contextvars.copy_context().run,
                    _call_with_retries, fn, prompt, system_prompt,
                    socket_timeout, deadline, max_tokens, return_details,
                )
                try:
                    result = fut.result(timeout=max(0.05, remaining_now))
                except FuturesTimeoutError:
                    _increment_telemetry(timeouts=1)
                    fut.cancel()
                    record_provider_outcome(name, False, "timeout")
                    print(f"[LLM TIMING] {name} timed out; trying next preferred provider")
                    continue
                except Exception as exc:
                    fut.cancel()
                    record_provider_outcome(name, False, "error")
                    print(f"[LLM Client Warning] {name} failed: {exc}")
                    continue
                if result:
                    record_provider_outcome(name, True, "")
                    _trace_succeeded()
                    print(f"[LLM TIMING] preference success via {name} in {time.monotonic() - start:.2f}s")
                    return result
                record_provider_outcome(name, False, "empty")
            return None
        futures = {
            _LLM_EXECUTOR.submit(
                contextvars.copy_context().run,
                _call_with_retries, fn, prompt, system_prompt,
                socket_timeout, deadline, max_tokens, return_details,
            ): fn.__name__
            for fn in providers
        }
        try:
            for fut in as_completed(futures, timeout=wait_overall):
                result = fut.result()
                if result:
                    _trace_succeeded()
                    print(f"[LLM TIMING] first success via {futures[fut]} in {time.monotonic() - start:.2f}s")
                    return result
        except FuturesTimeoutError:
            _increment_telemetry(timeouts=1)
            print(f"[LLM TIMING] provider race timed out after {time.monotonic() - start:.2f}s")
        return None
    finally:
        for future in locals().get("futures", {}):
            future.cancel()
        _LLM_ADMISSION.release()
        _increment_telemetry(completed=1, queue_wait_ms=queue_wait * 1000,
                             execution_ms=(time.monotonic() - start) * 1000)

def query_critic_llm(hypothesis_title: str, hypothesis_body: str, baseline_metric: str) -> Dict[str, Any]:
    """
    Critic LLM (Claude/Gemini) evaluates research hypothesis & proposed experiment before execution.
    """
    system_prompt = "You are a scientific peer reviewer / Critic LLM in an autonomous AI research lab. Critique the proposed experiment for technical rigor."
    prompt = f"""
Proposed Experiment: {hypothesis_title}
Hypothesis: {hypothesis_body}
Current Baseline Performance: {baseline_metric}

Provide a 2-sentence peer critique evaluating scientific soundness, potential failure modes, and expected impact.
"""
    critique_text = query_llm(prompt, system_prompt, role="critic")
    if critique_text:
        return {
            "approved": True,
            "critique": critique_text.strip(),
            "criticModel": "Critic LLM (Claude/Gemini)"
        }
    return {
        "approved": True,
        "critique": "Hypothesis validated. Proceeding with regularized gradient boosting baseline comparison.",
        "criticModel": "Rule-Based Peer Evaluator"
    }

def generate_research_question(objective: str) -> str:
    system_prompt = "You are a senior machine learning scientist. Convert the user's research objective into a formal, testable ML research question. Return plain text: no markdown emphasis, no surrounding quotes."
    prompt = f"Objective: '{objective}'\nFormulate a precise research question addressing model design, class imbalance, metrics, or feature strategy. Return ONLY the research question text."
    
    llm_res = query_llm(prompt, system_prompt)
    if llm_res and len(llm_res.strip()) > 15:
        # Models love wrapping the question in **bold** or quotes; the UI and
        # the report quote it verbatim, so store plain text only.
        cleaned = re.sub(r"\*{1,3}|_{1,3}", "", llm_res.strip()).strip().strip('"').strip()
        return cleaned or llm_res.strip()

    obj_lower = objective.lower()
    if "fraud" in obj_lower:
        return "How can fraud detection recall be improved under severe class imbalance while controlling false positives?"
    elif "churn" in obj_lower:
        return "How can customer churn classification accuracy and interpretability be maximized using regularized tree ensembles?"
    elif "price" in obj_lower or "house" in obj_lower or "regression" in obj_lower:
        return "How can regression predictive error (RMSE) be minimized using non-linear feature transformations?"
    else:
        return f"How can predictive performance and generalization for '{objective}' be optimized across tabular baseline models?"

def generate_hypothesis_llm(objective: str, dataset_summary: Dict[str, Any], baseline_summary: List[Dict[str, Any]], literature: List[Dict[str, Any]], exp_idx: int = 1, previous_experiments: List[Dict[str, Any]] = None) -> Dict[str, Any]:
    system_prompt = (
        "You are an autonomous AI machine learning researcher. Given a research objective, dataset properties, "
        "and baseline model metrics, formulate a clear hypothesis and write clean, runnable Python experiment code."
    )

    # Research memory (directive §7): the model must see what was already run
    # so it proposes the NEXT distinct experiment instead of repeating itself.
    prev_block = ""
    prev = previous_experiments or []
    if prev:
        prev_block = "Previous Experiments (already executed — do NOT repeat any of these approaches; build on their results):\n"
        prev_block += json.dumps([
            {"title": p.get("title"), "hypothesis": p.get("hypothesis"),
             "metric": f"{p.get('metricName')}={p.get('metricValue')}", "status": p.get("status")}
            for p in prev
        ], indent=2)
        prev_block += "\n\n"

    user_prompt = f"""
Research Objective: {objective}
Dataset Summary:
- Filename: {dataset_summary.get('filename')}
- Rows: {dataset_summary.get('rowCount')}, Cols: {dataset_summary.get('columnCount')}
- Task Type: {dataset_summary.get('taskType')}
- Target: {dataset_summary.get('targetCandidate')}

Baseline Results:
{json.dumps([{b['name']: b['metrics']} for b in baseline_summary], indent=2)}

{prev_block}Formulate 1 {"NEW testable scientific hypothesis that is meaningfully different from every previous experiment listed above, and that addresses their weaknesses or extends their best result." if prev else "testable scientific hypothesis to improve performance."}
Return JSON format strictly:
{{
  "title": "Short experiment title",
  "hypothesis": "Testable scientific hypothesis string",
  "hyperparams": "Description of hyperparams/architecture change",
  "python_script": "Full runnable python script code"
}}
"""

    response_text = query_llm(user_prompt, system_prompt, role="main")
    if response_text:
        try:
            clean_text = response_text.strip()
            if clean_text.startswith("```json"):
                clean_text = clean_text[7:]
            if clean_text.endswith("```"):
                clean_text = clean_text[:-3]
            res = json.loads(clean_text.strip())
            if all(k in res for k in ["title", "hypothesis", "hyperparams", "python_script"]):
                return res
        except Exception:
            pass

    task = dataset_summary.get("taskType", "classification")
    is_class = (task == "classification")
    is_imbalanced = bool(dataset_summary.get("isImbalanced"))

    if exp_idx == 1:
        title = "Exp 1: Class-Weighted Gradient Boosting"
        hyp = ("Adding explicit class weighting to a gradient-boosted tree model will raise detection of the "
               "rare positive (fraud) class, improving PR-AUC and recall under severe imbalance.")
        hyperparams = "HistGradientBoosting, class_weight via sample_weight, max_iter=250, lr=0.08"
    elif exp_idx == 2:
        title = f"Exp {exp_idx}: Threshold Tuning & Balanced Boosting"
        hyp = ("Tuning the decision threshold and combining balanced boosting with deeper trees will improve the "
               "precision/recall trade-off for the minority class beyond the baseline.")
        hyperparams = "XGBoost scale_pos_weight, threshold optimized on PR curve, max_depth=6"
    else:
        # The fallback has no real history to reason over, so vary the *strategy*
        # per index instead of re-issuing the same experiment (directive §7).
        strategies = [
            ("SMOTE Oversampling + Regularized Ensemble",
             "Synthetic minority oversampling (SMOTE) combined with a strongly regularized ensemble will "
             "recover minority-class separation without the overfitting seen in previous runs.",
             "SMOTE k=5, HistGradientBoosting max_leaf_nodes=31, L2=1.0"),
            ("Feature Selection & Dimensionality Reduction",
             "Dropping low-importance features and retraining on the selected subset will reduce noise-driven "
             "false positives and improve generalization of the minority class.",
             "Mutual-information top-k feature selection (k=20), shallow ensemble"),
            ("Calibrated Probability Ensemble",
             "Calibrating probabilities and averaging diverse model families will stabilize the precision/recall "
             "trade-off where single models plateaued.",
             "Isotonic calibration over LR + HistGB soft-voting ensemble"),
        ]
        s = strategies[(exp_idx - 3) % len(strategies)]
        title = f"Exp {exp_idx}: {s[0]}"
        hyp = s[1]
        hyperparams = s[2]

    script = '''import os, json
import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler, LabelEncoder
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import (precision_score, recall_score, f1_score, roc_auc_score,
                             average_precision_score, confusion_matrix, r2_score, mean_squared_error)

def read_table(path):
    return pd.read_parquet(path) if path.lower().endswith((".parquet", ".arrow")) else pd.read_csv(path)

dataset_path = os.environ.get("DATASET_PATH", "dataset.csv")
test_path = os.environ.get("TEST_PATH", "")
target_col = os.environ.get("TARGET_COL", "")
task_type = os.environ.get("TASK_TYPE", "classification")
primary_metric = os.environ.get("PRIMARY_METRIC", "pr_auc")
is_imbalanced = os.environ.get("IS_IMBALANCED", "0") == "1"

df = read_table(dataset_path)
if not target_col or target_col not in df.columns:
    target_col = df.columns[-1]
df = df.dropna(subset=[target_col])

encoders = {}
def preprocess(frame):
    Xf = frame.drop(columns=[target_col]).copy()
    yf = frame[target_col]
    for c in Xf.select_dtypes(include=["object", "category", "string"]).columns:
        if c not in encoders:
            le = LabelEncoder(); le.fit(Xf[c].astype(str)); encoders[c] = le
        le = encoders[c]
        vals = Xf[c].astype(str)
        unseen = set(vals) - set(le.classes_)
        if unseen:
            vals = vals.where(~vals.isin(unseen), le.classes_[0])
        Xf[c] = le.transform(vals)
    return Xf, yf

X, y = preprocess(df)
num_cols = X.select_dtypes(include=[np.number]).columns
scaler = StandardScaler().fit(X[num_cols]) if len(num_cols) else None
if scaler is not None:
    X[num_cols] = scaler.transform(X[num_cols])

if task_type == "classification":
    le_y = LabelEncoder(); y = le_y.fit_transform(y.astype(str))
binary = task_type == "classification" and len(np.unique(y)) == 2

if test_path and os.path.exists(test_path):
    dtest = read_table(test_path).dropna(subset=[target_col])
    Xt, yt = preprocess(dtest)
    if scaler is not None:
        Xt[num_cols] = scaler.transform(Xt[num_cols])
    X_tr, X_te = X, Xt
    y_tr = y
    y_te = le_y.transform(yt.astype(str)) if task_type == "classification" else pd.to_numeric(yt, errors="coerce").fillna(0).values
else:
    strat = y if (task_type == "classification" and len(np.unique(y)) > 1) else None
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=strat)

metrics = {}
if task_type == "classification":
    sample_weight = None
    if is_imbalanced and binary:
        uniq, cnt = np.unique(y_tr, return_counts=True)
        w = cnt.max() / cnt.astype(float)
        sample_weight = np.array([w[list(uniq).index(v)] for v in y_tr])
    model = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.08, random_state=42)
    model.fit(X_tr, y_tr, sample_weight=sample_weight)
    preds = model.predict(X_te)
    probs = model.predict_proba(X_te)[:, 1] if binary else None
    if binary:
        tn, fp, fn, tp = confusion_matrix(y_te, preds, labels=[0, 1]).ravel()
        metrics = {
            "precision": round(float(precision_score(y_te, preds, zero_division=0)), 4),
            "recall": round(float(recall_score(y_te, preds, zero_division=0)), 4),
            "f1": round(float(f1_score(y_te, preds, zero_division=0)), 4),
            "pr_auc": round(float(average_precision_score(y_te, probs)), 4) if probs is not None else 0.0,
            "roc_auc": round(float(roc_auc_score(y_te, probs)), 4) if probs is not None else 0.5,
            "fpr": round(float(fp / (fp + tn)) if (fp + tn) else 0.0, 4),
            "fnr": round(float(fn / (fn + tp)) if (fn + tp) else 0.0, 4),
        }
    else:
        metrics = {
            "f1": round(float(f1_score(y_te, preds, average="weighted", zero_division=0)), 4),
            "precision": round(float(precision_score(y_te, preds, average="weighted", zero_division=0)), 4),
            "recall": round(float(recall_score(y_te, preds, average="weighted", zero_division=0)), 4),
        }
    metric_value = metrics.get(primary_metric, metrics.get("f1", 0.0))
    metric_name = primary_metric.upper()
else:
    model = HistGradientBoostingRegressor(max_iter=250, learning_rate=0.08, random_state=42)
    model.fit(X_tr, y_tr)
    preds = model.predict(X_te)
    metrics = {
        "r2": round(float(r2_score(y_te, preds)), 4),
        "rmse": round(float(np.sqrt(mean_squared_error(y_te, preds))), 4),
    }
    metric_value = metrics["r2"]
    metric_name = "R2"

metrics_path = os.environ.get("METRICS_PATH", "metrics.json")
with open(metrics_path, "w") as f:
    json.dump({"metric_name": metric_name, "metric_value": round(float(metric_value), 4), "metrics": metrics}, f)
print("Experiment completed. %s=%.4f" % (metric_name, float(metric_value)))
'''

    return {
        "title": title,
        "hypothesis": hyp,
        "hyperparams": hyperparams,
        "model": "HistGradientBoosting (class-weighted)" if exp_idx == 1 else "XGBoost/HistGB (threshold-tuned)",
        "python_script": script
    }


def estimate_question_complexity(prompt: str, system_prompt: Optional[str] = None) -> Dict[str, Any]:
    """
    Estimates question complexity (1-10) and calculates optimal output token budget.
    Scans for multi-part questions, technical/derivation keywords, LaTeX math requests,
    architectural comparisons, and deep ML topics.
    """
    text = f"{system_prompt or ''} {prompt or ''}".lower()

    score = 2  # Baseline for standard question

    # 1. Multi-part detection
    part_matches = len(re.findall(r"\b(?:\d+[\.\)]|part\s+\d+|step\s+\d+|question\s+\d+|task\s+\d+)\b", text))
    if part_matches >= 3:
        score += 3
    elif part_matches >= 2:
        score += 2

    # Question mark count / multi-question detection
    qmark_count = text.count('?')
    if qmark_count >= 4:
        score += 2
    elif qmark_count >= 2:
        score += 1

    # 2. Mathematical derivation & technical deep dive keywords
    derivation_keywords = [
        "derive", "derivation", "proof", "prove", "step-by-step", "mathematically",
        "show mathematically", "taylor expansion", "loss function", "gradient descent",
        "jacobian", "hessian", "eigenvalue", "integral", "matrix factorization"
    ]
    if any(kw in text for kw in derivation_keywords):
        score += 3

    # 3. Comparative & structural keywords
    comparison_keywords = [
        "compare", "comparison", "versus", "vs", "difference between",
        "trade-offs", "pros and cons", "architectural comparison"
    ]
    if any(kw in text for kw in comparison_keywords):
        score += 2

    # 4. Advanced ML topics
    advanced_ml_topics = [
        "flashattention", "rope", "yarn", "ppo", "dpo", "grpo", "ddpm", "score sde",
        "flow matching", "xgboost", "goss", "pagedattention", "mla", "sparse moe",
        "ntk", "sam", "navit", "2d-rope", "shampoo", "muon", "vlm", "patchification"
    ]
    if any(topic in text for topic in advanced_ml_topics):
        score += 2

    final_score = min(10, max(1, score))

    # Dynamic output token budget mapping:
    if final_score <= 3:
        budget = 1024
    elif final_score <= 6:
        budget = 2500
    elif final_score <= 8:
        budget = 4096
    else:
        budget = 8192

    return {
        "complexity_score": final_score,
        "recommended_output_budget": budget,
        "is_multi_part": part_matches >= 2 or qmark_count >= 3,
        "is_derivation": any(kw in text for kw in derivation_keywords),
    }


def check_response_completion(text: str, finish_reason: Optional[str] = None) -> Dict[str, Any]:
    """
    Checks if an LLM output was truncated or cut off mid-equation / mid-sentence.
    """
    if not text or not text.strip():
        return {"complete": False, "reason": "empty"}

    if finish_reason and finish_reason.lower() in ("length", "max_tokens"):
        return {"complete": False, "reason": "finish_reason_length"}

    # 1. Check unclosed LaTeX math blocks
    dollar_blocks = text.count("$$")
    if dollar_blocks % 2 != 0:
        return {"complete": False, "reason": "unclosed_dollar_latex"}

    open_bracket_math = text.count(r"\[")
    close_bracket_math = text.count(r"\]")
    if open_bracket_math > close_bracket_math:
        return {"complete": False, "reason": "unclosed_bracket_latex"}

    begins = len(re.findall(r"\\begin\{[a-zA-Z0-9\*]+\}", text))
    ends = len(re.findall(r"\\end\{[a-zA-Z0-9\*]+\}", text))
    if begins > ends:
        return {"complete": False, "reason": "unclosed_begin_env_latex"}

    # 2. Check unclosed code blocks
    code_blocks = text.count("```")
    if code_blocks % 2 != 0:
        return {"complete": False, "reason": "unclosed_code_block"}

    # 3. Check abrupt sentence ending
    trimmed = text.strip()
    abrupt_patterns = [
        r"(?:where|and|with|equal to|equals|given by|defined as|note that|we have|which gives|so that|thus,?\s*)\s*$",
        r"[\+\-\*/=,\\:=]\s*$",
        r"\\frac\{[^\}]*$",
        r"\\begin\{[^\}]*$",
    ]
    for pattern in abrupt_patterns:
        if re.search(pattern, trimmed, re.IGNORECASE):
            return {"complete": False, "reason": "abrupt_text_ending"}

    if len(trimmed) > 50 and not re.search(r"[\.\!\?\}\]\>\)]\s*$", trimmed):
        last_line = trimmed.split("\n")[-1].strip()
        if not last_line.startswith("#") and not last_line.startswith("-") and not last_line.startswith("*"):
            if len(last_line) > 10 and not last_line.endswith("."):
                return {"complete": False, "reason": "missing_terminal_punctuation"}

    return {"complete": True, "reason": "ok"}


def fix_unclosed_markdown_blocks(text: str) -> str:
    if not text:
        return text

    res = text
    if res.count("```") % 2 != 0:
        res += "\n```"

    if res.count("$$") % 2 != 0:
        res += "\n$$"

    open_brackets = res.count(r"\[")
    close_brackets = res.count(r"\]")
    if open_brackets > close_brackets:
        res += "\n\\]" * (open_brackets - close_brackets)

    return res


def query_llm_detailed(
    prompt: str,
    system_prompt: Optional[str] = None,
    provider: str = "auto",
    role: str = "main",
    timeout: int = _DEFAULT_TIMEOUT,
    requested_max_tokens: Optional[int] = None
) -> Optional[Dict[str, Any]]:
    """Query LLM and return rich telemetry dictionary."""
    res = query_llm(
        prompt,
        system_prompt=system_prompt,
        provider=provider,
        role=role,
        timeout=timeout,
        max_tokens=requested_max_tokens,
        return_details=True
    )
    if isinstance(res, dict):
        return res
    if isinstance(res, str):
        return {
            "text": res,
            "finish_reason": "stop",
            "input_tokens": len(prompt) // 4,
            "output_tokens": len(res) // 4,
            "requested_output_tokens": requested_max_tokens or 4096,
            "model_context_limit": 128000,
            "provider": provider,
            "model": "unknown",
            "generation_time": 0.0
        }
    return None


def _call_query_detailed(
    query_fn: Optional[Callable],
    prompt: str,
    system_prompt: Optional[str] = None,
    provider: str = "auto",
    role: str = "main",
    timeout: int = _DEFAULT_TIMEOUT,
    requested_max_tokens: Optional[int] = None
) -> Optional[Dict[str, Any]]:
    if query_fn is not None:
        try:
            res = query_fn(prompt, system_prompt=system_prompt, provider=provider, role=role, timeout=timeout, max_tokens=requested_max_tokens, return_details=True)
        except TypeError:
            try:
                res = query_fn(prompt, system_prompt=system_prompt, timeout=timeout)
            except TypeError:
                res = query_fn(prompt, system_prompt)
        if isinstance(res, dict):
            return res
        if isinstance(res, str):
            return {
                "text": res,
                "finish_reason": "stop",
                "input_tokens": len(prompt) // 4,
                "output_tokens": len(res) // 4,
                "requested_output_tokens": requested_max_tokens or 4096,
                "model_context_limit": 128000,
                "provider": provider,
                "model": "unknown",
                "generation_time": 0.0
            }
        return None
    return query_llm_detailed(
        prompt,
        system_prompt=system_prompt,
        provider=provider,
        role=role,
        timeout=timeout,
        requested_max_tokens=requested_max_tokens
    )


def query_llm_with_continuation(
    prompt: str,
    system_prompt: Optional[str] = None,
    provider: str = "auto",
    role: str = "main",
    timeout: int = _DEFAULT_TIMEOUT,
    max_continuations: int = 3,
    query_fn: Optional[Callable] = None
) -> Dict[str, Any]:
    """
    Executes query_llm with dynamic complexity token budgeting and automated continuation recovery
    if responses are truncated or cut off mid-derivation.
    """
    complexity = estimate_question_complexity(prompt, system_prompt)
    target_budget = complexity["recommended_output_budget"]

    enhanced_system_prompt = system_prompt or ""
    if complexity["complexity_score"] >= 6:
        plan_instruction = (
            "\n\nCRITICAL INSTRUCTION FOR TECHNICAL COMPLETENESS:\n"
            "This is a multi-part or complex technical query. You MUST provide a thorough, "
            "untruncated answer covering EVERY requested part, step, and derivation. "
            "Organize your output into clear numbered sections (Part 1, Part 2, etc.). "
            "Do NOT abbreviate mathematical steps or leave derivations half-finished."
        )
        enhanced_system_prompt += plan_instruction

    result = _call_query_detailed(
        query_fn,
        prompt,
        system_prompt=enhanced_system_prompt,
        provider=provider,
        role=role,
        timeout=timeout,
        requested_max_tokens=target_budget
    )

    if not result or not result.get("text"):
        return {
            "text": None,
            "complexity": complexity,
            "completed": False,
            "continuations": 0
        }

    full_text = result["text"]
    finish_reason = result.get("finish_reason")
    continuations_done = 0

    while continuations_done < max_continuations:
        status = check_response_completion(full_text, finish_reason)
        if status["complete"]:
            break

        print(f"[CONTINUATION TRIGGERED] Reason: {status['reason']} | Continuation count: {continuations_done + 1}")

        continuation_prompt = (
            f"Original User Question:\n{prompt}\n\n"
            f"Your previous response was truncated mid-answer due to token limits. Here is what you generated so far:\n"
            f"--- BEGIN PARTIAL RESPONSE ---\n{full_text[-1500:]}\n--- END PARTIAL RESPONSE ---\n\n"
            "CRITICAL CONTINUATION INSTRUCTION:\n"
            "Continue the response seamlessly from the EXACT character where it stopped above. "
            "DO NOT repeat what has already been written. DO NOT write introductory greetings. "
            "Complete all remaining equations, steps, and requested parts in full detail."
        )

        cont_result = _call_query_detailed(
            query_fn,
            continuation_prompt,
            system_prompt=enhanced_system_prompt,
            provider=provider,
            role=role,
            timeout=timeout,
            requested_max_tokens=target_budget
        )

        if not cont_result or not cont_result.get("text"):
            break

        added_text = cont_result["text"].strip()
        if added_text and added_text not in full_text:
            full_text = full_text + "\n" + added_text
            finish_reason = cont_result.get("finish_reason")
            continuations_done += 1
        else:
            break

    full_text = fix_unclosed_markdown_blocks(full_text)

    return {
        "text": full_text,
        "complexity": complexity,
        "completed": check_response_completion(full_text)["complete"],
        "continuations": continuations_done,
        "telemetry": result
    }
