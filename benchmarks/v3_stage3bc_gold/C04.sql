SELECT p.product_category_name,
       COUNT(*) AS item_rows,
       COUNT(DISTINCT i.order_id) AS distinct_orders,
       ROUND(AVG(i.price), 2) AS average_item_price
FROM orders AS o
JOIN order_items AS i ON o.order_id = i.order_id
JOIN products AS p ON i.product_id = p.product_id
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2018-05-01'
  AND o.order_purchase_timestamp < '2018-06-01'
  AND p.product_category_name IS NOT NULL
GROUP BY p.product_category_name
ORDER BY item_rows DESC, p.product_category_name ASC
LIMIT 5
