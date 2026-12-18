"""Structured logging with rotation and UI queue forwarding."""

from __future__ import annotations

import logging
import queue
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILENAME = "isekai_bot.log"
MAX_LOG_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 5


@dataclass(frozen=True, slots=True)
class LogRecordEntry:
    """Formatted log record safe to pass across threads to the UI."""

    timestamp: str
    level: str
    logger_name: str
    message: str


class QueueLogHandler(logging.Handler):
    """Thread-safe handler that forwards log entries into a bounded queue."""

    def __init__(self, target_queue: queue.Queue[LogRecordEntry]) -> None:
        super().__init__()
        self._queue = target_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = LogRecordEntry(
                timestamp=datetime.fromtimestamp(record.created).strftime("%H:%M:%S"),
                level=record.levelname,
                logger_name=record.name,
                message=record.getMessage(),
            )
            try:
                self._queue.put_nowait(entry)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                    self._queue.put_nowait(entry)
                except queue.Empty:
                    pass
        except Exception:
            self.handleError(record)


def configure_logging(
    logs_dir: Path,
    level: int = logging.INFO,
    ui_queue: queue.Queue[LogRecordEntry] | None = None,
) -> logging.Logger:
    """Configure root package logger without duplicating handlers."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / LOG_FILENAME

    root_logger = logging.getLogger("isekai_bot")
    root_logger.setLevel(level)
    root_logger.propagate = False

    for existing in list(root_logger.handlers):
        root_logger.removeHandler(existing)
        existing.close()

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=MAX_LOG_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    root_logger.addHandler(stream_handler)

    if ui_queue is not None:
        queue_handler = QueueLogHandler(ui_queue)
        queue_handler.setLevel(level)
        root_logger.addHandler(queue_handler)

    return root_logger
