"""Example test file with good practices."""

import os
import pytest


def test_addition():
    """Verify basic addition works."""
    result = 1 + 1
    assert result == 2


def test_string_concatenation():
    """Verify string concatenation."""
    result = "hello" + " " + "world"
    assert result == "hello world"
    assert len(result) == 11


def test_list_operations():
    """Verify list append and length."""
    items = []
    items.append("item1")
    items.append("item2")
    assert len(items) == 2
    assert "item1" in items


def test_division_by_zero_raises():
    """Verify division by zero raises ZeroDivisionError."""
    with pytest.raises(ZeroDivisionError):
        _ = 1 / 0


def test_file_operations(tmp_path):
    """Verify file write and read using tmp_path fixture."""
    test_file = tmp_path / "test.txt"
    test_file.write_text("hello")
    assert test_file.read_text() == "hello"


def test_environment_variable(monkeypatch):
    """Verify env var handling with proper cleanup via monkeypatch."""
    monkeypatch.setenv("MY_VAR", "test_value")
    assert os.environ.get("MY_VAR") == "test_value"
