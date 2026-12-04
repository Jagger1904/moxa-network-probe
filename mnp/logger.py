# -*- coding: utf-8 -*-
"""Logging configuration for MNP v0.1."""

from __future__ import division, print_function

import logging
import logging.handlers
import os
import sys

from mnp.config import filesystem_path

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def configure_logging(
    level_name="INFO",
    log_file=None,
    max_bytes=1048576,
    backup_count=3,
    logger_name="mnp",
):
    """Configure application logger with stderr and optional rotating file output."""
    logger = logging.getLogger(logger_name)
    level = getattr(logging, str(level_name).upper(), logging.INFO)
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(LOG_FORMAT)

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_file:
        try:
            log_file = filesystem_path(log_file)
            parent_dir = os.path.dirname(os.path.abspath(log_file))
            if parent_dir and not os.path.isdir(parent_dir):
                os.makedirs(parent_dir)
            file_handler = logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=int(max_bytes),
                backupCount=int(backup_count),
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except (IOError, OSError, ValueError) as exc:
            logger.warning("Unable to initialize log file '%s': %s", log_file, exc)

    return logger
