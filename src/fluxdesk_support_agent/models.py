from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

# Swapping provider is a one-line change: "openai:gpt-…", "google_genai:gemini-…".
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
