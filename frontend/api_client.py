from __future__ import annotations

import os
from typing import Any

import requests


class APIError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class PharmaAPI:
    def __init__(self, base_url: str, token: str | None = None):
        self.base_url = (base_url or "http://127.0.0.1:8000").rstrip("/")
        self.token = token
        self.timeout = float(os.getenv("PHARMA_API_TIMEOUT", "25"))

    def request(self, method: str, path: str, *, params=None, json=None, headers=None):
        request_headers = {"Accept": "application/json"}
        if self.token:
            request_headers["Authorization"] = f"Bearer {self.token}"
        if headers:
            request_headers.update(headers)
        try:
            response = requests.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                json=json,
                headers=request_headers,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise APIError(
                f"Cannot connect to Pharma API at {self.base_url}. Check that FastAPI is running. ({exc})"
            ) from exc

        if not response.ok:
            try:
                body: Any = response.json()
                detail = body.get("detail", body) if isinstance(body, dict) else body
                if isinstance(detail, (dict, list)):
                    # Keep errors human-readable; never dump raw response JSON in the UI.
                    if isinstance(detail, dict):
                        detail = detail.get("message") or detail.get("reason") or str(detail)
                    else:
                        detail = "; ".join(str(x) for x in detail)
            except ValueError:
                detail = response.text[:300] or response.reason
            raise APIError(str(detail), response.status_code)

        if response.status_code == 204 or not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {"message": response.text}

    def login(self, email: str, password: str):
        return self.request("POST", "/api/v1/auth/login", json={"email": email, "password": password})

    def register(self, full_name: str, email: str, password: str):
        return self.request(
            "POST",
            "/api/v1/auth/register",
            json={"full_name": full_name, "email": email, "password": password},
        )

    def me(self):
        return self.request("GET", "/api/v1/auth/me")

    def logout(self):
        return self.request("POST", "/api/v1/auth/logout")

    def health(self):
        return self.request("GET", "/health")

    def readiness(self):
        return self.request("GET", "/ready")

    def retry_health(self):
        return self.request("GET", "/api/v1/epcis/retry-worker/health")

    def inbox_event(self, idempotency_key: str):
        return self.request("GET", f"/api/v1/events/inbox/{idempotency_key}")

    def dlq(self):
        return self.request("GET", "/api/v1/events/dlq")

    def replay_dlq(self, dlq_id: str):
        return self.request("POST", "/api/v1/events/replay", json={"dlq_id": dlq_id})

    def quarantine(self):
        return self.request("GET", "/api/v1/events/quarantine")

    def quarantine_detail(self, dlq_id: str):
        return self.request("GET", f"/api/v1/events/quarantine/{dlq_id}")

    def submit_correction(self, dlq_id: str, corrected_payload: dict, reason: str):
        return self.request(
            "POST",
            "/api/v1/events/quarantine/correct",
            json={"dlq_id": dlq_id, "corrected_payload": corrected_payload, "correction_reason": reason},
        )

    def replay_correction(self, correction_id: str):
        return self.request("POST", f"/api/v1/events/quarantine/corrections/{correction_id}/replay")

    def correction_audit(self, correction_id: str):
        return self.request("GET", f"/api/v1/events/quarantine/corrections/{correction_id}/audit")

    def retry_pending(self, limit: int = 20):
        return self.request("POST", "/api/v1/events/retry", params={"limit": limit})

    def ingest_epcis(self, payload: dict, partner_id: str, version: str, correlation_id: str):
        return self.request(
            "POST",
            "/api/v1/events/epcis",
            json=payload,
            headers={
                "X-Partner-Id": partner_id,
                "X-Event-Version": version,
                "X-Correlation-Id": correlation_id,
            },
        )

    def product(self, gtin: str):
        return self.request("GET", f"/api/v1/products/{gtin}")

    def create_product(self, payload: dict):
        return self.request("POST", "/api/v1/products", json=payload)

    def create_batch(self, payload: dict):
        return self.request("POST", "/api/v1/products/batches", json=payload)

    def create_serials(self, payload: dict):
        return self.request("POST", "/api/v1/products/serials", json=payload)

    def update_product_status(self, gtin: str, status: str):
        return self.request("PATCH", f"/api/v1/products/{gtin}/status", json={"status": status})
