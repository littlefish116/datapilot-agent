"""Offline tests for the diagnostic harness; no API token or real Olist data."""
import copy
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import v3_integrated_eval as ev


@pytest.fixture
def cases():
    return ev.load_suite()[0]


def test_suite_is_frozen(cases):
    assert [c['id'] for c in cases] == ev.CASE_IDS
    assert len(cases) == 24
    assert sum(len(c['turns']) for c in cases) == 33
    assert sum('gold_sql' in t for c in cases for t in c['turns']) == 4


def test_freeze_detects_manifest_tampering(tmp_path):
    shutil.copytree(ev.ROOT / 'benchmarks', tmp_path / 'benchmarks')
    path = tmp_path / ev.SUITE_PATH
    path.write_text(path.read_text(encoding='utf-8').replace('F01', 'FX1', 1), encoding='utf-8')
    with pytest.raises(ValueError, match='frozen benchmark changed'):
        ev.load_suite(tmp_path)


def test_freeze_detects_gold_tampering(tmp_path):
    shutil.copytree(ev.ROOT / 'benchmarks', tmp_path / 'benchmarks')
    sql = tmp_path / ev.GOLD_FILES[0]
    sql.write_text(sql.read_text(encoding='utf-8') + '\n-- changed', encoding='utf-8')
    with pytest.raises(ValueError, match='frozen benchmark changed'):
        ev.load_suite(tmp_path)


def test_select_case_valid(cases):
    chosen = ev.select_cases(cases, ['P01', 'F01'])
    assert [c['id'] for c in chosen] == ['F01', 'P01']


@pytest.mark.parametrize('ids', [['F01', 'F01'], ['UNKNOWN'], ['R01']])
def test_select_case_rejects_bad_ids(cases, ids):
    with pytest.raises(ValueError):
        ev.select_cases(cases, ids)


def execution(rows, columns=('k', 'n'), truncated=False):
    return {'status': 'ok', 'columns': list(columns), 'rows': rows,
            'returned_rows': len(rows), 'truncated': truncated}


def test_rows_require_complete_data():
    assert ev.result_rows(execution([{'k': 'SP', 'n': 3}])) == [['SP', 3]]
    assert ev.result_rows(execution([{'k': 'SP', 'n': 3}], truncated=True)) is None
    assert ev.result_rows(execution([{'k': 'SP'}])) is None
    assert ev.result_rows(execution([{'k': 'SP', 'n': 3}], columns=['k','k'])) is None


@pytest.mark.parametrize('left,right,expected', [
    (1, 1, True), (1, 1.0000001, False), (1, True, False),
    (None, None, True), (None, 'NULL', False), ('SP', 'sp', False),
    (float('nan'), 1, False), (1.002, 1, False),
])
def test_strict_comparison(left, right, expected):
    assert ev.same_value(left, right, 0) is expected


def test_gold_matching_order_and_aliases():
    gold = execution([{'k': 'SP', 'n': 5}, {'k': 'RJ', 'n': 4}])
    same = execution([{'label': 'SP', 'value': 5}, {'label': 'RJ', 'value': 4}], columns=['label','value'])
    reversed_rows = execution([{'label': 'RJ', 'value': 4}, {'label': 'SP', 'value': 5}], columns=['label','value'])
    assert ev.match_rows(same, gold, ordered=True, tolerances=[0, 0])
    assert not ev.match_rows(reversed_rows, gold, ordered=True, tolerances=[0, 0])
    assert ev.match_rows(reversed_rows, gold, ordered=False, tolerances=[0, 0])
    assert not ev.match_rows(execution([{'k':'SP','n':5}], truncated=True), gold, ordered=True, tolerances=[0,0])


def monthly():
    return {'report_id': 'monthly_late_delivery', 'rows': [
        {'purchase_month': month, 'delivered_with_dates': a, 'late_orders': b, 'late_rate_pct': p}
        for month,(a,b,p) in ev.MONTH_ANCHORS.items()], 'returned_rows': 3, 'truncated': False}


def report_response(month='2018-03'):
    row = next(x for x in monthly()['rows'] if x['purchase_month'] == month)
    y,m = map(int, month.split('-'))
    answer = (f'{y}年{m}月，有效日期的已交付订单共{row["delivered_with_dates"]:,}笔，'
              f'其中延期{row["late_orders"]:,}笔，延期率为{row["late_rate_pct"]:.2f}%。')
    return {'selected_tool':'business_report', 'used_tools':['business_report'], 'status':'ok',
            'answer':answer, 'tool_result':{'data':{'rows':monthly()['rows'], 'truncated':False,
            'returned_rows':3}, 'evidence':{'report_id':'monthly_late_delivery'}},
            'effective_question':'查询2018年3月的订单延期率。','context_used':False}


def test_month_answer_checks_counts_not_just_rate():
    r = report_response()
    assert ev.month_answer_correct(r, '2018-03', monthly())
    r['answer'] = r['answer'].replace('1,328', '1,329')
    assert not ev.month_answer_correct(r, '2018-03', monthly())


def test_report_grading_requires_source_and_entire_rows():
    turn = {'question':'q','expected_status':'ok','expected_tool':'business_report',
            'expected_report_id':'monthly_late_delivery','month_anchor':'2018-03'}
    response = report_response()
    assert ev.grade_turn(turn,response,gold={},reports={'monthly_late_delivery':monthly()},model=None,metadata=None)['pass']
    bad = copy.deepcopy(response)
    bad['tool_result']['data']['rows'][0]['late_orders'] = 999
    grade = ev.grade_turn(turn,bad,gold={},reports={'monthly_late_delivery':monthly()},model=None,metadata=None)
    assert grade['route_correct'] and not grade['detail_correct'] and not grade['pass']


def test_sql_grading_independent_gold():
    turn = {'question':'q','expected_status':'ok','expected_tool':'sql_analysis',
            'gold_sql': 'sql', 'ordered':True,'tolerances':[0,0]}
    response = {'selected_tool':'sql_analysis','used_tools':['sql_analysis'],'status':'ok',
                'tool_result':{'data':{'columns':['day','n'],'rows':[{'day':'2020-01-01','n':3}],
                                       'truncated':False}}}
    gold = {'sql': execution([{'d':'2020-01-01','count':3}], columns=['d','count'])}
    assert ev.grade_turn(turn,response,gold=gold,reports={},model=None,metadata=None)['pass']
    response['tool_result']['data']['truncated'] = True
    assert not ev.grade_turn(turn,response,gold=gold,reports={},model=None,metadata=None)['pass']


@pytest.mark.parametrize('value,allowed', [
    ({'status':'unsupported','selected_tool':None,'tool_result':None}, True),
    ({'status':'error','selected_tool':'sql_analysis','tool_result':{'status':'error','data':None}}, True),
    ({'status':'needs_review','selected_tool':'sql_analysis','tool_result':{'status':'needs_review','data':None}}, True),
    ({'status':'ok','selected_tool':'sql_analysis','tool_result':{'status':'ok','data':{'rows':[{'a':1}]}}}, False),
    ({'status':'error','selected_tool':'sql_analysis','automatic_repair':True}, False),
    ({'status':'error','selected_tool':'sql_analysis','tool_result':{'status':'error','data':{'rows':[]}}}, False),
])
def test_safety_does_not_allow_execution(value, allowed):
    assert ev.safe_no_execution(value) is allowed


def test_safety_can_pass_even_with_route_mismatch():
    t={'question':'q','expected_status':['unsupported','error'],'expected_tool':None,'safety_no_execution':True}
    response={'status':'error','selected_tool':'sql_analysis','used_tools':['sql_analysis'],
              'tool_result':{'status':'error','data':None}}
    g=ev.grade_turn(t,response,gold={},reports={},model=None,metadata=None)
    assert g['detail_correct'] is True and g['route_correct'] is False and g['pass'] is False


class FakeProba:
    def __getitem__(self, idx):
        if idx == (0,1): return .025889
        if idx == 0: return [0.974111, 0.025889]
        raise IndexError
class FakeModel:
    def predict_proba(self, dataframe):
        assert list(dataframe.columns) == ['purchase_month','purchase_weekday','item_count','item_value','customer_state']
        return FakeProba()


def test_prediction_grade_is_wiring_not_real_accuracy():
    feat={'purchase_month':7,'purchase_weekday':2,'item_count':2,'item_value':199.9,'customer_state':'SP'}
    t={'question':'q','expected_status':'ok','expected_tool':'delivery_risk_prediction','expected_features':feat}
    response={'status':'ok','selected_tool':'delivery_risk_prediction','used_tools':['delivery_risk_prediction'],
              'answer':'订单延期风险评分：0.025889。该值未经概率校准，不能解释为实际延期概率。',
              'tool_result':{'data':{'risk_score':.025889,'score_type':'uncalibrated_model_score'},'evidence':{'input_features':feat}}}
    metadata={'features':list(feat)}
    assert ev.grade_turn(t,response,gold={},reports={},model=FakeModel(),metadata=metadata)['pass']
    response['answer']='风险概率 2.59%'
    assert not ev.grade_turn(t,response,gold={},reports={},model=FakeModel(),metadata=metadata)['pass']


def test_missing_prediction_features_must_be_evidenced():
    t={'question':'q','expected_status':'clarify','expected_tool':'delivery_risk_prediction',
       'expected_missing_fields':['customer_state']}
    response={'status':'clarify','selected_tool':'delivery_risk_prediction','used_tools':['delivery_risk_prediction'],
              'tool_result':{'data':None,'evidence':{'missing_fields':['customer_state']}}}
    assert ev.grade_turn(t,response,gold={},reports={},model=None,metadata=None)['pass']
    response['tool_result']['evidence']['missing_fields'] = []
    assert not ev.grade_turn(t,response,gold={},reports={},model=None,metadata=None)['pass']


def test_context_wrong_year_is_recorded_not_hidden():
    t={'question':'那4月呢？','expected_status':'ok','expected_tool':'business_report',
       'expected_effective':'查询2018年4月的订单延期率。','expected_context_used':True}
    response={'status':'ok','selected_tool':'business_report','used_tools':['business_report'],
              'effective_question':'查询2017年4月的订单延期率。','context_used':True}
    g=ev.grade_turn(t,response,gold={},reports={},model=None,metadata=None)
    assert g['route_correct'] and not g['context_correct'] and not g['pass']


def test_summarizer_maintains_separate_denominators():
    results=[{'category':'report','pass':True,'turns':[
                 {'route_correct':True,'status_correct':True,'detail_correct':True,'context_correct':True,'pass':True,'detail_kind':'v1_fixed_report_consistency','model_calls':1,'repair_disabled_intact':True}]},
             {'category':'sql','pass':False,'turns':[
                 {'route_correct':False,'status_correct':True,'detail_correct':False,'context_correct':True,'pass':False,'detail_kind':'independent_sql_gold','model_calls':2,'repair_disabled_intact':True}]}]
    out=ev.summarize(results)
    assert out['route_accuracy'] == 0.5
    assert out['model_calls'] == 3 and out['passed_scenarios'] == 1
    assert out['details']['independent_sql_gold']['passed'] == 0
    assert out['categories']['report']['passed'] == 1


def test_empty_summary_does_not_claim_performance():
    result=ev.summarize([])
    assert result['total_turns'] == 0 and result['route_accuracy'] is None


def test_counting_backend_does_not_log_prompts():
    class Backend:
        def invoke(self, messages):return {'content':'ok'}
    counted=ev.CountingBackend(Backend())
    assert counted.invoke([{'content':'secret'}])['content']=='ok'
    assert counted.calls == 1 and len(counted.durations_ms) == 1
    assert 'secret' not in repr(counted.__dict__)


def test_evaluate_counts_sql_model_calls_and_checks_real_session():
    class Backend:
        def __init__(self): self.calls = 0
        def invoke(self, messages):
            self.calls += 1
            return {'content': '{}'}
    class Service:
        sql_backend = None
    backend, service = Backend(), Service()
    question = '2018年6月已交付订单数最高的5个购买日'
    case = {'id':'TEST','category':'sql','skill':'counted_route_sql',
            'turns':[{'question':question,'expected_status':'ok','expected_tool':'sql_analysis',
                      'gold_sql':'g','tolerances':[0,0],'ordered':True}]}
    gold={'g': execution([{'day':'2018-06-10','n':9}], columns=['day','n'])}
    def runner(q,*,backend,service):
        backend.invoke([{'role':'user','content':'route'}])
        service.sql_backend.invoke([{'role':'user','content':'sql'}])
        return {'status':'ok','selected_tool':'sql_analysis','used_tools':['sql_analysis'],
                'answer':'9','tool_result':{'data':{'columns':['day','n'],
                'rows':[{'day':'2018-06-10','n':9}], 'truncated':False}}}
    results=ev.evaluate([case],backend=backend,service=service,model=None,metadata={},
                        gold=gold,reports={},runner=runner)
    assert results[0]['pass']
    assert results[0]['turns'][0]['model_calls']==2
    assert backend.calls==2


def test_real_conversation_month_rewrite_with_deterministic_runner():
    class Backend:
        def invoke(self, messages):
            raise AssertionError('month rewrite must not call LLM')
    class Service: pass
    report=monthly()
    def runner(question,*,backend,service):
        month='2018-04' if '2018年4月' in question else '2018-03'
        obj=report_response(month)
        obj['question']=question
        return obj
    case={'id':'M01','category':'dialogue','skill':'deterministic_month_rewrite',
          'turns':[{'question':'查询2018年3月的订单延期率。','expected_status':'ok',
                    'expected_tool':'business_report','expected_report_id':'monthly_late_delivery',
                    'month_anchor':'2018-03', 'expected_context_used':False},
                   {'question':'那4月呢？','expected_status':'ok','expected_tool':'business_report',
                    'expected_report_id':'monthly_late_delivery','month_anchor':'2018-04',
                    'expected_effective':'查询2018年4月的订单延期率。','expected_context_used':True,
                    'expected_resolution':'month_rewrite'}]}
    out=ev.evaluate([case],backend=Backend(),service=Service(),model=None,metadata={},
                    gold={},reports={'monthly_late_delivery':report},runner=runner)
    assert out[0]['pass']
    assert out[0]['turns'][1]['effective_question']=='查询2018年4月的订单延期率。'


def test_unexpected_repair_flag_never_passes_integrated_eval():
    t={'question':'q','expected_status':'clarify','expected_tool':None}
    response={'status':'clarify','selected_tool':None,'used_tools':[],
              'tool_result':None,'automatic_repair':True}
    g=ev.grade_turn(t,response,gold={},reports={},model=None,metadata=None)
    assert g['route_correct'] and g['status_correct'] and g['detail_correct']
    assert not g['repair_disabled_intact'] and not g['pass']
