# Demo Corpus — locations & provenance

Mixed-format document set for the cancellation/reason-extraction demo. All sources public/open.

## Where it lives
- **A40 GPU pod** (`ssh root@<POD_HOST> -p <SSH_PORT>`): `/workspace/cancel-sort-data/`
- **S3-compatible object storage** (Cloudflare R2), bucket `$R2_BUCKET`, under the `cancel-sort/` prefix:
  `r2:$R2_BUCKET/cancel-sort/` — 474 objects, ~23.7 MiB
  - rclone remote `r2` is configured on the pod; credentials are kept out of the repo (env / secrets manager).

## Contents (465 documents, 6 file formats)
| Dir | Format | Source | Count |
|-----|--------|--------|-------|
| cfpb/   | CSV + JSON | CFPB Consumer Complaint Database (hits API, `has_narrative=true`) | 500 rows, ground-truth `issue`/`sub_issue` labels |
| enron/  | EML (RFC822) | CMU CALO Enron corpus | 300 |
| pdf/    | PDF | CUAD commercial contracts (sourced from SEC EDGAR) | 30 |
| html/   | HTML | SEC EDGAR 8-K/10-K/10-Q (AAPL/MSFT/TSLA) | 12 |
| images/ | PNG | FUNSD scanned forms (OCR target) | 120 |

Note: FUNSD substituted for Tobacco3482 (the Tobacco mirror 404'd); both are scanned-form OCR corpora.

## Gotchas learned
- CFPB `?format=json|csv` **ignores `size`** and streams the entire multi-GB DB. Use the
  default hits API (`?size=N&has_narrative=true&no_aggs=true`, no `format=`) → bounded, respects size.
  Parse `data["hits"]["hits"][n]["_source"]`.
- CMU Enron tarball is ~423 MB; extract a sample by streaming tar members (stop at N).

## Regenerate
On the pod under `/workspace/cancel-sort-data/`: `fetch.py` (enron/pdf/html/tobacco),
`derive.py` (CFPB hits JSON → cfpb_500.csv/json), `funsd.py` (scanned images).
Re-sync: `rclone copy /workspace/cancel-sort-data r2:$R2_BUCKET/cancel-sort/`.
