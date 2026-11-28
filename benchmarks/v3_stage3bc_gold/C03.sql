SELECT p.payment_type,
       COUNT(*) AS payment_rows,
       COUNT(DISTINCT p.order_id) AS distinct_orders,
       ROUND(SUM(p.payment_value), 2) AS total_payment_value
FROM orders AS o
JOIN order_payments AS p ON o.order_id = p.order_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-11-01'
  AND o.order_purchase_timestamp < '2017-12-01'
GROUP BY p.payment_type
ORDER BY total_payment_value DESC, p.payment_type ASC
LIMIT 5
