SELECT c.customer_state AS state,
       COUNT(*) AS valid_delivered_orders,
       SUM(CASE WHEN DATE(o.order_delivered_customer_date) > DATE(o.order_estimated_delivery_date)
                THEN 1 ELSE 0 END) AS late_orders
FROM orders AS o
JOIN customers AS c ON o.customer_id = c.customer_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2018-03-01'
  AND o.order_purchase_timestamp < '2018-04-01'
  AND DATE(o.order_delivered_customer_date) IS NOT NULL
  AND DATE(o.order_estimated_delivery_date) IS NOT NULL
GROUP BY c.customer_state
ORDER BY valid_delivered_orders DESC, state ASC
LIMIT 5
