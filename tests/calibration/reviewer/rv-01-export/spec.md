# CSV export of orders

Operators of the shop admin want to download orders as CSV for their accountant.

R1: The orders page gets an "Export CSV" button that downloads the orders currently matched by the page's filters.
R2: One row per order with columns: order id, created at, customer email, item count, total, currency, status.
R3: Totals are written in the order's own currency with two decimal places.
R4: Exports larger than 50,000 rows run in the background; the operator gets an email with a download link when the file is ready.
R5: The download link works for 7 days.
R6: Only users with the `orders:read` permission see the button.
R7: Dates are written in ISO 8601.
