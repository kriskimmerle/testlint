"""Example test file with common antipatterns for testlint to catch."""

import os
import time
import subprocess


# TL002: Empty test
def test_placeholder():
    pass


# TL002: Docstring-only test
def test_documented_but_empty():
    """This test needs implementation."""


# TL003: Always-true assertion
def test_always_passes():
    assert True


def test_tautology():
    assert 1 == 1


# TL001: No assertions
def test_no_assertion():
    result = 1 + 1
    print(result)


# TL004: Exception swallowing
def test_swallows_errors():
    try:
        result = 1 / 0
    except:
        pass


def test_swallows_exception():
    try:
        result = int("not a number")
    except Exception:
        pass


# TL005: Sleep in test
def test_with_sleep():
    time.sleep(2)
    assert True


# TL006: Hardcoded path
def test_hardcoded_path():
    path = "/Users/developer/projects/myapp/config.json"
    assert os.path.exists(path) or True


# TL007: Too many assertions (>10)
def test_too_many_assertions():
    assert 1 == 1
    assert 2 == 2
    assert 3 == 3
    assert 4 == 4
    assert 5 == 5
    assert 6 == 6
    assert 7 == 7
    assert 8 == 8
    assert 9 == 9
    assert 10 == 10
    assert 11 == 11


# TL010: Subprocess without timeout
def test_subprocess_no_timeout():
    result = subprocess.run(["echo", "hello"], capture_output=True)
    assert result.returncode == 0


# TL011: Print in test
def test_with_print():
    result = 42
    print(f"The result is {result}")
    assert result == 42


# TL012: Non-descriptive name
def test_a():
    assert True


# TL014: Global state modification
def test_modifies_env():
    os.environ["MY_TEST_VAR"] = "test_value"
    assert os.environ.get("MY_TEST_VAR") == "test_value"


# TL016: Duplicate test name
def test_duplicate():
    assert 1 == 1


def test_duplicate():
    assert 2 == 2


# TL015: Commented-out assertion
def test_with_commented_assertion():
    result = calculate_something()
    # assert result == 42
    pass


def calculate_something():
    return 42
