#!/usr/bin/env python3
"""testlint — Python Test Quality Static Analyzer.

AST-based static analysis of Python test files. Detect test antipatterns:
vacuous tests, always-true assertions, flaky indicators, exception swallowing,
duplicate names, and more.

Usage:
    testlint test_example.py          Analyze a test file
    testlint tests/                   Analyze all test files in directory
    testlint --json                   JSON output
    testlint --check                  CI mode (exit 1 on ERROR findings)

Zero dependencies. Python 3.9+ stdlib only.
"""

__version__ = "1.0.0"

import argparse
import ast
import json
import os
import re
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


# ─── Severity & Findings ───────────────────────────────────────────────────

class Severity:
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"

    @staticmethod
    def weight(sev: str) -> int:
        return {"error": 10, "warning": 5, "info": 1}.get(sev, 0)

    @staticmethod
    def color(sev: str) -> str:
        return {"error": "\033[31m", "warning": "\033[33m", "info": "\033[36m"}.get(sev, "")


@dataclass
class Finding:
    rule_id: str
    severity: str
    message: str
    file: str
    line: int
    test_name: str = ""
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# ─── AST Helpers ───────────────────────────────────────────────────────────

def is_test_file(path: str) -> bool:
    """Check if a file is likely a Python test file."""
    name = os.path.basename(path)
    return (name.startswith("test_") or name.endswith("_test.py") or
            name == "tests.py" or name.startswith("test.py"))


def is_test_function(node: ast.AST) -> bool:
    """Check if an AST node is a test function."""
    if isinstance(node, ast.FunctionDef):
        return node.name.startswith("test_") or node.name.startswith("test")
    return False


def is_test_class(node: ast.AST) -> bool:
    """Check if an AST node is a test class."""
    if isinstance(node, ast.ClassDef):
        return (node.name.startswith("Test") or
                any(is_unittest_base(base) for base in node.bases))
    return False


def is_unittest_base(node: ast.AST) -> bool:
    """Check if a base class is unittest.TestCase."""
    if isinstance(node, ast.Attribute):
        return (isinstance(node.value, ast.Name) and
                node.value.id == "unittest" and node.attr == "TestCase")
    if isinstance(node, ast.Name):
        return node.id in ("TestCase", "unittest")
    return False


def get_function_name(node: ast.FunctionDef) -> str:
    """Get fully qualified test name."""
    return node.name


def count_lines(node: ast.AST) -> int:
    """Count lines in an AST node."""
    if hasattr(node, "end_lineno") and hasattr(node, "lineno"):
        return node.end_lineno - node.lineno + 1
    return 0


def has_assertion(node: ast.AST) -> bool:
    """Check if a node contains any assertion."""
    for child in ast.walk(node):
        # assert statement
        if isinstance(child, ast.Assert):
            return True
        # pytest.raises, pytest.warns, pytest.approx
        if isinstance(child, ast.Attribute):
            if isinstance(child.value, ast.Name) and child.value.id == "pytest":
                if child.attr in ("raises", "warns", "approx"):
                    return True
        # self.assert* methods (unittest)
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                if (isinstance(child.func.value, ast.Name) and
                        child.func.value.id == "self" and
                        child.func.attr.startswith("assert")):
                    return True
        # Mock assert methods
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                attr = child.func.attr
                if attr in ("assert_called", "assert_called_once",
                            "assert_called_with", "assert_called_once_with",
                            "assert_not_called", "assert_any_call",
                            "assert_has_calls"):
                    return True
    return False


def has_decorator(node: ast.FunctionDef, names: set) -> bool:
    """Check if function has specific decorators."""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Name) and dec.id in names:
            return True
        if isinstance(dec, ast.Attribute) and dec.attr in names:
            return True
        if isinstance(dec, ast.Call):
            if isinstance(dec.func, ast.Name) and dec.func.id in names:
                return True
            if isinstance(dec.func, ast.Attribute) and dec.func.attr in names:
                return True
    return False


def is_always_true_assertion(node: ast.Assert) -> bool:
    """Check if an assert statement is always true."""
    test = node.test

    # assert True
    if isinstance(test, ast.Constant) and test.value is True:
        return True

    # assert 1, assert "string", assert [1]
    if isinstance(test, ast.Constant) and test.value:
        return True

    # assert 1 == 1, assert "a" == "a"
    if isinstance(test, ast.Compare):
        if (len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq) and
                len(test.comparators) == 1):
            left = test.left
            right = test.comparators[0]
            if (isinstance(left, ast.Constant) and isinstance(right, ast.Constant) and
                    left.value == right.value):
                return True

    return False


def count_assertions(node: ast.AST) -> int:
    """Count assertions in a function body."""
    count = 0
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            count += 1
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                if (isinstance(child.func.value, ast.Name) and
                        child.func.value.id == "self" and
                        child.func.attr.startswith("assert")):
                    count += 1
    return count


def count_fixtures(node: ast.FunctionDef) -> int:
    """Count fixture parameters (args excluding self, cls)."""
    args = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
    return len(args)


def find_sleep_calls(node: ast.AST) -> list:
    """Find time.sleep() calls in a function."""
    sleeps = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                if (isinstance(child.func.value, ast.Name) and
                        child.func.value.id == "time" and
                        child.func.attr == "sleep"):
                    sleeps.append(child)
            elif isinstance(child.func, ast.Name) and child.func.id == "sleep":
                sleeps.append(child)
    return sleeps


def find_broad_except(node: ast.AST) -> list:
    """Find bare except or except Exception handlers."""
    handlers = []
    for child in ast.walk(node):
        if isinstance(child, ast.ExceptHandler):
            if child.type is None:
                handlers.append(("bare except", child))
            elif isinstance(child.type, ast.Name) and child.type.id == "Exception":
                # Check if handler body is just pass
                if (len(child.body) == 1 and isinstance(child.body[0], ast.Pass)):
                    handlers.append(("except Exception: pass", child))
    return handlers


def find_hardcoded_paths(node: ast.AST) -> list:
    """Find hardcoded absolute paths in test code."""
    paths = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            val = child.value
            # Unix absolute paths (but not common test patterns)
            if val.startswith("/") and not val.startswith("//") and len(val) > 3:
                # Skip common harmless patterns
                if not any(val.startswith(p) for p in ["/dev/null", "/tmp", "/api/", "/v1/", "/v2/"]):
                    paths.append(val)
            # Windows absolute paths
            if re.match(r"^[A-Z]:\\", val):
                paths.append(val)
    return paths


def find_magic_numbers(node: ast.AST) -> list:
    """Find non-obvious magic numbers in assertions."""
    magic = []
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            for sub in ast.walk(child):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, (int, float)):
                    # Skip common non-magic values
                    if sub.value not in (0, 1, -1, 2, True, False, None, 0.0, 1.0):
                        magic.append(sub.value)
    return magic


# ─── Rules ─────────────────────────────────────────────────────────────────

RULES = {}


def rule(rule_id: str, severity: str, description: str):
    """Register a rule."""
    def decorator(fn):
        RULES[rule_id] = {
            "id": rule_id,
            "severity": severity,
            "description": description,
            "check": fn,
        }
        return fn
    return decorator


@rule("TL001", Severity.ERROR, "Test has no assertions")
def check_no_assertion(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    # Skip if decorated with @pytest.mark.skip, @unittest.skip, @pytest.fixture
    skip_decorators = {"skip", "skipIf", "skipUnless", "fixture", "parametrize"}
    if has_decorator(func, skip_decorators):
        return findings

    # Skip if function body is just 'pass' or docstring only (placeholder)
    body = func.body
    if len(body) == 1:
        if isinstance(body[0], ast.Pass):
            return findings  # Handled by TL002
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            return findings  # Docstring only — placeholder

    # Skip if uses pytest.raises as context manager
    for child in ast.walk(func):
        if isinstance(child, ast.With):
            for item in child.items:
                if isinstance(item.context_expr, ast.Call):
                    call = item.context_expr
                    if isinstance(call.func, ast.Attribute):
                        if call.func.attr in ("raises", "warns", "deprecated_call"):
                            return findings

    if not has_assertion(func):
        findings.append(Finding(
            rule_id="TL001", severity=Severity.ERROR,
            message=f"Test '{func.name}' has no assertions",
            file=file, line=func.lineno, test_name=func.name,
            detail="A test without assertions passes vacuously. Add assert statements.",
        ))
    return findings


@rule("TL002", Severity.ERROR, "Empty test (only pass or docstring)")
def check_empty_test(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    body = func.body
    is_empty = False

    if len(body) == 1:
        if isinstance(body[0], ast.Pass):
            is_empty = True
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            is_empty = True  # Just a docstring
    elif len(body) == 2:
        # Docstring + pass
        if (isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and
                isinstance(body[1], ast.Pass)):
            is_empty = True

    if is_empty:
        findings.append(Finding(
            rule_id="TL002", severity=Severity.ERROR,
            message=f"Test '{func.name}' is empty (only pass/docstring)",
            file=file, line=func.lineno, test_name=func.name,
            detail="Empty tests provide no value. Implement or remove.",
        ))
    return findings


@rule("TL003", Severity.ERROR, "Always-true assertion")
def check_always_true(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    for child in ast.walk(func):
        if isinstance(child, ast.Assert) and is_always_true_assertion(child):
            findings.append(Finding(
                rule_id="TL003", severity=Severity.ERROR,
                message=f"Test '{func.name}' has an always-true assertion",
                file=file, line=child.lineno, test_name=func.name,
                detail="Assertions like 'assert True' or 'assert 1 == 1' never fail.",
            ))
    return findings


@rule("TL004", Severity.ERROR, "Broad exception handling swallows failures")
def check_exception_swallow(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    handlers = find_broad_except(func)
    for desc, handler in handlers:
        findings.append(Finding(
            rule_id="TL004", severity=Severity.ERROR,
            message=f"Test '{func.name}' has {desc} that may swallow failures",
            file=file, line=handler.lineno, test_name=func.name,
            detail="Bare except or 'except Exception: pass' can hide test failures. Use specific exceptions.",
        ))
    return findings


@rule("TL005", Severity.WARNING, "Sleep call in test (flaky indicator)")
def check_sleep(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    sleeps = find_sleep_calls(func)
    for sleep in sleeps:
        findings.append(Finding(
            rule_id="TL005", severity=Severity.WARNING,
            message=f"Test '{func.name}' uses time.sleep() — flaky test indicator",
            file=file, line=sleep.lineno, test_name=func.name,
            detail="Sleep-based synchronization causes flaky tests. Use polling, events, or mocks.",
        ))
    return findings


@rule("TL006", Severity.WARNING, "Hardcoded absolute path")
def check_hardcoded_path(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    paths = find_hardcoded_paths(func)
    for path in paths[:3]:  # Cap at 3 per function
        findings.append(Finding(
            rule_id="TL006", severity=Severity.WARNING,
            message=f"Test '{func.name}' has hardcoded path: {path[:60]}",
            file=file, line=func.lineno, test_name=func.name,
            detail="Hardcoded paths break on other machines. Use tmp_path, fixtures, or os.path.",
        ))
    return findings


@rule("TL007", Severity.WARNING, "Too many assertions in one test")
def check_too_many_assertions(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    count = count_assertions(func)
    if count > 10:
        findings.append(Finding(
            rule_id="TL007", severity=Severity.WARNING,
            message=f"Test '{func.name}' has {count} assertions (>10)",
            file=file, line=func.lineno, test_name=func.name,
            detail="Tests with many assertions are hard to debug. Split into focused tests.",
        ))
    return findings


@rule("TL008", Severity.WARNING, "Test function too long")
def check_too_long(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    lines = count_lines(func)
    if lines > 50:
        findings.append(Finding(
            rule_id="TL008", severity=Severity.WARNING,
            message=f"Test '{func.name}' is {lines} lines long (>50)",
            file=file, line=func.lineno, test_name=func.name,
            detail="Long tests are hard to understand. Extract helpers or split.",
        ))
    return findings


@rule("TL009", Severity.WARNING, "Too many fixtures/parameters")
def check_too_many_fixtures(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    count = count_fixtures(func)
    if count > 5:
        findings.append(Finding(
            rule_id="TL009", severity=Severity.WARNING,
            message=f"Test '{func.name}' uses {count} fixtures/parameters (>5)",
            file=file, line=func.lineno, test_name=func.name,
            detail="Too many fixtures suggest the test is testing too much. Simplify.",
        ))
    return findings


@rule("TL010", Severity.WARNING, "Subprocess call in test without timeout")
def check_subprocess_no_timeout(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    for child in ast.walk(func):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                if (isinstance(child.func.value, ast.Name) and
                        child.func.value.id == "subprocess" and
                        child.func.attr in ("run", "call", "check_call", "check_output")):
                    # Check for timeout kwarg
                    has_timeout = any(
                        kw.arg == "timeout" for kw in child.keywords
                    )
                    if not has_timeout:
                        findings.append(Finding(
                            rule_id="TL010", severity=Severity.WARNING,
                            message=f"Test '{func.name}' calls subprocess without timeout",
                            file=file, line=child.lineno, test_name=func.name,
                            detail="Subprocess calls without timeout can hang CI indefinitely.",
                        ))
    return findings


@rule("TL011", Severity.WARNING, "Print statement in test")
def check_print_in_test(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    print_count = 0
    for child in ast.walk(func):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Name) and child.func.id == "print":
                print_count += 1
    if print_count > 0:
        findings.append(Finding(
            rule_id="TL011", severity=Severity.WARNING,
            message=f"Test '{func.name}' has {print_count} print statement(s)",
            file=file, line=func.lineno, test_name=func.name,
            detail="Print statements pollute test output. Use logging or remove.",
        ))
    return findings


@rule("TL012", Severity.INFO, "Test name doesn't describe behavior")
def check_test_naming(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    name = func.name
    # Very short names (test_1, test_a, test_it)
    clean = name.replace("test_", "").replace("test", "")
    if len(clean) <= 2 and clean.strip("_"):
        findings.append(Finding(
            rule_id="TL012", severity=Severity.INFO,
            message=f"Test '{func.name}' has a non-descriptive name",
            file=file, line=func.lineno, test_name=func.name,
            detail="Test names should describe what they verify. E.g., test_login_fails_with_bad_password.",
        ))
    return findings


@rule("TL013", Severity.INFO, "Magic numbers in assertions")
def check_magic_numbers(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    magic = find_magic_numbers(func)
    if len(magic) > 3:
        findings.append(Finding(
            rule_id="TL013", severity=Severity.INFO,
            message=f"Test '{func.name}' has {len(magic)} magic numbers in assertions",
            file=file, line=func.lineno, test_name=func.name,
            detail=f"Values like {magic[:3]} should be named constants for clarity.",
        ))
    return findings


@rule("TL014", Severity.WARNING, "Global state modification without cleanup")
def check_global_state(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    # Check for os.environ modification, os.chdir, monkeypatch-like patterns
    modifies_global = False
    has_cleanup = False

    for child in ast.walk(func):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                # os.environ[...] = ..., os.chdir(), os.putenv()
                if isinstance(child.func.value, ast.Name) and child.func.value.id == "os":
                    if child.func.attr in ("chdir", "putenv", "unsetenv"):
                        modifies_global = True
        # os.environ[key] = value (subscript assignment)
        if isinstance(child, ast.Subscript):
            if isinstance(child.value, ast.Attribute):
                if (isinstance(child.value.value, ast.Name) and
                        child.value.value.id == "os" and child.value.attr == "environ"):
                    modifies_global = True

    # Check for cleanup patterns (try/finally, monkeypatch, addCleanup)
    for child in ast.walk(func):
        if isinstance(child, ast.Try) and child.finalbody:
            has_cleanup = True
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                if child.func.attr in ("addCleanup", "monkeypatch", "setenv"):
                    has_cleanup = True

    if modifies_global and not has_cleanup:
        findings.append(Finding(
            rule_id="TL014", severity=Severity.WARNING,
            message=f"Test '{func.name}' modifies global state without cleanup",
            file=file, line=func.lineno, test_name=func.name,
            detail="Global state changes (os.environ, os.chdir) affect other tests. Use fixtures or try/finally.",
        ))
    return findings


@rule("TL015", Severity.INFO, "Commented-out assertion")
def check_commented_assertion(func: ast.FunctionDef, file: str, **ctx) -> list:
    findings = []
    source = ctx.get("source", "")
    if not source:
        return findings

    # Get the source lines for this function
    start = func.lineno - 1
    end = func.end_lineno if hasattr(func, "end_lineno") else start + 50
    func_lines = source.split("\n")[start:end]

    for i, line in enumerate(func_lines):
        stripped = line.strip()
        if stripped.startswith("#") and "assert" in stripped.lower():
            # Skip if it's a regular comment about assertions
            if any(w in stripped.lower() for w in ["todo", "fixme", "note:", "see "]):
                continue
            findings.append(Finding(
                rule_id="TL015", severity=Severity.INFO,
                message=f"Test '{func.name}' has a commented-out assertion",
                file=file, line=start + i + 1, test_name=func.name,
                detail="Commented-out assertions suggest incomplete tests. Uncomment or remove.",
            ))
            break  # One per function is enough
    return findings


# ─── File-level rules ──────────────────────────────────────────────────────

FILE_RULES = {}


def file_rule(rule_id: str, severity: str, description: str):
    """Register a file-level rule."""
    def decorator(fn):
        FILE_RULES[rule_id] = {
            "id": rule_id,
            "severity": severity,
            "description": description,
            "check": fn,
        }
        return fn
    return decorator


@file_rule("TL016", Severity.WARNING, "Duplicate test names in file")
def check_duplicate_names(tree: ast.Module, file: str, **ctx) -> list:
    findings = []
    names = {}

    for node in ast.walk(tree):
        if is_test_function(node):
            name = node.name
            if name in names:
                findings.append(Finding(
                    rule_id="TL016", severity=Severity.WARNING,
                    message=f"Duplicate test name '{name}' (also at line {names[name]})",
                    file=file, line=node.lineno, test_name=name,
                    detail="Duplicate names cause one test to shadow the other. Rename for uniqueness.",
                ))
            else:
                names[name] = node.lineno
    return findings


@file_rule("TL017", Severity.INFO, "No test class grouping")
def check_no_class_grouping(tree: ast.Module, file: str, **ctx) -> list:
    findings = []
    # Count top-level test functions (not in classes)
    top_level_tests = sum(
        1 for node in ast.iter_child_nodes(tree)
        if isinstance(node, ast.FunctionDef) and is_test_function(node)
    )

    if top_level_tests > 15:
        findings.append(Finding(
            rule_id="TL017", severity=Severity.INFO,
            message=f"File has {top_level_tests} top-level test functions without class grouping",
            file=file, line=1,
            detail="Large test files benefit from grouping related tests into classes.",
        ))
    return findings


@file_rule("TL018", Severity.WARNING, "Test file imports production secrets/credentials")
def check_secret_imports(tree: ast.Module, file: str, **ctx) -> list:
    findings = []
    source = ctx.get("source", "")

    # Check for patterns that suggest real credentials in test files
    patterns = [
        (r'(?:API_KEY|SECRET|TOKEN|PASSWORD)\s*=\s*["\'][a-zA-Z0-9_-]{16,}["\']',
         "Hardcoded credential in test file"),
        (r'\.env\.production\b', "Production .env reference in test"),
    ]

    for pat, desc in patterns:
        for i, line in enumerate(source.split("\n"), 1):
            if re.search(pat, line, re.IGNORECASE):
                findings.append(Finding(
                    rule_id="TL018", severity=Severity.WARNING,
                    message=desc,
                    file=file, line=i,
                    detail="Tests should use mock credentials, not real ones.",
                ))
                break  # One per pattern
    return findings


# ─── Analysis engine ───────────────────────────────────────────────────────

def analyze_file(filepath: str, ignore_rules: set = None,
                 min_severity: str = None) -> tuple:
    """Analyze a single test file. Returns (findings, test_count)."""
    ignore_rules = ignore_rules or set()
    findings = []
    test_count = 0

    try:
        source = Path(filepath).read_text(encoding="utf-8", errors="replace")
    except (OSError, IOError) as e:
        return [Finding(
            rule_id="TL000", severity=Severity.ERROR,
            message=f"Cannot read file: {e}",
            file=filepath, line=0,
        )], 0

    try:
        tree = ast.parse(source, filename=filepath)
    except SyntaxError as e:
        return [Finding(
            rule_id="TL000", severity=Severity.ERROR,
            message=f"Syntax error: {e}",
            file=filepath, line=e.lineno or 0,
        )], 0

    ctx = {"source": source}

    # File-level rules
    for rule_id, rule_info in FILE_RULES.items():
        if rule_id in ignore_rules:
            continue
        results = rule_info["check"](tree, filepath, **ctx)
        findings.extend(results)

    # Function-level rules
    for node in ast.walk(tree):
        if is_test_function(node):
            test_count += 1
            for rule_id, rule_info in RULES.items():
                if rule_id in ignore_rules:
                    continue
                results = rule_info["check"](node, filepath, **ctx)
                findings.extend(results)

    # Filter by severity
    if min_severity:
        sev_order = {"error": 0, "warning": 1, "info": 2}
        min_order = sev_order.get(min_severity, 2)
        findings = [f for f in findings if sev_order.get(f.severity, 2) <= min_order]

    # Sort by severity then line
    sev_order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (sev_order.get(f.severity, 2), f.line))

    return findings, test_count


def find_test_files(path: str) -> list:
    """Find all test files in a path."""
    path = Path(path)
    if path.is_file():
        return [str(path)]

    files = []
    for root, dirs, filenames in os.walk(path):
        # Skip common non-test dirs
        dirs[:] = [d for d in dirs if d not in (
            "__pycache__", ".git", ".venv", "venv", "node_modules",
            ".tox", ".eggs", "build", "dist", ".mypy_cache",
        )]
        for f in filenames:
            if f.endswith(".py") and is_test_file(f):
                files.append(os.path.join(root, f))

    return sorted(files)


# ─── Scoring ───────────────────────────────────────────────────────────────

def compute_score(findings: list, test_count: int) -> int:
    """Compute quality score 0-100 (higher is better)."""
    if test_count == 0:
        return 100
    total_penalty = sum(Severity.weight(f.severity) for f in findings)
    # Normalize: 100 - (penalty / test_count) * scale
    penalty_per_test = total_penalty / max(test_count, 1)
    score = max(0, min(100, 100 - int(penalty_per_test * 5)))
    return score


def compute_grade(score: int) -> str:
    """A+ to F grade from score (higher = better)."""
    if score >= 95:
        return "A+"
    if score >= 85:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    if score >= 40:
        return "D"
    return "F"


# ─── Output ────────────────────────────────────────────────────────────────

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
RED = "\033[31m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
CYAN = "\033[36m"


def severity_icon(sev: str) -> str:
    return {"error": "❌", "warning": "⚠️", "info": "ℹ️"}.get(sev, "")


def print_text_report(all_findings: dict, scores: dict, total_tests: int,
                      overall_score: int, overall_grade: str, verbose: bool = False):
    """Print human-readable report."""
    print(f"\n{BOLD}testlint v{__version__}{RESET} — Python Test Quality Analyzer\n")

    # Overall
    grade_color = GREEN if overall_grade.startswith("A") else (YELLOW if overall_grade in ("B", "C") else RED)
    print(f"{BOLD}Grade: {grade_color}{overall_grade}{RESET} ({overall_score}/100)")
    print(f"Tests analyzed: {BOLD}{total_tests}{RESET}")

    total_findings = sum(len(f) for f in all_findings.values())
    error_count = sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.ERROR)
    warn_count = sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.WARNING)
    info_count = sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.INFO)

    print(f"Findings: {BOLD}{total_findings}{RESET}", end="")
    if total_findings:
        parts = []
        if error_count:
            parts.append(f"{error_count} error")
        if warn_count:
            parts.append(f"{warn_count} warning")
        if info_count:
            parts.append(f"{info_count} info")
        print(f" ({', '.join(parts)})")
    else:
        print()

    # Per-file findings
    for filepath, findings in all_findings.items():
        if not findings:
            continue
        rel = os.path.relpath(filepath)
        file_score = scores.get(filepath, 100)
        print(f"\n{BOLD}{CYAN}{rel}{RESET} (score: {file_score}/100)")

        for f in findings:
            icon = severity_icon(f.severity)
            sev_color = Severity.color(f.severity)
            print(f"  {icon} {sev_color}{f.rule_id}{RESET} L{f.line}: {f.message}")
            if verbose and f.detail:
                print(f"     {DIM}{f.detail}{RESET}")

    if total_findings == 0:
        print(f"\n  {GREEN}✓ No issues found. Tests look good!{RESET}")

    print()


def format_json_report(all_findings: dict, scores: dict, total_tests: int,
                       overall_score: int, overall_grade: str) -> dict:
    """Format as JSON-serializable dict."""
    return {
        "version": __version__,
        "grade": overall_grade,
        "score": overall_score,
        "total_tests": total_tests,
        "total_findings": sum(len(f) for f in all_findings.values()),
        "summary": {
            "error": sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.ERROR),
            "warning": sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.WARNING),
            "info": sum(1 for ff in all_findings.values() for f in ff if f.severity == Severity.INFO),
        },
        "files": [
            {
                "path": filepath,
                "score": scores.get(filepath, 100),
                "findings": [f.to_dict() for f in findings],
            }
            for filepath, findings in all_findings.items()
        ],
    }


# ─── CLI ───────────────────────────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        prog="testlint",
        description="Python Test Quality Static Analyzer. "
                    "AST-based analysis of test files for antipatterns.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  testlint test_example.py            Analyze a single test file
  testlint tests/                     Analyze all test files in directory
  testlint . --json                   JSON output for automation
  testlint --check                    CI mode: exit 1 on ERROR findings
  testlint --check warning            CI mode: exit 1 on WARNING+
  testlint --list-rules               Show all rules
  testlint --verbose                  Show fix suggestions
  testlint --ignore TL011,TL013       Ignore specific rules
""",
    )
    parser.add_argument("paths", nargs="*", default=["."],
                        help="Files or directories to analyze (default: .)")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--check", nargs="?", const="error", metavar="SEVERITY",
                        help="CI mode: exit 1 if findings at SEVERITY+ (default: error)")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Show detailed fix suggestions")
    parser.add_argument("--ignore", metavar="RULES",
                        help="Comma-separated rule IDs to ignore")
    parser.add_argument("--severity", metavar="LEVEL",
                        help="Minimum severity to show (error/warning/info)")
    parser.add_argument("--list-rules", action="store_true",
                        help="List all rules and exit")
    parser.add_argument("--version", action="version",
                        version=f"testlint {__version__}")

    return parser.parse_args()


def list_rules():
    """Print all rules."""
    print(f"testlint v{__version__} — Rules\n")
    all_rules = {**RULES, **FILE_RULES}
    for rule_id in sorted(all_rules):
        info = all_rules[rule_id]
        icon = severity_icon(info["severity"])
        sev_color = Severity.color(info["severity"])
        print(f"  {icon} {BOLD}{rule_id}{RESET} [{sev_color}{info['severity']:7s}{RESET}] {info['description']}")
    print(f"\nTotal: {len(all_rules)} rules ({len(RULES)} per-test, {len(FILE_RULES)} per-file)")


def main():
    args = parse_args()

    if args.list_rules:
        list_rules()
        return 0

    ignore_rules = set()
    if args.ignore:
        ignore_rules = {r.strip().upper() for r in args.ignore.split(",")}

    # Find test files
    test_files = []
    for path in args.paths:
        test_files.extend(find_test_files(path))

    if not test_files:
        if not args.json:
            print(f"testlint v{__version__}: No test files found.")
        else:
            print(json.dumps({"version": __version__, "error": "No test files found"}))
        return 0

    # Analyze
    all_findings = {}
    scores = {}
    total_tests = 0

    for filepath in test_files:
        findings, test_count = analyze_file(
            filepath, ignore_rules=ignore_rules,
            min_severity=args.severity,
        )
        all_findings[filepath] = findings
        total_tests += test_count
        scores[filepath] = compute_score(findings, test_count)

    # Overall score
    all_flat = [f for ff in all_findings.values() for f in ff]
    overall_score = compute_score(all_flat, total_tests)
    overall_grade = compute_grade(overall_score)

    # Output
    if args.json:
        report = format_json_report(all_findings, scores, total_tests,
                                    overall_score, overall_grade)
        print(json.dumps(report, indent=2))
    else:
        print_text_report(all_findings, scores, total_tests,
                          overall_score, overall_grade, verbose=args.verbose)

    # CI mode
    if args.check:
        valid_severities = {"error", "warning", "info"}
        check_sev = args.check.lower()
        if check_sev not in valid_severities:
            # --check got a non-severity value (e.g., a file path was consumed)
            # Treat as if --check was used without a value (default to "error")
            check_sev = "error"
            # The consumed value is likely a path — add it back
            if os.path.exists(args.check):
                extra_files = find_test_files(args.check)
                for fp in extra_files:
                    if fp not in all_findings:
                        findings, tc = analyze_file(fp, ignore_rules=ignore_rules,
                                                    min_severity=args.severity)
                        all_findings[fp] = findings
                        total_tests += tc
                        all_flat.extend(findings)

        sev_order = {"error": 0, "warning": 1, "info": 2}
        check_order = sev_order.get(check_sev, 0)
        matching = [f for f in all_flat if sev_order.get(f.severity, 2) <= check_order]
        if matching:
            if not args.json:
                print(f"{RED}CI CHECK FAILED: {len(matching)} finding(s) at {check_sev.upper()} or above{RESET}")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
