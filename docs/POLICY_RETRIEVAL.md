# Policy retrieval and the G-10 calibration

`retrieve_policy_clauses(query, category)` answers policy questions only from the 29 fictional VoxCom clauses in `src/voxcare/domain/data/policies.json`, generated from the customer policy document [policy/VOXCOM_CUSTOMER_POLICY.md](policy/VOXCOM_CUSTOMER_POLICY.md) (version 3.0-demo: the project report of November 2026 plus policy table 3.0 of 22 November 2026; `scripts/sync_policy_corpus.py` builds and checks the file).

## Pipeline

1. **Topic filter** — the requested `category` (`SHIPPING`, `INSTALLATION`, `WARRANTY`, `RETURNS`, `ORDERS`, `SUPPORT`, or `ALL`).
2. **Applicability filter** — market, channel, product categories and brands inferred from the query text (`domain/rules.py::product_categories_in`, `brands_in`). A kitchen-appliance installation question never receives the TV/AV installation clause; an LG warranty question never receives the Samsung clause.
3. **Vector search** — Chroma collection `voxcom_policy_v1`, cosine space, `similarity_score = 1 − cosine_distance`, top-k = 3 (`VOXCARE_RAG_TOP_K`). The embedded text is `title + ". " + content_en`; the stored document stays `content_en` verbatim. The collection is rebuilt automatically when the corpus, the embedding model or this recipe changes.
4. **Grounding gate** — when the best score reaches the threshold, the tool returns the clauses at or above it (with corpus metadata and applicability rules); otherwise `INSUFFICIENT_EVIDENCE` with `http: 200`, and the bot speaks the out-of-domain admission (G§7.3), never a fee or a timeline.

The spoken reply reads at most three clauses and the technician condition; the screen shows the full clause text.

## Why the threshold is not 0.70 (G-10)

The design's 0.70 threshold and its demo scores (0.88 / 0.52) belong to an embedding model the design does not name. Similarity scores are not comparable across models, so the threshold was recalibrated for the model this prototype uses.

- **Model:** `all-MiniLM-L6-v2` (Chroma's default ONNX embedding, 384 dimensions, downloaded once, about 80 MB). `VOXCARE_POLICY_EMBEDDING=minilm`.
- **Offline alternative:** a deterministic hashing embedding (`VOXCARE_POLICY_EMBEDDING=hashing`) for tests and machines without the model. It is lexical, not semantic.
- **Labeled set:** `evaluation/policy_calibration.json`, 79 queries — 61 in-domain paraphrases with the expected clause ids (29 added for policy v2.0) and 18 out-of-domain questions. The first two rows are the Scenario 4 and Scenario 5 queries.
- **Method:** `scripts/calibrate_policy_threshold.py` runs the real pipeline above for every query and every candidate threshold. An in-domain query counts as grounded when its best score reaches the threshold and an expected clause is returned; an out-of-domain query counts as refused when nothing reaches the threshold. Accuracy = (grounded + refused) / 79.

### Results (policy v3.0, 29 clauses, measured on 79 queries, 22 November 2026)

| Embedding | Threshold | Accuracy | In-domain grounded | Out-of-domain refused | Correct top-1 clause | Scenario 4 / 5 |
| --- | --- | --- | --- | --- | --- | --- |
| all-MiniLM-L6-v2 | **0.32 (default)** | **0.81** | 56 / 61 | 8 / 18 | 51 / 61 | pass / pass |
| all-MiniLM-L6-v2 | 0.70 (design value) | 0.29 | 5 / 61 | 18 / 18 | 51 / 61 | **fail** / pass |
| hashing | **0.08 (default)** | **0.80** | 52 / 61 | 11 / 18 | 45 / 61 | pass / pass |
| hashing | 0.0827 (best on this set) | 0.81 | 52 / 61 | 12 / 18 | 45 / 61 | pass / pass |
| hashing | 0.09 (v2.0 default) | 0.78 | 50 / 61 | 12 / 18 | 45 / 61 | pass / pass |

The 0.32 MiniLM default is kept: on the 29-clause corpus it is still the best value (0.3214) rounded down to two decimals. The hashing embedding weights words by how many clauses contain them, so the eight new clauses of v3.0 (several of them about warranty) lowered its scores: its default moves from 0.09 to 0.08 by the same rounding rule (best value 0.0827). The labelled set itself is unchanged (no queries for the new clauses yet). Policy v2.0 (21 clauses) measured 0.82 for MiniLM at 0.32 and 0.78 for hashing at 0.09. Full per-query reports: `evaluation/results/policy_calibration_minilm.json` and `…_hashing.json`. Policy v1.0 (9 clauses, 50 queries) also measured 0.82 at the same threshold.

Scenario 4 scores with MiniLM: POL-WAR-001 0.6896, POL-RET-001 0.3766, POL-WAR-004 0.3766. Scenario 5's best score is 0.2716.

### Remaining errors at 0.32 (MiniLM)

- **Missed (6 in-domain):** the short installation questions as before ("Do you set up the TV stand for free?", 0.24; "Will the technician connect the water hoses of my washer?", 0.27; "Is installation free for my washing machine?", 0.30; the copper-pipe question, 0.30) and "Can you tell me about my wife's order?" (0.18; the order path refuses it anyway). "Can I check the box for damage before paying the driver?" now grounds on Clause 1.4 (damage during delivery) rather than 1.2.
- **Wrongly grounded (8 out-of-domain):** the four from v1.0 (extended warranty insurance, concert-ticket refunds, delivery to Cambodia, drone delivery) and four that the larger corpus now attracts: "Can I cancel my membership?" (0.54, Clause 5.3), "Do you sell phones on contract?" (0.40, Clause 5.2), "Do you offer student discounts?" (0.33) and "Is there a loyalty points program?" (0.32, both Clause 5.2). The reply reads a real clause that does not answer the question; no fee or timeline is invented. A bigger corpus makes a single similarity gate leakier; a second-stage relevance check is the next step.

## Reproduce and change

```sh
uv run python scripts/calibrate_policy_threshold.py --embedding minilm          # summary
uv run python scripts/calibrate_policy_threshold.py --embedding minilm --json   # per-query report
```

`VOXCARE_RAG_THRESHOLD` overrides the default for the configured model. Recalibrate after changing the embedding model, the embedded-text recipe, or the corpus. A larger labeled set (and a second-stage check such as a clause-level entailment test) would be needed before quoting these numbers as general retrieval accuracy; they describe this 79-query set only.
