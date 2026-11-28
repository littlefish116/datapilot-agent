SELECT p.payment_type, COUNT(*) AS payment_rows
FROM orders AS o
JOIN order_payments AS p ON o.order_id = p.order_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-04-01'
  AND o.order_purchase_timestamp < '2017-05-01'
GROUP BY p.payment_type
ORDER BY payment_rows DESC, p.payment_type ASC
LIMIT 3
