# Testing Best Practices Guide

What testlint checks for and why it matters.

## Core Principles

1. **Critical code must have tests** - Security, authentication, payments, data loss paths
2. **Tests should be maintainable** - Clear names, no magic values, good structure
3. **Coverage is a guide, not a goal** - 100% coverage doesn't mean bug-free
4. **Test behavior, not implementation** - Tests should survive refactors

## What testlint Detects

### 1. Missing Tests for Critical Functions

**Why it matters:**
Functions that handle authentication, authorization, payments, or data deletion MUST have tests.

**Example:**
```python
# src/auth.py - testlint will flag this
def verify_password(password: str, hash: str) -> bool:
    """Verify password against hash."""
    return bcrypt.checkpw(password.encode(), hash.encode())

# No corresponding test found in tests/
```

**Fix:**
```python
# tests/test_auth.py
def test_verify_password_correct():
    hash = bcrypt.hashpw(b"secret", bcrypt.gensalt())
    assert verify_password("secret", hash.decode())

def test_verify_password_incorrect():
    hash = bcrypt.hashpw(b"secret", bcrypt.gensalt())
    assert not verify_password("wrong", hash.decode())

def test_verify_password_empty():
    hash = bcrypt.hashpw(b"secret", bcrypt.gensalt())
    assert not verify_password("", hash.decode())
```

### 2. Weak Assertions

**Why it matters:**
Tests that don't actually verify behavior give false confidence.

**Bad:**
```python
def test_user_creation():
    user = create_user("alice", "alice@example.com")
    assert user  # ❌ Only checks truthy, not correctness
```

**Good:**
```python
def test_user_creation():
    user = create_user("alice", "alice@example.com")
    assert user.username == "alice"
    assert user.email == "alice@example.com"
    assert user.id is not None
    assert user.created_at is not None
```

### 3. Missing Error Path Tests

**Why it matters:**
Error handling is where most bugs hide.

**Example:**
```python
# ❌ Only tests happy path
def test_divide():
    assert divide(10, 2) == 5

# ✅ Also tests edge cases
def test_divide_by_zero():
    with pytest.raises(ZeroDivisionError):
        divide(10, 0)

def test_divide_negative():
    assert divide(-10, 2) == -5

def test_divide_floats():
    assert divide(10, 3) == pytest.approx(3.333, rel=1e-2)
```

### 4. Tests Without Cleanup

**Why it matters:**
Tests should be isolated. Side effects from one test shouldn't affect others.

**Bad:**
```python
def test_create_file():
    with open("test.txt", "w") as f:
        f.write("data")
    assert os.path.exists("test.txt")
    # ❌ File left behind
```

**Good:**
```python
def test_create_file(tmp_path):
    # pytest provides tmp_path fixture
    file = tmp_path / "test.txt"
    file.write_text("data")
    assert file.exists()
    # ✅ Cleaned up automatically

# Or use teardown
def test_create_file_manual():
    try:
        with open("test.txt", "w") as f:
            f.write("data")
        assert os.path.exists("test.txt")
    finally:
        if os.path.exists("test.txt"):
            os.remove("test.txt")
```

### 5. Slow Tests (No Mocking)

**Why it matters:**
Slow tests don't get run. Fast tests run on every commit.

**Slow (1-5 seconds per test):**
```python
def test_api_endpoint():
    response = requests.get("https://api.example.com/data")  # Real HTTP call
    assert response.status_code == 200
```

**Fast (<100ms):**
```python
def test_api_endpoint(mocker):
    mock_get = mocker.patch("requests.get")
    mock_get.return_value.status_code = 200
    mock_get.return_value.json.return_value = {"data": "test"}
    
    response = fetch_data()
    assert response == {"data": "test"}
```

### 6. Brittle Tests (Too Specific)

**Why it matters:**
Tests should verify behavior, not implementation details.

**Brittle:**
```python
def test_user_dict():
    user = get_user(1)
    # ❌ Breaks if we add/remove fields
    assert user == {
        "id": 1,
        "name": "Alice",
        "email": "alice@example.com",
        "created": "2025-01-01T00:00:00Z",
        "updated": "2025-01-15T12:30:00Z",
    }
```

**Robust:**
```python
def test_user_dict():
    user = get_user(1)
    # ✅ Only checks what matters
    assert user["id"] == 1
    assert user["name"] == "Alice"
    assert user["email"] == "alice@example.com"
    # Don't care about timestamps
```

### 7. Magic Numbers

**Why it matters:**
Tests should be readable without context.

**Bad:**
```python
def test_discount():
    assert calculate_discount(100, 20) == 80  # ❌ What is 20?
```

**Good:**
```python
def test_discount():
    price = 100
    discount_percent = 20
    expected = 80
    assert calculate_discount(price, discount_percent) == expected
```

## Testing Patterns

### Arrange-Act-Assert (AAA)

```python
def test_user_login():
    # Arrange - set up test data
    user = create_user("alice", "password123")
    
    # Act - perform the action
    result = login("alice", "password123")
    
    # Assert - verify the outcome
    assert result.success is True
    assert result.user_id == user.id
```

### Fixtures for Reusable Setup

```python
@pytest.fixture
def sample_user():
    user = create_user("alice", "alice@example.com")
    yield user
    # Cleanup
    delete_user(user.id)

def test_user_update(sample_user):
    update_user(sample_user.id, email="newemail@example.com")
    updated = get_user(sample_user.id)
    assert updated.email == "newemail@example.com"
```

### Parameterized Tests

```python
@pytest.mark.parametrize("input,expected", [
    (0, 0),
    (1, 1),
    (2, 4),
    (3, 9),
    (10, 100),
])
def test_square(input, expected):
    assert square(input) == expected
```

### Test Doubles (Mocks, Stubs, Fakes)

```python
# Mock - verify calls were made
def test_send_email(mocker):
    mock_smtp = mocker.patch("smtplib.SMTP")
    send_welcome_email("alice@example.com")
    mock_smtp.return_value.send_message.assert_called_once()

# Stub - return fake data
def test_fetch_user(mocker):
    mocker.patch("db.query", return_value={"id": 1, "name": "Alice"})
    user = fetch_user(1)
    assert user.name == "Alice"

# Fake - working implementation
class FakeDatabase:
    def __init__(self):
        self.data = {}
    
    def save(self, key, value):
        self.data[key] = value
    
    def get(self, key):
        return self.data.get(key)
```

## Coverage Goals

| Code Type | Minimum Coverage | Why |
|-----------|------------------|-----|
| Security | 100% | Auth, crypto, access control - no exceptions |
| Business logic | 80-90% | Core features users depend on |
| Utilities | 70-80% | Helpers, formatters, parsers |
| UI/Views | 50-60% | Integration tests more valuable |
| Infrastructure | Variable | Test critical paths, mock IO |

**Note:** Focus on critical paths first, then increase coverage.

## Running testlint

```bash
# Check test coverage for critical functions
testlint --check-critical

# Show missing tests
testlint --show-missing

# Integrate with pytest
testlint --pytest-integration

# CI mode (fail if coverage below threshold)
testlint --check --threshold 80
```

## CI Integration

```yaml
# .github/workflows/test.yml
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Run tests
        run: pytest --cov=src tests/
      
      - name: Check test quality
        run: |
          pip install testlint
          testlint --check-critical
```

## Test Smells (What to Avoid)

### ❌ Sleep in Tests
```python
def test_async_operation():
    trigger_async()
    time.sleep(5)  # ❌ Flaky, slow
    assert operation_completed()
```

### ❌ Hidden Dependencies
```python
# ❌ Depends on external state
def test_feature():
    # Assumes database has specific data
    user = get_user(1)
    assert user.name == "Alice"
```

### ❌ Multiple Assertions on Different Concepts
```python
def test_everything():
    # ❌ Tests multiple unrelated things
    assert add(1, 2) == 3
    assert user.email == "test@example.com"
    assert file_exists("data.txt")
    # Split into separate tests
```

### ❌ Testing Framework Code
```python
def test_pytest_assert():
    # ❌ Don't test your tools
    assert True == True
```

## Resources

- [testlint on GitHub](https://github.com/kriskimmerle/testlint)
- [pytest documentation](https://docs.pytest.org/)
- [Python Testing Best Practices](https://docs.python-guide.org/writing/tests/)
- [Test Smells Catalog](https://testsmells.org/)
