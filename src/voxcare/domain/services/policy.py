"""PolicyService: ``retrieve_policy_clauses(query, category)`` (guide §7.3, design D§4.5, D§8.1).

1. Filter by topic (the category, unless ``ALL``).
2. Filter by applicability inferred from the query text (market, channel,
   product categories, brands, version): a ``KITCHEN`` installation question never
   gets ``POL-INST-001``, an LG warranty question never gets ``POL-WAR-001``.
3. Vector top_k = 3.
4. Highest similarity ≥ threshold → SUCCESS (the clauses at or above the
   threshold); otherwise ``INSUFFICIENT_EVIDENCE`` with ``http: 200``.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from ...storage.vector_store import CLAUSE_VERSION, CORPUS_ID, PolicyVectorStore
from ..enums import ErrorCode
from ..rules import PRODUCT_CATEGORY_TERMS, brands_in, product_categories_in
from .envelope import DEFAULT_TOOL_TIMEOUT_S, error, guarded, success

MISS_MESSAGE = "No fictional demo policy clause matched the inquiry above the grounding threshold."

# A phone caller's first sentence usually opens with a greeting ("Hello, what is…", "Xin chào, …" glossed "hello").
# It carries no policy meaning but pulls the embedding away from every clause, so it is not part of the search.
_OPENING = re.compile(
    r"^\s*(?:(?:hello|hi|hey|good\s+(?:morning|afternoon|evening)|xin\s+chào|chào(?:\s+(?:em|anh|chị|bạn))?|"
    r"al[oô]|a\s+lô)\b[\s,.!]*)+(?:(?:there|voxcare|voxcom)\b[\s,.!]*)?",
    re.IGNORECASE,
)


def search_text(query: str) -> str:
    """The query without an opening greeting; the query itself when nothing else is left."""
    return _OPENING.sub("", query).strip() or query


_INSTALL = re.compile(r"\binstall\w*", re.I)
_FEE_QUESTION = re.compile(
    r"\b(?:free(?:\s+of\s+charge)?|(?:is\s+there\s+)?(?:a|an|any)\s+(?:\w+\s+)?(?:fee|charge|cost)s?|"
    r"(?:does\s+it\s+)?cost\s+(?:anything|extra|money)|charged?|fees?|paid)\b",
    re.I,
)


def _installation_wording(query: str) -> str:
    """ "Is installation free?" in the corpus's own word: the clauses say "complimentary installation", and the
    embedding matched "free" / "is there a fee" too weakly (realistic-call review 2026-11-17)."""
    if not _INSTALL.search(query):
        return query
    return _FEE_QUESTION.sub("complimentary", query, count=1)


def _without_products(query: str) -> str:
    """The query with product and brand names taken out (they are applied as filters already)."""
    stripped = query
    for pattern in PRODUCT_CATEGORY_TERMS.values():
        stripped = pattern.sub(" ", stripped)
    for brand in brands_in(query):
        stripped = re.sub(rf"\b{brand}\b", " ", stripped, flags=re.I)
    stripped = re.sub(r"\b(?:a|an|the|my|for)\s+(?=[?.!,]|$)", " ", stripped, flags=re.I)
    return re.sub(r"\s+", " ", stripped).strip()


class PolicyService:
    def __init__(
        self,
        store: PolicyVectorStore | None,
        *,
        threshold: float,
        top_k: int = 3,
        timeout_s: float = DEFAULT_TOOL_TIMEOUT_S,
    ) -> None:
        self.store = store
        self.threshold = threshold
        self.top_k = top_k
        self.timeout_s = timeout_s

    async def retrieve(self, query: str, category: str) -> dict[str, Any]:
        if self.store is None:
            return error(ErrorCode.SERVICE_ERROR, "The policy index is unavailable.")
        return await guarded(lambda: self._retrieve(query, category), timeout_s=self.timeout_s, system="policy system")

    async def _retrieve(self, query: str, category: str) -> dict[str, Any]:
        assert self.store is not None  # noqa: S101 - checked by retrieve()
        query = _installation_wording(search_text(query))
        product_categories = product_categories_in(query)
        brands = brands_in(query)
        hits = await asyncio.to_thread(
            self.store.query,
            query,
            category=category,
            product_categories=product_categories,
            brands=brands,
            top_k=self.top_k,
        )
        best = max((hit.similarity_score for hit in hits), default=0.0)
        topic_only = _without_products(query) if best < self.threshold else query
        if topic_only != query and len(topic_only.split()) >= 2:
            # "is washing machine installation free?": the product name drowns the topic in the embedding, and the
            # product is already applied as a filter, so the topic words alone are matched once more (same
            # threshold; realistic-call review 2026-11-17)
            retry = await asyncio.to_thread(
                self.store.query,
                topic_only,
                category=category,
                product_categories=product_categories,
                brands=brands,
                top_k=self.top_k,
            )
            retry_best = max((hit.similarity_score for hit in retry), default=0.0)
            if retry_best > best:
                hits, best = retry, retry_best
        applicability = {"product_categories": list(product_categories), "brands": list(brands)}
        if not hits or best < self.threshold:
            return {
                **error(
                    ErrorCode.INSUFFICIENT_EVIDENCE,
                    MISS_MESSAGE,
                    highest_similarity_score=round(best, 4),
                    threshold_required=self.threshold,
                    corpus_id=CORPUS_ID,
                    is_fictional=True,
                ),
                "_applicability": applicability,
                "_candidates": [(hit.clause_id, hit.similarity_score) for hit in hits],
            }
        grounded = [hit for hit in hits if hit.similarity_score >= self.threshold]
        return {
            **success(
                corpus_id=CORPUS_ID,
                is_fictional=True,
                clause_version=CLAUSE_VERSION,
                clauses=[
                    {
                        "clause_id": hit.clause_id,
                        "clause_ref": hit.clause_ref,
                        "category": hit.category,
                        "title": hit.title,
                        "text": hit.text,
                        "similarity_score": hit.similarity_score,
                        "applicability_rules": dict(hit.applicability_rules),
                    }
                    for hit in grounded
                ],
            ),
            "_applicability": applicability,
        }


__all__ = ["MISS_MESSAGE", "PolicyService", "search_text"]
