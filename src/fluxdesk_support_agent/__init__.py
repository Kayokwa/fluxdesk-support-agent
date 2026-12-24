import os

# Read when LangGraph is imported: checkpoints may only be loaded into the types our state declares.
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")


def main() -> None:
    from fluxdesk_support_agent.cli import main as run

    run()
