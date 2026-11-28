SELECT STRFTIME('%Y-%m', o.order_purchase_timestamp) AS purchase_month,
       COUNT(*) AS valid_delivered_orders,
       SUM(CASE WHEN DATE(o.order_delivered_customer_date) > DATE(o.order_estimated_delivery_date)
                THEN 1 ELSE 0 END) AS late_orders
FROM orders AS o
WHERE o.order_status = 'delivered'
  AND o.order_purchase_timestamp >= '2017-01-01'
  AND o.order_purchase_timestamp < '2018-01-01'
  AND DATE(o.order_delivered_customer_date) IS NOT NULL
  AND DATE(o.order_estimated_delivery_date) IS NOT NULL
GROUP BY STRFTIME('%Y-%m', o.order_purchase_timestamp)
ORDER BY purchase_month ASC
