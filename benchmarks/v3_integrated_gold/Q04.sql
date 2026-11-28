SELECT s.seller_state AS state,
       COUNT(DISTINCT o.order_id) AS distinct_order_count
FROM orders AS o
JOIN order_items AS i ON o.order_id = i.order_id
JOIN sellers AS s ON i.seller_id = s.seller_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2018-06-01'
  AND o.order_purchase_timestamp < '2018-07-01'
GROUP BY s.seller_state
ORDER BY distinct_order_count DESC, state ASC
LIMIT 5;
