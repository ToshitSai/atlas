"""Canonical Atlas Qwen model manifest loader, adapter validator, and context guard."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST_PATH = ROOT / "models" / "atlas-qwen" / "manifest.json"


class ModelIdentityError(RuntimeError):
    """Raised when model or adapter configuration is missing, invalid, or incompatible."""


class ContextLengthExceededError(ValueError):
    """Raised when a prompt cannot fit within the inference server's supported context window."""


def _normalize_model_id(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    # Normalize Hugging Face local cache snapshot paths like .../models--Qwen--Qwen3-1.7B/snapshots/<sha>
    match = re.search(r"models--([^/\\]+)--([^/\\]+)", text)
    if match:
        return f"{match.group(1)}/{match.group(2)}"
    return text


def load_model_manifest(manifest_path: Optional[Path] = None) -> Dict[str, Any]:
    path = Path(manifest_path) if manifest_path else DEFAULT_MANIFEST_PATH
    if not path.is_file():
        raise ModelIdentityError(f"Canonical model manifest not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ModelIdentityError(f"Failed to parse model manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or not data.get("base_model_id"):
        raise ModelIdentityError(f"Model manifest {path} is missing required 'base_model_id'.")
    return data


def resolve_runtime_model_identity(manifest_path: Optional[Path] = None) -> Dict[str, Any]:
    """Resolve canonical model identity with explicit, validated environment overrides."""
    manifest = load_model_manifest(manifest_path)
    overrides: Dict[str, str] = {}

    base_model = str(manifest["base_model_id"]).strip()
    env_base = (os.environ.get("ATLAS_BASE_MODEL") or os.environ.get("LOCAL_QWEN_MODEL") or "").strip()
    if env_base:
        base_model = env_base
        overrides["base_model_id"] = env_base

    api_alias = str(manifest.get("api_model_alias") or "qwen3-1.7b-gen4").strip()
    env_alias = (os.environ.get("LOCAL_LLM_MODEL") or "").strip()
    if env_alias:
        api_alias = env_alias
        overrides["api_model_alias"] = env_alias

    adapter_path_raw = manifest.get("adapter_path")
    adapter_id = manifest.get("adapter_id")
    env_adapter = (os.environ.get("ATLAS_ADAPTER_PATH") or os.environ.get("LOCAL_QWEN_ADAPTER") or "").strip()
    if env_adapter:
        adapter_path_raw = env_adapter
        adapter_id = Path(env_adapter).name or adapter_id
        overrides["adapter_path"] = env_adapter

    max_input = int(manifest.get("max_input_tokens") or 2048)
    env_ctx = (os.environ.get("ATLAS_MAX_INPUT_TOKENS") or "").strip()
    if env_ctx:
        try:
            parsed_ctx = int(env_ctx)
        except ValueError as exc:
            raise ModelIdentityError(f"Invalid ATLAS_MAX_INPUT_TOKENS={env_ctx!r}") from exc
        if parsed_ctx < 512 or parsed_ctx > 32768:
            raise ModelIdentityError(f"ATLAS_MAX_INPUT_TOKENS out of safe range (512..32768): {parsed_ctx}")
        max_input = parsed_ctx
        overrides["max_input_tokens"] = str(parsed_ctx)

    max_output = int(manifest.get("max_output_tokens") or 512)
    env_out = (os.environ.get("ATLAS_MAX_OUTPUT_TOKENS") or "").strip()
    if env_out:
        try:
            parsed_out = int(env_out)
        except ValueError as exc:
            raise ModelIdentityError(f"Invalid ATLAS_MAX_OUTPUT_TOKENS={env_out!r}") from exc
        if parsed_out < 64 or parsed_out >= max_input:
            raise ModelIdentityError(f"ATLAS_MAX_OUTPUT_TOKENS must be in [64, {max_input - 1}], got {parsed_out}")
        max_output = parsed_out
        overrides["max_output_tokens"] = str(parsed_out)

    return {
        "config_version": str(manifest.get("config_version") or "1.0.0"),
        "provider_family": str(manifest.get("provider_family") or "qwen"),
        "base_model_id": base_model,
        "api_model_alias": api_alias,
        "tokenizer_source": str(manifest.get("tokenizer_source") or base_model),
        "adapter_id": adapter_id,
        "adapter_path": str(adapter_path_raw) if adapter_path_raw else None,
        "quantization": dict(manifest.get("quantization") or {}),
        "max_input_tokens": max_input,
        "max_output_tokens": max_output,
        "status": str(manifest.get("status") or "candidate"),
        "env_overrides": overrides,
    }


def validate_adapter_compatibility(adapter_dir: Path, expected_base_model: str) -> Dict[str, Any]:
    """Validate that an adapter directory exists, has adapter_config.json, and matches expected_base_model."""
    cfg_path = adapter_dir / "adapter_config.json"
    if not adapter_dir.exists():
        raise ModelIdentityError(f"Configured adapter directory does not exist: {adapter_dir}")
    if not cfg_path.is_file():
        raise ModelIdentityError(f"Configured adapter is missing adapter_config.json: {adapter_dir}")
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ModelIdentityError(f"Invalid adapter_config.json in {adapter_dir}: {exc}") from exc

    adapter_base_raw = str(cfg.get("base_model_name_or_path") or "").strip()
    if not adapter_base_raw:
        raise ModelIdentityError(f"adapter_config.json in {adapter_dir} is missing 'base_model_name_or_path'.")

    norm_adapter_base = _normalize_model_id(adapter_base_raw).lower()
    norm_expected = _normalize_model_id(expected_base_model).lower()
    if norm_adapter_base != norm_expected:
        raise ModelIdentityError(
            f"Incompatible adapter base model: adapter {adapter_dir} targets '{adapter_base_raw}' "
            f"(normalized '{norm_adapter_base}'), but configured base model is '{expected_base_model}'."
        )
    return cfg


def prepare_prompt_for_context_limit(
    messages: List[Dict[str, Any]],
    render_fn,
    count_tokens_fn,
    max_input_tokens: int,
    reserved_output_tokens: int = 512,
) -> Tuple[str, int, int]:
    """Fit conversation messages into max_input_tokens while reserving output space.

    Preserves the system message(s) and the latest user message, dropping oldest
    intermediate history turns first. Raises ContextLengthExceededError if the
    system prompt + latest user message alone exceed the available input budget.
    """
    if not messages:
        raise ContextLengthExceededError("Messages list cannot be empty.")

    effective_budget = max(256, int(max_input_tokens) - max(0, int(reserved_output_tokens)))

    prompt = render_fn(messages)
    tokens = int(count_tokens_fn(prompt))
    if tokens <= effective_budget:
        return prompt, tokens, 0

    system_msgs = [m for m in messages if str(m.get("role") or "").lower() == "system"]
    non_system = [m for m in messages if str(m.get("role") or "").lower() != "system"]
    if not non_system:
        raise ContextLengthExceededError(
            f"Prompt ({tokens} tokens) exceeds supported input budget ({effective_budget} tokens; "
            f"max_input_tokens={max_input_tokens}, reserved_output_tokens={reserved_output_tokens})."
        )

    latest = non_system[-1:]
    middle = non_system[:-1]
    dropped = 0
    while middle:
        middle.pop(0)
        dropped += 1
        candidate = system_msgs + middle + latest
        prompt = render_fn(candidate)
        tokens = int(count_tokens_fn(prompt))
        if tokens <= effective_budget:
            return prompt, tokens, dropped

    # Even with all intermediate turns removed, check system + latest
    minimal = system_msgs + latest
    prompt = render_fn(minimal)
    tokens = int(count_tokens_fn(prompt))
    if tokens > effective_budget:
        raise ContextLengthExceededError(
            f"Current message and system prompt ({tokens} tokens) exceed the supported input budget "
            f"({effective_budget} tokens after reserving {reserved_output_tokens} output tokens; "
            f"max_input_tokens={max_input_tokens}). Please shorten your message or attachment."
        )
    return prompt, tokens, dropped
