#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
bug_stats.py
Read bug list from CSV/XLSX, filter by date range, compute release QA stats,
and output JSON for Copilot/agent to draft summaries.

Usage:
  python bug_stats.py --input bugs.csv --from 2026-03-23 --to 2026-03-29 --release "4.1 bits"
  python bug_stats.py --input bugs.xlsx --sheet "Sheet1" --from 2026-03-23 --to 2026-03-29
"""

import argparse
import json
import os
from datetime import datetime
import pandas as pd


# ---------- helpers ----------
def parse_date(s: str):
    """Parse YYYY-MM-DD into pandas Timestamp."""
    if not s:
        return None
    return pd.to_datetime(s, errors="raise").normalize()


def normalize_text(x):
    if pd.isna(x):
        return ""
    return str(x).strip()


def detect_source(found_by: str, tags: str = "", area: str = "") -> str:
    """
    Heuristic mapping. Adjust to match your org's actual fields/keywords.
    Return one of: e2e | manual | bugbash | unknown
    """
    t = " ".join([found_by, tags, area]).lower()

    # common keywords - customize freely
    if any(k in t for k in ["e2e", "automation", "pipeline", "ci", "test run"]):
        return "e2e"
    if any(k in t for k in ["bug bash", "bugbash", "bgbash"]):
        return "bugbash"
    if any(k in t for k in ["manual", "manually", "exploratory"]):
        return "manual"
    return "unknown"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="Path to CSV/XLSX bug list.")
    p.add_argument("--sheet", default=None, help="Excel sheet name (optional).")
    p.add_argument("--from", dest="date_from", required=True, help="Start date YYYY-MM-DD (inclusive).")
    p.add_argument("--to", dest="date_to", required=True, help="End date YYYY-MM-DD (inclusive).")
    p.add_argument("--release", default=None, help="Release/train label to filter or just annotate output.")
    p.add_argument("--out", default=None, help="Output json path (optional). If omitted prints to stdout.")
    return p.parse_args()


# ---------- main ----------
def main():
    args = parse_args()
    path = args.input

    if not os.path.exists(path):
        raise FileNotFoundError(f"Input file not found: {path}")

    date_from = parse_date(args.date_from)
    date_to = parse_date(args.date_to)
    if date_from > date_to:
        raise ValueError("--from must be <= --to")

    # ---- load ----
    ext = os.path.splitext(path)[1].lower()
    if ext in [".xlsx", ".xls"]:
        # requires openpyxl for .xlsx
        df = pd.read_excel(path, sheet_name=args.sheet, engine="openpyxl" if ext == ".xlsx" else None)
    elif ext in [".csv"]:
        df = pd.read_csv(path)
    else:
        raise ValueError("Only .csv/.xlsx/.xls supported")

    # ---- column mapping (CUSTOMIZE HERE) ----
    # Try to map common column names to canonical fields.
    # If your columns differ, edit this mapping.
    colmap_candidates = {
        "id": ["id", "bugid", "work item id", "issue id"],
        "title": ["title", "summary"],
        "priority": ["priority", "sev", "severity", "p0/p1/p2", "p"],
        "created": ["created", "created date", "createddate", "opened", "opened date"],
        "release": ["release", "train", "milestone", "bits"],
        "found_by": ["found by", "foundby", "detected by", "detection", "source"],
        "tags": ["tags", "labels"],
        "area": ["area", "feature", "component"],
    }

    lower_cols = {c.lower(): c for c in df.columns}

    def pick_col(key):
        for cand in colmap_candidates[key]:
            if cand in lower_cols:
                return lower_cols[cand]
        return None

    c_id = pick_col("id")
    c_priority = pick_col("priority")
    c_created = pick_col("created")
    c_release = pick_col("release")
    c_found_by = pick_col("found_by")
    c_tags = pick_col("tags")
    c_area = pick_col("area")

    if c_created is None:
        raise ValueError(
            "Cannot find a created/opened date column. "
            "Please edit colmap_candidates['created'] to match your file."
        )
    if c_priority is None:
        raise ValueError(
            "Cannot find a priority/severity column. "
            "Please edit colmap_candidates['priority'] to match your file."
        )

    # ---- normalize ----
    df["_created"] = pd.to_datetime(df[c_created], errors="coerce").dt.normalize()
    df["_priority"] = df[c_priority].apply(normalize_text).str.upper()
    df["_release"] = df[c_release].apply(normalize_text) if c_release else ""
    df["_found_by"] = df[c_found_by].apply(normalize_text) if c_found_by else ""
    df["_tags"] = df[c_tags].apply(normalize_text) if c_tags else ""
    df["_area"] = df[c_area].apply(normalize_text) if c_area else ""

    # ---- filter by date ----
    in_range = df[(df["_created"] >= date_from) & (df["_created"] <= date_to)].copy()

    # ---- optional filter by release ----
    release_label = args.release.strip() if args.release else None
    if release_label and c_release:
        in_range = in_range[in_range["_release"].str.contains(release_label, case=False, na=False)]

    # ---- compute stats ----
    def count_priority(p):
        # accept formats like "P1", "1", "SEV1" etc; customize if needed
        return in_range[in_range["_priority"].str.contains(p, na=False)].shape[0]

    p1 = count_priority("P1") + in_range[in_range["_priority"].isin(["1", "SEV1", "S1"])].shape[0]
    p2 = count_priority("P2") + in_range[in_range["_priority"].isin(["2", "SEV2", "S2"])].shape[0]

    # sources (heuristic)
    in_range["_source"] = in_range.apply(
        lambda r: detect_source(r["_found_by"], r["_tags"], r["_area"]),
        axis=1
    )
    src_counts = in_range["_source"].value_counts(dropna=False).to_dict()

    # If you need "P2 manual" specifically:
    p2_manual = in_range[(in_range["_source"] == "manual") & (
        in_range["_priority"].str.contains("P2", na=False) | in_range["_priority"].isin(["2", "SEV2", "S2"])
    )].shape[0]

    # Provide a small breakdown list for P1 sources if needed
    p1_rows = in_range[
        (in_range["_priority"].str.contains("P1", na=False)) | (in_range["_priority"].isin(["1", "SEV1", "S1"]))
    ]
    p1_sources = p1_rows["_source"].value_counts(dropna=False).to_dict()

    out = {
        "input": os.path.basename(path),
        "date_from": str(date_from.date()),
        "date_to": str(date_to.date()),
        "release": release_label or "",
        "total_in_range": int(in_range.shape[0]),
        "P1_total": int(p1),
        "P2_total": int(p2),
        "sources_total": {k: int(v) for k, v in src_counts.items()},
        "P2_manual": int(p2_manual),
        "P1_sources": {k: int(v) for k, v in p1_sources.items()},
        "notes": [
            "source detection is keyword-based; adjust detect_source() for your real data.",
            "priority mapping is heuristic; adjust in count_priority() if your file uses different format."
        ]
    }

    text = json.dumps(out, ensure_ascii=False, indent=2)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()