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
