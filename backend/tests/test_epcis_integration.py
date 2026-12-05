
import pytest

from backend.domain.services.normalizer import normalize_epcis_event
from backend.domain.services.epc_identifier_service import (
    extract_sgtin_identifier,
    extract_epc_list,
)


def valid_epcis_event():
    return {
        "eventID": "urn:uuid:test-event-001",
        "eventType": "ObjectEvent",
        "eventTime": "2026-11-30T10:00:00+05:30",
        "recordTime": "2026-11-30T10:05:00+05:30",
        "bizStep": "urn:epcglobal:cbv:bizstep:shipping",
        "disposition": "urn:epcglobal:cbv:disp:in_transit",
        "epcList": [
            "urn:epc:id:sgtin:0614141.112345.400"
        ],
    }


# ==========================================
# NORMALIZER TESTS
# ==========================================

def test_normalizer_event_type():
    result = normalize_epcis_event(valid_epcis_event())

    assert result["event_type"] == "OBJECT"


def test_normalizer_business_step():
    result = normalize_epcis_event(valid_epcis_event())

    assert result["biz_step"] == "SHIPPING"


def test_normalizer_timezone_conversion():
    result = normalize_epcis_event(valid_epcis_event())

    assert result["event_time_utc"].endswith("+00:00")


def test_normalizer_preserves_epc_list():
    result = normalize_epcis_event(valid_epcis_event())

    assert len(result["epc_list"]) == 1
    assert result["epc_list"][0].startswith(
        "urn:epc:id:sgtin:"
    )


def test_normalizer_rejects_missing_event_time():
    event = valid_epcis_event()
    event.pop("eventTime")

    with pytest.raises((ValueError, TypeError, KeyError)):
        normalize_epcis_event(event)


# ==========================================
# EPC IDENTIFIER TESTS
# ==========================================

def test_sgtin_identifier_extraction():

    result = extract_sgtin_identifier(
        "urn:epc:id:sgtin:0614141.112345.400"
    )

    assert result["gtin"] ==  "06141411123453"
    assert result["serial_number"] == "400"


def test_epc_list_extraction():

    result = extract_epc_list([
        "urn:epc:id:sgtin:0614141.112345.400"
    ])

    assert len(result["identifiers"]) == 1
    assert result["count"] == 1
    assert result["unsupported"] == []

    identifier = result["identifiers"][0]

    assert identifier["scheme"] == "SGTIN"
    assert identifier["gtin"] == "06141411123453"
    assert identifier["serial_number"] == "400"


def test_unsupported_epc_identifier():

    result = extract_epc_list([
        "urn:epc:id:sscc:0614141.1234567890"
    ])

    assert len(result["unsupported"]) == 1
