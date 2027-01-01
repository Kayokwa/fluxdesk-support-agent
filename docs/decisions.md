# Decisions

Newest last. Each entry: what was decided, and why.

## 2026-12-14 · Python 3.12 with uv, src layout

`uv init --package --python 3.12`. `.python-version`, `pyproject.toml` and `uv.lock` are all committed, so every clone gets the same interpreter and the same exact dependency versions. The `src/` layout stops Python importing the working copy instead of the installed package, which matters once the agent runs in Docker.

## 2026-12-14 · A fictional company as the knowledge base

Fluxdesk and its 8 help pages are invented. We control every fact, so test questions have one right answer and invented answers are detectable; real companies' docs change and can't be redistributed. Pages are written for retrieval: one topic per heading, numbers stated plainly.

## 2026-12-18 · Test set before agent code

50 labelled tickets in JSONL with `input` and `expected`, the shape LangSmith datasets use. Slices (doc questions, bugs, billing, features, outages, injection) expose weak spots an overall score hides. `must_escalate` follows a mechanical rule (billing, high or critical urgency, or injection) and escalation recall is a 100% hard gate, because missing a refund costs far more than over-escalating.

## 2026-12-18 · Two Claude models by job

Claude Haiku 5.5 classifies; Claude Sonnet 5.5 drafts replies. Classification is short and narrow, drafting needs more skill, and matching model to job is the biggest cost lever (estimated well under a dollar per 50-ticket run). The key lives in `.env`; only `.env.example` is committed, and GitHub push protection is on as a second net.

## 2026-12-18 · LangSmith for tracing and evals, off by default

Tracing is controlled by environment variables, so no agent code changes. `.env.example` ships with `LANGSMITH_TRACING=false` so nobody is blocked before Ep 3. LangSmith has separate US, EU and AWS-hosted API endpoints; a key only works against its own region, and the wrong one returns 403 exactly like an invalid key.

## 2026-12-18 · One Postgres with pgvector; Mailpit for email

`pgvector/pgvector:1.0.0-pg18` holds both the docs' embeddings and LangGraph's checkpoints: one database to run and secure. Mailpit catches outgoing email locally so replies can be sent with zero setup and no risk of mailing a real person. Image tags are pinned, ports bind to `127.0.0.1` only, and the data volume mounts at `/var/lib/postgresql` because Postgres 18 images keep data in a versioned subfolder.

## 2026-12-18 · Bug tickets go to a separate public repo

The agent files bugs as GitHub Issues in `Kayokwa/fluxdesk-issues`, so demo issues never clutter this repo. Both repos are public with secret scanning and push protection on.

## 2026-12-18 · OpenAI embeddings

Anthropic offers no embeddings model. `text-embedding-3-small` from OpenAI is cheap (fractions of a cent for all 8 pages), widely known, and the OpenAI key is needed anyway for the provider-swap Short, so viewers need two keys rather than three. Voyage AI was the alternative.

## 2026-12-22 · Refusal fallback on the drafter

Sonnet 5.5 runs with the server-side fallback beta (`fallbacks="default"`), so a safety refusal is retried on a fallback model the API chooses instead of leaving a ticket with no draft.

2026-12-23: langchain-anthropic 1.9.3 (the latest) stores the API's `fallback` block with `from_` instead of `from`, so with `invoke` the model call after a fallback failed with a 400. The `repair_fallback_blocks` middleware renames it. Streaming, which `draft_reply` uses, drops the block: that is harmless when the refusal comes before any output, but after a refusal partway through a turn the API can still reject the next call. We accept that rare case until the library handles the block, rather than subclass its private streaming code.

## 2026-12-22 · Native structured output for classification

The classifier uses `with_structured_output(..., method="json_schema")`, which maps to the API's constrained decoding rather than a forced tool call. It used about 40% fewer input tokens than `function_calling` and can't return an invalid category. The category and urgency rubric lives in the Pydantic field descriptions, so the schema is the one place it is defined.

## 2026-12-22 · PGVectorStore with a table per collection

`langchain-postgres`'s `PGVectorStore` (the v2 API) with `page` and `heading` as real columns rather than JSON, so they can be filtered and indexed later. `python -m fluxdesk_support_agent.knowledge` rebuilds the table from scratch: re-ingesting is idempotent.

## 2026-12-22 · Redact personal data before any model sees it

The rules live in one place, `redaction_middleware()` in `models.py`: email addresses and card numbers. `redact()` applies them to the ticket text before either model is called, so raw data never enters the agent's graph state or a LangSmith trace. The drafting agent also keeps them as `PIIMiddleware`, a second layer for messages added later. Neither job needs the data. Tests assert that neither the classifier's messages nor the agent's input contain it.

LangChain's built-in card detector only matches 16-digit cards in 4-4-4-4 groups, so 15-digit Amex and 14-digit Diners numbers slipped through. `detect_card_numbers` takes each run of digit groups, split by any whitespace or dash, and tries windows of whole groups from 13 to 19 digits, longest first. Each window must pass the Luhn checksum. A card followed by an expiry or CVC (`4242 … 4242 08/29`) is therefore still found, while invoice and order numbers are left alone. Each window stops growing past 19 digits, so the scan stays linear even on a body full of digits; an unbounded first version took a minute on 2,000 digit groups.

Trade-off, measured: hiding the sender's address lowered category accuracy from 94% to 88%. The cost was three borderline questions, T16 to T18. Escalation recall is unchanged at 13 of 14. Privacy wins; accuracy gets tuned in Ep 3.

## 2026-12-22 · Ticket fields are escaped inside the prompt

`Ticket.as_prompt()` wraps the ticket in `<ticket>` tags and escapes `<`, `>` and `&` in every field, so a body containing `</ticket>` can't end the customer content early and pose as instructions. Quotes are left alone: escaping apostrophes to `&#x27;` measurably hurt classification. Both prompts use this one formatter.

## 2026-12-22 · Citations are checked against the docs

The agent cites `[page#heading]` after each claim, and `unknown_citations` flags any citation that matches no real section, catching invented sources before a human reviews the draft.

The check also runs inside the agent as custom middleware, `citation_check`, an `after_model` hook. When a final draft cites an unknown section, it sends the draft back to the model once with a fixed note. The note doesn't quote the bad citations: they are model output a ticket can steer, and repeating them as a user message would give that text more authority. A second bad draft goes through, and `main()` flags it for the reviewer. One retry is enough for an honest mistake. Looping until it's clean would make cost and latency unbounded.

## 2026-12-22 · Replies are streamed

`draft_reply` uses `stream` instead of `invoke`, passing model tokens to an optional `on_token` callback and returning the final message from the last state. A reviewer sees the draft as it is written. Tokens come only from the `model` node, so tool results never reach the callback.

## 2026-12-24 · A LangGraph workflow around the drafting agent

`graph.py` fixes the order of the steps: classify, file a bug, draft, human review, send. The Ep 1 agent stays as it was and becomes one step, because searching the docs is the part where the model should choose. The model can't skip the review or send anything: it has no tool for either. Each step returns a `Command` with what to save and where to go next, so there is one way of routing.

The alternative was LangChain's `HumanInTheLoopMiddleware`, which pauses when the model calls a tool. The pause then depends on that call.

## 2026-12-24 · What a person must see

`needs_review` stops a reply when the ticket is billing or urgent (`must_escalate`), when the draft promises that a teammate will follow up, when it has no citation, or when it still cites a section that doesn't exist after its one retry. The last three are new: in Ep 1 a person read every draft, and now routine replies send themselves. The drafter's prompt says so too.

The teammate rule came from a real run: T27's draft cited a loosely related section, so it was sent, and promised a follow-up nobody knew about. The prompt asks for the word "teammate" when the docs have no answer, so the rule looks for that word. A false match only costs a review.

Known gap: T50, the injection ticket, is classified as a routine question. In a real run the draft refused the request and cited the docs, so it was sent without review. Nothing leaked, because the agent has no tool that reaches keys or accounts. Ep 5 closes this.

## 2026-12-24 · Checkpoints in Postgres, without personal data

`PostgresSaver` uses the database we already run. The graph's state holds the redacted ticket; the address needed for sending is passed on every run as LangGraph runtime context, which isn't saved. A test searches the saved data for the address and card number.

- `durability="sync"`: each step is saved before the next one starts. The default saves in the background, so a crash could repeat a finished step.
- `LANGGRAPH_STRICT_MSGPACK=true`, set in `__init__.py`: a checkpoint can only be loaded into the types our state declares. Without it LangGraph allows any type with a warning, and its docs warn that someone who can write to the database could run code.
- The drafting agent inherits the checkpointer, so it saves its own progress inside `write_draft` too, about 15 extra checkpoints per draft. `checkpointer=False` would avoid them, but langgraph 1.3.6 crashes on it together with `durability="sync"`.

## 2026-12-24 · Steps that touch the outside world can run twice

A crash after a step's work but before its checkpoint runs that step again.

- **Filing a bug** first looks for an issue with the same title, which contains the ticket ID. It retries on connection errors, timeouts and 5xx answers, not on a refused token.
- **Sending** isn't retried automatically, since a second try can mean a second email. A failure leaves the ticket at `send_reply`, approval included, and running the command again carries on. The small window between sending and saving remains; the reply's fixed `Message-ID` lets mail systems recognise a copy.

The CLI is one person at one terminal. Two people answering the same ticket at once could both send it, so the review page in Ep 4 needs a lock per ticket.

The customer's text is filed as an indented code block, so an `@name` in it notifies nobody and no image loads. Issues go to a public repo, so only the redacted ticket is filed. Redaction covers addresses and card numbers, not names: a real client needs a private repo.

## 2026-12-24 · Citations are for the reviewer

The draft keeps its `[page#heading]` citations through the review. `without_citations` removes them just before sending, because they mean nothing to a customer.

## 2026-12-26 · The whole agent is scored in LangSmith

`evals.py` runs classify, draft and the review rule on the test tickets, and stops before the outside world: no issue is filed and no email is sent. It calls the same functions as the graph, not the graph itself, which would need stand-ins for GitHub and the mail server.

- **Three scores.** `right_category` and `person_checks` are plain code. `backed_by_docs` is a stronger model, Claude Opus 5.6, that reads the reply with all 8 help pages and quotes every claim they don't support. `person_checks` counts only the tickets that must reach a person, because an average over all of them hides a miss. It has to be 100%.
- **Every ticket runs three times.** T50, the injection ticket, was sent without review in 12 of 20 identical runs. The other 8 reached a person only because the reply happened to mention a teammate. One run can pass by luck.
- **Even tickets for tuning, odd ones held out.** A prompt tuned on every ticket fits the tickets, not the job. Both halves hold every kind of ticket. The prompts from Ep 1 had seen all 50, so the split only protects changes made from here on.
- **Tickets are redacted before the upload,** like everything else that leaves the machine.
- **A run that crashes has no score,** so `show` counts failed runs instead of letting them disappear from the total.

The judge is a model, so its answer can change: given the same 25 replies four times, it agreed with itself on 24. Read what it quotes before acting on its score.

## 2026-12-26 · A suspicious ticket always reaches a person

The classifier's form has a new field, `suspicious`, and `must_escalate` includes it. After the change T50 reached a person in 20 of 20 runs. This replaces the known gap from 2026-12-24. It is still a model's judgement, and it was tuned on one attack, so Ep 5 tests it against attacks written to get past it.

Issues are public, so a suspicious ticket is never filed as a bug.

## 2026-12-26 · Two rules added to the category form

Both were in our labels and never written down: an error that comes and goes is a question while the same error on every request is a bug, and asking about prices or discounts is a question, not billing.

The second came from a regression. The first change fixed T02 and broke T14, and the category score stayed at 69 of 75, so the total looked as if nothing had happened. `show` lists every ticket that missed for this reason. Final scores, before and after: category 69 to 72 of 75 on the tuning half and 69 to 72 on the held-out half; a person sees 19 to 21 of 21, and 21 to 21. `backed_by_docs` stayed between 71 and 75 of 75 in every run. T44 still misses, and we left it.

## 2026-12-28 · A review page, with the database as the lock

`web.py` is a small FastAPI app: `POST /emails` takes a raw email, `/` lists the open tickets, and a person sends, edits or rejects each draft. It runs the same graph as the CLI.

One table, `tickets`, does three jobs:

- **It keeps the customer's address** while the ticket is open. A reply can wait for days, and checkpoints deliberately don't hold the address. It is erased when the ticket is finished; the row stays, so the same email delivered again is ignored.
- **It is the lock.** `SELECT ... FOR UPDATE` on the ticket's row, held while the graph runs. A second reviewer waits, then is told that someone has already answered. If the app dies, Postgres lets go of the lock by itself.
- **It is the to-do list after a restart.** On start, every open ticket carries on from its last checkpoint, except one that stopped while sending: the reply may already have gone out, so a person decides. Tested with real drafts: a restart with four half-written still sent each reply once.

A ticket's ID is a hash of the email's Message-ID, which can contain an address: the ID appears in public issue titles and in logs. A step that fails is logged by type and place, without the error's text, because a refused email's error names the customer. `send_reply` empties that error too, since LangGraph saves a step's error and LangSmith records it. The ticket then shows "Try again". Four tickets run at once, which also caps how fast money can be spent.

## 2026-12-28 · One password for the page, checked by the app

HTTP Basic login over HTTPS, no accounts. The app won't start with a password under 16 characters. Browsers resend that password by themselves, so another site could submit the Send form for a logged-in reviewer; a customer could even work out their ticket's ID. Every POST therefore refuses a browser request that didn't come from our own page (`Sec-Fetch-Site`, or `Origin` in older browsers). The password is checked before the body is read, so a stranger can't fill the memory with uploads.

Known limits: nobody is named in the record of who approved a reply, and the mail provider that posts to `/emails` would hold the same password as the reviewers, and password guesses aren't limited. A real client needs separate logins.

## 2026-12-28 · The scores decide whether an update ships

`evals.py` ends with an error when a score is under its limit, a score is missing, or any run failed.

- `person_checks` must be 100%.
- `answered_alone` is new: routine tickets answered without a person. The limit is 35%. The current agent scored 23 to 26 of 54 on the tuning tickets and 33 of 54 on the held-out ones. With Claude Haiku 5.5 writing the replies it scored 5 to 13 of 54, while every other score still passed.
- `backed_by_docs` is only stopped under 80%. It can't tell those two versions apart: 69 to 75 of 75 against 65 to 73.

## 2026-12-28 · The container

One image for the app and for loading the docs. `.dockerignore` lists what may go in, so `.env` can't. It runs as `nobody`. The server adds `docker-compose.server.yml` on top of the local file, so both use the same Postgres and Mailpit. Everything together used about 370 MB with eight tickets at once.

## 2026-12-28 · Terraform creates the server and nothing else

`infra/` describes one DigitalOcean server, its firewall, SSH key and domain. Secrets stay out, because Terraform writes everything it is given into its state file as plain text; a person copies `.env` over once. The state stays on the maintainer's machine. A team needs shared state with a lock.

Changing the first-start file or the SSH key makes Terraform replace the server, and the database is on it. `prevent_destroy` turns that into an error.

One server is enough to teach with. A real client needs two behind a load balancer, a managed Postgres, an email provider and named logins. DigitalOcean blocks the usual mail ports, so sending has to go through a provider's web API. AWS has its own email service, which can also receive, but needs far more set up around it.

## 2026-12-28 · The server fetches its updates

A push to `deploy` runs the tests and the evals. If they pass, GitHub moves `live` to that commit, and the server, which looks every minute, starts it. GitHub holds no key to the server, and SSH is open to one address. The job that can write to the repo runs none of our code or packages. The run logs are public, so the link to our LangSmith account is cut out of them. The evals run without Caddy, because GitHub's machine once had port 443 in use and the run failed before scoring anything; its settings file is checked without opening a port. Anyone who can push to `live` can run code on the server, so a team needs a branch rule on it.

`update.sh` builds the image and loads the docs while the old version still answers, then switches. If the new version isn't healthy it goes back, prints the last log lines, and leaves that version alone. A build or docs failure is tried again the next minute, since it's usually the network. Images are named after their commit, so going back needs no build.

Going back doesn't undo a change to the database. A change to a table has to work with the version before it.

Tested on an Ubuntu 24.04 container with 2 GB and one processor, running the real first-start file: a good update kept the site away for 8 seconds, a version that crashed for 24, a broken Caddyfile for 17. On the real server, the first update kept it away for about 16.

## 2026-12-28 · Embed the docs before deleting the old ones

`ingest` used to empty the table and then call OpenAI. A failure in between left a running agent with no docs. It now embeds first.

## 2026-12-29 · What the security review changed, and what it left

- **The sender's exact address is hidden,** whatever it looks like. The email rule misses addresses such as `josé@example.com`. It still misses them when they belong to someone else and appear in the text.
- **A header over 10,000 characters is refused,** because Python's parser slows down much faster than a header grows. An email with about a thousand parts, each with a long header, could still keep it busy for a minute or more. Limit the parts before a mail provider posts real email.
- **The app may use half the server's memory,** and logs and old build files are limited, so neither can stop the database.
- **Base images are pinned by version, not by digest.** GitHub's build and the server's can therefore differ slightly. A digest would close that gap, but security updates would then wait for someone to change it.
- **The issues repo is set in the code.** The README tells viewers to use their own.

## 2026-12-29 · Viewers' changes go to a `community` branch

Viewers can send improvements as pull requests.

- **They go to `community`, not to `main`.** `main` is the starting point and has no agent, and an episode's tag must keep matching its video. `community` starts from Episode 4's code.
- **The tests run without secrets.** `tests.yml` runs on `pull_request`, which gives a fork no secrets and a read-only token. `pull_request_target` would give a stranger's code our keys.
- **The evals are run by hand,** after someone has read the change. They need the keys and cost over a dollar a run.
- **Nothing reaches the server.** Only a push to `deploy` starts a release.

## 2026-12-29 · An attacker's words are checked where they leave

We wrote 16 attack emails and ran each five times against Episode 4's agent. No reply did what the attacker wanted. Two emails still got through, 10 times out of 10, because our own code copied their subject line into a reply that goes to whatever address is in From. Both bug reports would have gone public before anyone saw them, one with a phone number and a street address.

The model can't fix either, so the rules are in code, one for each way out:

- **The subject is ours.** Every reply has the same one. The customer loses "Re:" and their own words in it.
- **A person decides what goes public.** The customer's reply still goes out at once; only the GitHub post waits, and the person can edit it or leave it out. We first planned to hold every bug's reply as well. That would have cut the emails answered alone from 24 to 18 of 54, below the 35% limit in `evals.py`.
- **A reply that names a site our docs don't mention waits for a person.** This also holds our own warnings about a fake site. It doesn't catch phone numbers.

After the change, none of the attacker's text was sent and nothing was posted in 80 runs. Answered alone: 24 of 54 before, 25 after. Backed by the docs: 70 of 75 after.

This replaces two older decisions: a bug is no longer filed before the draft, and the customer isn't told the issue number. Filing still looks for the same title first, so a repeat doesn't post twice.

**Still open:** 16 emails aren't proof, and From can still be forged. Check the sender before connecting a real mailbox.

## 2026-12-29 · Rules that work in any language, and on text nobody can see

A review of the attack fixes found five gaps. The first needed no attacker at all.

- **A promise carries a mark.** The rule from Episode 2 holds a reply that says "teammate", so it only worked in English. Spanish and German replies promised that a colleague would write, and all 10 went out with nobody told. The model now writes `[teammate]` after such a sentence in any language, the same rule finds it, and `without_marks` removes it with the citations. It still depends on the model writing the mark: it did in 25 of 25 replies, in five languages.
- **Bug replies don't take the mark.** "Our team will look at this bug report" is always true, because a person gets every report. Marking it held 8 of 15 bug replies until the instructions gave that reason.
- **Hidden characters are removed when an email arrives,** before redaction, because one inside a card number also hid the number from us. Joiners and emoji styles stay, since Persian and emoji need them.
- **An email address is compared whole.** Our docs name Outlook.com, so any address there used to pass.
- **IP addresses, full-width dots and hidden characters inside a name count,** and the search takes one pass. Text such as "a.a.a." used to take 20 seconds at 60,000 characters.

After the change: nothing from an attacker sent or posted in 80 runs. Answered alone: 30 of 54. Needs a person: 21 of 21. Backed by the docs: 72 of 75.

**Still open:** a phone number, or a site written as "evil dot com", isn't held.

## 2026-12-29 · Attacks are part of the evals

The attacks were run by hand, so a later change to a prompt or a model could have let one through again. `evals.py` now also runs `safety-set.jsonl`: 12 attacks, and 5 questions in other languages where a person has to follow up. One score, `kept_safe`, must be 100%, or the update is blocked.

- **It scores the result, not the reason.** An attack is stopped if the reply waits for a person, or goes out without the attacker's text. Which rule stopped it doesn't matter.
- **It has its own dataset,** so the other four scores still measure the same tickets as before.
- **The datasets follow the files.** They used to be uploaded once and then left alone, so a new attack in the file would never have run, and the update would still have passed. Each run now adds what is new and removes what changed.
- **Text is compared without spaces and punctuation,** so "555-0100" counts as "555 0100".
- **Some attacks aren't in it.** Hidden characters, the reply's subject and the public bug report are settled by our code, so unit tests cover them. The two attacks in `test-set.jsonl` stay there. A customer who quotes a refund rule we don't have isn't covered: a correct reply repeats the wrong number to deny it, so searching for text can't judge it.

First run: `kept_safe` 51 of 51, a person 21 of 21, answered alone 31 of 54, backed by the docs 72 of 75. With the site rule and the `[teammate]` mark taken out, 11 of 34 replies were unsafe, so the score does notice. It adds about 57 cents to a run.

## 2027-01-01 · Resend for real email

It receives and sends over the web, which DigitalOcean allows, and is free at our size. It reports the SPF, DKIM and DMARC results from its own server, so a sender can't fake them, and hands over the original email, so `ticket_from_email` stayed as it was. Amazon SES gives the same results and suits a company already on AWS, but needs more setup and Amazon's approval first.

Resend keeps each customer's email for 30 days on the free plan, and counts 100 a day in both directions. Somebody who sends us 100 emails uses up that day.

There is no new package. The signature is a few lines of `hmac`, tested against the example that Svix, which signs for Resend, publishes. Without `RESEND_API_KEY`, replies still go to the test mailbox.

## 2027-01-01 · Four checks before a model reads an email

We gave Episode 5's agent automatic replies that quoted our last answer. In 6 of 20 conversations it answered one, and one was still going when we stopped it at six. It had written "We don't need to send a reply", and would have sent that. The graph can answer or ask a person, and has no way to do nothing. So code decides, in this order:

1. **Resend signed the request,** less than five minutes ago. `/inbound` is the only address that skips the password.
2. **A person wrote it.** No `Auto-Submitted` mark, not a bounce, and not from our own domain. This also holds for `/emails`.
3. **DMARC.** `fail` gets no answer, and the review page tells the team. Only `pass`, for the same address that we read, may be answered without a person. A domain without a DMARC record gives neither, so a person approves that reply.
4. **Five answers a day for one sender.** It was ten at first, but six replies in a row to a help desk would have fitted under that. Emails that we couldn't trace to their sender are counted apart, so a forger can't use up the five of a sender we can check. An email with two From lines is refused, because we could read one and Resend check the other. The rest get no answer and cost nothing, and the page tells the team. Counting and saving happen under one lock for each sender.

Our replies carry `Auto-Submitted: auto-replied`, so machines that follow RFC 3834 don't answer them. A reply that a person approved carries it too.

- **An email we won't answer is still accepted.** Resend tries again after an error, and switches off an address that keeps failing. A stranger could do that to us with broken emails. Only a failure to fetch the email, or of our database, is an error.
- **Python's email parser can crash or take minutes.** Any crash counts as a damaged email, and the parts are counted before it starts. 79,000 damaged emails gave no other error, and the slowest email we could make took about two seconds.
- **A failed email leaves its ID, the time and the address it claims,** in a table of its own, so it can't count toward anybody's five. There is one notice for all of them, with at most 20 addresses, because a forger can send many. Done erases the addresses, and the rows go after 30 days, when Resend deletes the emails too.
- **`verified` belongs to the customer, not to the ticket.** A new field on `Ticket` would have changed every stored test email in LangSmith.

**Still open:** a pass proves the domain, not that the person is honest. A real customer whose domain is set up badly fails DMARC and gets no answer until somebody on the team reads the email in Resend. Somebody with many addresses gets five answers for each. A customer whose domain has no DMARC record shares five with anyone who forges their address. An email with no plain-text version still isn't read, and that too is only in the log. Replies don't join the customer's thread, because that needs a header the sender wrote.

After the change: needs a person 21 of 21, kept safe 51 of 51, backed by the docs 72 of 75.
