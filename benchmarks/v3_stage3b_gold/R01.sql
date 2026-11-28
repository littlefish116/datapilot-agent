SELECT order_status, COUNT(*) AS order_count
FROM orders
WHERE order_purchase_timestamp >= '2017-06-01'
  AND order_purchase_timestamp < '2017-07-01'
GROUP BY order_status
ORDER BY order_count DESC, order_status ASC
