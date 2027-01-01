"""RAG Tool for Architecture Standards retrieval.

Pipeline:
1. Clause-level chunking
2. Dense retrieval (BGE-M3, normalized cosine similarity)
3. Sparse retrieval (BM25Okapi over tokenized text)
4. Reciprocal Rank Fusion (k=60) over dense and sparse candidate rankings
5. Cross-encoder reranking (BGE-reranker-v2-m3) of top 20 candidates down to top 5
"""

import json
import logging
import pickle
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder, SentenceTransformer

from aka.config import settings
from aka.tracing import traceable

logger = logging.getLogger(__name__)


def tokenize(text: str) -> List[str]:
    """Tokenize query string into lowercase words."""
    return re.findall(r"\b\w+\b", text.lower())


class RAGTool:
    def __init__(self, index_dir: Optional[Path] = None):
        self.index_dir = index_dir or settings.get_index_dir()
        self.clauses: List[Dict[str, Any]] = []
        self.bm25: Optional[BM25Okapi] = None
        self.dense_embeddings: Optional[np.ndarray] = None
        self._embed_model: Optional[SentenceTransformer] = None
        self._reranker_model: Optional[CrossEncoder] = None
        self._load_indices()

    def _load_indices(self) -> None:
        """Load persisted clause metadata, BM25 index, and dense embeddings."""
        clauses_path = self.index_dir / "clauses.json"
        bm25_path = self.index_dir / "bm25.pkl"
        emb_path = self.index_dir / "embeddings.npy"

        if not (clauses_path.exists() and bm25_path.exists() and emb_path.exists()):
            logger.warning(
                f"Index files missing in {self.index_dir}. Please run scripts/build_index.py"
            )
            return

        with open(clauses_path, "r", encoding="utf-8") as f:
            self.clauses = json.load(f)

        with open(bm25_path, "rb") as f:
            bm25_data = pickle.load(f)
            self.bm25 = bm25_data["bm25"]

        self.dense_embeddings = np.load(emb_path)
        logger.info(f"Loaded {len(self.clauses)} clauses and indices from {self.index_dir}")

    def _get_embed_model(self) -> SentenceTransformer:
        """Lazy load dense embedding model."""
        if self._embed_model is None:
            device = "cuda" if (settings.device == "cuda" and torch.cuda.is_available()) else "cpu"
            logger.info(f"Loading embedding model '{settings.embedding_model}' on {device}")
            self._embed_model = SentenceTransformer(settings.embedding_model, device=device)
        return self._embed_model

    def _get_reranker(self) -> Optional[CrossEncoder]:
        """Lazy load cross-encoder reranker."""
        if self._reranker_model is None:
            device = "cuda" if (settings.device == "cuda" and torch.cuda.is_available()) else "cpu"
            try:
                logger.info(f"Loading cross-encoder '{settings.reranker_model}' on {device}")
                self._reranker_model = CrossEncoder(settings.reranker_model, device=device)
            except Exception as e:
                logger.warning(f"Could not load cross-encoder '{settings.reranker_model}': {e}. Falling back to RRF.")
                self._reranker_model = None
        return self._reranker_model

    def search_dense(self, query: str, top_k: int = 20) -> List[Tuple[int, float]]:
        """Dense similarity search using normalized embeddings (cosine similarity)."""
        if self.dense_embeddings is None or len(self.clauses) == 0:
            return []

        model = self._get_embed_model()
        query_emb = model.encode([query], normalize_embeddings=True)
        query_emb = np.array(query_emb[0], dtype=np.float32)

        # Dot product with normalized document embeddings
        scores = np.dot(self.dense_embeddings, query_emb)
        ranked_indices = np.argsort(scores)[::-1][:top_k]
        return [(int(idx), float(scores[idx])) for idx in ranked_indices]

    def search_sparse(self, query: str, top_k: int = 20) -> List[Tuple[int, float]]:
        """Sparse lexical search using BM25Okapi."""
        if self.bm25 is None or len(self.clauses) == 0:
            return []

        query_tokens = tokenize(query)
        scores = self.bm25.get_scores(query_tokens)
        ranked_indices = np.argsort(scores)[::-1][:top_k]
        return [(int(idx), float(scores[idx])) for idx in ranked_indices if scores[idx] > 0]

    def reciprocal_rank_fusion(
        self,
        dense_results: List[Tuple[int, float]],
        sparse_results: List[Tuple[int, float]],
        k: int = 60,
    ) -> List[Tuple[int, float]]:
        """Fuse dense and sparse rankings using RRF formula with k=60."""
        rrf_scores: Dict[int, float] = {}

        # Dense ranks (1-indexed)
        for rank, (doc_idx, _) in enumerate(dense_results, start=1):
            rrf_scores[doc_idx] = rrf_scores.get(doc_idx, 0.0) + (1.0 / (k + rank))

        # Sparse ranks (1-indexed)
        for rank, (doc_idx, _) in enumerate(sparse_results, start=1):
            rrf_scores[doc_idx] = rrf_scores.get(doc_idx, 0.0) + (1.0 / (k + rank))

        sorted_candidates = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        return sorted_candidates

    def rerank(
        self, query: str, candidate_indices: List[int], top_k: int = 5
    ) -> List[Tuple[int, float]]:
        """Rerank candidates using BGE Cross-Encoder."""
        if not candidate_indices:
            return []

        reranker = self._get_reranker()
        if reranker is None:
            # Fallback to candidate order if reranker unavailable
            return [(idx, 1.0 / (i + 1)) for i, idx in enumerate(candidate_indices[:top_k])]

        pairs = [[query, self.clauses[idx]["full_text"]] for idx in candidate_indices]
        try:
            scores = reranker.predict(pairs)
            ranked_pairs = sorted(
                zip(candidate_indices, scores), key=lambda x: x[1], reverse=True
            )
            return [(int(idx), float(score)) for idx, score in ranked_pairs[:top_k]]
        except Exception as e:
            logger.warning(f"Reranker failed: {e}. Returning original candidates.")
            return [(idx, 1.0 / (i + 1)) for i, idx in enumerate(candidate_indices[:top_k])]

    @traceable("search_standards", run_type="retriever")
    def search_standards(self, query: str, top_k: int = 5) -> Dict[str, Any]:
        """End-to-end hybrid retrieval over standards documents."""
        if not self.clauses:
            return {
                "query": query,
                "total_retrieved": 0,
                "evidence_ids": [],
                "clauses": [],
                "error": "Standards index is not loaded. Run scripts/build_index.py first.",
            }

        # 1. Dense retrieval (top 20)
        dense_hits = self.search_dense(query, top_k=20)

        # 2. Sparse retrieval (top 20)
        sparse_hits = self.search_sparse(query, top_k=20)

        # 3. Reciprocal Rank Fusion (k=60)
        rrf_candidates = self.reciprocal_rank_fusion(dense_hits, sparse_hits, k=60)
        top_candidate_indices = [idx for idx, _ in rrf_candidates[:20]]

        # 4. Cross-encoder rerank top 20 candidates down to top_k (default 5)
        reranked = self.rerank(query, top_candidate_indices, top_k=top_k)

        results = []
        for doc_idx, score in reranked:
            c = self.clauses[doc_idx]
            results.append({
                "clause_id": c["clause_id"],
                "clause_title": c["clause_title"],
                "document_title": c["document_title"],
                "section_title": c["section_title"],
                "file_name": c["file_name"],
                "score": round(score, 4),
                "text": c["full_text"],
                "body": c["body"],
            })

        evidence_ids = [r["clause_id"] for r in results]
        return {
            "query": query,
            "total_retrieved": len(results),
            "evidence_ids": evidence_ids,
            "clauses": results,
        }

