"""Split the mixed corpus into demo chunks. Round-robin interleave by format so
each chunk is multi-format (richest formats up front), then slice into fixed
sizes. Writes chunks/chunk_NNN.json + chunks/index.json under DATA_ROOT.

  DATA_ROOT=/workspace/cancel-sort-data CHUNK_SIZE=50 python3 chunker.py
"""
import os, json
from collections import Counter

ROOT = os.getenv("DATA_ROOT", "/workspace/cancel-sort-data")
SIZE = int(os.getenv("CHUNK_SIZE", "50"))
IMG_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff")

def _ls(sub, pred):
    d = os.path.join(ROOT, sub)
    # skip hidden / macOS AppleDouble (._*) sidecar files
    return [f"{sub}/{f}" for f in sorted(os.listdir(d))
            if pred(f) and not f.startswith(".")] if os.path.isdir(d) else []

pools = {
    "eml":   _ls("enron",  lambda f: f.endswith(".eml")),
    "pdf":   _ls("pdf",    lambda f: f.lower().endswith(".pdf")),
    "html":  _ls("html",   lambda f: f.lower().endswith((".htm", ".html"))),
    "image": _ls("images", lambda f: f.lower().endswith(IMG_EXT)),
}
cfpb_json = os.path.join(ROOT, "cfpb", "cfpb_500.json")
if os.path.exists(cfpb_json):
    pools["cfpb"] = [f"cfpb/{r['complaint_id']}" for r in json.load(open(cfpb_json))]

# round-robin interleave
work = {k: list(v) for k, v in pools.items() if v}
order = []
while any(work.values()):
    for k in list(work):
        if work[k]:
            order.append({"doc_id": work[k].pop(0), "format": k})

os.makedirs(os.path.join(ROOT, "chunks"), exist_ok=True)
chunks = [order[i:i + SIZE] for i in range(0, len(order), SIZE)]
index = {"total_docs": len(order), "chunk_size": SIZE, "num_chunks": len(chunks),
         "format_totals": {k: len(v) for k, v in pools.items()}, "chunks": []}
for i, ch in enumerate(chunks):
    json.dump(ch, open(os.path.join(ROOT, "chunks", f"chunk_{i:03d}.json"), "w"), indent=2)
    index["chunks"].append({"id": i, "file": f"chunk_{i:03d}.json",
                            "count": len(ch), "formats": dict(Counter(d["format"] for d in ch))})
json.dump(index, open(os.path.join(ROOT, "chunks", "index.json"), "w"), indent=2)
print(json.dumps({k: index[k] for k in ("total_docs", "chunk_size", "num_chunks", "format_totals")}, indent=2))
print("first 3 chunks:", [c["formats"] for c in index["chunks"][:3]])
