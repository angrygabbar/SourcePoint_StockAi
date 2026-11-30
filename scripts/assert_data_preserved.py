#!/usr/bin/env python3
"""Fail if a pre-existing StockAI table or any of its rows were lost."""

from __future__ import annotations

import sys


def read_counts(path: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    with open(path, encoding="utf-8") as source:
        for line in source:
            table, separator, value = line.rstrip("\n").partition("|")
            if not separator:
                raise SystemExit(f"Invalid row-count snapshot in {path}.")
            counts[table] = int(value)
    return counts


before = read_counts(sys.argv[1])
after = read_counts(sys.argv[2])
missing = sorted(before.keys() - after.keys())
lost = sorted((table, count, after.get(table, -1)) for table, count in before.items() if after.get(table, -1) < count)
if missing or lost:
    if missing:
        print("Tables missing after deployment: " + ", ".join(missing), file=sys.stderr)
    for table, previous, current in lost:
        print(f"Row count decreased for {table}: {previous} -> {current}", file=sys.stderr)
    raise SystemExit("StockAI data-preservation verification failed.")

print(f"Verified {len(before)} pre-existing tables have retained all rows.")
new_tables = sorted(after.keys() - before.keys())
if new_tables:
    print("New tables created by application startup: " + ", ".join(new_tables))
