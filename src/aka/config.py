"""Configuration management for Architecture Knowledge Assistant (AKA)."""
import os
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Reference date for all temporal queries and evaluation
    as_of_date: str = "2026-11-15"

    # LLM Endpoint (local vLLM server)
    vllm_base_url: str = "http://localhost:8000/v1"
    vllm_api_key: str = "dummy"
    llm_model: str = "Qwen/Qwen2.5-7B-Instruct"
    llm_max_retries: int = 0
    # Evidence share of the context window. With the 8192-token window, the rest covers the
    # system prompt, the question and the 600-token answer.
    evidence_max_tokens: int = 6500

    # LangSmith tracing (optional; sends prompts and answers to an external service)
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = "arch-knowledge-assistant"
    langsmith_endpoint: str = "https://api.smith.langchain.com"

    # Embeddings & Reranker models
    embedding_model: str = "BAAI/bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    device: str = "cuda"

    # Base directory paths
    base_dir: Path = Path(__file__).resolve().parent.parent.parent
    db_path: Path = Path("data/arch_repo.db")
    index_dir: Path = Path("data/index")
    standards_dir: Path = Path("docs/standards")
    audit_log_jsonl: Path = Path("data/audit_log.jsonl")

    # Roles
    roles: List[str] = ["architect", "analyst", "viewer"]

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def get_db_path(self) -> Path:
        if self.db_path.is_absolute():
            return self.db_path
        return self.base_dir / self.db_path

    def get_index_dir(self) -> Path:
        if self.index_dir.is_absolute():
            return self.index_dir
        return self.base_dir / self.index_dir

    def get_standards_dir(self) -> Path:
        if self.standards_dir.is_absolute():
            return self.standards_dir
        return self.base_dir / self.standards_dir

    def get_audit_log_path(self) -> Path:
        if self.audit_log_jsonl.is_absolute():
            return self.audit_log_jsonl
        return self.base_dir / self.audit_log_jsonl


settings = Settings()

