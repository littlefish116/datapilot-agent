SELECT c.customer_state AS state, COUNT(*) AS delivered_orders
FROM orders AS o
JOIN customers AS c ON o.customer_id = c.customer_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-09-01'
  AND o.order_purchase_timestamp < '2017-10-01'
GROUP BY c.customer_state
ORDER BY delivered_orders DESC, state ASC
LIMIT 5
