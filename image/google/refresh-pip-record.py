#!/usr/bin/env python3
"""Record the vendor's relocatable entry points in the rebuilt pip install."""

import base64
import csv
import hashlib
import sys
from pathlib import Path


def update_entry_points(record_path):
    entry_points = {"pip", "pip3", "pip3.14"}
    with record_path.open(newline="") as record:
        rows = list(csv.reader(record))
    for row in rows:
        relative_path = Path(row[0])
        if relative_path.parent != Path("../../../bin") or relative_path.name not in entry_points:
            continue
        launcher = (record_path.parent.parent / relative_path).read_bytes()
        digest = base64.urlsafe_b64encode(hashlib.sha256(launcher).digest()).rstrip(b"=")
        row[1:] = [f"sha256={digest.decode('ascii')}", str(len(launcher))]
        entry_points.remove(relative_path.name)
    if entry_points:
        raise ValueError(f"Missing rebuilt pip entry points: {sorted(entry_points)}")
    with record_path.open("w", newline="") as record:
        csv.writer(record).writerows(rows)


if __name__ == "__main__":
    update_entry_points(Path(sys.argv[1]))
