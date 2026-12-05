
import hashlib
import os
import shutil
from pathlib import Path
from typing import Any

import clamd


class DocumentSecurityScanner:
    """
    ClamAV malware scanning and document quarantine.

    Modes:
      disabled: scanning is explicitly disabled (development only).
      optional: scanner unavailable -> reject/quarantine.
      required: scanner unavailable -> reject/quarantine.

    Infected files are always quarantined.
    """

    VALID_MODES = {"disabled", "optional", "required"}

    def __init__(
        self,
        quarantine_dir: str = "./data/quarantine",
        mode: str | None = None,
        host: str | None = None,
        port: int | None = None,
    ):
        self.mode = (
            mode or os.getenv("RAG_MALWARE_SCAN_MODE", "disabled")
        ).lower()

        if self.mode not in self.VALID_MODES:
            raise ValueError(
                f"Invalid malware scan mode: {self.mode}"
            )

        self.host = host or os.getenv("CLAMAV_HOST", "127.0.0.1")
        self.port = int(
            port or os.getenv("CLAMAV_PORT", "3310")
        )

        self.quarantine_dir = Path(quarantine_dir)
        self.quarantine_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

    @staticmethod
    def calculate_sha256(file_path: str | Path) -> str:
        digest = hashlib.sha256()

        with open(file_path, "rb") as file:
            for block in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):
                digest.update(block)

        return digest.hexdigest()

    def quarantine(
        self,
        file_path: str | Path,
        reason: str,
    ) -> dict[str, Any]:
        source = Path(file_path)

        if not source.exists() or not source.is_file():
            raise FileNotFoundError(str(source))

        file_hash = self.calculate_sha256(source)

        destination = self.quarantine_dir / (
            f"{file_hash}_{source.name}"
        )

        if destination.exists():
            return {
                "status": "QUARANTINED",
                "reason": reason,
                "file_hash": file_hash,
                "quarantine_path": str(destination),
            }

        shutil.copy2(source, destination)

        return {
            "status": "QUARANTINED",
            "reason": reason,
            "file_hash": file_hash,
            "quarantine_path": str(destination),
        }

    def _connect(self):
        scanner = clamd.ClamdNetworkSocket(
            host=self.host,
            port=self.port,
            timeout=10,
        )

        scanner.ping()
        return scanner

    def scan(self, file_path: str | Path) -> dict[str, Any]:
        path = Path(file_path)

        if not path.exists() or not path.is_file():
            raise FileNotFoundError(str(path))

        file_hash = self.calculate_sha256(path)

        if self.mode == "disabled":
            return {
                "status": "SKIPPED",
                "reason": "Malware scanning disabled by configuration",
                "file_hash": file_hash,
            }

        try:
            scanner = self._connect()

            with open(path, "rb") as file:
                result = scanner.instream(file)

            scan_result = result.get("stream")

            if not scan_result:
                quarantine = self.quarantine(
                    path,
                    "ClamAV returned an invalid scan response",
                )

                return {
                    **quarantine,
                    "scanner": "ClamAV",
                }

            status, signature = scan_result

            if status == "OK":
                return {
                    "status": "CLEAN",
                    "scanner": "ClamAV",
                    "file_hash": file_hash,
                }

            if status == "FOUND":
                quarantine = self.quarantine(
                    path,
                    f"Malware detected: {signature}",
                )

                return {
                    **quarantine,
                    "scanner": "ClamAV",
                    "threat": signature,
                }

            quarantine = self.quarantine(
                path,
                f"Unknown ClamAV result: {scan_result}",
            )

            return {
                **quarantine,
                "scanner": "ClamAV",
            }

        except Exception as exc:
            quarantine = self.quarantine(
                path,
                f"Malware scanner unavailable or failed: {exc}",
            )

            return {
                **quarantine,
                "scanner": "ClamAV",
                "error": str(exc),
            }

    def ensure_clean(self, file_path: str | Path) -> dict[str, Any]:
        result = self.scan(file_path)

        if result["status"] in {"CLEAN", "SKIPPED"}:
            return result

        raise DocumentSecurityError(
            result.get("reason", "Document rejected by security scanner"),
            result,
        )


class DocumentSecurityError(Exception):

    def __init__(
        self,
        message: str,
        scan_result: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.scan_result = scan_result or {}
