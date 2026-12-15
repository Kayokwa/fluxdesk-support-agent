# Getting started with Fluxdesk

Fluxdesk is a reporting and API platform for developers. You connect your own databases, build dashboards and reports on top of them, export them as PDF or CSV, and pull the same data into your own code through the Fluxdesk API.

## Sign up

1. Go to app.fluxdesk.example/signup.
2. Sign up with an email address and password, or with Continue with Google or Continue with GitHub.
3. If you used an email address, open the verification email and click the link. Verification links are valid for 24 hours.
4. Create your first workspace: give it a name and choose a hosting region, US or EU. The region cannot be changed later, except on the Enterprise plan (see Security & data).

Every new workspace starts with a 14-day free trial of the Pro plan. No card is needed. When the trial ends, the workspace moves to the Free plan unless you add a payment method and choose a paid plan. See Plans & pricing for what each plan includes.

## Connect a data source

Fluxdesk reads your data live from the source; it does not copy your whole database.

Supported sources:

- PostgreSQL
- MySQL
- BigQuery
- Snowflake
- CSV upload (up to 50 MB per file)

To connect one, open Settings → Data sources → Add data source and enter the connection details. We recommend a read-only database user. If your database only accepts known IP addresses, allow the Fluxdesk addresses listed on the same page.

The number of data sources you can connect depends on your plan.

## Build your first dashboard

1. Open Dashboards → New dashboard.
2. Add widgets: charts, tables, KPI tiles and heat maps. Each widget runs a query against one data source.
3. Add filters and a date range. Viewers can change them without editing the dashboard.
4. Save. Dashboards refresh when opened; query results are cached for up to 24 hours unless you click Refresh.

A report is a saved, printable view of a dashboard with a fixed layout. Reports are what you export and schedule (see Exporting reports).

## Invite your team

Open Settings → Members → Invite. Each member has one role:

| Role | Can do |
|---|---|
| Owner | everything, including billing, plan changes, deleting the workspace and transferring ownership; one per workspace |
| Admin | manage members, data sources and API keys |
| Editor | create and edit dashboards and reports |
| Viewer | view and export dashboards and reports |

On Pro and above you can also share a dashboard with a public link, optionally protected by a password.

## Use the API

Everything you can see in a report you can also fetch through the REST API at api.fluxdesk.example/v2. Admins create API keys in Settings → API keys. See API reference & errors to get started.

## Mobile apps

Fluxdesk has apps for iOS and Android. They let you view dashboards and reports and receive alert notifications. Creating and editing dashboards is only possible in the web app. The mobile apps currently use a light appearance only; the dark theme is available in the web app (Profile → Appearance).

## Getting help

- Help center: these docs.
- Status page: status.fluxdesk.example shows incidents and planned maintenance.
- Email: support@fluxdesk.example. Response times depend on your plan (see Plans & pricing).
- Feature requests: use Feedback in the app menu or email support. See Known issues & changelog for how we handle them.
