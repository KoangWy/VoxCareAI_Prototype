# Policy sources

The VoxCom customer policy is written once, in English, in [policy/VOXCOM_CUSTOMER_POLICY.md](policy/VOXCOM_CUSTOMER_POLICY.md) (`VOXCOM-DEMO-POLICY-V1`, version `3.0-demo`, 29 clauses, `is_fictional=true`). `scripts/sync_policy_corpus.py --write` turns it into `src/voxcare/domain/data/policies.json`; without `--write` it fails when the two differ (also checked by `tests/test_policy_retrieval.py`). The corpus is loaded by `src/voxcare/storage/vector_store.py`, indexed in the Chroma collection `voxcom_policy_v1`, and served through the `retrieve_policy_clauses` tool.

## Where each clause comes from

Version 3.0 (22 November 2026) applies the approved rows of policy table 3.0 (`VoxCare_Bang_chinh_sach.docx` in Vietnamese, `VoxCom_Policy_Table_EN.docx` in English): the six open policy decisions are decided, eight clauses are new and most others gain concrete terms. Those terms follow the shape of a Vietnamese electronics retailer's published policies (source 6 below); no text was copied and every figure is VoxCom's own fictional demo term. Version 2.0 followed the Specialised Project report (*Báo cáo tổng kết ĐACN*, Group 33, November 2026). Version 1.0 transcribed the nine clauses of design D§8.2 (`02_research/42_voxcare_p1_detailed_design.md`); those texts are kept wherever the report agrees with them.

| Clause | Category | Source | Change |
| --- | --- | --- | --- |
| 1.1 `POL-SHIP-001` | SHIPPING | D§8.2.1; table 3.0 GH-01, GH-02, OPD-06 | v3.0: small-order fee, per-km rule from the nearest warehouse, quote beyond 30 km with free cancellation |
| 1.2 `POL-SHIP-002` | SHIPPING | D§8.2.1; table 3.0 GH-03, GH-04, GH-07 | v3.0: undeclared floors, crane or hoist option, no removal of doors or railings |
| 1.3 `POL-SHIP-003` | SHIPPING | Table 4.1 (B4 carriers), Fig. 5.6 (delivery_failed, 3 attempts → returned), CN2 null-ETA line, OPD-06; table 3.0 GH-05, GH-06 | new in v2.0; v3.0: 2 to 6 working days beyond 30 km |
| 1.4 `POL-SHIP-004` | SHIPPING | UC-10 (issues during delivery), OPD-05; table 3.0 GH-08 | new in v2.0; v3.0: refuse or replace at delivery, 48-hour report with photos, voucher alternative |
| 2.1 `POL-INST-001` | INSTALLATION | D§8.2.2; table 3.0 LD-01 | v3.0: wall-mounted air conditioners added |
| 2.2 `POL-INST-002` | INSTALLATION | D§8.2.2; table 3.0 LD-02 | v3.0: points to the price list in 2.4 |
| 2.3 `POL-INST-003` | INSTALLATION | UC-08/UC-09 view notes (eligible groups, valid slots, no technician choice, fee before confirmation, changes stop when the technician departs), US-A07 (no clash with delivery); table 3.0 LD-03, LD-06 | new in v2.0; v3.0: customer responsibilities |
| 2.4 `POL-INST-004` | INSTALLATION | table 3.0 LD-04, table 2b (site survey, removal, relocation, auxiliary price list) | **new in v3.0** |
| 2.5 `POL-INST-005` | INSTALLATION | table 3.0 LD-05 (workmanship warranty) | **new in v3.0** |
| 3.1 `POL-WAR-001` | WARRANTY | D§8.2.3; §4.1.4 (Samsung 24 months at home) | unchanged |
| 3.2 `POL-WAR-002` | WARRANTY | §4.1.4: LG 24 months at home; TVs under 32 inches and refrigerators under 70 L are carried in | **carry-in rule added** |
| 3.3 `POL-WAR-003` | WARRANTY | §4.1.4: Panasonic by country of origin, 24/36/12 months | **general period now by origin** (v1.0: 24 months, 12 for select TV/audio) |
| 3.4 `POL-WAR-004` | WARRANTY | UC-16 notes (verified access, eligible product, acceptance is not approval), FR-09 (≤ 3 questions, then handoff); table 3.0 BH-04 | new in v2.0; v3.0: VoxCom is the single contact |
| 3.5 `POL-WAR-005` | WARRANTY | table 3.0 BH-05 (repair time in the first 12 months) | **new in v3.0** |
| 4.1 `POL-RET-001` | RETURNS | D§8.2.4; Fig. 5.6 (RMA within 30 days); table 3.0 DT-01, DT-02 | v3.0: refund when no same model is in stock |
| 4.2 `POL-RET-002` | RETURNS | D§8.2.4; OPD-01; table 3.0 DT-03, DT-05 | v3.0: change-of-mind returns within 15 days with a 10% / 20% fee |
| 4.3 `POL-RET-003` | RETURNS | UC-13/14/15 notes (VoxCom decides; no money movement by the assistant), FR-10, Fig. 5.4 (RMA after certification) | new in v2.0 |
| 4.4 `POL-RET-004` | RETURNS | OPD-02; table 3.0 HT-01, HT-02, HT-03 (refund times by payment method) | **new in v3.0** |
| 4.5 `POL-RET-005` | RETURNS | table 3.0 DT-04, table 4b (fees from month 2 to month 12) | **new in v3.0** |
| 4.6 `POL-RET-006` | RETURNS | table 3.0 DT-06, DT-08 (accessories, gifts, exclusions) | **new in v3.0** |
| 4.7 `POL-RET-007` | RETURNS | table 3.0 DT-07 (showroom display units) | **new in v3.0** |
| 5.1 `POL-ORD-001` | ORDERS | supervisor feedback 2026-09-21/28 (the assistant does not place orders), OPD-02 payment methods; table 3.0 TT-01, TT-03 | new in v2.0; v3.0: payment terms |
| 5.2 `POL-ORD-002` | ORDERS | FR-01 (values at call time), FR-SEC-01 (no bulk stock), DR-08 (voucher conditions), D§9.1 (retired codes); table 3.0 TT-03 | new in v2.0; v3.0: voucher rules |
| 5.3 `POL-ORD-003` | ORDERS | rule R4 (cancellable states), OPD-03, UC-20 (preview with fee); table 3.0 HD-03 | new in v2.0; v3.0: refusing at the door |
| 5.4 `POL-ORD-004` | ORDERS | rule R3, FR-05/FR-07, UC-20/21/22 notes | new |
| 6.1 `POL-SUP-001` | SUPPORT | rules R1/R2, threats T1/T2/T4 (Table 5.8), OPD-04 (OTP in production); table 3.0 BM-02 | new in v2.0; v3.0: SMS one-time code |
| 6.2 `POL-SUP-002` | SUPPORT | §4.1.4 legal constraints (Law 91/2025/QH15, Decree 356/2025/ND-CP), §5.3.10 third parties, NFR-05; table 3.0 BM-07 | new in v2.0; v3.0: data residency |
| 6.3 `POL-SUP-003` | SUPPORT | CN4, AD-06 (recorded handoff, no live transfer), §4.1.4 transparency | new in v2.0 |
| 6.4 `POL-SUP-004` | SUPPORT | table 3.0 CS-01 (contact channels and hotline hours), AI-01 | **new in v3.0** |

Stored categories are `SHIPPING`, `INSTALLATION`, `WARRANTY`, `RETURNS`, `ORDERS` and `SUPPORT`; `ALL` is accepted only as the retrieval parameter, never stored. Brand and product scoping lives in each clause's marker (`applicability_rules`).

**Policy decisions.** The six OPD questions of report Table 5.9 were open until v2.0. Policy table 3.0 decided them on 22 November 2026: OPD-01 change-of-mind returns (Clause 4.2), OPD-02 refund times (Clause 4.4), OPD-03 cancelling after hand-over (Clause 5.3), OPD-04 the SMS one-time code (Clause 6.1), OPD-05 cosmetic transit damage (Clause 1.4) and OPD-06 deliveries beyond 30 km (clauses 1.1 and 1.3). The fixed lines `copy.OPD_01` to `OPD_06` (and their `copy_vi` twins) state the decided terms and still answer those questions before any retrieval. The Vietnamese mirror `policies_vi.json` carries the same 29 clauses with the same numbers (`tests/test_languages.py`).

**Transparency.** Report §4.1.4 asks the assistant to say it is automated at the start of a call. Every session opens with `copy.GREETING` ("Hello, this is VoxCare, VoxCom's automated voice assistant…"): shown on screen when the session starts, spoken by the voice path the first time the microphone opens (`VOXCARE_VOICE_GREETING=on`), or read aloud when the caller first clicks into the text box. Clause 6.3 states this.

## Retrieval honesty

Retrieval follows the design's vector pipeline (topic filter, applicability filter, top-k = 3, similarity gate). The gate is calibrated for the embedding model actually used (0.32 for all-MiniLM-L6-v2, measured on 50 queries), not the design's 0.70, whose model is unnamed (G-10); see [POLICY_RETRIEVAL.md](POLICY_RETRIEVAL.md). Below the gate the tool returns `INSUFFICIENT_EVIDENCE` (http 200) and the bot admits it has no matching clause.

## Verified external sources (shape/scope only)

The external sources below only verify the shape of real-world information and warn against importing another seller's terms as VoxCom terms. No external text was copied into the fictional corpus:

1. **Vietnam Consumer Protection Law 19/2023/QH15**, National Legal Database, active from 2024-07-01: <https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=161263&Keyword=>. Article 30: warranty follows parties' agreement or mandatory law; if offered, business must publicly announce policy, including time, scope, method and exclusions. Supports asking for the applicable published policy and evidence; does not establish a general change-of-mind return entitlement. The prototype states no legal conclusion.
2. **Samsung Vietnam product warranty**: <https://www.samsung.com/vn/support/warranty/>. Date-tiered inverter component terms motivate the `POL-WAR-001` purchase-date tiering; exact model/date and authoritative manufacturer evidence are still required per query.
3. **LG Vietnam warranty center**: <https://www.lg.com/vn/tro-giup/bao-hanh/>. Product/component-specific terms (e.g. 10-year entries for selected washer motors / refrigerator compressors); no general 24-month duration for every LG device. Corpus retrieval requires exact model/date evidence and states no LG duration without it.
4. **Panasonic Vietnam product warranty periods**: <https://www.panasonic.com/vn/support/product-warranty-period.html>. Product/origin/evidence distinctions; no general duration was copied into the fictional fixture.
5. **GHN developer docs**, official carrier API docs: <https://developer.ghn.vn/vi>. Delivery status/date is dynamic carrier/OMS evidence; fee/ETA cannot be inferred from policy prose. No GHN statuses, prices, or service promises are presented as VoxCom policy.

6. **Điện Máy Xanh published policies**, used for v3.0 as a model of which terms a Vietnamese electronics retailer publishes (fee tiers, refund times by payment method, auxiliary price lists); nothing was copied and VoxCom's figures are its own: <https://www.dienmayxanh.com/giao-hang>, <https://www.dienmayxanh.com/kinh-nghiem-hay/chinh-sach-giao-hang-lap-dat-1261528>, <https://www.dienmayxanh.com/bao-hanh-doi-tra>, <https://www.dienmayxanh.com/kinh-nghiem-hay/chinh-sach-bao-hanh-doi-tra-tivi-tu-lanh-may-lanh-777579>, <https://www.dienmayxanh.com/thanh-toan>, <https://www.dienmayxanh.com/dieu-khoan-su-dung>.

`POL-RET-001` keeps its 30-day term only as an explicit fictional test condition, conditioned on verified delivery evidence and authorized technician assessment — not a statutory cooling-off period, actual VoxCom promise, or approval. Since v3.0 the policy states the change-of-mind, fee and refund-time terms itself (clauses 4.2, 4.4 and 4.5); the assistant quotes what a clause says and never decides an outcome.
