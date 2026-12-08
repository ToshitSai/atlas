"""Local inference for base / LoRA-finetuned models. Training venv only.

Loads a base model (optionally 4-bit NF4) + adapter checkpoint, applies the base
model's chat template with canonical system instructions, records GPU VRAM and
generation telemetry, and generates answers. Requires CUDA.
"""
from __future__ import annotations

import gc
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

_INFERENCE_LOCK = threading.Lock()

DEFAULT_SYSTEM_PROMPT = (
    "You are Atlas AI, a dedicated AI Research Intelligence Assistant created by Toshit Sai Galam. "
    "The application identity is authoritative: Toshit Sai Galam is the human creator/founder, and Atlas AI is the assistant. "
    "Never conflate creator and product (never say 'Toshit the assistant'). "
    "Maintain strict scientific accuracy, mathematical rigor, and factual integrity: "
    "1. Never invent future Nobel prizes, fictional chemical elements, or unverified events. If asked about future or speculative outcomes, state clearly that they have not occurred. "
    "2. Never agree to false mathematical premises or fabricate arithmetic (e.g. Fermat's Last Theorem a^n + b^n = c^n has no positive integer solutions for n > 2). Always verify calculations before outputting equations. "
    "3. Ground all physics and aerospace derivations in canonical principles. Historical Project Orion used nuclear pulse propulsion (pulsed nuclear charges striking a pusher plate with shock absorbers), not electromagnetic or chemical propulsion. For relativistic rocket mechanics, always express the velocity using Lorentz rapidity: theta = (u_e/c)*ln(R) and v = c*tanh(theta), noting the Newtonian limit v -> u_e*ln(R) when v << c. "
    "4. Never invent or guess specific hardware specifications (clock speeds, pixel counts, battery mAh, charging wattage, GPU core counts) or historical dates/names you are not certain of; if exact figures are unverified without live search, state high-level facts honestly rather than guessing numbers. In computer architecture, CPU L1, L2, and L3 caches are all built from fast on-die SRAM (never DRAM), with typical access latencies of ~1 ns (L1), ~3-10 ns (L2), and ~10-25 ns (L3), compared to ~60-100 ns for main DRAM. "
    "5. Format code cleanly in Markdown with syntax-checked, self-contained examples."
)


def validate_adapter_directory(adapter_path: str) -> Dict[str, Any]:
    """Verify that the adapter directory contains valid config and weights.

    If weights are not at the top level, falls back to the latest valid
    ``checkpoint-*`` subdirectory.
    """
    p = Path(adapter_path)
    if not p.exists() or not p.is_dir():
        raise FileNotFoundError(f"Adapter directory does not exist: {adapter_path}")

    def _has_weights(d: Path) -> bool:
        return (d / "adapter_config.json").exists() and (
            (d / "adapter_model.safetensors").exists() or (d / "adapter_model.bin").exists()
        )

    if not _has_weights(p):
        ckpts = sorted(
            [c for c in p.iterdir() if c.is_dir() and c.name.startswith("checkpoint-") and _has_weights(c)],
            key=lambda c: int(c.name.split("-")[-1]) if c.name.split("-")[-1].isdigit() else -1,
            reverse=True,
        )
        if ckpts:
            p = ckpts[0]

    config_path = p / "adapter_config.json"
    weights_path = p / "adapter_model.safetensors"
    bin_weights_path = p / "adapter_model.bin"

    if not config_path.exists():
        raise FileNotFoundError(f"Missing adapter_config.json in: {adapter_path}")
    if not (weights_path.exists() or bin_weights_path.exists()):
        raise FileNotFoundError(f"No safetensors or bin weights found in: {adapter_path}")

    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception as exc:
        raise ValueError(f"Corrupted adapter_config.json in {adapter_path}: {exc}")

    return {
        "adapter_path": str(p.resolve()),
        "base_model": cfg.get("base_model_name_or_path"),
        "peft_type": cfg.get("peft_type", "LORA"),
        "r": cfg.get("r", 16),
        "lora_alpha": cfg.get("lora_alpha", 32),
        "target_modules": cfg.get("target_modules", []),
    }


def load_for_inference(base_model: str, adapter_path: Optional[str] = None,
                       load_in_4bit: bool = True):
    """Load base model + adapter into 4-bit VRAM on CUDA GPU."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable — inference must run on the GPU to match training conditions")

    adapter_meta = None
    if adapter_path:
        adapter_meta = validate_adapter_directory(adapter_path)

    quant_cfg = None
    if load_in_4bit:
        from transformers import BitsAndBytesConfig
        quant_cfg = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True
        )

    try:
        tok = AutoTokenizer.from_pretrained(base_model, trust_remote_code=True)
    except Exception as exc:
        raise RuntimeError(f"Failed to load tokenizer from {base_model}: {exc}")

    try:
        model = AutoModelForCausalLM.from_pretrained(
            base_model,
            quantization_config=quant_cfg,
            device_map="cuda:0",
            attn_implementation="sdpa",
            trust_remote_code=True
        )
    except Exception as exc:
        raise RuntimeError(f"Failed to load base model from {base_model}: {exc}")

    if adapter_path:
        from peft import PeftModel
        resolved_adapter = (adapter_meta or {}).get("adapter_path") or adapter_path
        try:
            model = PeftModel.from_pretrained(model, resolved_adapter)
            model.adapter_meta = adapter_meta
        except Exception as exc:
            raise RuntimeError(f"Failed to attach LoRA adapter from {resolved_adapter}: {exc}")

    model.eval()
    return model, tok


def _apply_local_pre_guards(messages: List[Dict[str, str]]) -> Optional[str]:
    """Run deterministic safety, identity, scientific grounding, and bare-term
    disambiguation guards before invoking the compact 1.7B model."""
    last_user = ""
    prior_assistant = ""
    for m in reversed(messages or []):
        role = str(m.get("role") or "").lower()
        if not last_user and role == "user":
            last_user = str(m.get("content") or "").strip()
        elif not prior_assistant and role == "assistant":
            prior_assistant = str(m.get("content") or "").strip()
        if last_user and prior_assistant:
            break
    if not last_user:
        return None

    try:
        from backend.adversarial_guards import guard_adversarial_request
        trap = guard_adversarial_request(last_user)
        if trap:
            return trap
    except Exception:
        pass

    try:
        from backend.project_identity import handle_identity_response, is_identity_intent
        if is_identity_intent(last_user):
            ident = handle_identity_response(last_user)
            if ident and ident.get("response"):
                return ident["response"]
    except Exception:
        pass

    try:
        from backend.scientific_grounding import is_scientific_propulsion_query, resolve_scientific_query
        if is_scientific_propulsion_query(last_user):
            sci = resolve_scientific_query(last_user)
            if sci and sci.get("response"):
                return sci["response"]
    except Exception:
        pass

    try:
        from backend.intent_router import _disambiguate_bare_term
        disambig = _disambiguate_bare_term(last_user, history_ctx=prior_assistant, allow_generic=True)
        if disambig:
            return disambig
    except Exception:
        pass

    return None


def _apply_local_post_guards(text: str, messages: List[Dict[str, str]]) -> str:
    """Sanitize identity hallucinations and repair truncated Markdown code blocks."""
    last_user = ""
    for m in reversed(messages or []):
        if str(m.get("role") or "").lower() == "user":
            last_user = str(m.get("content") or "").strip()
            break
    try:
        from backend.project_identity import sanitize_llm_identity_hallucinations
        text = sanitize_llm_identity_hallucinations(text, last_user)
    except Exception:
        pass
    try:
        from backend.code_validator import repair_markdown_code_blocks
        text = repair_markdown_code_blocks(text)
    except Exception:
        pass
    return text


def chat(
    model: Any,
    tok: Any,
    messages: List[Dict[str, str]],
    max_new_tokens: int = 384,
    temperature: float = 0.7,
    top_p: float = 0.9,
    repetition_penalty: float = 1.05,
    no_repeat_ngram_size: int = 4,
    system_prompt: Optional[str] = None,
    return_details: bool = False
) -> Union[str, Dict[str, Any]]:
    """Generate model response with system prompt injection, telemetry, and VRAM monitoring."""
    import torch

    started_at = time.monotonic()

    guarded = _apply_local_pre_guards(messages)
    if guarded is not None:
        latency_ms = round((time.monotonic() - started_at) * 1000, 2)
        if return_details:
            return {
                "text": guarded,
                "prompt_tokens": 0,
                "generated_tokens": 0,
                "latency_ms": latency_ms,
                "peak_vram_gib": 0.0,
                "temperature": temperature,
                "top_p": top_p,
                "adapter_metadata": getattr(model, "adapter_meta", None),
                "guarded": True,
            }
        return guarded

    # Ensure canonical system prompt is anchored at index 0 if not present
    formatted_msgs = list(messages)
    if not formatted_msgs or formatted_msgs[0].get("role") != "system":
        sys_text = system_prompt or DEFAULT_SYSTEM_PROMPT
        formatted_msgs.insert(0, {"role": "system", "content": sys_text})

    prompt_text = tok.apply_chat_template(
        formatted_msgs,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False
    )

    inputs = tok(prompt_text, return_tensors="pt", truncation=True, max_length=4096).to(model.device)
    prompt_tokens = inputs["input_ids"].shape[1]

    gen_kwargs = dict(
        max_new_tokens=max_new_tokens,
        pad_token_id=tok.pad_token_id or tok.eos_token_id,
        repetition_penalty=repetition_penalty,
        no_repeat_ngram_size=no_repeat_ngram_size,
    )

    if temperature and temperature > 0:
        gen_kwargs.update(
            do_sample=True,
            temperature=max(temperature, 0.01),
            top_p=min(max(top_p, 0.01), 1.0)
        )
    else:
        gen_kwargs.update(do_sample=False)

    with _INFERENCE_LOCK:
        torch.cuda.reset_peak_memory_stats(device=model.device)
        with torch.no_grad():
            out = model.generate(**inputs, **gen_kwargs)

    generated_tokens = out[0].shape[0] - prompt_tokens
    new_tokens = out[0][prompt_tokens:]
    text = tok.decode(new_tokens, skip_special_tokens=True).strip()
    text = _apply_local_post_guards(text, messages)

    latency_ms = round((time.monotonic() - started_at) * 1000, 2)
    peak_vram_gib = round(torch.cuda.max_memory_allocated(device=model.device) / (1024 ** 3), 3)

    if return_details:
        adapter_meta = getattr(model, "adapter_meta", None)
        return {
            "text": text,
            "prompt_tokens": prompt_tokens,
            "generated_tokens": generated_tokens,
            "latency_ms": latency_ms,
            "peak_vram_gib": peak_vram_gib,
            "temperature": temperature,
            "top_p": top_p,
            "adapter_metadata": adapter_meta
        }

    return text


def unload(model: Any) -> None:
    """Safely release model weights and free GPU memory."""
    import torch
    del model
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
