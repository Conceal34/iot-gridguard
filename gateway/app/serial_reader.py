"""Serial port discovery, resilient ESP32 USB reader, and mock serial source."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import random
import threading
import time
from typing import Iterator, Protocol

import serial
from serial import SerialException
from serial.tools import list_ports

logger = logging.getLogger(__name__)

# Common USB-to-UART bridge VIDs for ESP32 dev boards (CP210x, CH340, FTDI, Espressif)
ESP32_USB_VIDS = {0x10C4, 0x1A86, 0x0403, 0x303A}
ESP32_PORT_KEYWORDS = ("cp210", "ch340", "ch341", "ch910", "ftdi", "usb serial", "uart", "esp32")


@dataclass(frozen=True)
class SerialPortInfo:
    """Metadata describing a discovered OS serial port."""

    device: str
    description: str
    hwid: str
    vid: int | None
    pid: int | None
    likely_esp32: bool


class SerialLineSource(Protocol):
    """Protocol implemented by both hardware and mock serial line readers."""

    source_mode: str

    def iter_lines(self) -> Iterator[str]:
        """Yield decoded text lines until stopped."""

    def stop(self) -> None:
        """Signal the reader to shut down gracefully."""


def list_serial_ports() -> list[SerialPortInfo]:
    """Enumerate available serial ports and flag likely ESP32 USB-UART adapters."""
    ports: list[SerialPortInfo] = []
    for port in list_ports.comports():
        desc_lower = f"{port.description or ''} {port.manufacturer or ''}".lower()
        likely = (port.vid in ESP32_USB_VIDS) or any(
            kw in desc_lower for kw in ESP32_PORT_KEYWORDS
        )
        ports.append(
            SerialPortInfo(
                device=port.device,
                description=port.description or "Unknown",
                hwid=port.hwid or "",
                vid=port.vid,
                pid=port.pid,
                likely_esp32=likely,
            )
        )
    return ports


def auto_detect_port(preferred_port: str | None = None) -> str | None:
    """Return an explicit port or auto-select the most likely ESP32 serial port."""
    if preferred_port and preferred_port.lower() != "auto":
        return preferred_port

    ports = list_serial_ports()
    likely_ports = [p for p in ports if p.likely_esp32]
    if likely_ports:
        return likely_ports[0].device

    # Avoid picking motherboard COM1 unless no USB serial candidates exist and it's the only port.
    non_com1 = [p for p in ports if p.device.upper() != "COM1"]
    if non_com1:
        return non_com1[0].device
    return None


def _open_serial_no_dtr(port: str, baudrate: int, timeout: float) -> serial.Serial:
    """Open serial port without asserting DTR/RTS so ESP32 does not hard-reset on attach."""
    conn = serial.Serial()
    conn.port = port
    conn.baudrate = baudrate
    conn.timeout = timeout
    conn.dtr = False
    conn.rts = False
    conn.open()
    conn.reset_input_buffer()
    return conn


class ESP32SerialReader:
    """Continuously read lines from an ESP32 over USB serial with auto-reconnection."""

    source_mode = "serial"

    def __init__(
        self,
        port: str | None = None,
        baud_rate: int = 115200,
        timeout_s: float = 1.0,
        reconnect_initial_s: float = 1.0,
        reconnect_max_s: float = 10.0,
        stop_event: threading.Event | None = None,
        serial_factory=_open_serial_no_dtr,
        port_detector=auto_detect_port,
    ) -> None:
        self.configured_port = port
        self.baud_rate = baud_rate
        self.timeout_s = timeout_s
        self.reconnect_initial_s = reconnect_initial_s
        self.reconnect_max_s = reconnect_max_s
        self._stop_event = stop_event or threading.Event()
        self._serial_factory = serial_factory
        self._port_detector = port_detector
        self._conn = None

    def stop(self) -> None:
        """Request graceful shutdown and close any active serial connection."""
        self._stop_event.set()
        self._close_connection()

    def _close_connection(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            finally:
                self._conn = None

    def _send_usb_handshake(self) -> None:
        """Notify ESP32 firmware that a USB gateway is active so it disables Wi-Fi."""
        if self._conn is not None and hasattr(self._conn, "write"):
            self._conn.write(b"MODE:USB\n")

    def iter_lines(self) -> Iterator[str]:
        """Yield incoming lines from USB serial, reconnecting on disconnect or port loss."""
        backoff = self.reconnect_initial_s

        while not self._stop_event.is_set():
            target_port = self._port_detector(self.configured_port)
            if not target_port:
                logger.warning(
                    "No ESP32 serial port detected. Retrying in %.1fs...", backoff
                )
                self._stop_event.wait(backoff)
                backoff = min(backoff * 2.0, self.reconnect_max_s)
                continue

            try:
                logger.info("Connecting to ESP32 on %s at %d baud...", target_port, self.baud_rate)
                self._conn = self._serial_factory(
                    port=target_port,
                    baudrate=self.baud_rate,
                    timeout=self.timeout_s,
                )
                logger.info("Connected to %s.", target_port)
                backoff = self.reconnect_initial_s

                connected_at = time.monotonic()
                last_handshake_at = 0.0
                usb_mode_confirmed = False

                while not self._stop_event.is_set():
                    if not usb_mode_confirmed:
                        now = time.monotonic()
                        handshake_interval = 0.5 if (now - connected_at) < 5.0 else 10.0
                        if now - last_handshake_at >= handshake_interval:
                            self._send_usb_handshake()
                            last_handshake_at = now

                    raw_bytes = self._conn.readline()
                    if not raw_bytes:
                        continue
                    decoded = raw_bytes.decode("utf-8", errors="replace")
                    if "Mode: USB Serial Gateway" in decoded or '"device_id"' in decoded:
                        usb_mode_confirmed = True
                    elif "GridGuard PZEM" in decoded or "Mode: Standalone Wi-Fi" in decoded:
                        usb_mode_confirmed = False
                        connected_at = time.monotonic()
                        last_handshake_at = 0.0
                    yield decoded

            except (SerialException, OSError) as exc:
                logger.error("Serial connection lost on %s: %s", target_port, exc)
                self._close_connection()
                if not self._stop_event.is_set():
                    logger.info("Reconnecting in %.1fs...", backoff)
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2.0, self.reconnect_max_s)
            finally:
                self._close_connection()


class MockSerialReader:
    """Simulated ESP32 serial stream matching `iot-gridguard-arduino.ino` output."""

    source_mode = "mock"

    def __init__(
        self,
        device_id: str = "gridguard-node-1",
        interval_s: float = 2.0,
        inject_faults: bool = False,
        seed: int = 42,
        stop_event: threading.Event | None = None,
    ) -> None:
        self.device_id = device_id
        self.interval_s = interval_s
        self.inject_faults = inject_faults
        self._rng = random.Random(seed)
        self._stop_event = stop_event or threading.Event()

    def stop(self) -> None:
        """Request graceful shutdown of the mock serial stream."""
        self._stop_event.set()

    def iter_lines(self) -> Iterator[str]:
        """Yield realistic boot diagnostics, JSON telemetry, and optional fault packets."""
        yield "GridGuard PZEM-004T-100A (v4.0) Wi-Fi Node\n"
        yield 'Connecting to Wi-Fi "SIMULATED_2_4GHZ"...\n'
        yield "Wi-Fi connected! ESP32 IP: 192.168.1.150\n"

        seq = 0
        energy_kwh = 0.010
        start_monotonic = time.monotonic()

        while not self._stop_event.is_set():
            seq += 1
            uptime_ms = int((time.monotonic() - start_monotonic) * 1000) + 2000

            if self.inject_faults and seq % 7 == 0:
                yield "PZEM read error (NaN); reporting event to cloud.\n"
                err_payload = {
                    "device_id": self.device_id,
                    "seq": seq,
                    "uptime_ms": uptime_ms,
                    "ok": False,
                    "event": "pzem_read_error",
                }
                yield json.dumps(err_payload) + "\n"
            elif self.inject_faults and seq % 11 == 0:
                yield '{"device_id":"' + self.device_id + '","seq":' + str(seq) + ',"voltage":\n'
            else:
                voltage = round(230.0 + self._rng.uniform(-2.5, 2.5), 2)
                current = round(0.32 + self._rng.uniform(-0.04, 0.05), 3)
                pf = round(0.54 + self._rng.uniform(-0.03, 0.03), 2)
                power = round(voltage * current * pf, 2)
                energy_kwh = round(energy_kwh + (power / 1000.0) * (self.interval_s / 3600.0), 3)
                frequency = round(50.0 + self._rng.uniform(-0.1, 0.1), 1)
                payload = {
                    "device_id": self.device_id,
                    "seq": seq,
                    "uptime_ms": uptime_ms,
                    "ok": True,
                    "voltage": voltage,
                    "current": current,
                    "power": power,
                    "energy": energy_kwh,
                    "frequency": frequency,
                    "pf": pf,
                }
                yield json.dumps(payload) + "\n"
                yield "POST 200 (ok)\n"

            self._stop_event.wait(self.interval_s)
