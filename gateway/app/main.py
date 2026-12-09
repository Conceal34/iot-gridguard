"""Entry point for the GridGuard Phase 1 Python serial gateway."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import signal
import sys
import threading

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.backend_client import BackendBatchForwarder  # noqa: E402
    from app.data_logger import CsvDataLogger, default_csv_path  # noqa: E402
    from app.parser import parse_serial_line  # noqa: E402
    from app.serial_reader import (  # noqa: E402
        ESP32SerialReader,
        MockSerialReader,
        SerialLineSource,
        list_serial_ports,
    )
    from app.validator import (  # noqa: E402
        ReadingValidator,
        ValidatedRecord,
        build_malformed_record,
    )
else:
    from .backend_client import BackendBatchForwarder
    from .data_logger import CsvDataLogger, default_csv_path
    from .parser import parse_serial_line
    from .serial_reader import (
        ESP32SerialReader,
        MockSerialReader,
        SerialLineSource,
        list_serial_ports,
    )
    from .validator import (
        ReadingValidator,
        ValidatedRecord,
        build_malformed_record,
    )

REPO_ROOT = Path(__file__).resolve().parents[2]
GATEWAY_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RAW_DIR = REPO_ROOT / "data" / "raw"
DEFAULT_MOCK_DIR = REPO_ROOT / "data" / "sample"
DEFAULT_LOG_PATH = GATEWAY_DIR / "logs" / "gateway.log"

logger = logging.getLogger("gridguard.gateway")


@dataclass
class GatewayStats:
    """Counters summarizing lines and records processed during a gateway run."""

    lines_read: int = 0
    valid_records: int = 0
    sensor_errors: int = 0
    out_of_range_records: int = 0
    invalid_records: int = 0
    malformed_lines: int = 0
    diagnostic_lines: int = 0

    @property
    def total_records_logged(self) -> int:
        return (
            self.valid_records
            + self.sensor_errors
            + self.out_of_range_records
            + self.invalid_records
            + self.malformed_lines
        )


def configure_logging(log_file: Path | str | None, verbose: bool = False) -> None:
    """Configure console and rotating file logging for gateway operations."""
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)

    if log_file is not None:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)


def format_terminal_record(record: ValidatedRecord) -> str:
    """Format a validated record into a concise single-line terminal status string."""
    mode_tag = "MOCK" if record.source_mode == "mock" else "SERIAL"
    seq_txt = str(record.seq) if record.seq is not None else "-"
    if record.data_quality in ("SENSOR_ERROR", "MALFORMED") or record.voltage is None:
        return (
            f"[{record.timestamp_utc}] [{mode_tag}] {record.device_id} "
            f"seq={seq_txt} quality={record.data_quality} "
            f"event={record.event or '-'} notes={record.validation_notes or '-'}"
        )

    def _fmt(val: float | None, fmt: str) -> str:
        return f"{val:{fmt}}" if val is not None else "-"

    notes_suffix = f" notes={record.validation_notes}" if record.validation_notes else ""
    return (
        f"[{record.timestamp_utc}] [{mode_tag}] {record.device_id} seq={seq_txt} "
        f"V={_fmt(record.voltage, '.2f')}V I={_fmt(record.current, '.3f')}A "
        f"P={_fmt(record.power, '.2f')}W E={_fmt(record.energy, '.3f')}kWh "
        f"f={_fmt(record.frequency, '.1f')}Hz pf={_fmt(record.power_factor, '.2f')} "
        f"quality={record.data_quality}{notes_suffix}"
    )


def run_gateway(
    reader: SerialLineSource,
    csv_logger: CsvDataLogger,
    validator: ReadingValidator | None = None,
    max_records: int | None = None,
    log_diagnostics: bool = False,
    output_stream=None,
    forwarder: BackendBatchForwarder | None = None,
) -> GatewayStats:
    """Process lines from `reader`, validate, print live output, log to CSV, and optionally forward."""
    active_validator = validator or ReadingValidator()
    out = output_stream or sys.stdout
    stats = GatewayStats()

    try:
        for line in reader.iter_lines():
            stats.lines_read += 1
            parsed = parse_serial_line(line)

            if parsed.kind == "empty":
                continue

            if parsed.kind == "diagnostic":
                stats.diagnostic_lines += 1
                if log_diagnostics:
                    logger.info("ESP32 diagnostic: %s", parsed.raw_line)
                else:
                    logger.debug("ESP32 diagnostic: %s", parsed.raw_line)
                continue

            if parsed.kind == "malformed" or parsed.reading is None:
                stats.malformed_lines += 1
                err_msg = parsed.error or "Unknown parse error"
                logger.warning("Malformed serial line (%s): %r", err_msg, parsed.raw_line)
                record = build_malformed_record(err_msg, source_mode=reader.source_mode)
                csv_logger.write(record)
                print(format_terminal_record(record), file=out, flush=True)
            else:
                record = active_validator.validate(parsed.reading, source_mode=reader.source_mode)
                csv_logger.write(record)
                if forwarder is not None:
                    forwarder.enqueue(record)
                print(format_terminal_record(record), file=out, flush=True)

                if record.data_quality == "VALID":
                    stats.valid_records += 1
                elif record.data_quality == "SENSOR_ERROR":
                    stats.sensor_errors += 1
                    logger.warning("PZEM sensor read error reported by %s", record.device_id)
                elif record.data_quality == "OUT_OF_RANGE":
                    stats.out_of_range_records += 1
                    logger.warning(
                        "Out-of-range reading from %s: %s",
                        record.device_id,
                        record.validation_notes,
                    )
                else:
                    stats.invalid_records += 1
                    logger.warning(
                        "Invalid reading from %s: %s",
                        record.device_id,
                        record.validation_notes,
                    )

            if max_records is not None and stats.total_records_logged >= max_records:
                reader.stop()
                break
    finally:
        if forwarder is not None:
            forwarder.flush(force=True)

    return stats


def _print_ports() -> int:
    ports = list_serial_ports()
    if not ports:
        print("No serial ports detected.")
        return 0
    print("Detected serial ports:")
    for port in ports:
        esp_tag = " [likely ESP32]" if port.likely_esp32 else ""
        vid_pid = (
            f" (VID=0x{port.vid:04X}, PID=0x{port.pid:04X})"
            if port.vid is not None and port.pid is not None
            else ""
        )
        print(f"  - {port.device}: {port.description}{vid_pid}{esp_tag}")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for the GridGuard serial gateway."""
    parser = argparse.ArgumentParser(
        description="GridGuard Phase 1 Python USB Serial Gateway"
    )
    parser.add_argument(
        "--port",
        default=os.environ.get("GRIDGUARD_SERIAL_PORT", "auto"),
        help="Serial port (e.g. COM3, /dev/ttyUSB0, or 'auto'). Default: auto.",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=int(os.environ.get("GRIDGUARD_BAUD_RATE", "115200")),
        help="Serial baud rate (default: 115200).",
    )
    parser.add_argument(
        "--csv-path",
        type=Path,
        default=None,
        help="Explicit CSV output path. Overrides --output-dir.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for daily CSV logs (default: data/raw for serial, data/sample for mock).",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=DEFAULT_LOG_PATH,
        help=f"Gateway log file path (default: {DEFAULT_LOG_PATH}).",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run with simulated ESP32 serial data instead of physical hardware.",
    )
    parser.add_argument(
        "--mock-interval",
        type=float,
        default=2.0,
        help="Seconds between simulated readings in --mock mode (default: 2.0).",
    )
    parser.add_argument(
        "--mock-faults",
        action="store_true",
        help="Inject periodic PZEM read errors and malformed lines in --mock mode.",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        default=None,
        help="Stop gracefully after logging N records.",
    )
    parser.add_argument(
        "--list-ports",
        action="store_true",
        help="List detected serial ports and exit.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging and print ESP32 diagnostic serial lines.",
    )
    parser.add_argument(
        "--backend-url",
        default=os.environ.get("GRIDGUARD_BACKEND_URL", ""),
        help="Optional backend base or batch endpoint URL to forward serial readings (Mode A).",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("GRIDGUARD_API_KEY", ""),
        help="Optional X-API-Key header for backend forwarding.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=5,
        help="Batch size when forwarding serial readings to backend (default: 5).",
    )
    parser.add_argument(
        "--event-label",
        default=None,
        help="Optional controlled experiment label attached to forwarded readings.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the GridGuard serial gateway."""
    args = build_arg_parser().parse_args(argv)
    if args.list_ports:
        return _print_ports()

    configure_logging(args.log_file, verbose=args.verbose)
    stop_event = threading.Event()

    if args.mock:
        print("=== GridGuard Gateway running in MOCK MODE (SIMULATED DATA) ===", flush=True)
        reader: SerialLineSource = MockSerialReader(
            interval_s=args.mock_interval,
            inject_faults=args.mock_faults,
            stop_event=stop_event,
        )
        default_dir = DEFAULT_MOCK_DIR
        prefix = "gridguard_mock_raw"
    else:
        reader = ESP32SerialReader(
            port=args.port,
            baud_rate=args.baud,
            stop_event=stop_event,
        )
        default_dir = DEFAULT_RAW_DIR
        prefix = "gridguard_raw"

    csv_path = args.csv_path or default_csv_path(args.output_dir or default_dir, prefix=prefix)
    logger.info("Recording measurements to %s", csv_path)

    def _handle_signal(signum, _frame) -> None:
        logger.info("Shutdown signal (%s) received; stopping gateway...", signum)
        reader.stop()

    previous_sigint = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    forwarder: BackendBatchForwarder | None = None
    if args.backend_url and args.backend_url.strip():
        forwarder = BackendBatchForwarder(
            backend_url=args.backend_url,
            api_key=args.api_key,
            batch_size=args.batch_size,
            event_label=args.event_label,
        )
        logger.info("Mode A forwarding enabled -> %s (batch_size=%d)", forwarder.batch_url, forwarder.batch_size)

    try:
        with CsvDataLogger(csv_path) as csv_logger:
            stats = run_gateway(
                reader=reader,
                csv_logger=csv_logger,
                max_records=args.max_records,
                log_diagnostics=args.verbose,
                forwarder=forwarder,
            )
    finally:
        reader.stop()
        signal.signal(signal.SIGINT, previous_sigint)

    logger.info(
        "Gateway stopped. lines=%d logged=%d valid=%d sensor_errors=%d "
        "out_of_range=%d invalid=%d malformed=%d diagnostics=%d csv=%s",
        stats.lines_read,
        stats.total_records_logged,
        stats.valid_records,
        stats.sensor_errors,
        stats.out_of_range_records,
        stats.invalid_records,
        stats.malformed_lines,
        stats.diagnostic_lines,
        csv_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
