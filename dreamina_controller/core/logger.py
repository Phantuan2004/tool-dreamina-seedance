"""Structured logging setup for Dreamina Controller."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def configure_logging(
    log_dir: Path | None = None,
    *,
    level: int = logging.INFO,
    log_filename: str = "dreamina_controller.log",
) -> logging.Logger:
    """Configure root logger for dreamina_controller with optional rotating file output."""
    logger = logging.getLogger("dreamina_controller")
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(DEFAULT_LOG_FORMAT)

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / log_filename,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced child logger under dreamina_controller."""
    if name.startswith("dreamina_controller"):
        return logging.getLogger(name)
    return logging.getLogger(f"dreamina_controller.{name}")


def shutdown_logging() -> None:
    """Close and detach all handlers on the dreamina_controller logger."""
    logger = logging.getLogger("dreamina_controller")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
