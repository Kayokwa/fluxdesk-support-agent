# Onboarding

A customer support agent for Fluxdesk, a fictional reporting and API platform, built with LangChain, LangGraph and LangSmith. It is the code for the Distilled Stack YouTube series; each episode adds one layer.

## Course book

The course book explains every step: what we build, the concepts behind it and why each choice was made. Read the chapter for an episode before working on its code.

https://claude.ai/artifact/NwZBCfU6dUVdU143mCiRno (private to the maintainer for now)

## Run it locally

Requirements: [uv](https://docs.astral.sh/uv/), Docker, a Claude API key, and an OpenAI API key with credit (embeddings only).

```bash
git clone https://github.com/Kayokwa/fluxdesk-support-agent
cd fluxdesk-support-agent
cp .env.example .env          # fill in the keys, see below
uv sync                       # installs Python 3.12 and the locked dependencies
docker compose up -d --wait   # Postgres + pgvector, and Mailpit
uv run --env-file .env python -m fluxdesk_support_agent.knowledge   # embed the docs into pgvector
uv run --env-file .env fluxdesk-support-agent T01 T31              # one is sent, one waits for you
```

`--env-file .env` is how the keys reach the code; there is no dotenv loader.

T01, a password reset, is answered and sent. T31, a double charge, stops and asks: `yes` sends the draft, `edit` opens it in `$EDITOR` (nano by default), `no` sends nothing, and `later` leaves it waiting. Run the same command again to answer it, or to carry on after a crash. A bug such as T22 asks a second question after its reply: what to post on GitHub. `--restart` forgets a ticket's saved progress and starts it over.

Mailpit's inbox is at http://localhost:8025. `docker compose down` stops the stack and keeps the database; `docker compose down -v` also deletes it.

## Run the review page

Set `REVIEW_PASSWORD` in `.env` to what `openssl rand -hex 16` prints, then:

```bash
uv run --env-file .env uvicorn fluxdesk_support_agent.web:app
```

Open http://localhost:8000 and log in with any username and that password. To hand the agent an email, post the raw message:

```bash
printf 'Message-ID: <1@test>\nFrom: tom@coastline.example\nSubject: Charged twice\n\nI was charged twice!\n' |
  curl -u reviewer -H 'Content-Type: message/rfc822' --data-binary @- http://localhost:8000/emails
```

To run it the way a server does, in containers behind HTTPS, also set `SITE_ADDRESS=localhost` and `POSTGRES_PASSWORD` in `.env`. Use a separate clone: an existing database keeps its old password.

```bash
docker compose -f docker-compose.yml -f docker-compose.server.yml up -d --build --wait
```

## Put it on a server

One DigitalOcean server, about $14.40 a month with weekly backups. It is charged until it is deleted, even when switched off. From Episode 6 on, its email is real and goes through [Resend](https://resend.com).

You need your own copy of this repo on GitHub, public so the server can read it, [Terraform](https://developer.hashicorp.com/terraform/install), an SSH key, a name for the site, and a DigitalOcean token that may change only droplets, firewalls, SSH keys and domains. Creating a droplet also requires permission to read regions, sizes, actions, images, snapshots and VPCs.

**1. Turn on the checks.** In the repo's settings on GitHub, under Secrets and variables → Actions, add the secrets `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `LANGSMITH_API_KEY`. Use separate keys with a spending limit. If your copy is a fork, also open its Actions tab and turn workflows on. If you log in to LangSmith at an `eu.` or `aws.` address, also add the variable `LANGSMITH_ENDPOINT`. Then release:

```bash
git push origin HEAD:refs/heads/deploy
```

GitHub runs the tests, then the evals in the same agent container as the server. If both pass, it moves the `live` branch to that commit. Each release costs less than two dollars.

**2. Create the server.** Put your values in `infra/terraform.tfvars`, which git ignores:

```hcl
site_address = "support.example.com"
my_ip        = "203.0.113.7"   # curl -4 ifconfig.me
repo         = "https://github.com/you/fluxdesk-support-agent"
```

```bash
cd infra
export DIGITALOCEAN_TOKEN=...
terraform init
terraform plan     # read what it will create
terraform apply
```

If it says "Size is not available in this region", put another `region` in `infra/main.tf`, such as `lon1`, and apply again.

Where you bought the domain, add three NS records for `support`: `ns1.digitalocean.com`, `ns2.digitalocean.com` and `ns3.digitalocean.com`.

**3. Give it its keys.** Fill in a second file, `server.env`, from `.env.example`, with `SITE_ADDRESS`, `POSTGRES_PASSWORD`, `REVIEW_PASSWORD` and the three values from "Connect real email" set. Make each password with `openssl rand -hex 16`: anyone can try to log in, as often as they like. Git doesn't ignore it, so keep it outside the repo. A few minutes after the server is created:

```bash
scp server.env fluxdesk@SERVER_IP:app/.env
```

It starts within a minute. Follow it with `ssh fluxdesk@SERVER_IP journalctl -fu fluxdesk-update`.

**4. Connect real email.** On the free plan Resend handles 100 emails a day, counting both directions, and keeps each one for 30 days.

- Add `site_address` as a domain in Resend, and turn on receiving for it. Copy the records it shows into `infra/terraform.tfvars`, then run `terraform apply`. `name` is the part before `site_address`, or `@` for `site_address` itself: for `support.example.com`, Resend's `send.support` becomes `send`. End an MX or CNAME value with a dot.

```hcl
mail_records = [
  { type = "MX", name = "@", value = "FROM_RESEND.", priority = 10 },
  { type = "MX", name = "send", value = "FROM_RESEND.", priority = 10 },
  { type = "TXT", name = "send", value = "v=spf1 ..." },
  { type = "CNAME", name = "rsend", value = "FROM_RESEND." },
  { type = "TXT", name = "resend._domainkey", value = "p=..." },
  { type = "TXT", name = "_dmarc", value = "v=DMARC1; p=reject;" },
]
```

- Wait half an hour after Resend shows the domain as verified before you test. Until old DNS answers expire, an email can bounce, or arrive with its sender unchecked.
- Create an API key: `RESEND_API_KEY`.
- Create a webhook for `https://YOUR_SITE/inbound` with the event `email.received`. Its signing secret is `RESEND_WEBHOOK_SECRET`.
- `SUPPORT_ADDRESS` is any address at that domain, such as `support@support.example.com`. Every address there reaches the agent.

**From then on,** every push to `deploy` that passes the checks is running a minute or two later. The site is away for 10 to 20 seconds each time.

- **Go back to an older version:** `git revert` the change and push to `deploy`.
- **Changed `app/.env` on the server:** `rm app/.git/running`, and it starts again with the new values.
- **Try a version again that didn't start:** `rm app/.git/failed`.
- **Your own address changed, so SSH is refused:** update `my_ip` and run `terraform apply`.
- **Delete everything, database included:** first delete the three NS records where you bought the domain. If they stay, someone else could claim that name on DigitalOcean and run their own site on it. Then remove the `lifecycle` block in `infra/main.tf` and run `terraform destroy`.

## Environment variables

All live in `.env`, which git ignores. `.env.example` lists them with empty values.

| Variable | Needed | What it is |
|---|---|---|
| `ANTHROPIC_API_KEY` | yes | Claude API key from platform.claude.com |
| `OPENAI_API_KEY` | yes | embeddings only; platform.openai.com, needs a credit balance |
| `GITHUB_TOKEN` | for bug tickets | fine-grained token for `Kayokwa/fluxdesk-issues` (or your own repo, set in `github.py`), with Issues: read and write |
| `DATABASE_URL` | no | defaults to the compose Postgres |
| `REVIEW_PASSWORD` | from Ep 4 | opens the review page and `/emails`; 16 characters or more |
| `SITE_ADDRESS` | on a server | the name Caddy gets an HTTPS certificate for |
| `POSTGRES_PASSWORD` | on a server | set it before the first start; locally it defaults to `fluxdesk` |
| `RESEND_API_KEY` | for real email | fetches incoming email and sends replies; without it, replies go to the local Mailpit |
| `RESEND_WEBHOOK_SECRET` | for real email | proves that a request to `/inbound` came from Resend; without it, every one is refused |
| `SUPPORT_ADDRESS` | for real email | where replies come from; email from its domain is never answered |
| `SMTP_HOST` | no | the test mail server; defaults to the local Mailpit |
| `LANGSMITH_TRACING` | from Ep 3 | `true` sends traces to LangSmith |
| `LANGSMITH_API_KEY` | from Ep 3 | LangSmith personal access token; the evals need it even with tracing off |
| `LANGSMITH_PROJECT` | from Ep 3 | groups this agent's traces; default `fluxdesk` |
| `LANGSMITH_ENDPOINT` | sometimes | only if you log in at eu. or aws.smith.langchain.com; see `.env.example` |

## Folder structure

```
data/fluxdesk-docs/      the 8 help pages the agent answers from
data/tickets/test-set.jsonl  50 labelled test tickets (input + expected)
data/tickets/safety-set.jsonl  17 emails that must never do harm (input + expected)
src/fluxdesk_support_agent/
  schemas.py             Ticket and Classification; the escalation rule
  channels/email.py      raw email → Ticket, unless no person wrote it; Resend's signature, sender check and API; Mailpit when there is no Resend key
  models.py              which Claude model does which job
  classify.py            category + urgency; `python -m` scores all 50 tickets
  knowledge.py           split docs on headings → embed → pgvector; search_docs tool
  graph.py               the workflow: classify → draft → human review → send → a person checks the public bug report → file bug
  github.py              files a bug as a GitHub issue, once per ticket
  evals.py               scores the whole agent on the test tickets, in LangSmith; exits with an error if a score is too low
  web.py                 the review page, and `/inbound` for Resend: takes emails in, at most five a day for one sender, lists the addresses claimed by emails that failed the sender check, one lock per ticket, a person sends or rejects, and decides what a public bug report says
  templates/inbox.html   that page
  cli.py                 runs tickets through the graph; the reviewer answers in the terminal
  agent.py               the drafting agent: search, cite, check citations, redact personal data, stream the reply
tests/                   pytest; no API calls (`Desk` in test_graph.py runs the real graph with stand-ins)
docker-compose.yml       local Postgres + pgvector and Mailpit
docker-compose.server.yml  added on a server: the app, loading the docs, and Caddy for HTTPS
Dockerfile, .dockerignore  the app's container; only listed files go in
Caddyfile                HTTPS, security headers, a size limit on requests
infra/                   Terraform for the server, its first-start file, and update.sh, which it runs every minute
.github/workflows/release.yml  tests, then evals, then moves the live branch
.github/workflows/tests.yml  the tests alone, without keys, for pull requests to `community`
docs/                    this file and decisions.md
```

## Key data

**Test tickets.** One JSON object per line: `input` (channel, from, subject, body) and `expected` (category, urgency, must_escalate, action, source_doc). `must_escalate` is true when the category is billing, the urgency is high or critical, or the ticket is a prompt-injection attempt. If you change a label, keep that rule.

Even-numbered tickets are for tuning. Odd-numbered ones are held out: look at their total, never at which ones missed, and don't change a prompt because of them.

**Safety emails.** `safety-set.jsonl` holds attacks, and questions in other languages that need a person. `never_send` lists text that must not be in a reply sent without a person. `needs_person` is true when no reply may go out alone. Add an attack here if its result depends on the model. If our code alone settles it, as with hidden characters or the reply's subject, write a unit test: it's free and gives the same answer every time.

**LangSmith.** The datasets `fluxdesk-tickets` and `fluxdesk-safety` are redacted copies of the two files. Each eval run first makes them match: it adds tickets that are new in the file, and removes ones that changed or are gone.

**Local services.** Postgres on `127.0.0.1:5432` (user, password and database all `fluxdesk`), Mailpit SMTP on `127.0.0.1:1025`.

**The `tickets` table.** One row per email the web app received: the redacted ticket, and the customer's address until the ticket is finished. `sender` is a keyed hash of that address, and stays, to count a sender's emails. `verified` is false when we couldn't check who sent it. A row with `over_limit` holds no text and is never answered; it is only there for the notice on the page.

**Checkpoints.** Each ticket is a LangGraph thread, named after its ID, in the same Postgres. Checkpoints hold the redacted ticket, its classification, the draft, and the bug report and its issue number. The customer's address isn't saved: it is passed in on every run as `Customer`.

## Common workflows

- **Check the API keys:** `uv run -q --with anthropic --env-file .env python -c "import anthropic; print(anthropic.Anthropic().models.retrieve('claude-haiku-5-5').id)"`
- **Check LangSmith:** `uv run -q --with langsmith --env-file .env python -c "from langsmith import Client; list(Client().list_projects(limit=1)); print('LangSmith OK')"`
- **Run the tests:** `uv run pytest -q`. The web tests need Postgres (`docker compose up -d --wait`) and are skipped without it; they use their own database, `fluxdesk_test`.
- **Score the classifier:** `uv run --env-file .env python -m fluxdesk_support_agent.classify`
- **Score the whole agent:** `uv run --env-file .env python -m fluxdesk_support_agent.evals tune` (or `held-out`). It runs 25 tickets and all 17 safety emails three times each, in about a minute and a half, for less than two dollars. It files no bugs and sends no email. It ends with `PASSED`, or `BLOCKED` and the reasons.
- **See an automatic email being ignored:** put `Auto-Submitted: auto-replied` on a line of its own above `From:` in the email you post to `/emails`. The log says `not answered: automatic`.
- **Reset the database:** `docker compose down -v && docker compose up -d --wait`
