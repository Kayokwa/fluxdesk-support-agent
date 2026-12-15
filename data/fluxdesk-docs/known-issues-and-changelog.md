# Known issues & changelog

Current versions: web app 4.18 · iOS and Android apps 3.4.0 · API v2.

## Known issues

### FD-2291 · PDF export crashes when the date range is All time

- Affects: web app 4.17 and 4.18, all browsers.
- Symptoms: when exporting a report to PDF with its date range set to All time, the browser tab freezes or crashes, or the export fails with "Something went wrong". It happens when the report covers more than 12 months of data.
- Workaround: set an explicit date range, such as the last 12 months, and export longer periods in parts. Or export through the API with POST /v2/exports and "format": "pdf", which is not affected.
- Status: fixed in 4.19, planned for release in mid-December.

### FD-2320 · Extra 504 errors for some BigQuery data sources

- Affects: API GET /v2/reports/{report_id}/data and dashboards using BigQuery sources, for queries covering more than 180 days, mostly between 14:00 and 16:00 UTC.
- Symptoms: intermittent 504 gateway_timeout responses; slow dashboards.
- Workaround: request 90 days or less per call, or use POST /v2/exports for large pulls. See API reference & errors.
- Status: investigating. Updates on status.fluxdesk.example.

### FD-2307 · Scheduled CSV exports ignore the workspace time zone

- Affects: scheduled CSV exports on all plans.
- Symptoms: timestamps are in UTC even when Workspace time zone is selected. Manual exports are correct.
- Workaround: export manually, or convert the times from UTC.
- Status: fix planned for 4.19.

### FD-2276 · Late password reset emails for some Outlook addresses

- Affects: some Microsoft 365 and Outlook.com addresses.
- Symptoms: password reset and verification emails arrive up to 10 minutes late, sometimes in the junk folder.
- Workaround: wait 10 minutes, check junk, and add no-reply@fluxdesk.example to your allowed senders. Request a new link if the 30-minute link expired before it arrived.
- Status: working with our email provider.

### FD-2315 · Large dashboards load slowly on iPad in landscape

- Affects: iOS app 3.4.0 on iPad.
- Symptoms: dashboards with more than 20 widgets load slowly or show blank widgets in landscape.
- Workaround: use portrait orientation, or open the dashboard in a browser.
- Status: fix planned for iOS 3.4.1.

## Feature requests

Send feature requests with Feedback in the app menu or to support@fluxdesk.example. Every request is logged on our product board and read by the product team. We don't commit to dates for unreleased features, but we email you when a feature you asked for ships.

Frequently requested and not yet available:

- Dark mode in the iOS and Android apps. The web app has had a dark theme since 4.16.
- Excel (XLSX) export.
- Embedding dashboards in other websites.

## Changelog

### Web app 4.18 · 30 November 2026
- Report history search.
- Faster loading for dashboards with many KPI tiles.
- Fixed: filters reset after duplicating a dashboard.

### Mobile apps 3.4.0 · 18 November 2026
- Push notifications for alerts on Android.
- Pinch to zoom on charts.
- Fixed: sign-in loop when switching workspaces.

### Web app 4.17 · 10 November 2026
- Heat map widget.
- PDF exports now include the active filters on the first page.
- Known issue introduced: FD-2291 (PDF export with All time date range).

### Web app 4.16 · 20 October 2026
- Dark theme for the web app (Profile → Appearance).
- Idempotency-Key support on POST /v2/exports.
- Fixed: CSV exports cut off at 65,536 rows on the Pro plan.
