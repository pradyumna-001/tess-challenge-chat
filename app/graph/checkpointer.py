"""LangGraph checkpointer seam for Trilha.

Provides the checkpointer instance used by the agent graph plus helpers to
rebuild ``AgentState`` from persisted conversation history.

Durability: the database (``messages`` table) is the source of truth. The
checkpointer (``MemorySaver``) provides in-run thread isolation keyed by
``thread_id = conversation_id``. At the start of each request the chat
endpoints reload history from the DB into the state, so a service restart
preserves conversation history.
"""

from langgraph.checkpoint.memory import MemorySaver

checkpointer = MemorySaver()


def thread_config(thread_id: str) -> dict:
    """LangGraph run config scoping a conversation to a thread.

    ``thread_id`` is the conversation id, so two conversations never share
    graph state.
    """
    return {"configurable": {"thread_id": thread_id}}


def build_state(
    *,
    conversation_id: str,
    user_id: str,
    correlation_id: str,
    messages: list[dict],
    user_message: str | None = None,
) -> dict:
    """Build a fresh ``AgentState`` for a turn, seeded with persisted history."""
    return {
        "conversation_id": conversation_id,
        "user_id": user_id,
        "correlation_id": correlation_id,
        "messages": list(messages),
        "user_message": user_message,
        "tool_calls": [],
        "tool_results": [],
        "response": None,
        "model": None,
        "tokens_used": None,
        "cost_cents": None,
        "latency_ms": None,
        "error": None,
        "next": "llm_reason",
        "streaming": True,
    }
