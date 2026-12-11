from pathlib import Path

from pydantic_settings import BaseSettings

# Repo-relative base: services/api (so .env paths survive moving the project)
BASE_DIR = Path(__file__).resolve().parents[2]


def _resolve_path(value: str, fallback: str = "") -> str:
    """Make configured paths portable.

    Relative values are resolved against services/api. Absolute values that
    point at a missing root (e.g. another user's profile) fall back instead of
    crashing the RAG/STT layer with PermissionError.
    """
    if not value:
        return fallback
    path = Path(value)
    if not path.is_absolute():
        return str((BASE_DIR / path).resolve())
    anchor = Path(path.anchor)
    parts = path.parts[1:3]
    if parts and not (anchor.joinpath(*parts)).exists():
        return fallback
    return str(path)


class Settings(BaseSettings):
    app_name: str = "ai-sales-copilot"
    version: str = "0.1.0"
    api_port: int = 8420
    # Loopback-only bind
    host: str = "127.0.0.1"
    # Secret for JWT signing (dev only -- override in prod)
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_seconds: int = 3600
    # Provider selection: "mock" (default) or real implementations
    stt_provider: str = "mock"  # mock | whisper | salute | groq
    hint_provider: str = "mock"  # mock | giga (SDK, GigaChat-2) | groq (Llama 3.3)

    # -- RAG (Qdrant Local + E5-small-384 via FastEmbed) --
    rag_enabled: bool = True
    rag_backend: str = "local"  # "local" | "disabled"
    qdrant_path: str = ""  # "" -> %LOCALAPPDATA%/ai-sales-copilot/qdrant
    kb_revision: str = "v1"  # collection suffix: kb_v1, kb_v2 ...
    rag_collection_prefix: str = "kb"
    fastembed_model: str = "intfloat/multilingual-e5-small"
    fastembed_dim: int = 384
    fastembed_pinned_version: str = "0.7.3"
    rag_hf_endpoint: str = (
        ""  # "" -> default; e.g. https://hf-mirror.com for slow links
    )
    rag_hf_cache: str = ""  # "" -> default HF cache (sets HF_HOME when non-empty)
    rag_model_dir: str = (
        ""  # "" -> auto-download; or local dir with onnx/model.onnx + tokenizer
    )
    rag_chunk_target_chars: int = 900
    rag_chunk_overlap_chars: int = 150
    rag_top_k: int = 3  # hard requirement: <= 3 chunks
    rag_overfetch: int = 12  # qdrant fetch before dedupe
    rag_cache_maxsize: int = 128
    rag_warmup: bool = True
    rag_executor_workers: int = 2
    rag_bench_budget_ms: float = 250.0  # measured local budget for warm retrieval
    demo_dir: str = ""  # "" -> <repo>/services/api/demo

    # -- runtime-editable via /api/v1/settings (persisted app-side) --
    proxy_url: str = ""  # HTTP(S) proxy for external LLM APIs
    audio_input_device_id: str = ""  # mic device (whisper/salute capture)
    audio_loopback_device_id: str = ""  # output device for WASAPI loopback

    # -- STT pipeline (Groq / capture / VAD / scheduler) --
    stt_engine: str = "groq"  # transcription engine: "groq" | "salute" | "local"
    stt_groq_model: str = "whisper-large-v3-turbo"
    stt_client_silence_ms: int = 320  # loopback: 300-350 ms allowed
    stt_client_max_seg_ms: int = 6000  # safety cut for continuous speech
    stt_manager_silence_ms: int = 500  # mic: 500 ms
    stt_manager_max_seg_ms: int = 7000  # max segment 6-8 s
    stt_vad_start_thresh: float = 0.5
    stt_vad_end_thresh: float = 0.42
    stt_backchannel_min_ms: int = 900  # short exact interjections dropped
    stt_rpm_initial: int = 20
    stt_rpm_min: int = 2
    stt_rpm_max: int = 30
    stt_merge_gap_ms: int = 80  # gap inserted between merged segments
    stt_merge_max_ms: int = 8000  # cap on one merged request (latency bound)
    stt_min_seg_ms: int = 200  # VAD fragments below this are dropped when mixed
    stt_manager_max_wait_ms: int = 1200  # manager anti-starvation start gate
    stt_max_attempts: int = 4  # 429 retries before dropping (no storm)
    stt_sim_client: str = ""  # file-based simulation: client track
    stt_sim_manager: str = ""  # file-based simulation: manager track
    stt_sim_speed: float = 1.0  # simulation playback speed
    # -- Offline local Whisper (stt_engine="local"; no keys, no network) --
    stt_offline_model: str = "tiny"  # tiny (~300 MB RAM) | base (~500) | small (~1 GB)
    stt_offline_device: str = "cpu"  # cpu | cuda
    stt_offline_compute: str = "int8"  # int8 | float16 | ...
    # Decoding hint for Whisper: domain vocabulary measurably lowers WER
    # (base: 9.0% -> 5.9% on the demo set) at zero extra latency.
    stt_offline_prompt: str = (
        "Разговор менеджера по продажам SaaS-продукта с клиентом. Термины: CRM, "
        "amoCRM, Bitrix24, лид, сделка, цикл сделки, этап, воронка, "
        "коммерческое предложение, демонстрация, интеграция, дашборд, CloudFlow."
    )

    # -- GigaChat SDK --
    gigachat_use_function_calling: bool = False  # FC only as an ALTERNATIVE format
    # Mock providers
    mock_stt_chunk_ms: int = 1200
    mock_hint_delay_ms: int = 600
    # CORS -- loopback only
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "tauri://localhost",
    ]

    model_config = {
        "env_prefix": "COPILOT_",
        "env_file": str(BASE_DIR / ".env"),
        "env_file_encoding": "utf-8",
    }

    def model_post_init(self, __context) -> None:  # noqa: D401 - pydantic hook
        # Portable path handling: relative -> services/api, stale absolute -> default.
        self.qdrant_path = _resolve_path(self.qdrant_path)
        self.rag_model_dir = _resolve_path(self.rag_model_dir)
        self.rag_hf_cache = _resolve_path(self.rag_hf_cache)
        self.demo_dir = _resolve_path(self.demo_dir) or str(BASE_DIR / "demo")
        self.stt_sim_client = _resolve_path(self.stt_sim_client)
        self.stt_sim_manager = _resolve_path(self.stt_sim_manager)


settings = Settings()
