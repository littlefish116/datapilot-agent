"""Contract tests for isolated dirty-data injection against actual tracked report SQL."""
from contextlib import closing
from scripts.v31a_quality_injection import REPORT_PATHS, build_connection, evaluate, report


def test_all_cases_are_present_and_offline():
    cases = evaluate()
    assert [x["id"] for x in cases] == [f"Q{i:02d}" for i in range(1, 11)]
    assert len({x["id"] for x in cases}) == 10
    assert all(x["result"] in {"PASS", "GAP", "REVIEW"} for x in cases)


def test_expected_baseline_observations():
    by_id = {x["id"]: x for x in evaluate()}
    for cid in ("Q01", "Q02", "Q03", "Q04", "Q06", "Q09", "Q10"):
        assert by_id[cid]["result"] == "PASS", cid
    # These are dynamic diagnostics: once quality handling is added, GAP can become PASS.
    assert by_id["Q05"]["result"] in {"GAP", "PASS"}
    assert by_id["Q07"]["result"] in {"GAP", "PASS"}
    assert by_id["Q08"]["result"] == "REVIEW"


def test_uses_tracked_sql_not_hardcoded_select():
    for path in REPORT_PATHS.values():
        assert path.is_file()
        assert "SELECT" in path.read_text(encoding="utf-8-sig").upper()
    with closing(build_connection()) as db:
        assert report(db, "monthly") == []
        assert report(db, "states") == []
        assert report(db, "categories") == []


def test_in_memory_database_is_isolated():
    with build_connection() as db_a:
        db_a.execute("INSERT INTO customers VALUES('a', 'SP')")
        assert db_a.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1
    with build_connection() as db_b:
        assert db_b.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0
