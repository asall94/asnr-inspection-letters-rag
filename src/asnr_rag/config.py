"""Settings from config/settings.yaml (behaviour) and environment variables (endpoints). No secrets."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    chunking_mode: str
    retrieval_mode: str
    semantic_reranker: bool
    crag_enabled: bool
    guard_enabled: bool
    generator_rules: bool
    decompose_enabled: bool
    decompose_instruction: bool
    max_parts: int
    chunks_per_part: int
    top_k: int
    candidates: int
    max_chunks_per_letter: int
    min_reranker_score: float
    embedding_dimensions: int
    reasoning_effort: dict[str, str]
    prices: dict[str, dict[str, float]]
    embedding_model: str
    generator_model: str
    grader_model: str
    judge_model: str

    @property
    def index_name(self) -> str:
        # One index per chunking mode so variants can be compared side by side.
        return f"asnr-letters-{self.chunking_mode}"


def load_settings(path: Path = ROOT / "config" / "settings.yaml") -> Settings:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    models = raw["models"]
    return Settings(
        chunking_mode=raw["chunking_mode"],
        retrieval_mode=raw["retrieval_mode"],
        semantic_reranker=raw["semantic_reranker"],
        crag_enabled=raw["crag_enabled"],
        guard_enabled=raw["guard_enabled"],
        generator_rules=raw["generator_rules"],
        decompose_enabled=raw["decompose_enabled"],
        decompose_instruction=raw["decompose_instruction"],
        max_parts=raw["max_parts"],
        chunks_per_part=raw["chunks_per_part"],
        top_k=raw["top_k"],
        candidates=raw["candidates"],
        max_chunks_per_letter=raw["max_chunks_per_letter"],
        min_reranker_score=float(raw["min_reranker_score"]),
        embedding_dimensions=raw["embedding_dimensions"],
        reasoning_effort=dict(raw["reasoning_effort"]),
        prices={m: dict(p) for m, p in raw["prices_usd_per_million"].items()},
        embedding_model=models["embedding"],
        generator_model=models["generator"],
        grader_model=models["grader"],
        judge_model=models["judge"],
    )


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing environment variable {name} (see .env.example)")
    return value
