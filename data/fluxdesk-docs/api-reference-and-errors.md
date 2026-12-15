# API reference & errors

The Fluxdesk REST API gives you the same dashboards, reports and exports as the web app.

- Base URL: https://api.fluxdesk.example/v2
- Format: JSON requests and responses
- Version: v2. Version v1 was retired on 31 March 2026 and now returns 410 Gone.

## Authentication

Admins create API keys in Settings → API keys. A key is shown once, when it is created; store it in a secret manager. Keys start with fdx_live_ for production or fdx_test_ for test workspaces, and are either read-only or read-write.

Send the key in the Authorization header:

```
Authorization: Bearer fdx_live_...
```

If a key leaks, revoke it in Settings → API keys and create a new one. Revoking takes effect within a minute.

## Endpoints

| Method and path | What it does |
|---|---|
| GET /v2/dashboards | list dashboards |
| GET /v2/reports | list reports |
| GET /v2/reports/{report_id} | get a report's definition |
| GET /v2/reports/{report_id}/data | get a report's rows; query parameters from, to, limit, cursor |
| POST /v2/exports | start a PDF or CSV export in the background |
| GET /v2/exports/{export_id} | get an export's status and download link |
| GET /v2/usage | your API usage this month |

### Pagination

List and data endpoints return up to limit items (default 100, maximum 1,000) and a next_cursor. Pass it as cursor to get the next page; when next_cursor is null there are no more pages.

## Rate limits and quotas

Limits apply per workspace, across all of its API keys.

| Plan | Requests per minute | Requests per month |
|---|---|---|
| Free | 60 | 10,000 |
| Pro | 300 | 500,000 |
| Business | 1,000 | 5,000,000 |
| Enterprise | custom | custom |

Every response includes X-RateLimit-Limit, X-RateLimit-Remaining and X-RateLimit-Reset. Going over the per-minute limit returns 429 with error code rate_limited and a Retry-After header in seconds. Using up the monthly quota returns 429 with error code quota_exceeded until the quota resets at 00:00 UTC on the 1st of the month, or until you upgrade.

## Errors

Errors return a JSON body:

```json
{"error": {"code": "gateway_timeout", "message": "The request took too long.", "request_id": "req_8f3k2..."}}
```

The same request ID is in the X-Request-Id response header. Include it whenever you contact support about an API problem.

| Status | Code | Meaning and what to do |
|---|---|---|
| 400 | bad_request | malformed request or invalid parameter; read message |
| 401 | unauthorized | missing, invalid or revoked API key |
| 403 | forbidden | the key is read-only, or lacks access to this workspace |
| 404 | not_found | the dashboard, report or export does not exist |
| 409 | conflict | an export with the same Idempotency-Key is already running |
| 410 | gone | you are calling the retired v1 API; move to v2 |
| 422 | unprocessable | valid JSON but invalid values, such as from after to |
| 429 | rate_limited / quota_exceeded | see Rate limits and quotas |
| 500 | internal_error | a Fluxdesk error; retry once, then contact support with the request ID |
| 502 | bad_gateway | a temporary network error between Fluxdesk services; retry |
| 503 | service_unavailable | planned maintenance or temporary overload; wait for Retry-After |
| 504 | gateway_timeout | the request took longer than 30 seconds; see below |

## 502, 503 and 504 errors

### What a 504 means

Every API request has a 30-second limit. A 504 means Fluxdesk did not finish within it. Almost all 504s come from GET /v2/reports/{report_id}/data, where the time depends on your own data source: large date ranges, large limit values and slow or busy source databases push the query past 30 seconds. Intermittent 504s usually mean the query normally finishes just under the limit and sometimes goes over, for example when your database is busiest.

### How to fix 504s

1. Request less per call: keep from and to within 90 days and limit at 500 or below, and use pagination.
2. For large pulls, use POST /v2/exports instead. Exports run in the background and have no 30-second limit.
3. Retry 502, 503 and 504 responses with exponential backoff and jitter: wait about 1 second, then 2, 4 and 8, up to 5 attempts. GET requests are always safe to retry. For POST /v2/exports, send an Idempotency-Key header so a retry never starts a second export.
4. Check status.fluxdesk.example for incidents and planned maintenance. Planned maintenance is announced at least 72 hours ahead.
5. Check whether your data source is slow: run the report's query directly against your database.

Also check Known issues & changelog: FD-2320 currently causes extra 504s for some BigQuery sources.

### When to contact support

Contact support@fluxdesk.example if 504s continue for more than 15 minutes after these steps, or affect more than 5% of your requests. Include the endpoint, the request IDs of a few failed requests, the times in UTC, and your data source type. If a production integration is down, say so in the subject line and we treat it as urgent.

### 503 during maintenance

During planned maintenance the API returns 503 with a Retry-After header. Wait for that many seconds before retrying.
