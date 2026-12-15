#!/usr/bin/env python3
"""Build and persist clause-level hybrid search index for Architecture Standards.

Extracts clauses from docs/standards/*.md, computes:
1. Clause metadata & text store (data/index/clauses.json)
2. BM25 sparse index (data/index/bm25.pkl)
3. Dense BGE-M3 normalized embeddings (data/index/embeddings.npy)
"""

import json
import os
import pickle
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import torch
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

# Add src to path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.config import settings


def tokenize(text: str) -> List[str]:
    """Tokenize text into lowercase alphanumeric words for BM25."""
    return re.findall(r"\b\w+\b", text.lower())


def extract_clauses(standards_dir: Path) -> List[Dict[str, Any]]:
    """Parse all markdown files in standards_dir and extract individual numbered clauses."""
    clauses = []
    md_files = sorted(standards_dir.glob("*.md"))

    for md_file in md_files:
        content = md_file.read_text(encoding="utf-8")

        # Document title
        doc_title_match = re.search(r"^#\s+(.+)$", content, re.M)
        doc_title = doc_title_match.group(1).strip() if doc_title_match else md_file.stem

        # Extract sections and clauses
        # Split document by section headers: ## Section X: Name
        section_splits = re.split(r"(^##\s+Section\s+[^\n]+)", content, flags=re.M)
        current_section = "General"

        for part in section_splits:
            part = part.strip()
            if part.startswith("## Section"):
                current_section = part.lstrip("#").strip()
                continue

            # In this section, extract all ### Clause ID: Title
            pattern = r"###\s+Clause\s+([A-Z0-9_\.\-]+):\s*([^\n]+)\n(.*?)(?=\n###|\Z)"
            matches = re.findall(pattern, part, re.DOTALL)
            for c_id, c_title, c_body in matches:
                c_id = c_id.strip()
                c_title = c_title.strip()
                c_body = c_body.strip()

                full_text = (
                    f"Clause {c_id}: {c_title}\n"
                    f"Standard: {doc_title} ({current_section})\n"
                    f"{c_body}"
                )

                clauses.append({
                    "clause_id": c_id,
                    "clause_title": c_title,
                    "document_title": doc_title,
                    "section_title": current_section,
                    "file_name": md_file.name,
                    "body": c_body,
                    "full_text": full_text,
                })

    return clauses


def build_and_save_index():
    standards_dir = settings.get_standards_dir()
    index_dir = settings.get_index_dir()
    index_dir.mkdir(parents=True, exist_ok=True)

    print(f"Extracting clauses from {standards_dir}...")
    clauses = extract_clauses(standards_dir)
    print(f"Found {len(clauses)} clauses across standards documents.")

    # 1. Save clauses.json
    clauses_file = index_dir / "clauses.json"
    with open(clauses_file, "w", encoding="utf-8") as f:
        json.dump(clauses, f, indent=2)
    print(f"Saved clause metadata to {clauses_file}")

    # 2. Build and save BM25 index
    corpus_tokens = [tokenize(c["full_text"]) for c in clauses]
    bm25 = BM25Okapi(corpus_tokens)
    bm25_file = index_dir / "bm25.pkl"
    with open(bm25_file, "wb") as f:
        pickle.dump({"bm25": bm25, "corpus_tokens": corpus_tokens}, f)
    print(f"Saved BM25 sparse index to {bm25_file}")

    # 3. Dense Embeddings with BGE-M3
    device = "cuda" if (settings.device == "cuda" and torch.cuda.is_available()) else "cpu"
    print(f"Loading embedding model '{settings.embedding_model}' on device: {device}...")
    model = SentenceTransformer(settings.embedding_model, device=device)

    texts = [c["full_text"] for c in clauses]
    print(f"Computing dense normalized embeddings for {len(texts)} clauses...")
    embeddings = model.encode(texts, normalize_embeddings=True, show_progress_bar=True)
    embeddings = np.array(embeddings, dtype=np.float32)

    embeddings_file = index_dir / "embeddings.npy"
    np.save(embeddings_file, embeddings)
    print(f"Saved dense embeddings (shape: {embeddings.shape}) to {embeddings_file}")
    print("Index build completed successfully!")


if __name__ == "__main__":
    build_and_save_index()

