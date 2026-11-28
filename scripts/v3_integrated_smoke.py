"""Pure offline fixture and scorer smoke; no DeepSeek or real Olist access."""
from __future__ import annotations

import sqlite3
from contextlib import closing

from evaluation.v3_integrated_eval import GOLD_FILES, ROOT, MONTH_ANCHORS, load_suite, month_answer_correct


def main() -> int:
    cases, digest = load_suite()
    assert len(cases) == 24 and sum(len(c['turns']) for c in cases) == 33
    print('PASS 冻结题集：24 个场景、33 轮，内容哈希完整；0 DeepSeek 请求')
    # Syntax-only dry check with disposable in-memory schema. Real 5M-VM/3s
    # policy and Olist results are checked with --check on the user's machine.
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.executescript('''
            CREATE TABLE orders(order_id TEXT, customer_id TEXT, order_status TEXT, order_purchase_timestamp TEXT);
            CREATE TABLE customers(customer_id TEXT, customer_state TEXT);
            CREATE TABLE order_items(order_id TEXT, seller_id TEXT);
            CREATE TABLE sellers(seller_id TEXT, seller_state TEXT);
            CREATE TABLE order_payments(order_id TEXT, payment_type TEXT);
        ''')
        for relative in GOLD_FILES:
            sql = (ROOT / relative).read_text(encoding='utf-8-sig')
            conn.execute(sql).fetchall()
    print('PASS Q01–Q04：内存 SQLite 语法试跑正常（不是 V2 原预算 Gold 验收）')
    monthly = {'rows':[{'purchase_month':k, 'delivered_with_dates':v[0],
                         'late_orders':v[1], 'late_rate_pct':v[2]}
                        for k,v in MONTH_ANCHORS.items()]}
    answer = {'answer':'2018年4月，已交付6,798笔，其中延期306笔，延期率4.50%。'}
    assert month_answer_correct(answer,'2018-04',monthly)
    assert not month_answer_correct({'answer':'2017年4月，已交付6,798笔，其中延期306笔，延期率4.50%。'},
                                    '2018-04',monthly)
    print('PASS 上下文年份核验能识别月份串线；测试结束，临时内存库已关闭')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
