import re

from langchain.agents.middleware import AgentMiddleware, PIIMiddleware
from langchain.agents.middleware.pii import PIIMatch
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from fluxdesk_support_agent.schemas import Ticket

# To swap provider, change the string ("openai:gpt-…", "google_genai:gemini-…") and the Claude-only settings below.
CLASSIFIER_MODEL = "anthropic:claude-haiku-5-5"
DRAFTER_MODEL = "anthropic:claude-sonnet-5-5"


def classifier_model() -> BaseChatModel:
    return init_chat_model(CLASSIFIER_MODEL, max_tokens=1024, output_config={"effort": "low"})


def drafter_model() -> BaseChatModel:
    return init_chat_model(
        DRAFTER_MODEL,
        max_tokens=16000,
        output_config={"effort": "medium"},
        # On a safety refusal the API reruns the request on a fallback model it picks.
        betas=["server-side-fallback-2026-07-01"],
        model_kwargs={"fallbacks": "default"},
    )


DIGIT_GROUP = re.compile(r"\d+")
DIGIT_RUN = re.compile(r"\d+(?:[\s\-\u2010-\u2015]\d+)*")


def _passes_luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(int(c) for c in reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def detect_card_numbers(text: str) -> list[PIIMatch]:
    # LangChain's built-in detector only matches 16-digit 4-4-4-4 cards, so Amex and Diners slip through.
    # Windows of whole digit groups are tried longest first, so "4242 … 4242 08/29" still finds the card.
    matches = []
    for run in DIGIT_RUN.finditer(text):
        groups = [(run.start() + g.start(), run.start() + g.end()) for g in DIGIT_GROUP.finditer(run.group())]
        i = 0
        while i < len(groups):
            windows, digits = [], ""
            for j in range(i, len(groups)):
                digits += text[groups[j][0] : groups[j][1]]
                if len(digits) > 19:
                    break
                windows.append((j, digits))
            for j, candidate in reversed(windows):
                if len(candidate) >= 13 and _passes_luhn(candidate):
                    start, end = groups[i][0], groups[j][1]
                    matches.append(PIIMatch(type="credit_card", value=text[start:end], start=start, end=end))
                    i = j
                    break
            i += 1
    return matches


def redaction_middleware() -> list[AgentMiddleware]:
    return [
        PIIMiddleware("email", strategy="redact"),
        PIIMiddleware("credit_card", strategy="mask", detector=detect_card_numbers),
    ]


def redact(text: str) -> str:
    # For model calls outside an agent, where middleware can't run: same rules, applied directly.
    for rule in redaction_middleware():
        for match in sorted(rule.detector(text), key=lambda m: m["start"], reverse=True):
            text = f"{text[: match['start']]}[REDACTED_{match['type'].upper()}]{text[match['end'] :]}"
    return text


def redact_ticket(ticket: Ticket) -> Ticket:
    # The email rule misses some real addresses, such as josé@example.com, so hide the sender's exact one first.
    address = re.compile(re.escape(ticket.sender), re.IGNORECASE)
    fields = {name: redact(address.sub("[REDACTED_EMAIL]", getattr(ticket, name))) for name in ("sender", "subject", "body")}
    return ticket.model_copy(update=fields)
