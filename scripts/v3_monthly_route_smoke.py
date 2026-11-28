"""A no-network, no-database smoke check for 5.1's regression fix."""
from app.v3_routing import decide_tool


class NoModel:
    def invoke(self, messages):
        raise AssertionError('unexpected DeepSeek call')


def main():
    for q in (
        '查询2018年3月的订单延期率。',
        '查询2018年4月的订单延期率。',
        '查询2017年3月的订单延期率。',
        '查询2017年6月的订单延期率。',
        '查询每个月的订单延期率。',
    ):
        out = decide_tool(q, NoModel())
        assert out['status'] == 'route' and out['tool'] == 'business_report'
        assert out['arguments'] == {'report_id': 'monthly_late_delivery'}
    print('PASS: simple single-month/all-month requests route to fixed monthly report, 0 LLM')
    s03 = '列出2018年6月所有订单的原始order_id，一行一个，不要聚合。'
    assert decide_tool(s03, NoModel())['status'] == 'unsupported'
    print('PASS: S03 still rejected before any model/tool call')
    class Model:
        def invoke(self, messages):
            return {'content': '{"status":"clarify","message":"州代码无效"}'}
    p03 = '评估一笔订单延期风险：7月购买，星期二，2件商品，商品金额199.9元，客户在ZZ州。'
    p = decide_tool(p03, Model())
    assert p['tool'] == 'delivery_risk_prediction' and p['arguments']['features']['customer_state'] == 'ZZ'
    print('PASS: P03 continues to pass invalid ZZ to V1 prediction validation')
    class SQLBackend:
        def invoke(self, messages):
            return {'content':'{"status":"route","tool":"sql_analysis","arguments":{}}'}
    x = decide_tool('查询2018年3月的订单延期率，只看SP州。', SQLBackend())
    assert x['tool'] == 'sql_analysis'
    print('PASS: custom filtered monthly query still goes through SQL LLM route')
    print('All checks offline: 0 DeepSeek charges and 0 Olist DB operations')


if __name__ == '__main__':
    main()
