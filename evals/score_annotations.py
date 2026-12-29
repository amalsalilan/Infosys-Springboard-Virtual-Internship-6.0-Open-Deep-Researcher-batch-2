"""Compute the unsupported-claim rate from a manually labelled annotation sheet.

    uv run python evals/score_annotations.py evals/results/live-...-annotations.csv
"""

import csv
import sys
from collections import Counter

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
labels = Counter(r["label(supported|partial|unsupported)"].strip().lower() for r in rows)
labelled = sum(labels[k] for k in ("supported", "partial", "unsupported"))
if not labelled:
    sys.exit("No labelled rows yet. Fill the label column first (see evals/README.md).")
print(f"labelled cited sentences: {labelled} (unlabelled: {len(rows) - labelled})")
for k in ("supported", "partial", "unsupported"):
    print(f"{k:12s} {labels[k]:4d}  {labels[k] / labelled:.1%}")
print(f"unsupported-claim rate (unsupported / labelled): {labels['unsupported'] / labelled:.1%}")
