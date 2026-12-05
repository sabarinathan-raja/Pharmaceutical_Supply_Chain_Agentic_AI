
import pytest

from backend.domain.services import epcis_processing_service as service


def test_build_processor_returns_callable():

    processor = service.build_epcis_processor(
        partner_id="PARTNER-001",
        event_version="2.0",
    )

    assert callable(processor)


def test_build_processor_forwards_payload_and_context(monkeypatch):

    captured = {}

    def fake_process_epcis_payload(
        raw_payload,
        partner_id=None,
        event_version="2.0",
    ):
        captured["raw_payload"] = raw_payload
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version

        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        service,
        "process_epcis_payload",
        fake_process_epcis_payload,
    )

    processor = service.build_epcis_processor(
        partner_id="PARTNER-001",
        event_version="2.0",
    )

    payload = b'{"eventType":"ObjectEvent"}'

    result = processor(payload)

    assert result == {"status": "SUCCESS"}
    assert captured["raw_payload"] == payload
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"


def test_processor_accepts_runtime_partner_and_version(monkeypatch):

    captured = {}

    def fake_process_epcis_payload(
        raw_payload,
        partner_id=None,
        event_version="2.0",
    ):
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version
        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        service,
        "process_epcis_payload",
        fake_process_epcis_payload,
    )

    processor = service.build_epcis_processor()

    result = processor(
        b'{"eventType":"ObjectEvent"}',
        partner_id="PARTNER-002",
        event_version="2.1",
    )

    assert result["status"] == "SUCCESS"
    assert captured["partner_id"] == "PARTNER-002"
    assert captured["event_version"] == "2.1"


def test_processor_forwards_configured_partner(monkeypatch):

    captured = {}

    def fake_process_epcis_payload(
        raw_payload,
        partner_id=None,
        event_version="2.0",
    ):
        captured["partner_id"] = partner_id
        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        service,
        "process_epcis_payload",
        fake_process_epcis_payload,
    )

    processor = service.build_epcis_processor(
        partner_id="PARTNER-CONFIGURED",
    )

    processor(b'{"eventType":"ObjectEvent"}')

    assert captured["partner_id"] == "PARTNER-CONFIGURED"


def test_processor_preserves_processing_exception(monkeypatch):

    def fake_process_epcis_payload(
        raw_payload,
        partner_id=None,
        event_version="2.0",
    ):
        raise RuntimeError("Simulated processing failure")

    monkeypatch.setattr(
        service,
        "process_epcis_payload",
        fake_process_epcis_payload,
    )

    processor = service.build_epcis_processor()

    with pytest.raises(
        RuntimeError,
        match="Simulated processing failure",
    ):
        processor(b'{"eventType":"ObjectEvent"}')
