# PLA Discovery BM25 Replay — 2026-11-26

- Dataset: 100 curated cases from discovery_benchmark_v1.json
- Registry: 476 capability metadata records captured from installed PLA Desktop, registry revision 16
- Retrieval: source ComponentIndex with versioned Discovery Manifests, field-weighted BM25 and exact-alias hybrid scoring
- Search was replayed against a synthetic source registry reconstructed from the captured installed catalog; no provider tools were invoked.

## Results

| Metric | P0 alias baseline | Manifest + BM25 replay |
|---|---:|---:|
| Recall@1 | 65.8% | 78.9% |
| Recall@3 | 81.6% | 96.5% |
| Recall@5 | 81.6% | 100.0% |
| Precision@1 (positive queries) | 76.5% | 91.8% |
| Precision@5 (positive queries) | 19.0% | 23.3% |
| MRR@5 | 0.810 | 0.955 |
| Negative-query false-positive rate | 50.0% (1/2) | 0.0% |

- Recall@3 increased from 81.6% to 96.5%.
- Recall@5 increased from 81.6% to 100.0%.
- MRR@5 increased from 0.810 to 0.955.
- Multi-intent exact coverage@5: 100.0% across 16 multi-label cases.

## Behavioural controls

- Text-only transformations remain in the Skill discovery lane and do not produce local component candidates.
- Explicit no-local-tool informational requests return no local components.
- Negative desktop-UI instructions suppress the computer.desktop candidate while preserving file-management candidates.
- BM25 searches the normalized, field-separated component document; alias matches remain a weighted signal.

## Remaining label review

- No expected component was missed at top-5.

Benchmark labels are curated and not yet a release gate. In particular, component requirements for document extraction and multi-application workflows should be adjudicated before further tuning. The two negative cases are too few to establish a reliable production false-positive rate.

Raw output: discovery_bm25_baseline_20261126.json