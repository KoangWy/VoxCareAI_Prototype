"""Policy retrieval (guide §13.3): assert clause ids and threshold behaviour, never exact scores.

Runs with the offline hashing embedding; the same table runs with all-MiniLM-L6-v2
when its ONNX model is already in Chroma's cache (no download inside tests).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from voxcare.domain.services.policy import PolicyService
from voxcare.storage.embeddings import CALIBRATED_THRESHOLDS, create_embedder
from voxcare.storage.vector_store import COLLECTION_NAME, PolicyVectorStore, embedding_text, load_corpus

MINILM_CACHED = (Path.home() / ".cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx/model.onnx").exists()
EMBEDDINGS = [
    "hashing",
    pytest.param("minilm", marks=pytest.mark.skipif(not MINILM_CACHED, reason="MiniLM model not cached")),
]
_STORES: dict[str, PolicyVectorStore] = {}


def _service(name: str) -> PolicyService:
    if name not in _STORES:
        corpus = load_corpus()
        _STORES[name] = PolicyVectorStore(create_embedder(name, [embedding_text(c) for c in corpus["clauses"]])).build()
    return PolicyService(_STORES[name], threshold=CALIBRATED_THRESHOLDS[name])


def test_corpus_is_built_from_the_policy_document_and_every_clause_is_fictional():
    import importlib.util
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "scripts" / "sync_policy_corpus.py"
    spec = importlib.util.spec_from_file_location("sync_policy_corpus", script)
    assert spec is not None and spec.loader is not None
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    built = sync.render(sync.build(sync.DOCUMENT.read_text(encoding="utf-8")))
    assert sync.CORPUS.read_text(encoding="utf-8").replace("\r\n", "\n") == built  # == the policy document
    corpus = load_corpus()
    clauses = corpus["clauses"]
    ids = [c["policy_id"] for c in clauses]
    assert len(ids) == 29 and ids[:2] == ["POL-SHIP-001", "POL-SHIP-002"] and ids[-1] == "POL-SUP-004"
    header = (
        "[Fictional VoxCom Demo Policy v3.0, Market: VN, Language: EN, Channel: Voice CSKH, "
        "Scope: Consumer Electronics]"
    )
    for clause in clauses:
        assert clause["header"] == header and clause["is_fictional"] is True
        assert clause["corpus_id"] == "VOXCOM-DEMO-POLICY-V1" and clause["clause_version"] == "3.0-demo"
        assert clause["category"] in {
            "SHIPPING",
            "INSTALLATION",
            "WARRANTY",
            "RETURNS",
            "ORDERS",
            "SUPPORT",
        }  # never ALL


@pytest.mark.parametrize("embedding", EMBEDDINGS)
async def test_retrieval_table(embedding):
    service = _service(embedding)
    both = await service.retrieve(
        "What is the warranty period for a Samsung refrigerator compressor and can I return it if it has a "
        "manufacturing defect?",
        "ALL",
    )
    cited = [c["clause_id"] for c in both["clauses"]]
    assert cited[0] == "POL-WAR-001" and "POL-RET-001" in cited
    trade_in = await service.retrieve("Do you accept trade-ins for 10-year-old microwave ovens with cash back?", "ALL")
    assert trade_in["error_code"] == "INSUFFICIENT_EVIDENCE" and trade_in["http"] == 200
    assert trade_in["highest_similarity_score"] < trade_in["threshold_required"]
    kitchen = await service.retrieve("Can you install my kitchen oven?", "INSTALLATION")
    assert kitchen["error_code"] == "INSUFFICIENT_EVIDENCE"  # POL-INST-001 excluded by applicability
    assert "POL-INST-001" not in str(kitchen)
    lg = await service.retrieve("What warranty does an LG washer have?", "WARRANTY")
    assert [c["clause_id"] for c in lg["clauses"]] == ["POL-WAR-002"]  # never POL-WAR-001
    warranty = await service.retrieve("How long is the warranty on Panasonic appliances?", "WARRANTY")
    assert "POL-RET-001" not in [c["clause_id"] for c in warranty["clauses"]]  # topic mismatch
    tv_install = await service.retrieve("Is installation free for my TV on a table stand?", "INSTALLATION")
    assert tv_install["outcome"] == "SUCCESS" and tv_install["clauses"][0]["clause_id"] == "POL-INST-001"


async def test_success_carries_the_mandatory_corpus_fields_and_scores_in_range():
    result = await _service("hashing").retrieve(
        "Can I get a 1-for-1 replacement for a defective TV within 30 days?", "RETURNS"
    )
    assert {"corpus_id", "is_fictional", "clause_version", "clauses"} <= set(result)
    for clause in result["clauses"]:
        assert set(clause) >= {"clause_id", "clause_ref", "category", "title", "text", "similarity_score"}
        assert 0.0 <= clause["similarity_score"] <= 1.0
        assert clause["similarity_score"] >= result.get("threshold_required", 0)


async def test_index_down_is_service_error():
    service = PolicyService(None, threshold=0.5)
    result = await service.retrieve("anything", "ALL")
    assert result["error_code"] == "SERVICE_ERROR" and result["http"] == 500


def test_collection_metadata_and_flattened_applicability():
    store = _service("hashing").store
    assert store.collection.name == COLLECTION_NAME
    assert store.collection.metadata["hnsw:space"] == "cosine"
    record = store.collection.get(ids=["POL-INST-001"], include=["metadatas", "documents"])
    metadata = record["metadatas"][0]
    assert metadata["category"] == "INSTALLATION" and metadata["pc_TV_AV"] is True and metadata["pc_KITCHEN"] is False
    assert metadata["brand_ALL"] is True and metadata["is_fictional"] is True
    assert record["documents"][0].startswith("Standard complimentary installation service covers")


@pytest.mark.parametrize("embedding", EMBEDDINGS)
@pytest.mark.parametrize(
    ("query", "category", "clause"),
    [
        ("What happens if the courier cannot reach me for delivery?", "SHIPPING", "POL-SHIP-003"),
        ("Can I change my installation appointment after the technician has left?", "INSTALLATION", "POL-INST-003"),
        ("Is my small LG TV serviced at home or do I bring it in?", "WARRANTY", "POL-WAR-002"),
        ("How long is the Panasonic warranty, does it depend on where it was made?", "WARRANTY", "POL-WAR-003"),
        ("Who decides if my return is approved?", "RETURNS", "POL-RET-003"),
        ("Can the assistant place an order for me?", "ORDERS", "POL-ORD-001"),
        ("Can I cancel my order after it has been shipped?", "ORDERS", "POL-ORD-003"),
        ("Why do you need my phone number before telling me about my order?", "SUPPORT", "POL-SUP-001"),
        ("How do you protect my personal data?", "SUPPORT", "POL-SUP-002"),
    ],
)
async def test_policy_v2_clauses_are_retrieved(embedding, query, category, clause):
    """Clauses added by policy v2.0 (report of November 2026), under their new or existing categories."""
    result = await _service(embedding).retrieve(query, category)
    assert result["outcome"] == "SUCCESS", result
    assert clause in [c["clause_id"] for c in result["clauses"]]


def test_policy_v2_warranty_terms_follow_the_report():
    """Report §4.1.4: LG TVs under 32 inches and refrigerators under 70 litres are carry-in; Panasonic by origin."""
    clauses = {c["policy_id"]: c["content_en"] for c in load_corpus()["clauses"]}
    assert "under 32 inches and refrigerators under 70 liters" in clauses["POL-WAR-002"]
    assert "country of origin" in clauses["POL-WAR-003"] and "24, 36 or 12 months" in clauses["POL-WAR-003"]
    # policy decisions OPD-01..06, decided in policy table 3.0 (22 November 2026)
    assert "within 15 days of delivery" in clauses["POL-RET-002"]  # OPD-01
    assert "the actual time is set by your bank or card issuer" in clauses["POL-RET-004"]  # OPD-02
    assert "does not record a cancellation request for it" in clauses["POL-ORD-003"]  # OPD-03
    assert "Reported within 48 hours of delivery" in clauses["POL-SHIP-004"]  # OPD-05
    assert "take 2 to 6 working days" in clauses["POL-SHIP-003"]  # OPD-06
    assert "quotes the regional freight fee before the order is confirmed" in clauses["POL-SHIP-001"]  # OPD-06


@pytest.mark.skipif(not MINILM_CACHED, reason="MiniLM model not cached")
def test_minilm_keeps_one_onnx_session_and_matches_chroma_default_vectors():
    """SERVICE_TIMEOUT 2026-11-20: Chroma's DefaultEmbeddingFunction reloaded the ONNX model on every query (~0.6 s),
    so policy questions hit the 1.5 s tool timeout twice. The kept, unpadded session must give the same vectors."""
    import time

    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

    embedder = create_embedder("minilm", [])
    texts = ["what if the carrier cannot reach me", "Tủ lạnh bảo hành bao lâu?", "word " * 400]
    reference = DefaultEmbeddingFunction()(texts)
    for ours, theirs in zip(embedder.embed(texts), reference, strict=True):
        assert max(abs(a - float(b)) for a, b in zip(ours, theirs, strict=True)) < 1e-5
    started = time.perf_counter()
    for _ in range(5):
        embedder.embed(["is washing machine installation free?"])
    assert (time.perf_counter() - started) / 5 < 0.25
