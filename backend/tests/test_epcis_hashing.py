
import pytest

from backend.domain.services.epcis_consumer import (
    calculate_event_hash,
)


def make_source_event():

    return {
        "eventID": "EVENT-001",
        "type": "ObjectEvent",
        "eventTime": "2026-12-01T10:00:00Z",
        "recordTime": "2026-12-01T10:05:00Z",
        "action": "OBSERVE",
        "bizStep": "shipping",
        "epcList": [
            "urn:epc:id:sgtin:0614141.107346.1001"
        ],
    }


# ==========================================
# TEST 1: SAME EVENT, SAME HASH
# ==========================================

def test_same_event_generates_same_hash():

    event = make_source_event()

    hash_one = calculate_event_hash({
        "source_event": event,
    })

    hash_two = calculate_event_hash({
        "source_event": event,
    })

    assert hash_one == hash_two


# ==========================================
# TEST 2: CHANGED EVENT, DIFFERENT HASH
# ==========================================

def test_changed_event_generates_different_hash():

    event_one = make_source_event()

    event_two = make_source_event()
    event_two["bizStep"] = "receiving"

    hash_one = calculate_event_hash({
        "source_event": event_one,
    })

    hash_two = calculate_event_hash({
        "source_event": event_two,
    })

    assert hash_one != hash_two


# ==========================================
# TEST 3: GENERATED TIMESTAMP DOES NOT
# CHANGE ORIGINAL EVENT HASH
# ==========================================

def test_generated_timestamp_does_not_change_hash():

    source_event = make_source_event()

    normalized_one = {
        "source_event": source_event,
        "record_time_utc": "2026-12-01T10:05:00+00:00",
    }

    normalized_two = {
        "source_event": source_event,
        "record_time_utc": "2026-12-01T11:05:00+00:00",
    }

    hash_one = calculate_event_hash(normalized_one)
    hash_two = calculate_event_hash(normalized_two)

    assert hash_one == hash_two


# ==========================================
# TEST 4: ORIGINAL RECORD TIME CHANGE
# ==========================================

def test_original_record_time_change_changes_hash():

    event_one = make_source_event()

    event_two = make_source_event()
    event_two["recordTime"] = "2026-12-01T11:05:00Z"

    hash_one = calculate_event_hash({
        "source_event": event_one,
    })

    hash_two = calculate_event_hash({
        "source_event": event_two,
    })

    assert hash_one != hash_two


# ==========================================
# TEST 5: FALLBACK WITHOUT SOURCE EVENT
# ==========================================

def test_normalized_event_without_source_event():

    event = {
        "event_id": "EVENT-001",
        "event_type": "ObjectEvent",
        "record_time_original": None,
        "record_time_utc": "2026-12-01T10:05:00+00:00",
    }

    hash_one = calculate_event_hash(event)

    event["record_time_utc"] = "2026-12-01T11:05:00+00:00"

    hash_two = calculate_event_hash(event)

    assert hash_one == hash_two


# ==========================================
# TEST 6: INVALID INPUT
# ==========================================

def test_invalid_event_input():

    with pytest.raises(TypeError):
        calculate_event_hash(None)
