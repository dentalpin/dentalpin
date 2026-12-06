---
module: lab_orders
screen: index
route: /lab-orders
related_endpoints:
  - GET /api/v1/lab_orders/
  - GET /api/v1/lab_orders/{order_id}
  - PATCH /api/v1/lab_orders/{order_id}
related_permissions:
  - lab_orders.read
  - lab_orders.write
related_paths:
  - backend/app/modules/lab_orders/router.py
  - backend/app/modules/lab_orders/frontend/pages/lab-orders/index.vue
last_verified_commit: c84c3c08
---

# Lab work orders

Use **Lab orders** to send work to an external laboratory and track its status.

## Create a lab order

Open **New lab order**, select the patient and laboratory contact, enter the work type, optional tooth/impression/shade details, dates, and notes, then choose **Send order**.

## Track status

Open **Lab orders** to review existing orders. Use the status selector to move an order through `Sent`, `In progress`, `Ready`, `Received`, or `Cancelled`. Choosing `Received` records today as the receipt date; moving the order to any other status removes that date again. Roles without write access see the status as a read-only label.

## See an order's details

Choose **Details** on an order to see everything entered for it: patient, laboratory, work type, tooth/reference, impression, antagonist information, shade, status, sent, expected and received dates, and notes. Empty fields show a dash. The view is read-only; to change an order's status, use the status selector in the list.
