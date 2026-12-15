# BeinSystems ERP sales-order pilot

- Use the existing **Integrations → BeinSystems ERP** card. The owner enters the API URL, integration token and branch UUID. Do not switch the primary CRM for this rollout or paste the token in project communications.
- Obtain an ERP test branch, warehouse, customer (Partner) and one active product. Grant only the stock/catalogue/partner reads and sales order create/read needed for this pilot. The connector's generic CRM test reads pipelines; opening the new Products catalogue verifies the product read separately.
- Confirm that the catalogue resolver shows the correct branch price and never substitutes raw base price or an unknown balance. Choose the exact ERP customer and warehouse; never infer a mapping from a display name or phone.
- Save a local order, add lines, then explicitly transmit it to ERP. Check the returned ID and document number persisted to the local card. Verify the ERP document is still `draft`, stock/reservations and journals have not changed, and local order status/rewards are unchanged.
- Drop the first successful response on a test fixture; retry while the connection and immutable payload are the same. Confirm one ERP document, one ID and no duplicate. Verify idempotency available for at least the local 15-minute retry window with the ERP team. After that window, reconnect or an unexpected response, reconcile in ERP before considering another attempt.
- No automatic sale confirmation, deletion, customer creation or historical backfill. Products in the standalone catalogue are read-only.
