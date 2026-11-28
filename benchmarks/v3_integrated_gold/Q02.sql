SELECT c.customer_state AS state,
       COUNT(*) AS order_count
FROM orders AS o
JOIN customers AS c ON o.customer_id = c.customer_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-10-01'
  AND o.order_purchase_timestamp < '2017-11-01'
GROUP BY c.customer_state
ORDER BY order_count DESC, state ASC
LIMIT 5;
