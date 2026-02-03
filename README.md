# testlint

Python Test Quality Static Analyzer. AST-based analysis of test files for antipatterns: vacuous tests, always-true assertions, flaky indicators, exception swallowing, and more.

Zero dependencies. Python 3.9+ stdlib only.

## Why

Every codebase has bad tests hiding in plain sight:
- Tests with no assertions (they always pass — vacuously)
- `assert True` (congratulations, you tested nothing)
- `except: pass` in tests (failures get swallowed silently)
- `time.sleep(5)` (flaky test waiting to happen)
- Duplicate test names (one shadows the other)

Existing tools catch *code* quality issues (flake8, pylint, mypy). Runtime tools catch *flaky* tests (pytest-flakefinder, flaky). **Nobody catches test *quality* issues via static analysis.** testlint fills that gap.

## Install

```bash
curl -O https://raw.githubusercontent.com/kriskimmerle/testlint/main/testlint.py
chmod +x testlint.py
```

No pip install. No dependencies. One file.

## Usage

```bash
testlint test_example.py              # Analyze a test file
testlint tests/                       # Analyze all test files in directory
testlint .                            # Analyze current directory
testlint --json                       # JSON output
testlint tests/ --check               # CI mode: exit 1 on ERROR findings
testlint tests/ --check warning       # CI mode: exit 1 on WARNING+
testlint --list-rules                 # Show all rules
testlint --verbose                    # Show fix suggestions
testlint --ignore TL011,TL013         # Ignore specific rules
testlint --severity warning           # Show only warnings and errors
```

## Rules

18 rules across 3 severity levels:

### Error (test is broken or meaningless)

| Rule | Description |
|------|-------------|
| TL001 | Test has no assertions (passes vacuously) |
| TL002 | Empty test (only `pass` or docstring) |
| TL003 | Always-true assertion (`assert True`, `assert 1 == 1`) |
| TL004 | Broad exception handling swallows failures (`except: pass`) |

### Warning (likely problem)

| Rule | Description |
|------|-------------|
| TL005 | `time.sleep()` in test (flaky indicator) |
| TL006 | Hardcoded absolute path (breaks portability) |
| TL007 | Too many assertions in one test (>10) |
| TL008 | Test function too long (>50 lines) |
| TL009 | Too many fixtures/parameters (>5) |
| TL010 | `subprocess` call without timeout (can hang CI) |
| TL011 | Print statement in test (pollutes output) |
| TL014 | Global state modification without cleanup (`os.environ`, `os.chdir`) |
| TL016 | Duplicate test names in file (one shadows the other) |
| TL018 | Hardcoded credentials in test file |

### Info (code quality)

| Rule | Description |
|------|-------------|
| TL012 | Non-descriptive test name (`test_a`, `test_1`) |
| TL013 | Magic numbers in assertions (>3 unexplained numbers) |
| TL015 | Commented-out assertion |
| TL017 | No class grouping for large files (>15 top-level tests) |

## Output

### Text (default)

```
testlint v1.0.0 — Python Test Quality Analyzer

Grade: F (14/100)
Tests analyzed: 17
Findings: 37 (25 error, 8 warning, 4 info)

examples/test_bad.py (score: 14/100)
  ❌ TL002 L9: Test 'test_placeholder' is empty (only pass/docstring)
  ❌ TL003 L20: Test 'test_always_passes' has an always-true assertion
  ⚠️ TL005 L50: Test 'test_with_sleep' uses time.sleep() — flaky test indicator
  ℹ️ TL012 L89: Test 'test_a' has a non-descriptive name
```

### JSON

```bash
testlint --json tests/ | jq '.summary'
```

```json
{
  "error": 25,
  "warning": 8,
  "info": 4
}
```

## CI/CD Integration

### GitHub Actions

```yaml
- name: Lint test quality
  run: python testlint.py tests/ --check
```

### Pre-commit

```yaml
- repo: local
  hooks:
    - id: testlint
      name: Test quality check
      entry: python testlint.py --check
      language: python
      types: [python]
      files: ^tests/
```

## Smart Detection

testlint understands pytest and unittest patterns:
- **pytest.raises** as context manager → counted as assertion
- **self.assert*** methods → counted as assertion (unittest)
- **Mock.assert_called*** → counted as assertion
- **@pytest.mark.skip** → skipped test not flagged for missing assertions
- **@pytest.fixture** → fixture functions not flagged as tests
- **monkeypatch** → recognized as proper cleanup mechanism

## License

MIT
