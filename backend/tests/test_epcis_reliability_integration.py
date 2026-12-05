
import pytest

from backend.domain.services.epcis_reliability import (
    make_idempotency_key,
    calculate_payload_hash,
    _processor_accepts_context,
    _invoke_processor,
)


# ==========================================
# 1. IDEMPOTENCY TESTS
# ==========================================

def test_idempotency_key_is_deterministic():

    key1 = make_idempotency_key(
        "PARTNER-001",
        "EVENT-001",
        "2.0",
    )

    key2 = make_idempotency_key(
        "PARTNER-001",
        "EVENT-001",
        "2.0",
    )

    assert key1 == key2


def test_idempotency_key_is_partner_scoped():

    key1 = make_idempotency_key(
        "PARTNER-001",
        "EVENT-001",
        "2.0",
    )

    key2 = make_idempotency_key(
        "PARTNER-002",
        "EVENT-001",
        "2.0",
    )

    assert key1 != key2


def test_idempotency_key_is_version_scoped():

    key1 = make_idempotency_key(
        "PARTNER-001",
        "EVENT-001",
        "2.0",
    )

    key2 = make_idempotency_key(
        "PARTNER-001",
        "EVENT-001",
        "2.1",
    )

    assert key1 != key2


# ==========================================
# 2. PAYLOAD HASH TESTS
# ==========================================

def test_payload_hash_is_deterministic():

    payload = b'{"eventType":"ObjectEvent"}'

    hash1 = calculate_payload_hash(payload)
    hash2 = calculate_payload_hash(payload)

    assert hash1 == hash2


def test_payload_hash_changes_when_payload_changes():

    payload1 = b'{"eventType":"ObjectEvent"}'
    payload2 = b'{"eventType":"AggregationEvent"}'

    hash1 = calculate_payload_hash(payload1)
    hash2 = calculate_payload_hash(payload2)

    assert hash1 != hash2


# ==========================================
# 3. PROCESSOR COMPATIBILITY TESTS
# ==========================================

def test_processor_accepts_context():

    def processor(raw_payload, partner_id, event_version):
        return True

    assert _processor_accepts_context(processor) is True


def test_processor_supports_single_argument():

    def processor(raw_payload):
        return True

    assert _processor_accepts_context(processor) is False


# ==========================================
# 4. PROCESSOR INVOCATION TESTS
# ==========================================

def test_invoke_processor_with_context():

    captured = {}

    def processor(raw_payload, partner_id, event_version):

        captured["raw_payload"] = raw_payload
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version

        return "SUCCESS"

    result = _invoke_processor(
        processor,
        b'{"eventType":"ObjectEvent"}',
        "PARTNER-001",
        "2.0",
    )

    assert result == "SUCCESS"
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"


def test_invoke_processor_without_context():

    captured = {}

    def processor(raw_payload):

        captured["raw_payload"] = raw_payload

        return "SUCCESS"

    result = _invoke_processor(
        processor,
        b'{"eventType":"ObjectEvent"}',
        "PARTNER-001",
        "2.0",
    )

    assert result == "SUCCESS"
    assert captured["raw_payload"] == (
        b'{"eventType":"ObjectEvent"}'
    )
