"""Unit tests for Pydantic schema validation in chat routes.

Tests MessageIn and ConversationOut models from app.api.routes.chat.
No database — pure schema validation logic.
"""

from app.api.routes.chat import MessageIn, ConversationOut


def test_message_in_valid():
    """MessageIn accepts a non-empty content string."""
    msg = MessageIn(content="hello world")
    assert msg.content == "hello world"


def test_message_in_empty_content():
    """MessageIn accepts empty content string."""
    msg = MessageIn(content="")
    assert msg.content == ""


def test_message_in_missing_content():
    """MessageIn requires content field."""
    import pydantic

    try:
        MessageIn()  # type: ignore[call-arg]
        assert False, "Expected ValidationError"
    except pydantic.ValidationError:
        pass


def test_conversation_out_valid():
    """ConversationOut accepts id and optional title."""
    conv = ConversationOut(id="conv-1", title="My chat")
    assert conv.id == "conv-1"
    assert conv.title == "My chat"


def test_conversation_out_title_optional():
    """ConversationOut title is optional (None)."""
    conv = ConversationOut(id="conv-1")
    assert conv.id == "conv-1"
    assert conv.title is None
