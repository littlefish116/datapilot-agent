SELECT COUNT(*) AS valid_delivered_orders,
       SUM(CASE WHEN DATE(order_delivered_customer_date) > DATE(order_estimated_delivery_date)
                THEN 1 ELSE 0 END) AS late_delivered_orders
FROM orders
WHERE order_status = 'delivered'
  AND order_purchase_timestamp >= '2018-02-01'
  AND order_purchase_timestamp < '2018-03-01'
  AND DATE(order_delivered_customer_date) IS NOT NULL
  AND DATE(order_estimated_delivery_date) IS NOT NULL
