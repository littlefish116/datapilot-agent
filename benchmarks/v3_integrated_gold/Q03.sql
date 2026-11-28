SELECT p.payment_type AS payment_type,
       COUNT(*) AS payment_record_count
FROM orders AS o
JOIN order_payments AS p ON o.order_id = p.order_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2018-02-01'
  AND o.order_purchase_timestamp < '2018-03-01'
GROUP BY p.payment_type
ORDER BY payment_record_count DESC, payment_type ASC
LIMIT 3;
