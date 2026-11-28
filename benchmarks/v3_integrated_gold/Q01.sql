SELECT DATE(order_purchase_timestamp) AS purchase_day,
       COUNT(*) AS order_count
FROM orders
WHERE order_status = 'delivered'
  AND order_purchase_timestamp >= '2018-06-01'
  AND order_purchase_timestamp < '2018-07-01'
GROUP BY DATE(order_purchase_timestamp)
ORDER BY order_count DESC, purchase_day ASC
LIMIT 5;
