"""Regression tests for issue #81 — OpenAI tool-calling contract.

Proves the assistant ``tool_calls`` → ``tool`` message pair with matching
``tool_call_id`` is fed back to the LLM after tool execution, plain questions
answer with no tool, and history replays across turns.

``llm_stream`` and the web_search tool are monkeypatched, so no real NVIDIA
NIM / Tavily call is made. Runs without credentials.
"""

from httpx import AsyncClient, ASGITransport
import pytest

from app.main import app
import app.api.routes.chat as chat_mod
import app.graph.nodes as nodes_mod
from app.db.session import get_db
from app.db.models import AuditEvent, Conversation, Message, User
from app.core.security import create_access_token, hash_password
from app.tools.web_search import WebSearchOutput, WebSearchResult
import uuid


def _web_search_tool_call(call_id: str = "call_1") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "web_search", "arguments": '{"query": "q"}'},
    }


def _fake_web_search_canned():
    return WebSearchOutput(
        results=[
            WebSearchResult(
                title="Source Page",
                url="https://example.com/source",
                content="The answer is 42.",
            )
        ],
        source_url="https://example.com/source",
        title="Source Page",
        fetched_at="2026-12-15T00:00:00+00:00",
    )


async def _fake_web_search(query, max_results=5, client=None):
    return _fake_web_search_canned()


class _FakeLLMStream:
    """Replay a script of (delta, accumulated, tool_calls) yields.

    ``inspect`` callback, if given, receives the state before each yield so
    tests can assert on the messages assembled in ``state``.
    """

    def __init__(self, scripts, inspect=None):
        self.scripts = list(scripts)
        self.inspect = inspect

    async def __call__(self, state, client=None, tools=None):
        for delta, accumulated, tool_calls in self.scripts.pop(0):
            state["tool_calls"] = tool_calls or []
            if self.inspect is not None:
                self.inspect(state)
            yield delta, accumulated, tool_calls


def _headers(user):
    token = create_access_token({"sub": str(user.id)})
    return {"Authorization": f"Bearer {token}"}


async def _override_get_db(db_session):
    async def _gen():
        yield db_session

    return _gen


async def _post(db_session, monkeypatch, conv_id, content, llm_stream, user, path="/message"):
    app.dependency_overrides[get_db] = await _override_get_db(db_session)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/api/chat/{conv_id}{path}",
                json={"content": content},
                headers=_headers(user),
            )
    finally:
        app.dependency_overrides.pop(get_db, None)
    return resp


@pytest.mark.asyncio
async def test_plain_question_no_tool_message(db_session, monkeypatch):
    """(a) plain question completes with no tool message in the payload."""
    user = User(
        email=f"regression-plain-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    conv = Conversation(user_id=str(user.id), title="plain")
    db_session.add(conv)
    await db_session.flush()

    captured = {}

    def inspect(state):
        captured["messages"] = list(state.get("messages", []))

    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [
                    ("Bonjour le monde!", "Bonjour le monde!", None),
                ]
            ],
            inspect=inspect,
        ),
    )
    # tool_execute must NOT be invoked for a plain question.
    monkeypatch.setattr(nodes_mod, "tool_execute", lambda state: (_ for _ in ()).throw(AssertionError("tool_execute called for plain question")))

    resp = await _post(db_session, monkeypatch, conv.id, "hello", None, user)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: token\ndata: Bonjour le monde!" in body
    assert "event: done\ndata:" in body
    assert "event: error" not in body

    # No tool_calls were requested, so no tool role messages in the payload.
    roles = [m.get("role") for m in captured.get("messages", [])]
    assert "tool" not in roles

    # Persisted: user + assistant only.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(Message).where(
            Message.conversation_id == str(conv.id)
        ).order_by(Message.order_number)
    )
    messages = result.scalars().all()
    assert [m.role for m in messages] == ["user", "assistant"]


@pytest.mark.asyncio
async def test_search_question_tool_calls_tool_pair_same_id(db_session, monkeypatch):
    """(b) search question: assistant tool_calls -> tool pair with same id.

    Asserts the state fed to the second LLM pass carries an assistant message
    with tool_calls, then one tool message per result whose tool_call_id
    matches the call id, and the final answer cites the source.
    """
    user = User(
        email=f"regression-search-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    conv = Conversation(user_id=str(user.id), title="search")
    db_session.add(conv)
    await db_session.flush()

    captured = {}

    def inspect(state):
        captured["messages"] = list(state.get("messages", []))

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search)
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[
                [
                    ("Looking up ", "Looking up ", [_web_search_tool_call()]),
                ],
                [
                    ("The answer is 42 per https://example.com/source.", "The answer is 42 per https://example.com/source.", None),
                ],
            ],
            inspect=inspect,
        ),
    )

    resp = await _post(db_session, monkeypatch, conv.id, "What is the answer?", None, user)
    assert resp.status_code == 200, resp.text
    body = resp.text
    assert "event: done\ndata:" in body
    assert "event: error" not in body
    assert "https://example.com/source" in body

    # The second pass sees assistant(tool_calls) then tool(tool_call_id=call_1).
    roles = [m.get("role") for m in captured.get("messages", [])]
    assert "tool" in roles
    tool_msgs = [m for m in captured.get("messages", []) if m.get("role") == "tool"]
    assert len(tool_msgs) == 1
    assert tool_msgs[0].get("tool_call_id") == "call_1"

    assistant_tool_msgs = [
        m for m in captured.get("messages", []) if m.get("role") == "assistant" and m.get("tool_calls")
    ]
    assert len(assistant_tool_msgs) == 1
    assert assistant_tool_msgs[0]["tool_calls"][0]["id"] == "call_1"

    # Audit: tool_call_succeeded recorded.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(AuditEvent).where(
            AuditEvent.event_name == "tool_call_succeeded",
            AuditEvent.conversation_id == str(conv.id),
        )
    )
    assert result.scalars().all()


@pytest.mark.asyncio
async def test_second_turn_after_tool_turn_history_replay(db_session, monkeypatch):
    """(c) second turn after a tool turn completes (history replay).

    First turn uses a tool; second turn is a plain question that replays the
    persisted history (user + assistant) and answers without a tool.
    """
    user = User(
        email=f"regression-replay-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=hash_password("x"),
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    conv = Conversation(user_id=str(user.id), title="replay")
    db_session.add(conv)
    await db_session.flush()

    turn = {"count": 0}
    captured = {}

    def inspect(state):
        captured["messages"] = list(state.get("messages", []))

    def script_for_turn():
        turn["count"] += 1
        if turn["count"] == 1:
            return [
                (
                    "Looking up ",
                    "Looking up ",
                    [_web_search_tool_call()],
                ),
                (
                    "The answer is 42 per https://example.com/source.",
                    "The answer is 42 per https://example.com/source.",
                    None,
                ),
            ]
        # Second turn: plain answer, replays history, no tool.
        return [("Bonjour le monde!", "Bonjour le monde!", None)]

    monkeypatch.setattr(nodes_mod, "_web_search_fn", _fake_web_search)
    monkeypatch.setattr(
        chat_mod,
        "llm_stream",
        _FakeLLMStream(
            scripts=[script_for_turn(), script_for_turn()],
            inspect=inspect,
        ),
    )

    # Turn 1: tool turn.
    resp1 = await _post(db_session, monkeypatch, conv.id, "What is the answer?", None, user)
    assert resp1.status_code == 200, resp1.text

    # Turn 2: plain question, history replayed.
    resp2 = await _post(db_session, monkeypatch, conv.id, "hello again", None, user)
    assert resp2.status_code == 200, resp2.text
    body2 = resp2.text
    assert "event: token\ndata: Bonjour le monde!" in body2
    assert "event: done\ndata:" in body2
    assert "event: error" not in body2

    # History replayed: user + assistant from turn 1, then user + assistant turn 2.
    result = await db_session.execute(
        __import__("sqlalchemy", fromlist=["select"]).select(Message).where(
            Message.conversation_id == str(conv.id)
        ).order_by(Message.order_number)
    )
    messages = result.scalars().all()
    assert [m.role for m in messages] == ["user", "assistant", "user", "assistant"]
