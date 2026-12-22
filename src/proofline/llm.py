"""Model access for the narrative step. Standard library only.

Only a local Ollama server is supported, so case data does not leave the machine. Another
provider needs one class with the same `complete` method.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol


class ModelUnavailable(RuntimeError):
    """The model server cannot be reached or refused the request."""


class ChatModel(Protocol):
    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str: ...


@dataclass(frozen=True)
class Usage:
    ms: float
    prompt_tokens: int
    output_tokens: int


class OllamaModel:
    def __init__(self, model: str, host: str = "http://localhost:11434", seed: int = 7,
                 temperature: float = 0.0, timeout: float = 300.0) -> None:
        self.model, self.host = model, host.rstrip("/")
        self.seed, self.temperature, self.timeout = seed, temperature, timeout
        self.usage: list[Usage] = []

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        body = {"model": self.model, "stream": False, "format": schema,
                "options": {"temperature": self.temperature, "seed": self.seed},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        request = urllib.request.Request(f"{self.host}/api/chat", json.dumps(body).encode("utf-8"),
                                         {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            raise ModelUnavailable(f"Ollama answered {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}") from exc
        except OSError as exc:
            raise ModelUnavailable(f"no Ollama server at {self.host} ({exc})") from exc
        self.usage.append(Usage(data.get("total_duration", 0) / 1e6, data.get("prompt_eval_count", 0),
                                data.get("eval_count", 0)))
        return data["message"]["content"]
