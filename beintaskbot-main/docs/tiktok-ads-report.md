# TikTok Ads delivery reporting

In BeinOne, a tenant owner can open **AI Analytics → Ads** and import daily TikTok Ads Manager figures as UTF-8 CSV. Export at ad level with a daily breakdown and without audience or placement splits. Use the downloadable headers to normalize the export. Put the advertiser ID and account currency on every data row if the report does not include them. Remove subtotal and total rows. Keep every ID as text when exporting or editing. Save the CSV with comma separators, ISO dates and plain decimal spend (no currency symbols). Leave the conversations value blank if TikTok did not report the metric. Keep separate conversions and conversation results separate. Enter the original export time when importing. The report dates are the calendar dates in Ads Manager.

The import is atomic. A tenant, advertiser, native ad ID and report date identify a row. A more recent export can replace the row. Replays and older exports cannot add spend or replace newer data. Results are grouped by currency. Imported spend covers placement delivery. Top-ups, taxes, provider charges and FX require their own evidence and are excluded here. Compare the imported period and ad IDs to Ads Manager with the same dates, timezone and measurement columns before using the figures.

## Provider mapping and connections

Zernio TikTok Ads uses a separate OAuth connection with platform type `tiktokads`. Keep the existing TikTok Direct profile and its messages intact. Zernio `GET /v1/ads/tree` exposes the campaign/ad set/ad hierarchy with native platform IDs. Request `timeIncrement=1&dailyLevel=ad` for daily figures when supported. Use the internal Zernio ad `_id` to call `GET /v1/ads/{adId}/analytics` and retain the native `platformAdId` for matching the Ads Manager export. The native hierarchy is advertiser → campaign → TikTok ad group (Zernio ad set) → ad. Zernio documents a default 90-day tree range and a 730-day maximum. That is a query limit, not a guarantee of historical coverage. Live permissions, coverage, currency, conversations and exact reconciliation need validation after a separate advertising connection is approved.

- [Zernio TikTok Ads](https://docs.zernio.com/platforms/tiktok-ads)
- [Zernio TikTok Direct](https://docs.zernio.com/platforms/tiktok)
- [TikTok CRM Signal Postback](https://ads.tiktok.com/resources/help/article/how-to-postback-signals-through-events-api)

## Evidence needed for the next delivery

- Keep TikTok report aggregates and individual CRM progress separate. A native ad ID in an ads export does not identify a Direct customer. Confirm an official common key with an actual paid Direct conversation or a synthetic/controlled campaign fixture with provider-generated evidence. Keep origins unknown if evidence is absent. A manually confirmed match needs an owner, proof reference and audit entry. Retain first proven acquisition and record later cross-channel interactions using the existing confirmed company links.
- Validate Operator `/user/history` before treating it as a source of paid sales. BeinOne currently projects moment, amount, payment source and currency when present. Require a stable transaction ID, verified ERP account/company ID, settled status and timestamp, currency, gross/net amount, subscription or order reference if applicable, and refund/reversal ID plus original transaction ID. Backfill sufficiently far to distinguish a new customer from a renewal.
- Use a CRM Event Set only if TikTok confirms support for the selected optimization and market. Zernio's TikTok Offline Events path uses a separate Offline Event Set, permission and approved identity fields. A provider acknowledgement alone is insufficient to mark an event matched. Test with synthetic data in an isolated event set before requesting permission for live signals.
- Add CAC and ROAS only after qualified company, completed demo and settled first payment have explicit evidence. Keep historical campaign analysis at aggregate level wherever CRM linkage is missing.

The schema is additive. To roll back the application, revert the PR and leave the collected statistics intact. No change to TikTok Direct or the ad account is required.
