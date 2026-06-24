"""EdgeFN-compatible embedding and rerank client for agent-memory."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable


DEFAULT_AUTH_PATH = Path(r"C:\Users\SpringChen\.codex\auth.json")
DEFAULT_EMBEDDING_URL = "https://api.edgefn.net/v1/embeddings"
DEFAULT_RERANK_URL = "https://api.edgefn.net/v1/rerank"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_RERANK_MODEL = "bge-reranker-v2-m3"


class EdgeFNError(RuntimeError):
    """Raised when the remote embedding or rerank API fails."""


def _read_auth_file(auth_path: Path) -> dict[str, Any]:
    if not auth_path.exists():
        return {}
    try:
        return json.loads(auth_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EdgeFNError(f"Invalid auth JSON: {auth_path}") from exc


def load_api_keys(auth_path: str | Path | None = None) -> tuple[str | None, str | None]:
    path = Path(auth_path or os.environ.get("AGENT_MEMORY_AUTH") or DEFAULT_AUTH_PATH)
    auth = _read_auth_file(path)
    embedding_key = os.environ.get("AGENT_MEMORY_EMBEDDING_API_KEY") or auth.get("Embedding_API_KEY")
    rerank_key = os.environ.get("AGENT_MEMORY_RERANK_API_KEY") or auth.get("Rerank_API_KEY")
    return embedding_key, rerank_key


def _post_json(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: int = 60,
    retries: int = 5,
    retry_delay: float = 2.0,
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(retries + 1):
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8")
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code == 429 and attempt < retries:
                time.sleep(retry_delay * (2**attempt))
                continue
            raise EdgeFNError(f"HTTP {exc.code} from {url}: {detail}") from exc
        except urllib.error.URLError as exc:
            if attempt < retries:
                time.sleep(retry_delay * (2**attempt))
                continue
            raise EdgeFNError(f"Request failed for {url}: {exc.reason}") from exc

    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise EdgeFNError(f"Invalid JSON response from {url}: {body[:500]}") from exc


class EdgeFNClient:
    def __init__(
        self,
        auth_path: str | Path | None = None,
        embedding_url: str | None = None,
        rerank_url: str | None = None,
        embedding_model: str | None = None,
        rerank_model: str | None = None,
    ) -> None:
        self.embedding_key, self.rerank_key = load_api_keys(auth_path)
        self.embedding_url = embedding_url or os.environ.get("AGENT_MEMORY_EMBEDDING_URL") or DEFAULT_EMBEDDING_URL
        self.rerank_url = rerank_url or os.environ.get("AGENT_MEMORY_RERANK_URL") or DEFAULT_RERANK_URL
        self.embedding_model = (
            embedding_model or os.environ.get("AGENT_MEMORY_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL
        )
        self.rerank_model = rerank_model or os.environ.get("AGENT_MEMORY_RERANK_MODEL") or DEFAULT_RERANK_MODEL

    def embed(self, texts: str | Iterable[str]) -> list[list[float]]:
        if not self.embedding_key:
            raise EdgeFNError("Missing Embedding_API_KEY. Set it in auth.json or AGENT_MEMORY_EMBEDDING_API_KEY.")

        is_single = isinstance(texts, str)
        input_value: str | list[str] = texts if is_single else list(texts)
        payload = {"model": self.embedding_model, "input": input_value}
        response = _post_json(self.embedding_url, self.embedding_key, payload)
        data = response.get("data")
        if not isinstance(data, list):
            raise EdgeFNError(f"Embedding response missing data[]: {response}")
        ordered = sorted(data, key=lambda item: item.get("index", 0))
        vectors = [item.get("embedding") for item in ordered]
        if not all(isinstance(vector, list) for vector in vectors):
            raise EdgeFNError(f"Embedding response missing embedding arrays: {response}")
        return vectors

    def rerank(self, query: str, documents: list[str]) -> list[dict[str, Any]]:
        if not self.rerank_key:
            raise EdgeFNError("Missing Rerank_API_KEY. Set it in auth.json or AGENT_MEMORY_RERANK_API_KEY.")
        if not documents:
            return []
        payload = {"model": self.rerank_model, "query": query, "documents": documents}
        response = _post_json(self.rerank_url, self.rerank_key, payload)
        results = response.get("results")
        if not isinstance(results, list):
            raise EdgeFNError(f"Rerank response missing results[]: {response}")
        return results
