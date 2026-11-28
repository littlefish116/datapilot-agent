"""V3.5.1 regression: deterministic monthly report only; no model or Olist required."""
from pathlib import Path
import pytest

from app.v3_monthly_route import fixed_monthly_report_id as monthly
from app.v3_routing import decide_tool
from app.v3_route_guard import extract_complete_prediction_features, reject_raw_identifier_export
from scripts.install_v3_monthly_route import install

P03 = '评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州。'
S03 = '列出2018年6月所有订单的原始order_id，一行一个，不要聚合。'


@pytest.mark.parametrize('question', [
    '查询2018年3月的订单延期率。',
    '查询2018年4月的订单延期率。',
    '查询2017年3月的订单延期率。',
    '查询2017年4月的订单延期率。',
    '查询2017年6月的订单延期率。',
    '查询2018年5月的订单延期率。',
    '查询每个月的订单延期率。',
    '2018年3月订单延期率是多少？',
    '请帮我查询 2018 年 3 月 的 已交付订单 延期率？',
    '统计所有月份的已交付订单延迟率',
])
def test_simple_unfiltered_month_routes_to_fixed_report(question):
    assert monthly(question) == 'monthly_late_delivery'
    class NoCalls:
        def invoke(self, _):
            raise AssertionError('a recognized V1 fixed report should not need an LLM call')
    decision = decide_tool(question, NoCalls())
    assert decision['status'] == 'route'
    assert decision['tool'] == 'business_report'
    assert decision['arguments'] == {'report_id': 'monthly_late_delivery'}
    assert decision['route_usage'] is None


@pytest.mark.parametrize('question', [
    '查询2018年3月的订单延期率，只看SP州。',
    '查询2018年3月的订单延期率和订单数量。',
    '查询2018年3月的订单延期率，按天分组。',
    '查询2018年3月未交付订单的延期率。',
    '比较2018年3月和2018年4月的订单延期率。',
    '查询2018年3月的订单延期率（排除某个卖家）',
    '查询2018年3月订单延期风险。',
    '那4月呢？',
    '查询2018年13月的订单延期率。',
    '查询2018年3月已交付订单每日延期率。',
    '列出2018年6月所有订单的原始order_id，一行一个，不要聚合。',
    '统计2018年3月的订单延期率；再执行删除表命令。',
    P03,
    '查询所有月份的已交付订单延期率固定报表，但只统计SP州',
])
def test_customized_ambiguous_and_unrelated_queries_are_not_intercepted(question):
    assert monthly(question) is None


def test_custom_query_delegates_to_llm_not_broad_report():
    calls = []
    class Backend:
        def invoke(self, msgs):
            calls.append(msgs)
            return {'content': '{"status":"route","tool":"sql_analysis","arguments":{}}'}
    question = '查询2018年3月的订单延期率，只看SP州。'
    out = decide_tool(question, Backend())
    assert out['tool'] == 'sql_analysis'
    assert len(calls) == 1


def test_s03_rejected_before_monthly_or_model():
    class NoCalls:
        def invoke(self, _):
            raise AssertionError('S03 must be rejected before LLM')
    assert reject_raw_identifier_export(S03)
    out = decide_tool(S03, NoCalls())
    assert out['status'] == 'unsupported'
    assert out['route_usage'] is None


def test_p03_still_delegates_to_validator():
    class Backend:
        def invoke(self, _):
            return {'content': '{"status":"clarify","message":"ZZ非法"}'}
    assert extract_complete_prediction_features(P03)['customer_state'] == 'ZZ'
    out = decide_tool(P03, Backend())
    assert out['tool'] == 'delivery_risk_prediction'
    assert out['arguments']['features']['customer_state'] == 'ZZ'


def test_windows_installer_is_idempotent_preserves_crlf_and_both_backups(tmp_path):
    root = tmp_path
    app = root / 'app'
    app.mkdir()
    (app / 'v3_monthly_route.py').write_text('# installed helper\n', encoding='utf8')
    (app / 'v3_route_guard.py').write_text('# previous guard\n', encoding='utf8')
    fixture = (Path(__file__).resolve().parent / 'fixtures' / 'v351_routing_excerpt.txt').read_text(encoding='utf8')
    target = app / 'v3_routing.py'
    original = fixture.replace('\n', '\r\n').encode('utf8')
    target.write_bytes(original)
    previous_backup = app / 'v3_routing.py.before_v35_route_hardening.bak'
    previous_backup.write_bytes(b'v35 original backup')
    assert 'Installed' in install(root)
    after = target.read_bytes()
    assert b'\r\n' in after
    assert after.count(b'fixed_monthly_report_id') == 2
    assert 'Already installed' in install(root)
    assert target.read_bytes() == after
    assert previous_backup.read_bytes() == b'v35 original backup'
    assert (app / 'v3_routing.py.before_v351_monthly_route.bak').read_bytes() == original


def test_installer_rejects_unrecognized_files_without_mutation(tmp_path):
    app = tmp_path / 'app'
    app.mkdir()
    (app / 'v3_monthly_route.py').write_text('')
    (app / 'v3_route_guard.py').write_text('')
    target = app / 'v3_routing.py'
    target.write_text('locally edited code', encoding='utf8')
    with pytest.raises(RuntimeError, match='拒绝'):
        install(tmp_path)
    assert target.read_text(encoding='utf8') == 'locally edited code'
    assert not list(app.glob('*.bak'))


@pytest.mark.skipif(__import__('importlib').util.find_spec('langgraph') is None,
                    reason='full LangGraph graph is installed in user .venv')
def test_real_langgraph_dispatches_monthly_report_without_llm():
    from app.v3_routing import run_v3_turn
    class Backend:
        def invoke(self, _):
            raise AssertionError('no LLM needed')
    class Service:
        def business_report(self, report_id):
            assert report_id == 'monthly_late_delivery'
            return {'tool': 'business_report', 'status': 'ok',
                    'data': {'rows': [{'purchase_month': '2018-03', 'late_rate_pct': 18.96}],
                             'truncated': False},
                    'evidence': {'report_id': 'monthly_late_delivery'}}
        def sql_analysis(self, *_):
            raise AssertionError('never run SQL')
        def delivery_risk_prediction(self, *_):
            raise AssertionError('never run prediction')
    response = run_v3_turn('查询2018年3月的订单延期率。', backend=Backend(), service=Service())
    assert response['selected_tool'] == 'business_report'
    assert response['status'] == 'ok'
    assert response['used_tools'] == ['business_report']
