"""Direct REST client for Google AI Studio (Gemini Interactions API) using httpx."""

from __future__ import annotations

import time
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
PRESET_MODELS = [
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-4-argon",
    "gemini-3.5-flash-lite",
]


def _format_http_error(status_code: int, body_text: str) -> str:
    detail = body_text.strip()
    if len(detail) > 400:
        detail = detail[:400] + "..."
    if status_code in (401, 403):
        return f"AI Studio API Key 无效或无权限（HTTP {status_code}）。请检查设置中的 Key。详情: {detail}"
    if status_code == 429:
        return f"Google AI Studio 触发限流或配额不足（HTTP 429）。可稍后重试、切换轻量模型或检查计费。详情: {detail}"
    if status_code == 404:
        return f"请求的模型或接口不存在（HTTP 404）。请确认模型名称或 Base URL 是否正确。详情: {detail}"
    return f"Google AI Studio 请求失败（HTTP {status_code}）: {detail}"


def test_api_key(api_key: str, base_url: str = DEFAULT_BASE_URL, timeout: float = 15.0) -> dict[str, Any]:
    """Validate an AI Studio API key via GET /v1beta/models."""
    cleaned_key = (api_key or "").strip()
    if not cleaned_key:
        return {"ok": False, "latency_ms": 0, "models": [], "error": "尚未配置 Google AI Studio API Key。"}

    url = f"{base_url.rstrip('/')}/v1beta/models"
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(
                url,
                params={"pageSize": 25},
                headers={"x-goog-api-key": cleaned_key},
            )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "models": [],
                "error": _format_http_error(resp.status_code, resp.text),
            }
        payload = resp.json()
        raw_models = payload.get("models") or []
        names = []
        for item in raw_models:
            name = str(item.get("name") or "")
            if name.startswith("models/"):
                name = name[len("models/") :]
            if name:
                names.append(name)
        return {
            "ok": True,
            "latency_ms": latency_ms,
            "models": names[:20],
            "error": "",
        }
    except httpx.TimeoutException:
        return {"ok": False, "latency_ms": 0, "models": [], "error": "连接 Google AI Studio 超时，请检查网络或代理设置。"}
    except Exception as exc:
        return {"ok": False, "latency_ms": 0, "models": [], "error": f"网络请求异常: {exc}"}


def _parse_interaction_response(data: dict[str, Any]) -> dict[str, Any]:
    steps = data.get("steps") or []
    executed_call_ids = {
        str(s.get("call_id"))
        for s in steps
        if isinstance(s, dict) and s.get("type") == "function_result" and s.get("call_id")
    }

    text_chunks: list[str] = []
    function_calls: list[dict[str, Any]] = []

    for step in steps:
        if not isinstance(step, dict):
            continue
        stype = step.get("type")
        if stype == "model_output":
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                    text_chunks.append(str(part["text"]))
        elif stype == "function_call":
            call_id = str(step.get("id") or "")
            if call_id and call_id in executed_call_ids:
                continue
            function_calls.append(
                {
                    "id": call_id,
                    "name": str(step.get("name") or ""),
                    "arguments": step.get("arguments") or {},
                }
            )

    usage_raw = data.get("usage") or {}
    input_tokens = int(usage_raw.get("total_input_tokens") or usage_raw.get("input_tokens") or 0)
    output_tokens = int(usage_raw.get("total_output_tokens") or usage_raw.get("output_tokens") or 0)
    total_tokens = int(usage_raw.get("total_tokens") or (input_tokens + output_tokens))

    errors = data.get("errors") or []
    raw_error = ""
    if errors and isinstance(errors, list):
        first = errors[0]
        if isinstance(first, dict):
            raw_error = str(first.get("message") or first.get("code") or first)
        else:
            raw_error = str(first)

    return {
        "id": str(data.get("id") or ""),
        "status": str(data.get("status") or ""),
        "text": "\n".join(text_chunks).strip(),
        "function_calls": function_calls,
        "steps": steps,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
        },
        "raw_error": raw_error,
    }


def create_interaction(
    api_key: str,
    model: str,
    input_payload: Any,
    *,
    previous_interaction_id: str | None = None,
    system_instruction: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    generation_config: dict[str, Any] | None = None,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Call POST /v1/interactions on Google AI Studio and return normalized interaction state."""
    cleaned_key = (api_key or "").strip()
    if not cleaned_key:
        raise RuntimeError("尚未配置 Google AI Studio API Key。")

    body: dict[str, Any] = {
        "model": model,
        "input": input_payload,
        "store": True,
    }
    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id
    if system_instruction:
        body["system_instruction"] = system_instruction
    if tools:
        body["tools"] = tools
    if generation_config:
        body["generation_config"] = generation_config

    url = f"{base_url.rstrip('/')}/v1/interactions"
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                url,
                json=body,
                headers={
                    "x-goog-api-key": cleaned_key,
                    "Content-Type": "application/json",
                },
            )
    except httpx.TimeoutException as exc:
        raise RuntimeError("请求 Google AI Studio 超时（120s），请重试或切换更轻量的模型。") from exc
    except Exception as exc:
        raise RuntimeError(f"连接 Google AI Studio 失败: {exc}") from exc

    if resp.status_code >= 400:
        raise RuntimeError(_format_http_error(resp.status_code, resp.text))

    data = resp.json()
    parsed = _parse_interaction_response(data)
    if parsed["status"] == "failed" and parsed["raw_error"]:
        raise RuntimeError(f"AI Studio 模型执行失败: {parsed['raw_error']}")
    return parsed
