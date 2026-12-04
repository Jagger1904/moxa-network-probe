# -*- coding: utf-8 -*-
"""Basic JSON configuration loader and validator for MNP v0.1."""

from __future__ import division, print_function

import copy
import json
import math
import os
import sys

try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)

try:
    INT_TYPES = (int, long)
except NameError:
    INT_TYPES = (int,)

VALID_OUTPUT_FORMATS = ("console", "json", "both")
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

MIN_INTERVAL_SEC = 0.5
MAX_INTERVAL_SEC = 3600.0
MIN_LOG_MAX_BYTES = 1024
MAX_LOG_MAX_BYTES = 1048576
MAX_LOG_BACKUP_COUNT = 20
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

DEFAULT_CONFIG = {
    "interval_sec": 5.0,
    "storage_paths": ["/"],
    "interfaces": [],
    "output_format": "console",
    "log_level": "INFO",
    "log_file": None,
    "log_max_bytes": 1048576,
    "log_backup_count": 3,
}


class ConfigError(ValueError):
    """Raised when configuration loading or validation fails."""


def _is_number(value):
    return not isinstance(value, bool) and isinstance(value, (INT_TYPES + (float,)))


def _is_int(value):
    return not isinstance(value, bool) and isinstance(value, INT_TYPES)


def filesystem_path(path):
    """Encode Unicode paths for Python 2 POSIX filesystem calls."""
    if sys.version_info[0] == 2 and os.name == "posix" and not isinstance(path, bytes):
        encoding = sys.getfilesystemencoding()
        if not encoding or encoding.lower() == "ascii":
            encoding = "utf-8"
        return path.encode(encoding)
    return path


def _validate_string_list(value, field_name, allow_empty):
    if not isinstance(value, list):
        raise ConfigError("'%s' must be a list of strings" % field_name)
    if not allow_empty and len(value) == 0:
        raise ConfigError("'%s' must not be empty" % field_name)
    cleaned = []
    for item in value:
        if not isinstance(item, STRING_TYPES) or not item.strip():
            raise ConfigError("'%s' entries must be non-empty strings" % field_name)
        cleaned.append(item.strip())
    return cleaned


def validate_config(raw_config):
    """Validate and normalize a configuration dictionary."""
    if not isinstance(raw_config, dict):
        raise ConfigError("Configuration root must be a JSON object")

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in raw_config.items():
        if key not in DEFAULT_CONFIG:
            raise ConfigError("Unknown configuration key: '%s'" % key)
        cfg[key] = value

    interval = cfg["interval_sec"]
    if not _is_number(interval):
        raise ConfigError("'interval_sec' must be a number")
    if isinstance(interval, float) and (math.isnan(interval) or math.isinf(interval)):
        raise ConfigError("'interval_sec' must be finite")
    if not MIN_INTERVAL_SEC <= interval <= MAX_INTERVAL_SEC:
        raise ConfigError(
            "'interval_sec' must be between %s and %s"
            % (MIN_INTERVAL_SEC, MAX_INTERVAL_SEC)
        )
    cfg["interval_sec"] = float(interval)

    cfg["storage_paths"] = _validate_string_list(
        cfg["storage_paths"], "storage_paths", allow_empty=False
    )
    cfg["interfaces"] = _validate_string_list(
        cfg["interfaces"], "interfaces", allow_empty=True
    )

    output_format = cfg["output_format"]
    if not isinstance(output_format, STRING_TYPES):
        raise ConfigError("'output_format' must be a string")
    output_format = output_format.lower()
    if output_format not in VALID_OUTPUT_FORMATS:
        raise ConfigError(
            "'output_format' must be one of: %s" % ", ".join(VALID_OUTPUT_FORMATS)
        )
    cfg["output_format"] = output_format

    log_level = cfg["log_level"]
    if not isinstance(log_level, STRING_TYPES):
        raise ConfigError("'log_level' must be a string")
    log_level = log_level.upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigError(
            "'log_level' must be one of: %s" % ", ".join(VALID_LOG_LEVELS)
        )
    cfg["log_level"] = log_level

    log_file = cfg["log_file"]
    if log_file is not None:
        if not isinstance(log_file, STRING_TYPES) or not log_file.strip():
            raise ConfigError("'log_file' must be null or a non-empty string")
        log_file = log_file.strip()
        if "\x00" in log_file:
            raise ConfigError("'log_file' contains a null character")
        try:
            absolute = os.path.abspath(filesystem_path(log_file))
            parent = os.path.realpath(os.path.dirname(absolute))
            resolved = os.path.realpath(absolute)
        except (IOError, OSError, ValueError):
            raise ConfigError("Unable to resolve 'log_file'")
        root = os.path.normcase(REPO_ROOT)
        for path in (parent, resolved):
            normalized = os.path.normcase(path)
            if normalized == root or normalized.startswith(root + os.sep):
                raise ConfigError("'log_file' must be outside the repository")
        cfg["log_file"] = log_file

    log_max_bytes = cfg["log_max_bytes"]
    if (
        not _is_int(log_max_bytes)
        or not MIN_LOG_MAX_BYTES <= log_max_bytes <= MAX_LOG_MAX_BYTES
    ):
        raise ConfigError(
            "'log_max_bytes' must be an integer between %d and %d"
            % (MIN_LOG_MAX_BYTES, MAX_LOG_MAX_BYTES)
        )
    cfg["log_max_bytes"] = int(log_max_bytes)

    log_backup_count = cfg["log_backup_count"]
    if (
        not _is_int(log_backup_count)
        or log_backup_count < 0
        or log_backup_count > MAX_LOG_BACKUP_COUNT
    ):
        raise ConfigError(
            "'log_backup_count' must be an integer between 0 and %d"
            % MAX_LOG_BACKUP_COUNT
        )
    cfg["log_backup_count"] = int(log_backup_count)
    if log_file is not None and log_backup_count == 0:
        raise ConfigError("'log_backup_count' must be at least 1 with a log file")

    return cfg


def load_config(config_path=None):
    """Load JSON configuration from disk, or return defaults when path is None."""
    if config_path is None:
        return copy.deepcopy(DEFAULT_CONFIG)

    try:
        fp = open(config_path, "r")
    except (IOError, OSError) as exc:
        raise ConfigError("Unable to open config file '%s': %s" % (config_path, exc))

    try:
        raw = json.load(fp)
    except ValueError as exc:
        raise ConfigError("Invalid JSON in config file '%s': %s" % (config_path, exc))
    finally:
        fp.close()

    return validate_config(raw)
