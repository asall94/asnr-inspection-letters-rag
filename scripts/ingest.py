"""Chunk every downloaded letter, embed it and load it into Azure AI Search.

Usage:
    python scripts/ingest.py                      # mode from config/settings.yaml
    python scripts/ingest.py --mode fixed         # baseline index
    python scripts/ingest.py --dry-run            # chunk only, no Azure call
"""
from __future__ import annotations

import argparse
import dataclasses
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import env, load_settings  # noqa: E402
from asnr_rag.corpus import load_chunks  # noqa: E402


def chunk_dicts(mode: str) -> list[dict]:
    chunks, dropped = load_chunks(mode)
    if dropped:
        print(f"older versions of a republished letter dropped: doc_id {', '.join(dropped)}")
    return [c.to_dict() for c in chunks]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["fixed", "request"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--schema-only", action="store_true", help="apply the current schema to the existing index (no re-embedding)")
    args = ap.parse_args()

    settings = load_settings()
    if args.mode:
        settings = dataclasses.replace(settings, chunking_mode=args.mode)

    if args.schema_only:
        from azure.identity import DefaultAzureCredential

        from asnr_rag.index import update_schema

        update_schema(env("AZURE_SEARCH_ENDPOINT"), DefaultAzureCredential(), settings.index_name, settings.embedding_dimensions,
                      env("FOUNDRY_OPENAI_ENDPOINT"), settings.embedding_model)
        print(f"schema applied to {settings.index_name}")
        return

    chunks = chunk_dicts(settings.chunking_mode)
    print(f"{len(chunks)} chunks ({settings.chunking_mode}) -> index {settings.index_name}")
    if args.dry_run:
        return

    from azure.identity import DefaultAzureCredential

    from asnr_rag.embeddings import Embedder
    from asnr_rag.index import recreate_index, upload

    credential = DefaultAzureCredential()
    search_endpoint = env("AZURE_SEARCH_ENDPOINT")

    start = time.time()
    embedder = Embedder(env("FOUNDRY_OPENAI_ENDPOINT"), settings.embedding_model, settings.embedding_dimensions, credential)
    vectors = embedder.embed([c.pop("embed_text") for c in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector
    print(f"embeddings: {embedder.tokens_used} tokens in {time.time() - start:.0f}s")

    recreate_index(search_endpoint, credential, settings.index_name, settings.embedding_dimensions,
                   env("FOUNDRY_OPENAI_ENDPOINT"), settings.embedding_model)
    print(f"uploaded {upload(search_endpoint, credential, settings.index_name, chunks)} documents")


if __name__ == "__main__":
    main()
