from types import SimpleNamespace
from enum import Enum

from backend.core.permissions import (
    normalize_role,
    has_role,
    has_permission,
)


class UserRole(Enum):
    QA = "QA"
    OPERATOR = "OPERATOR"


def make_user(role):
    return SimpleNamespace(role=role)


def test_normalize_string_role():
    user = make_user("qa")
    assert normalize_role(user) == "QA"


def test_normalize_enum_role():
    user = make_user(UserRole.QA)
    assert normalize_role(user) == "QA"


def test_allowed_role():
    user = make_user("QA")
    assert has_role(user, {"QA", "REVIEWER"}) is True


def test_disallowed_role():
    user = make_user("OPERATOR")
    assert has_role(user, {"QA", "REVIEWER"}) is False


def test_qa_can_read_product():
    user = make_user("QA")
    assert has_permission(user, "product:read") is True


def test_operator_cannot_read_product():
    user = make_user("OPERATOR")
    assert has_permission(user, "product:read") is False


def test_admin_cannot_submit_human_review():
    user = make_user("ADMIN")
    assert has_permission(user, "review:submit") is False


def test_integration_admin_can_replay():
    user = make_user("INTEGRATION_ADMIN")
    assert has_permission(user, "events:replay") is True


def test_unknown_role_has_no_permissions():
    user = make_user("UNKNOWN_ROLE")
    assert has_permission(user, "events:replay") is False


def test_missing_role_has_no_permissions():
    user = SimpleNamespace()
    assert normalize_role(user) == ""
    assert has_permission(user, "product:read") is False

def test_admin_can_replay_dlq_event():
    user = make_user("ADMIN")
    assert has_permission(user, "events:replay") is True


def test_admin_can_submit_correction():
    user = make_user("ADMIN")
    assert has_permission(user, "events:correct") is True


def test_integration_admin_can_submit_correction():
    user = make_user("INTEGRATION_ADMIN")
    assert has_permission(user, "events:correct") is True


def test_operator_cannot_submit_correction():
    user = make_user("OPERATOR")
    assert has_permission(user, "events:correct") is False
