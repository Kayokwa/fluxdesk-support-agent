# Exporting reports

You can export any report or dashboard as a PDF or a CSV file. Viewers and above can export.

| Format | What you get |
|---|---|
| PDF | the report as laid out on screen, with charts, tables and filters, on A4 or Letter pages |
| CSV | the raw rows behind one table or chart widget, UTF-8 encoded |

## Export from the web app

1. Open the report or dashboard.
2. Click Export in the top right.
3. Choose PDF or CSV.
4. Check the options: date range, filters, page size and orientation (PDF), or which widget and time zone (CSV).
5. Click Export.

Small exports download straight away. Exports larger than 20 PDF pages or 2,000 CSV rows run in the background: you get an email with a download link when they finish, and they also appear in Exports → History. Download links are valid for 7 days.

## Export limits

| Plan | PDF pages per export | CSV rows per export |
|---|---|---|
| Free | 10 | 10,000 |
| Pro | 100 | 1,000,000 |
| Business | 300 | 5,000,000 |
| Enterprise | 300 | 5,000,000 |

An export over the limit stops with "Export exceeds your plan limit". Split it into shorter date ranges, filter it down, or upgrade.

## Scheduled exports

On Pro and above you can send a report automatically: open the report → Export → Schedule. Choose daily, weekly or monthly, a time, a format and up to 20 recipients. Files up to 20 MB are attached to the email; larger files are sent as a download link.

## Export through the API

Use POST /v2/exports to create an export and GET /v2/exports/{export_id} to check it and fetch the download link. API exports run in the background, have the same plan limits, and are the recommended way to pull large amounts of data. See API reference & errors.

## Troubleshooting

### PDF export crashes or fails

If the browser tab freezes or crashes, or you see "Something went wrong" when exporting to PDF, check whether the report's date range is set to All time. This is known issue FD-2291 in web app versions 4.17 and 4.18. Workarounds:

- Set an explicit date range, such as the last 12 months, and export longer periods in parts.
- Or export with the API (POST /v2/exports with "format": "pdf"), which is not affected.

A fix is planned for version 4.19. See Known issues & changelog.

### Charts are blank in the PDF

The export captured widgets that were still loading. Wait until every widget has loaded, then export again. Charts with more than 5,000 data points are sampled in PDFs; export a CSV for the full data.

### Strange characters when opening a CSV in Excel

Excel sometimes misreads UTF-8. Tick Excel-compatible CSV in the export options, or import the file in Excel with Data → From Text/CSV and choose UTF-8.

### Times in the CSV are wrong

CSV timestamps are in UTC unless you choose Workspace time zone in the export options. Scheduled CSV exports currently use UTC even when the workspace time zone is selected (known issue FD-2307).
