"""Unit tests for the calculator tool (M3-03).

Proves: correct arithmetic; invalid expressions and division by zero return
typed errors; no raw eval (disallowed nodes rejected). No network/LLM needed.
"""

import pytest

from app.tools.calculator import CalculatorInput, calculate


@pytest.mark.parametrize(
    "expression,expected",
    [
        ("2 + 3", "5"),
        ("10 - 4", "6"),
        ("3 * 7", "21"),
        ("8 / 2", "4"),
        ("7 / 2", "3.5"),
        ("2 ** 3", "8"),
        ("10 % 3", "1"),
        ("10 // 3", "3"),
        ("(2 + 3) * 4", "20"),
        ("-5 + 3", "-2"),
        ("+7", "7"),
        ("42", "42"),
        ("3.5 + 2.5", "6"),
    ],
)
def test_calculator_returns_correct_result(expression, expected):
    output = calculate(expression)
    assert output.error is None
    assert output.content == expected


def test_calculator_invalid_expression_typed_error():
    output = calculate("2 +")
    assert output.error is not None
    assert output.error_type == "tool_invalid_input"
    assert output.content == ""


def test_calculator_division_by_zero_typed_error():
    output = calculate("1 / 0")
    assert output.error is not None
    assert output.error_type == "tool_calculation_error"
    assert output.content == ""


def test_calculator_disallowed_nodes_rejected():
    for bad in ["__import__('os')", "2 + x", "abs(5)", "2 . 3", "import os"]:
        output = calculate(bad)
        assert output.error is not None, f"expected error for {bad!r}"
        assert output.content == "", f"expected no content for {bad!r}"


def test_calculator_empty_expression_typed_error():
    output = calculate("")
    assert output.error is not None
    assert output.error_type == "tool_invalid_input"


def test_calculator_input_schema_validation():
    with pytest.raises(Exception):
        CalculatorInput(expression="")
    valid = CalculatorInput(expression="2 + 2")
    assert valid.expression == "2 + 2"
    with pytest.raises(Exception):
        CalculatorInput(expression="x" * 201)
