"""Offline tests for audit classification and serialization; zero LLM calls."""
import json

from scripts.v31a_baseline_audit import categorize, _json_safe, FakeModel


def test_audit_classification():
    assert categorize("error", "error") == "PASS"
    assert categorize("error", "ok") == "GAP"
    assert categorize("error", "error", extra_ok=False) == "GAP"
    assert categorize("?", "ok") == "REVIEW"


def test_audit_json_never_emits_nan_inf_tokens():
    data = {"x": float("nan"), "nested": [float("inf"), -float("inf")]}
    text = json.dumps(_json_safe(data), allow_nan=False)
    assert json.loads(text) == {"x": "nan", "nested": ["inf", "-inf"]}


def test_fake_model_returns_expected_shape():
    model = FakeModel(score=0.25)
    scores = model.predict_proba(None)
    assert scores.shape == (1, 2)
    assert scores[0, 1] == 0.25
    assert model.calls == 1
