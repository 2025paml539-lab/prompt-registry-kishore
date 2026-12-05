"""Chat clients for the three models. Standard library only.

  OpenAICompat  : any OpenAI-compatible /chat/completions endpoint (Groq for gpt-oss-20b)
  OllamaNative  : Ollama /api/chat (Qwen3 and DeepSeek-R1 on the lab GPU). The native API is used because it accepts
                  `think` (thinking mode on or off) and returns the thinking separately from the answer.
Every call returns a ChatResult with the text, token counts reported by the server and the wall-clock latency.
The temperature is 0 and a seed is sent; hosted providers do not promise identical output on a rerun.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class ChatResult:
    text: str
    tokens_in: int
    tokens_out: int
    latency_s: float
    thinking: str = ""


class ApiError(RuntimeError):
    pass


def strip_think(text: str) -> str:
    """Remove the reasoning a thinking model may leave in the answer: everything up to the last </think>."""
    if "</think>" in text:
        text = text.split("</think>")[-1]
    return text.replace("<think>", "").strip()


def _post(url: str, payload: dict, headers: dict, timeout: float, retries: int) -> dict:
    data = json.dumps(payload).encode("utf-8")
    delay = 2.0
    for attempt in range(retries + 1):
        # Cloudflare in front of some hosted APIs (HTTP 403, error 1010) rejects the default Python-urllib signature
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "Accept": "application/json",
                                                              "User-Agent": "prompt-registry-eval/1.0 (python)", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait = float(e.headers.get("retry-after", delay)) if e.headers else delay
                time.sleep(min(max(wait, delay), 60))
                delay = min(delay * 2, 60)
                continue
            raise ApiError(f"HTTP {e.code}: {body}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt < retries:
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            raise ApiError(f"connection failed: {e}") from None
    raise ApiError("unreachable")


class OpenAICompat:
    def __init__(self, cfg: dict, defaults: dict):
        self.cfg, self.defaults = cfg, defaults
        key_env = cfg.get("api_key_env")
        self.key = os.environ.get(key_env, "") if key_env else ""
        if key_env and not self.key:
            raise ApiError(f"environment variable {key_env} is not set (create your own key and export it; never put it in a file)")
        self.min_interval = float(cfg.get("min_interval_s", 0))   # keeps a free-tier token-per-minute limit from being hit
        self._last_call = 0.0

    def chat(self, messages: List[Dict[str, str]], params: Dict[str, Any]) -> ChatResult:
        payload = {"model": self.cfg["model_id"], "messages": messages, "temperature": params.get("temperature", 0.0),
                   "max_completion_tokens": params.get("max_tokens", 1500), "seed": params.get("seed", self.defaults.get("seed", 7))}
        if params.get("reasoning_effort"):
            payload["reasoning_effort"] = params["reasoning_effort"]
        wait = self._last_call + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        t = time.perf_counter()
        r = _post(self.cfg["base_url"].rstrip("/") + "/chat/completions", payload, {"Authorization": f"Bearer {self.key}"},
                  self.defaults.get("timeout_s", 300), self.defaults.get("max_retries", 6))
        dt = time.perf_counter() - t
        self._last_call = time.monotonic()
        msg = r["choices"][0]["message"]
        u = r.get("usage", {})
        return ChatResult(msg.get("content") or "", u.get("prompt_tokens", 0), u.get("completion_tokens", 0), dt, msg.get("reasoning") or "")


class OllamaNative:
    def __init__(self, cfg: dict, defaults: dict):
        self.cfg, self.defaults = cfg, defaults

    def chat(self, messages: List[Dict[str, str]], params: Dict[str, Any]) -> ChatResult:
        payload = {"model": self.cfg["model_id"], "messages": messages, "stream": False,
                   "options": {"temperature": params.get("temperature", 0.0), "seed": params.get("seed", self.defaults.get("seed", 7)),
                               "num_predict": params.get("max_tokens", 1500), "num_ctx": params.get("num_ctx", 16384)}}
        if "think" in params:
            payload["think"] = bool(params["think"])
        t = time.perf_counter()
        r = _post(self.cfg["base_url"].rstrip("/") + "/api/chat", payload, {}, self.defaults.get("timeout_s", 300), 1)
        dt = time.perf_counter() - t
        msg = r.get("message", {})
        return ChatResult(msg.get("content") or "", r.get("prompt_eval_count", 0), r.get("eval_count", 0), dt, msg.get("thinking") or "")

    def describe(self) -> dict:
        """What the Ollama server reports about the model (quantisation, parameter size), for the run record."""
        try:
            r = _post(self.cfg["base_url"].rstrip("/") + "/api/show", {"model": self.cfg["model_id"]}, {}, 30, 0)
            d = r.get("details", {})
            return {"quantization_level": d.get("quantization_level"), "parameter_size": d.get("parameter_size"),
                    "family": d.get("family"), "format": d.get("format")}
        except ApiError as e:
            return {"error": str(e)}


def make_client(model_name: str, cfg: dict):
    m = cfg["models"][model_name]
    kind = m["kind"]
    if kind == "openai_compat":
        return OpenAICompat(m, cfg.get("defaults", {}))
    if kind == "ollama":
        return OllamaNative(m, cfg.get("defaults", {}))
    raise ValueError(f"unknown model kind {kind}")
