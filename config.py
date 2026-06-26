"""Environment-driven settings. Nothing here is secret; real secrets live in .env."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    # LLM — OpenAI-compatible endpoint. Points at vLLM on the A40 by default.
    llm_base_url: str = os.getenv("LLM_BASE_URL", "http://localhost:8000/v1")
    llm_api_key: str = os.getenv("LLM_API_KEY", "EMPTY")          # vLLM ignores it; SDK requires a value
    llm_model: str = os.getenv("LLM_MODEL", "Qwen/Qwen2.5-7B-Instruct")

    # Agent loop
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "12"))

    # Filesystem
    workspace_dir: str = os.getenv("WORKSPACE_DIR", os.path.join(os.path.dirname(__file__), "workspace"))
    data_dir: str = os.getenv("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
    db_path: str = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "data", "findings.db"))


settings = Settings()
