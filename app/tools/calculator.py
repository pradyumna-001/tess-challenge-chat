"""Calculator tool — Tier 2 deterministic tool (ADR 023).

Safe arithmetic using a restricted AST walker — no raw ``eval``. Allowed
nodes: binary ops (+ - * / // % **), unary +/- and parenthesised constants,
and numeric constants. Anything else (names, calls, attributes) is rejected
with a typed error.

Contract:
- Pydantic input schema (validated)
- Structured output ``{content, error, error_type}``
- Deterministic, no external call, no tokens consumed
"""

from __future__ import annotations

import ast
import operator
from typing import Any

from pydantic import BaseModel, Field


class CalculatorInput(BaseModel):
    """Validated input for the calculator tool."""

    expression: str = Field(
        min_length=1,
        max_length=200,
        description="Arithmetic expression to evaluate safely.",
    )


class CalculatorOutput(BaseModel):
    """Structured tool output."""

    content: str
    error: str | None = None
    error_type: str | None = None


# Allowlist of binary operators.
_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

# Allowlist of unary operators.
_UNOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_node(node: ast.AST) -> Any:
    """Recursively evaluate a restricted AST node.

    Raises ``ValueError`` for any disallowed node type.
    """
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("only numeric constants are allowed")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        op = _BINOPS.get(type(node.op))
        if op is None:
            raise ValueError(f"unsupported operator: {type(node.op).__name__}")
        return op(left, right)
    if isinstance(node, ast.UnaryOp):
        operand = _eval_node(node.operand)
        op = _UNOPS.get(type(node.op))
        if op is None:
            raise ValueError(f"unsupported unary operator: {type(node.op).__name__}")
        return op(operand)
    raise ValueError(f"disallowed expression element: {type(node).__name__}")


def calculate(expression: str) -> CalculatorOutput:
    """Safely evaluate an arithmetic expression.

    Returns a ``CalculatorOutput`` with the result on success, or a typed
    error (``tool_invalid_input`` / ``tool_calculation_error``) on failure.
    Never raises to the caller.
    """
    if not expression or not expression.strip():
        return CalculatorOutput(
            content="",
            error="calculator requires a non-empty expression",
            error_type="tool_invalid_input",
        )

    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        return CalculatorOutput(
            content="",
            error=f"invalid expression: {exc.msg}",
            error_type="tool_invalid_input",
        )

    try:
        result = _eval_node(tree)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        return CalculatorOutput(
            content="",
            error=str(exc) or "calculation failed",
            error_type="tool_calculation_error",
        )

    # Format: drop trailing .0 for whole numbers.
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return CalculatorOutput(content=str(result))
