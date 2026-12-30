# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Approval is tied to the exact inputs. Any later change makes it invalid."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FILES = ("pack.json", "items.csv", "rates.csv", "history.csv", "project.json", "quantities.csv")


def fingerprint(pack_dir, project_dir):
    h = hashlib.sha256()
    for name in FILES:
        base = Path(pack_dir) if name in FILES[:4] else Path(project_dir)
        path = base / name
        data = path.read_bytes() if path.exists() or name != "history.csv" else b""
        h.update(f"{name}:{len(data)}:".encode() + data)
    return h.hexdigest()


def approve(pack_dir, project_dir, by):
    if not by.strip():
        raise ValueError("an approver name is required")
    rec = {"approved_by": by.strip(), "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "fingerprint": fingerprint(pack_dir, project_dir)}
    (Path(project_dir) / "approval.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec


def status(pack_dir, project_dir):
    path = Path(project_dir) / "approval.json"
    if not path.exists():
        return "DRAFT: not approved"
    rec = json.loads(path.read_text(encoding="utf-8"))
    if rec.get("fingerprint") != fingerprint(pack_dir, project_dir):
        return "DRAFT: inputs changed after approval"
    return f"APPROVED by {rec['approved_by']} on {rec['approved_at'][:10]}"
