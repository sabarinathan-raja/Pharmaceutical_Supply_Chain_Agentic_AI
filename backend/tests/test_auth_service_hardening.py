import pytest

from backend.domain.services.auth_service import (
    validate_password_policy,
    MAX_FAILED_ATTEMPTS,
    LOCKOUT_MINUTES,
)


def test_valid_password():
    validate_password_policy("SecurePass123!")


@pytest.mark.parametrize(
    "password",
    [
        "short",
        "lowercasepassword1!",
        "UPPERCASEPASSWORD1!",
        "NoNumbersHere!!",
        "NoSpecialCharacter123",
    ],
)
def test_invalid_passwords(password):
    with pytest.raises(ValueError):
        validate_password_policy(password)


def test_lockout_configuration():
    assert MAX_FAILED_ATTEMPTS == 5
    assert LOCKOUT_MINUTES == 15


def test_password_policy_rejects_empty_password():
    with pytest.raises(ValueError):
        validate_password_policy("")