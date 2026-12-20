"""AgentState — LangGraph state shared across graph nodes for one conversation turn.

One instance per user turn. The graph rebuilds it from the persisted
conversation history at the start of every request, so the database is the
durable source of truth and the checkpointer only provides in-run thread
isolation keyed by ``thread_id = conversation_id``.
"""

from typing import Any, Optional, TypedDict


class AgentState(TypedDict, total=False):
    """Mutable state carried through ``llm_reason`` -> ``tool_execute`` -> ``respond``."""

    # --- Identity ---------------------------------------------------------
    conversation_id: str
    user_id: str
    correlation_id: str

    # --- Conversation history -------------------------------------------
    # List of ``{"role": ..., "content": ...}`` message dicts loaded from the DB.
    messages: list[dict[str, Any]]

    # --- Current turn ----------------------------------------------------
    user_message: Optional[str]
    # Tool calls the LLM requested this turn.
    tool_calls: list[dict[str, Any]]
    # Tool results to feed back to the LLM.
    tool_results: list[dict[str, Any]]
    # MCP registry snapshot for this turn's permission gates (#45).
    mcp_registry: dict[str, Any]

    # --- Produced response ----------------------------------------------
    response: Optional[str]

    # --- Telemetry -------------------------------------------------------
    model: Optional[str]
    tokens_used: Optional[int]
    cost_cents: Optional[int]
    latency_ms: Optional[int]

    # --- Errors / control ------------------------------------------------
    error: Optional[str]
    next: Optional[str]
    streaming: bool
