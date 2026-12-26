"""Optional HTTP model providers and the offline hashing embedder.

Only the Python standard library is used.  Ollama and OpenAI-compatible
endpoints (for example vLLM) share the same tiny ``chat``/``embed`` interfaces,
so a local model can be plugged in without touching the retrieval or agent code.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import Settings
from .text import tokenize


class ProviderError(RuntimeError):
    """Raised when a model endpoint is unreachable or returns invalid data."""


def _join(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + "/" + path.lstrip("/")


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> Any:
    """POST JSON and return decoded JSON, wrapping network errors uniformly."""

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "knowledge-ark/1.0",
    }
    if headers:
        request_headers.update(headers)
    request = Request(url, data=data, headers=request_headers, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            detail = ""
        detail = " ".join(detail.split())
        raise ProviderError(f"模型服务返回 HTTP {exc.code}：{detail or url}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ProviderError(f"无法连接模型服务 {url}：{reason}") from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError(f"模型服务响应不是有效 JSON：{url}") from exc


class LLMProvider:
    """Interface implemented by generative providers."""

    label = "unknown"

    def chat(self, messages: list[dict[str, str]], json_mode: bool = False) -> str:
        raise NotImplementedError


class OllamaLLM(LLMProvider):
    def __init__(self, settings: Settings) -> None:
        self.model = settings.llm_model
        self.base_url = settings.llm_base_url
        self.timeout = settings.llm_timeout
        self.label = f"Ollama · {self.model}"

    def chat(self, messages: list[dict[str, str]], json_mode: bool = False) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0.1},
        }
        if json_mode:
            payload["format"] = "json"
        data = post_json(
            _join(self.base_url, "api/chat"),
            payload,
            timeout=self.timeout,
        )
        try:
            content = data["message"]["content"]
        except (KeyError, TypeError) as exc:
            raise ProviderError("Ollama 响应缺少 message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("Ollama 返回了空回答")
        return content.strip()


class OpenAICompatibleLLM(LLMProvider):
    def __init__(self, settings: Settings) -> None:
        self.model = settings.llm_model
        self.base_url = settings.llm_base_url
        self.api_key = settings.llm_api_key
        self.timeout = settings.llm_timeout
        self.label = f"OpenAI 兼容 · {self.model}"

    def chat(self, messages: list[dict[str, str]], json_mode: bool = False) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "stream": False,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None
        data = post_json(
            _join(self.base_url, "chat/completions"),
            payload,
            headers=headers,
            timeout=self.timeout,
        )
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("OpenAI 兼容响应缺少 choices[0].message.content") from exc
        if isinstance(content, list):
            content = "".join(
                str(item.get("text", "")) for item in content if isinstance(item, dict)
            )
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("OpenAI 兼容服务返回了空回答")
        return content.strip()


def _normalise_vector(values: list[Any]) -> list[float]:
    if not isinstance(values, list) or not values:
        raise ProviderError("向量服务返回了空向量")
    result: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ProviderError("向量中包含非数值元素")
        number = float(value)
        if not math.isfinite(number):
            raise ProviderError("向量中包含非有限数值")
        result.append(number)
    norm = math.sqrt(sum(value * value for value in result))
    if norm == 0:
        return [0.0 for _ in result]
    return [value / norm for value in result]


class Embedder:
    signature = "unknown"
    label = "unknown"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"signature": self.signature, "label": self.label}


class HashingEmbedder(Embedder):
    """A deterministic, offline feature-hashing embedding baseline.

    This is a lexical vector representation (hashed n-grams), not a semantic
    neural model.  It keeps the offline demo fast and reproducible while
    exercising the same vector-index interface as an external embedding model.
    """

    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions
        # v2: tokenisation now canonicalises Chinese numerals before units
        # (一年 ↔ 1 年), so the old persisted vectors should be rebuilt once.
        self.signature = f"hashing:{dimensions}:v2"
        self.label = f"本地哈希向量 · {dimensions} 维"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dimensions
            counts = Counter(tokenize(text))
            for token, count in counts.items():
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                number = int.from_bytes(digest, "little")
                index = number % self.dimensions
                sign = 1.0 if (number >> 63) & 1 else -1.0
                vector[index] += sign * (1.0 + math.log(count))
            norm = math.sqrt(sum(value * value for value in vector))
            vectors.append([value / norm for value in vector] if norm else vector)
        return vectors


class OllamaEmbedder(Embedder):
    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.base_url = settings.resolved_embedding_base_url
        self.timeout = settings.llm_timeout
        self.signature = f"ollama:{self.model}"
        self.label = f"Ollama 向量 · {self.model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 16):
            batch = texts[start : start + 16]
            data = post_json(
                _join(self.base_url, "api/embed"),
                {"model": self.model, "input": batch},
                timeout=self.timeout,
            )
            rows = data.get("embeddings") if isinstance(data, dict) else None
            if not isinstance(rows, list) or len(rows) != len(batch):
                raise ProviderError("Ollama /api/embed 返回的向量数量不匹配")
            vectors.extend(_normalise_vector(row) for row in rows)
        return vectors


class OpenAIEmbedder(Embedder):
    def __init__(self, settings: Settings) -> None:
        self.model = settings.embedding_model
        self.base_url = settings.resolved_embedding_base_url
        self.api_key = settings.embedding_api_key or settings.llm_api_key
        self.timeout = settings.llm_timeout
        self.signature = f"openai_compatible:{self.model}"
        self.label = f"OpenAI 兼容向量 · {self.model}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None
        for start in range(0, len(texts), 32):
            batch = texts[start : start + 32]
            data = post_json(
                _join(self.base_url, "embeddings"),
                {"model": self.model, "input": batch},
                headers=headers,
                timeout=self.timeout,
            )
            rows = data.get("data") if isinstance(data, dict) else None
            if not isinstance(rows, list) or len(rows) != len(batch):
                raise ProviderError("OpenAI 兼容 /embeddings 返回的向量数量不匹配")
            try:
                ordered = sorted(rows, key=lambda item: int(item.get("index", 0)))
                vectors.extend(_normalise_vector(row["embedding"]) for row in ordered)
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("OpenAI 兼容 /embeddings 响应格式不正确") from exc
        return vectors


def build_llm(settings: Settings) -> LLMProvider | None:
    if settings.llm_provider == "ollama":
        return OllamaLLM(settings)
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLM(settings)
    return None


def build_embedder(settings: Settings) -> Embedder:
    if settings.embedding_provider == "ollama":
        return OllamaEmbedder(settings)
    if settings.embedding_provider == "openai_compatible":
        return OpenAIEmbedder(settings)
    return HashingEmbedder(settings.embedding_dimensions)
