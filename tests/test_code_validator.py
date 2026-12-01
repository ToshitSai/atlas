"""Tests for Atlas AI code block syntax validation and repair."""
from backend.code_validator import extract_code_blocks, validate_python_code, repair_markdown_code_blocks


def test_extract_code_blocks():
    md = "Here is some code:\n```python\nprint('hello')\n```\nAnd more:\n```json\n{\"a\": 1}\n```"
    blocks = extract_code_blocks(md)
    assert len(blocks) == 2
    assert blocks[0][0] == "python"
    assert "print('hello')" in blocks[0][1]
    assert blocks[1][0] == "json"


def test_validate_python_code():
    valid, msg = validate_python_code("def foo(x):\n    return x * 2")
    assert valid is True

    invalid, msg = validate_python_code("def foo(x):\n    return x *")
    assert invalid is False
    assert "Syntax error" in msg


def test_repair_unclosed_fence():
    unclosed = "Here is python:\n```python\nx = [1, 2, 3]\n"
    repaired = repair_markdown_code_blocks(unclosed)
    assert repaired.endswith("```")
    assert repaired.count("```") % 2 == 0


def test_repair_trailing_bracket():
    broken = "```python\nresult = sum([1, 2, 3\n```"
    repaired = repair_markdown_code_blocks(broken)
    assert "sum([1, 2, 3])" in repaired
