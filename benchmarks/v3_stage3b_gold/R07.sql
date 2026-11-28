SELECT s.seller_state, COUNT(DISTINCT i.order_id) AS delivered_orders
FROM orders AS o
JOIN order_items AS i ON o.order_id = i.order_id
JOIN sellers AS s ON i.seller_id = s.seller_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-03-01'
  AND o.order_purchase_timestamp < '2017-04-01'
GROUP BY s.seller_state
ORDER BY delivered_orders DESC, s.seller_state ASC
LIMIT 5
