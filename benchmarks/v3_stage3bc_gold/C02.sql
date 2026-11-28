WITH eligible AS (
  SELECT o.order_id, o.customer_id
  FROM orders AS o
  WHERE o.order_status = 'delivered'
    AND o.order_purchase_timestamp >= '2018-04-01'
    AND o.order_purchase_timestamp < '2018-05-01'
), per_order_items AS (
  SELECT i.order_id, COUNT(*) AS n_items
  FROM order_items AS i
  JOIN eligible AS e ON e.order_id = i.order_id
  GROUP BY i.order_id
)
SELECT c.customer_state AS state,
       COUNT(*) AS orders_with_items,
       SUM(CASE WHEN p.n_items >= 2 THEN 1 ELSE 0 END) AS multi_item_orders
FROM eligible AS e
JOIN per_order_items AS p ON p.order_id = e.order_id
JOIN customers AS c ON c.customer_id = e.customer_id
GROUP BY c.customer_state
ORDER BY orders_with_items DESC, state ASC
LIMIT 5
