"""Offline regression of newline-only archive portability; no real LLM/data access."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scripts.install_v31a_eol import TARGETS, frozen_preflight, transform


def test_idempotent_crlf_conversion():
    raw_lf = b"{\n  \"question\": \"test\"\n}\n"
    raw_crlf = raw_lf.replace(b"\n", b"\r\n")
    f = lambda b: b.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    assert f(raw_lf) == raw_crlf
    assert f(raw_crlf) == raw_crlf
    assert f(raw_crlf).count(b"\r\r\n") == 0


def test_transform_changes_only_approved_test_lines():
    a = 'path.write_bytes(path.read_bytes().replace(b"\\n", b"\\r\\n"))'
    b = 'dest.write_bytes((ROOT / name).read_bytes().replace(b"\\n", b"\\r\\n"))'
    assert 'replace(b"\\r\\n", b"\\n")' in transform(TARGETS[2], a)
    assert 'replace(b"\\r\\n", b"\\n")' in transform(TARGETS[3], b)


def test_frozen_v2_suite_matches_original_bytes():
    # Original LF suite and Windows CRLF checkout must hash to the *same* frozen
    # digest; a non-newline mutation must fail the comparison.
    from evaluation.v2_holdout_posthoc_audit import frozen_suite_sha256
    from evaluation.v2_holdout_benchmark import SUITE
    raw = SUITE.read_bytes()
    orig = raw.replace(b"\r\n", b"\n")
    want = hashlib.sha256(orig).hexdigest()
    assert frozen_suite_sha256(SUITE) == want
    assert want == frozen_preflight(Path(__file__).resolve().parents[1])[0]


def test_text_mutation_does_not_pass_hash_lock(tmp_path):
    from evaluation.v2_holdout_posthoc_audit import frozen_suite_sha256
    x = tmp_path / "case.json"
    x.write_bytes(b'{"cases": [1]}\n')
    expected = frozen_suite_sha256(x)
    x.write_bytes(b'{"cases": [2]}\r\n')
    assert frozen_suite_sha256(x) != expected
