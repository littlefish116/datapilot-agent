WITH eligible_orders AS (
  SELECT order_id FROM orders
  WHERE order_status = 'delivered'
    AND order_purchase_timestamp >= '2018-06-01'
    AND order_purchase_timestamp < '2018-07-01'
), item_counts AS (
  SELECT i.order_id, COUNT(*) AS item_rows
  FROM order_items AS i
  JOIN eligible_orders AS o ON i.order_id = o.order_id
  GROUP BY i.order_id
)
SELECT SUM(CASE WHEN item_rows = 1 THEN 1 ELSE 0 END) AS single_item_orders,
       SUM(CASE WHEN item_rows >= 2 THEN 1 ELSE 0 END) AS multi_item_orders
FROM item_counts
