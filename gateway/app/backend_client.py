"""HTTP batch forwarder for Mode A (ESP32 -> USB Serial -> Python Gateway -> Backend)."""

from __future__ import annotations

from collections import deque
import json
import logging
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .validator import ValidatedRecord

logger = logging.getLogger(__name__)


def normalize_batch_url(url: str) -> str:
    """Normalize base URL or full batch endpoint into `.../api/v1/readings/batch`."""
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        return ""
    if cleaned.endswith("/readings/batch"):
        return cleaned
    if cleaned.endswith("/api/v1"):
        return f"{cleaned}/readings/batch"
    return f"{cleaned}/api/v1/readings/batch"


def _default_post_json(
    url: str,
    payload: dict[str, Any],
    api_key: str,
    timeout_s: float,
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["X-API-Key"] = api_key.strip()
    req = Request(url, data=body, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else {}
            return int(resp.status), parsed
    except HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {err_body[:200]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error: {exc.reason}") from exc


class BackendBatchForwarder:
    """Buffer validated serial records, suppress duplicates, and POST batches to FastAPI."""

    def __init__(
        self,
        backend_url: str,
        api_key: str = "",
        batch_size: int = 5,
        max_buffer: int = 120,
        timeout_s: float = 10.0,
        event_label: str | None = None,
        post_fn: Callable[[str, dict[str, Any], str, float], tuple[int, dict[str, Any]]] | None = None,
    ) -> None:
        self.batch_url = normalize_batch_url(backend_url)
        self.api_key = api_key
        self.batch_size = max(1, int(batch_size))
        self.max_buffer = max(self.batch_size, int(max_buffer))
        self.timeout_s = timeout_s
        self.event_label = event_label.strip() if event_label and event_label.strip() else None
        self._post_fn = post_fn or _default_post_json

        self._buffer: deque[tuple[str, dict[str, Any]]] = deque(maxlen=self.max_buffer)
        self._seen_keys: deque[str] = deque(maxlen=1000)
        self._seen_set: set[str] = set()

        self.batches_sent = 0
        self.readings_accepted = 0
        self.duplicates_ignored = 0
        self.buffer_dropped = 0
        self.failed_flushes = 0

    def _dedup_signature(self, record: ValidatedRecord) -> str:
        if record.seq is not None and record.uptime_ms is not None:
            return f"{record.device_id}:seq={record.seq}:uptime={record.uptime_ms}"
        return f"{record.device_id}:ts={record.timestamp_utc}"

    def _remember_signature(self, sig: str) -> bool:
        if sig in self._seen_set:
            return False
        if len(self._seen_keys) == self._seen_keys.maxlen:
            evicted = self._seen_keys.popleft()
            self._seen_set.discard(evicted)
        self._seen_keys.append(sig)
        self._seen_set.add(sig)
        return True

    def enqueue(self, record: ValidatedRecord) -> bool:
        """Queue a non-malformed record for backend ingestion. Returns False if skipped/duplicate."""
        if not self.batch_url or record.data_quality == "MALFORMED":
            return False
        if not record.device_id or record.device_id == "unknown-device":
            return False

        sig = self._dedup_signature(record)
        if not self._remember_signature(sig):
            self.duplicates_ignored += 1
            return False

        item: dict[str, Any] = {
            "device_id": record.device_id,
            "timestamp": record.timestamp_utc,
            "seq": record.seq,
            "uptime_ms": record.uptime_ms,
            "ok": record.ok,
            "event": record.event,
            "voltage": record.voltage,
            "current": record.current,
            "power": record.power,
            "energy": record.energy,
            "frequency": record.frequency,
            "pf": record.power_factor,
        }
        if self.event_label is not None:
            item["event_label"] = self.event_label

        if len(self._buffer) == self._buffer.maxlen:
            self.buffer_dropped += 1
        self._buffer.append((record.device_id, item))

        if len(self._buffer) >= self.batch_size:
            self.flush(force=False)
        return True

    def flush(self, force: bool = True) -> int:
        """Send buffered readings to backend in `batch_size` chunks. Returns accepted count."""
        if not self.batch_url or not self._buffer:
            return 0

        total_accepted = 0
        while self._buffer and (force or len(self._buffer) >= self.batch_size):
            first_device = self._buffer[0][0]
            chunk: list[dict[str, Any]] = []
            popped: list[tuple[str, dict[str, Any]]] = []
            while self._buffer and len(chunk) < self.batch_size and self._buffer[0][0] == first_device:
                entry = self._buffer.popleft()
                popped.append(entry)
                chunk.append(entry[1])

            if not chunk:
                break

            payload = {
                "device_id": first_device,
                "buffered_dropped": self.buffer_dropped,
                "readings": chunk,
            }
            try:
                status_code, resp_json = self._post_fn(
                    self.batch_url, payload, self.api_key, self.timeout_s
                )
                if 200 <= status_code < 300:
                    self.batches_sent += 1
                    accepted = int(resp_json.get("accepted", len(chunk)))
                    dups = int(resp_json.get("duplicates_ignored", 0))
                    self.readings_accepted += accepted
                    self.duplicates_ignored += dups
                    total_accepted += accepted
                    logger.info(
                        "Gateway forwarded %d readings for %s (accepted=%d, dups=%d)",
                        len(chunk),
                        first_device,
                        accepted,
                        dups,
                    )
                else:
                    raise RuntimeError(f"Unexpected HTTP status {status_code}")
            except Exception as exc:
                self.failed_flushes += 1
                logger.warning(
                    "Backend batch upload failed (%s); keeping %d readings buffered (total buffered=%d)",
                    exc,
                    len(popped),
                    len(self._buffer) + len(popped),
                )
                for entry in reversed(popped):
                    if len(self._buffer) < self._buffer.maxlen:
                        self._buffer.appendleft(entry)
                    else:
                        self.buffer_dropped += 1
                break
        return total_accepted
