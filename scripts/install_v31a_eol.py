"""Repair three Windows-only historical benchmark checks without rewriting any frozen data.

The V2 review locks the original LF bytes of the *text suite*.  The detached
first-run responses and other evidence retain strict byte-for-byte SHA256 checks.
The two V3 tests should convert LF/CRLF idempotently, not produce CRCRLF.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "feat/v3.1-data-quality-ml"

TARGETS = (
    "evaluation/v2_holdout_posthoc_audit.py",
    "tests/test_v2_posthoc_audit.py",
    "tests/test_v3_recovery_challenge.py",
    "tests/test_v3_recovery_holdout.py",
)


def _one(s: str, old: str, new: str, label: str) -> str:
    count = s.count(old)
    if count != 1:
        raise RuntimeError(f"{label}: expected one exact anchor; found {count}. Nothing was modified.")
    return s.replace(old, new, 1)


def transform(rel: str, s: str) -> str:
    """Pure transformation; uses LF internally (caller restores original style)."""
    if rel == TARGETS[0]:
        s = _one(s, "import argparse\n", "import argparse\nimport hashlib\n", "v2 hashlib import")
        anchor = "def _read_verified(path: Path, sha: str):"
        helper = '''def frozen_suite_sha256(path: Path) -> str:
    """Hash only the historical UTF-8 text suite with canonical LF newlines.

    Original response/Gold/score evidence must remain byte-for-byte verified
    by holdout.sha256 in _read_verified; never canonicalize that evidence.
    """
    data = path.read_bytes()
    if b"\\r" in data.replace(b"\\r\\n", b""):
        raise ValueError("冻结题集存在非标准回车字符")
    return hashlib.sha256(data.replace(b"\\r\\n", b"\\n")).hexdigest()


'''
        s = _one(s, anchor, helper + anchor, "v2 suite helper")
        s = _one(s,
                 "if holdout.sha256(suite_path) != review.get('suite_sha256'):",
                 "if frozen_suite_sha256(suite_path) != review.get('suite_sha256'):",
                 "v2 audit suite check")
    elif rel == TARGETS[1]:
        s = _one(s,
                 "self.assertEqual(h.sha256(h.SUITE), self.review['suite_sha256'])",
                 "self.assertEqual(a.frozen_suite_sha256(h.SUITE), self.review['suite_sha256'])",
                 "v2 test suite provenance")
    elif rel == TARGETS[2]:
        s = _one(s,
                 'path.write_bytes(path.read_bytes().replace(b"\\n", b"\\r\\n"))',
                 'path.write_bytes(path.read_bytes().replace(b"\\r\\n", b"\\n").replace(b"\\n", b"\\r\\n"))',
                 "V3.3B-C CRLF test")
    elif rel == TARGETS[3]:
        s = _one(s,
                 'dest.write_bytes((ROOT / name).read_bytes().replace(b"\\n", b"\\r\\n"))',
                 'dest.write_bytes((ROOT / name).read_bytes().replace(b"\\r\\n", b"\\n").replace(b"\\n", b"\\r\\n"))',
                 "V3.3B CRLF test")
    else:
        raise ValueError("Not an approved target: " + rel)
    return s


def frozen_preflight(root: Path) -> tuple[str, str]:
    """Only proceed if checkout suite exactly matches the original frozen LF bytes.

    An actual content edit cannot be excused as a line-ending difference.
    """
    review = json.loads((root / "benchmarks/v2_holdout_posthoc_review_v1.json")
                        .read_text(encoding="utf-8-sig"))
    expected = review["suite_sha256"]
    raw = (root / "benchmarks/v2_holdout_cases.json").read_bytes()
    normalized = raw.replace(b"\r\n", b"\n")
    if b"\r" in normalized:
        raise RuntimeError("V2 suite has stray carriage returns; stop for investigation")
    actual = hashlib.sha256(normalized).hexdigest()
    if actual != expected:
        raise RuntimeError("Frozen V2 suite still differs after newline normalization; refuse changes")
    return expected, hashlib.sha256(raw).hexdigest()


def install(root: Path = ROOT) -> str:
    root = Path(root).resolve()
    expected, raw = frozen_preflight(root)
    original = {}
    replacements = {}
    done = []
    for rel in TARGETS:
        p = root / rel
        old = p.read_bytes()
        text = old.decode("utf-8")
        newline = "\r\n" if b"\r\n" in old else "\n"
        text = text.replace("\r\n", "\n")
        already = (
            (rel == TARGETS[0] and "def frozen_suite_sha256(" in text)
            or (rel == TARGETS[1] and "a.frozen_suite_sha256(h.SUITE)" in text)
            or (rel == TARGETS[2] and 'path.read_bytes().replace(b"\\r\\n", b"\\n")' in text)
            or (rel == TARGETS[3] and '(ROOT / name).read_bytes().replace(b"\\r\\n", b"\\n")' in text)
        )
        if already:
            done.append(rel)
            continue
        patched = transform(rel, text).replace("\n", newline).encode("utf-8")
        original[p] = old
        replacements[p] = patched
    if done:
        if len(done) == len(TARGETS):
            return "Already installed; frozen suite check valid; no changes"
        raise RuntimeError(f"Partial installation detected ({done}); refusing to modify")
    backups = {p: p.with_name(p.name + ".before_v31a_eol.bak") for p in replacements}
    if any(p.exists() for p in backups.values()):
        raise RuntimeError("EOL patch backup exists; refusing to overwrite")
    for p, backup in backups.items():
        backup.write_bytes(original[p])
    changed = []
    try:
        for p, data in replacements.items():
            p.write_bytes(data)
            changed.append(p)
    except Exception:
        for p in changed:
            p.write_bytes(original[p])
        raise
    return ("Installed EOL-only benchmark checks; "
            f"V2 canonical hash {expected[:12]}..., current raw {raw[:12]}...; "
            "4 source/test files patched, original evidence untouched")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    root = args.root.resolve()
    if root == ROOT.resolve():
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=root,
                                capture_output=True, text=True, check=True).stdout.strip()
        if branch != BRANCH:
            raise SystemExit(f"Expected branch {BRANCH}, found {branch}; no edits")
    print(install(root))


if __name__ == "__main__":
    main()
