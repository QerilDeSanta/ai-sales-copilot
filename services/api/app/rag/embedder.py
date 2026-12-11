"""Embedder: E5-small (384 dims, cosine) via FastEmbed.

Strategy:
1. Try the pinned FastEmbed's built-in support for the model
   (intfloat/multilingual-e5-small, dim=384).
2. If the pinned version does not list it, fall back to CustomTextEmbedding
   (ONNX sources from the same HF repo, mean pooling + normalization) --
   the MODEL stays the same, only the wrapper changes.

E5 protocol: query strings must be prefixed with "query: ", documents (passages)
with "passage: ". The loader exposes embed_query()/embed_passages() that apply
the prefixes internally -- callers never pass raw text with prefixes.
"""

from __future__ import annotations

import threading

from app.core.config import settings

QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "


class Embedder:
    """Lazy, thread-safe wrapper around fastembed. All inference is blocking;
    callers must run it through app.rag.executor.run_cpu."""

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()
        self._backend: str | None = None
        # instrumentation for benchmarking: total raw embedding calls
        self.embed_calls = 0

    # -- internals --

    def _build_native(self):
        from fastembed import TextEmbedding

        model_name = settings.fastembed_model
        supported = {
            m.get("model") for m in TextEmbedding.list_supported_models()
        }
        if model_name not in supported:
            raise RuntimeError(f"{model_name} not supported natively by installed fastembed")
        return TextEmbedding(model_name=model_name), "native"

    def _build_custom(self):
        # Same HF model, but wrapped manually: ONNX + mean pooling + normalization.
        # fastembed 0.7.x: register a custom DenseModelDescription, then instantiate
        # CustomTextEmbedding with model_name == desc.model.
        from fastembed.common.model_description import (
            DenseModelDescription, ModelSource, PoolingType,
        )
        from fastembed.text.custom_text_embedding import CustomTextEmbedding

        repo = settings.fastembed_model  # huggingface repo id, e.g. intfloat/multilingual-e5-small
        desc = DenseModelDescription(
            model=repo,
            sources=ModelSource(hf=repo),
            model_file="onnx/model.onnx",
            description=(
                f"E5-small multilingual, dim={settings.fastembed_dim}, cosine; "
                "custom ONNX wrapper (mean pooling + normalization) -- "
                "same model as native e5, only wrapper differs"
            ),
            license="apache-2.0",
            size_in_GB=0.5,
            dim=settings.fastembed_dim,
        )
        CustomTextEmbedding.add_model(desc, pooling=PoolingType.MEAN, normalization=True)
        if settings.rag_model_dir:
            # Local pre-downloaded copy: no network at all. The dir must contain
            # onnx/model.onnx + config.json + tokenizer files.
            return CustomTextEmbedding(
                model_name=repo,
                specific_model_path=settings.rag_model_dir,
            ), "custom-onnx-local"
        return CustomTextEmbedding(model_name=repo), "custom-onnx"

    def _ensure_model(self):
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            if settings.rag_hf_endpoint:
                import os
                os.environ.setdefault("HF_ENDPOINT", settings.rag_hf_endpoint)
            if settings.rag_hf_cache:
                import os
                os.environ.setdefault("HF_HOME", settings.rag_hf_cache)
            try:
                self._model, self._backend = self._build_native()
            except Exception as exc:
                print(f"[rag] native fastembed path failed ({exc!r}); using CustomTextEmbedding")
                self._model, self._backend = self._build_custom()
            print(f"[rag] embedder ready via '{self._backend}' ({settings.fastembed_model}, dim={settings.fastembed_dim})")

    @property
    def backend(self) -> str | None:
        return self._backend

    def is_loaded(self) -> bool:
        return self._model is not None

    # -- public, blocking --

    def _raw_embed(self, prefixed_texts: list[str]) -> list[list[float]]:
        self._ensure_model()
        self.embed_calls += 1
        return [list(v) for v in self._model.embed(prefixed_texts)]

    def embed_query(self, query: str) -> list[float]:
        return self._raw_embed([QUERY_PREFIX + query])[0]

    def embed_passages(self, passages: list[str]) -> list[list[float]]:
        return self._raw_embed([PASSAGE_PREFIX + p for p in passages])

    def warmup(self) -> None:
        """Single tiny embedding at startup: loads ONNX into memory."""
        self.embed_query("warmup")
