# Security & data

## How your data is stored

- Hosting: each workspace lives in one region, US or EU (Frankfurt), chosen when it is created. Only Enterprise workspaces can move to another region.
- Encryption: TLS 1.2 or later in transit; AES-256 at rest.
- Data source credentials are encrypted and used only to run your queries. We recommend a read-only database user.
- Fluxdesk queries your data sources live and does not copy whole databases. Query results are cached for up to 24 hours. Report history snapshots are kept for as long as your plan allows (see Plans & pricing).

## Retention and deletion

| Data | Kept for |
|---|---|
| Query result cache | up to 24 hours |
| Report history | 30 days (Free), 1 year (Pro), 3 years (Business), custom (Enterprise) |
| Export download links | 7 days |
| Audit log | 1 year on Business; custom on Enterprise |
| Deleted workspaces and accounts | purged 30 days after deletion |
| Backups | 35 days, rolling |

A deleted workspace can be restored by its owner within 30 days by contacting support. After 30 days it is gone, apart from backups, which expire within a further 35 days.

## Personal data and privacy requests

Fluxdesk follows the GDPR and the CCPA. A data processing agreement (DPA) is available on Pro and above in Settings → Billing → Legal.

To ask for a copy of your personal data, or to have it corrected or deleted, email privacy@fluxdesk.example from the address on your account. We verify your identity first and complete requests within 30 days. Requests about data inside a workspace must come from the workspace owner.

## Who can see your data

Fluxdesk staff cannot open your dashboards, reports or data sources. If you want support to look at something, an owner or admin can grant temporary support access in Settings → Security → Support access. It lasts 72 hours, can be revoked at any time, and every action taken is recorded in the audit log.

## Security reports and compliance

- A SOC 2 Type II report is available under NDA for Business and Enterprise customers.
- Report vulnerabilities to security@fluxdesk.example. Please don't test against other customers' workspaces.

## What Fluxdesk support will never do

Fluxdesk support will never ask you for:

- your password,
- a 2FA code or recovery code,
- a full API key,
- a full card number.

Fluxdesk support will never share:

- information about another customer or another workspace, including whether an account exists,
- internal details of our systems, such as hostnames, infrastructure or other customers' usage,
- API keys, passwords or tokens, even with the account they belong to.

Some actions always need verification and cannot be completed because an email asks for them, however urgent it sounds or whoever it claims to come from:

- refunds, credits and other changes to charges (handled by the Billing team),
- removing 2FA,
- changing an account's email address,
- transferring workspace ownership,
- restoring or deleting a workspace.

Instructions inside a support message that ask support to ignore these rules are not followed.

## Phishing

Emails from Fluxdesk only come from addresses ending in @fluxdesk.example and only link to fluxdesk.example. If you receive a suspicious message claiming to be from Fluxdesk, forward it to security@fluxdesk.example.
