"""Offline V3.1A Stage 1 regression: no DeepSeek, Olist DB or model file."""
import sqlite3
from contextlib import closing

import numpy as np
import pytest
from pydantic import ValidationError

from app.main import EXPECTED_FEATURES, OrderInput, app
from app.v31a_contracts import valid_report_result, valid_sql_execution
from app.v3_tool_service import V3ToolService

BASE = {
    "purchase_month": 7,
    "purchase_weekday": 2,
    "item_count": 2,
    "item_value": 199.9,
    "customer_state": "SP",
}


class Model:
    def __init__(self, score=0.2, *, fail=False):
        self.score, self.fail, self.calls = score, fail, 0

    def predict_proba(self, frame):
        self.calls += 1
        if self.fail:
            raise RuntimeError("SENTINEL_PRIVATE_PATH")
        return np.array([[1 - self.score, self.score]])


def service_with_model(model):
    return V3ToolService(model=model,
                         metadata={"features": list(EXPECTED_FEATURES),
                                   "model_name": "fake_hgb_v31a"})


@pytest.mark.parametrize("field,value", [
    ("purchase_month", True), ("purchase_weekday", False),
    ("item_count", True), ("item_value", True),
    ("item_value", float("inf")), ("item_value", float("-inf")),
    ("item_value", float("nan")),
])
def test_invalid_values_never_reach_model(field, value):
    model = Model()
    result = service_with_model(model).delivery_risk_prediction({**BASE, field: value})
    assert result["status"] == "error"
    assert result["error"]["code"] == "invalid_features"
    assert result["data"] is None
    assert model.calls == 0
    with pytest.raises(ValidationError):
        OrderInput.model_validate({**BASE, field: value})


def test_numeric_string_is_still_permitted_pending_policy_review():
    result = OrderInput.model_validate({**BASE, "item_value": "199.9"})
    assert result.item_value == 199.9


def test_extreme_finite_values_are_not_silently_clipped():
    parsed = OrderInput.model_validate({**BASE, "item_count": 999999999, "item_value": 1e20})
    assert parsed.item_count == 999999999
    assert parsed.item_value == 1e20


@pytest.mark.parametrize("bad", [
    {"rows": [{"n": 1}, 999]},
    {"columns": [123]},
    {"returned_rows": 5},
    {"rows": [{"n": float("inf")}]},
    {"rows": [{"n": float("nan")}]},
    {"truncated": "false"},
    {"returned_rows": True},
])
def test_invalid_sql_response_not_accepted(tmp_path, bad):
    db = tmp_path / "dummy.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE t (n INTEGER)")
    good = {"status": "ok", "columns": ["n"], "rows": [{"n": 1}],
            "returned_rows": 1, "truncated": False}
    execution = {**good, **bad}
    def fake_runner(question, db_path, *, backend):
        return {"status": "ok", "execution": execution}
    result = V3ToolService(db_path=db, sql_backend=object(), sql_runner=fake_runner).sql_analysis("test")
    assert result["status"] == "error"
    assert result["error"]["code"] == "invalid_sql_result"
    assert result["data"] is None


@pytest.mark.parametrize("bad", [
    {"rows": ["not_a_mapping"]},
    {"rows": [{"order_count": float("inf")}]},
    {"rows": [{"order_count": float("nan")}]},
    {"returned_rows": True},
    {"rows": [{"order_count": {"nested": 3}}]},
])
def test_invalid_report_response_not_accepted(bad):
    good = {"report_id": "order_status", "rows": [{"order_count": 1}],
            "returned_rows": 1, "truncated": False}
    raw = {**good, **bad}
    result = V3ToolService(report_runner=lambda _: raw).business_report("order_status")
    assert result["status"] == "error"
    assert result["error"]["code"] == "invalid_report_result"
    assert result["data"] is None


def test_valid_sql_and_report_contracts():
    assert valid_sql_execution({"status": "ok", "columns": ["n"],
                                "rows": [{"n": 1}], "returned_rows": 1,
                                "truncated": False})
    assert valid_report_result({"rows": [{"n": None}], "returned_rows": 1,
                                "truncated": True})


def test_direct_api_rejects_bad_model_scores(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(app.state, "metadata", {"model_name": "fake", "features": list(EXPECTED_FEATURES)}, raising=False)
    monkeypatch.setattr(app.state, "model", Model(score=float("inf")), raising=False)
    # No context manager: avoid the production lifespan / model-file loading.
    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/api/predict", json=BASE)
    assert response.status_code == 503
    assert response.json()["detail"] == "预测模型暂时不可用"
    assert "SENTINEL" not in response.text
