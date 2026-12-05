"""File-based prompt registry with a small Python API.

    reg = Registry()
    reg.list()                                    # [(prompt_id, [versions])]
    spec = reg.get("risk_flagger", version="1.1.0")   # latest version when version is omitted
    r = reg.render("risk_flagger", "1.1.0", model="qwen3-8b", extraction={...})
    r.messages, r.params, r.variant               # chat messages, merged parameters, model variant used

Each prompt version is one YAML file: registry/prompts/<prompt_id>/<semver>.yaml. A prompt is composed of separate parts
(system prompt, rules, task instruction, few-shot examples, output-format contract) joined by a Jinja2 template with typed
variables. Inputs are validated with the prompt's input schema before anything is rendered. Model-specific changes
(thinking mode, token limits, reasoning effort) live in `model_variants`, not in code.
"""
from __future__ import annotations

import importlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import jinja2
import yaml

ROOT = Path(__file__).resolve().parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
REQUIRED = ("id", "version", "owner", "description", "task_type", "input_schema", "output_schema", "system", "instruction",
            "rules", "few_shots", "output_contract", "template", "model_variants", "default_params", "changelog", "created_at")


def _semver_key(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def _import(dotted: str):
    module, _, name = dotted.rpartition(".")
    return getattr(importlib.import_module(module), name)


@dataclass
class PromptSpec:
    data: Dict[str, Any]
    path: Path

    def __getattr__(self, name: str) -> Any:
        try:
            return self.data[name]
        except KeyError as e:
            raise AttributeError(name) from e

    @property
    def input_model(self):
        return _import(self.data["input_schema"])

    @property
    def output_model(self):
        return _import(self.data["output_schema"])


@dataclass
class Rendered:
    messages: List[Dict[str, str]]
    params: Dict[str, Any]
    variant: str
    spec: PromptSpec = field(repr=False)


def _env() -> jinja2.Environment:
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=False)
    env.filters["pretty"] = lambda o: json.dumps(o, indent=2, ensure_ascii=False)
    return env


class Registry:
    def __init__(self, root: Optional[str] = None):
        self.root = Path(root) if root else ROOT / "prompts"
        self._cache: Dict[Tuple[str, str], PromptSpec] = {}
        self._env = _env()

    # ---------------------------------------------------------------- lookup
    def versions(self, prompt_id: str) -> List[str]:
        d = self.root / prompt_id
        if not d.is_dir():
            raise KeyError(f"unknown prompt id: {prompt_id}")
        return sorted((p.stem for p in d.glob("*.yaml")), key=_semver_key)

    def list(self) -> List[Tuple[str, List[str]]]:
        return [(d.name, self.versions(d.name)) for d in sorted(self.root.iterdir()) if d.is_dir()]

    def latest(self, prompt_id: str) -> str:
        return self.versions(prompt_id)[-1]

    def get(self, prompt_id: str, version: Optional[str] = None) -> PromptSpec:
        version = version or self.latest(prompt_id)
        key = (prompt_id, version)
        if key not in self._cache:
            path = self.root / prompt_id / f"{version}.yaml"
            if not path.exists():
                raise KeyError(f"{prompt_id} has no version {version}; known: {self.versions(prompt_id)}")
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            missing = [k for k in REQUIRED if k not in data]
            if missing:
                raise ValueError(f"{path.name}: missing metadata {missing}")
            if data["id"] != prompt_id or data["version"] != version or not SEMVER.match(version):
                raise ValueError(f"{path}: id/version in the file do not match its location or are not semver")
            self._cache[key] = PromptSpec(data, path)
        return self._cache[key]

    # ---------------------------------------------------------------- rendering
    def _messages(self, spec: PromptSpec, input_json: str) -> List[Dict[str, str]]:
        rules = "\n".join(f"{i}. {r}" for i, r in enumerate(spec.rules, 1))
        system = f"{spec.system.strip()}\n\nRules you must follow:\n{rules}"
        shots = [{"input_json": json.dumps(s["input"], indent=2, ensure_ascii=False),
                  "output_json": json.dumps(s["output"], indent=2, ensure_ascii=False)} for s in spec.few_shots]
        schema = json.dumps(spec.output_model.model_json_schema(), ensure_ascii=False)
        user = self._env.from_string(spec.template).render(
            instruction=spec.instruction.strip(), few_shots=shots, input_json=input_json,
            output_contract=spec.output_contract.strip(), output_json_schema=schema)
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def render(self, prompt_id: str, version: Optional[str] = None, model: Optional[str] = None, **inputs: Any) -> Rendered:
        spec = self.get(prompt_id, version)
        validated = spec.input_model.model_validate(inputs)          # fails before any model call
        input_json = json.dumps(validated.model_dump(mode="json"), indent=2, ensure_ascii=False)
        variant = (spec.model_variants or {}).get(model or "", {})
        params = {**spec.default_params, **variant}
        return Rendered(self._messages(spec, input_json), params, model if variant else "default", spec)

    def static_text(self, prompt_id: str, version: Optional[str] = None) -> str:
        """The fixed part of a prompt (system, rules, instruction, few-shot examples, output contract, schema) with an
        empty input. This is what token_count.py counts."""
        spec = self.get(prompt_id, version)
        msgs = self._messages(spec, "")
        return "\n\n".join(m["content"] for m in msgs)
