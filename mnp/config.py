# -*- coding: utf-8 -*-
"""JSON configuration loader and validator for MNP."""

from __future__ import division, print_function

import copy
import json
import math
import os
import re
import socket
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

MIN_ACTIVE_INTERVAL_SEC = 1.0
MAX_ACTIVE_INTERVAL_SEC = 3600.0
MIN_ICMP_COUNT = 1
MAX_ICMP_COUNT = 10
MIN_TIMEOUT_SEC = 0.2
MAX_TIMEOUT_SEC = 30.0
MIN_WORKERS = 1
MAX_WORKERS = 4
MIN_ALERT_THRESHOLD = 1
MAX_ALERT_THRESHOLD = 20
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 365
MIN_DB_MAX_BYTES = 1048576
MAX_DB_MAX_BYTES = 2147483648
MIN_DB_JOURNAL_LIMIT_BYTES = 65536
MAX_DB_JOURNAL_LIMIT_BYTES = 16777216
MAX_PORTS_PER_DEVICE = 32

VALID_WEB_HOSTS = ("127.0.0.1", "::1")
MIN_WEB_PORT = 1024
MAX_WEB_PORT = 65535
MIN_WEB_MAX_CONNECTIONS = 1
MAX_WEB_MAX_CONNECTIONS = 3
MIN_WEB_TIMEOUT_SEC = 1.0
MAX_WEB_TIMEOUT_SEC = 30.0
MIN_WEB_HISTORY_POINTS = 10
MAX_WEB_HISTORY_POINTS = 1000

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
ALLOWED_DEVICE_KEYS = set(
    ("id", "name", "ip", "enabled", "icmp_enabled", "tcp_ports")
)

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
    "active_interval_sec": 30.0,
    "icmp_count": 2,
    "icmp_timeout_sec": 2.0,
    "tcp_timeout_sec": 2.0,
    "max_workers": 4,
    "alert_failure_threshold": 3,
    "db_path": None,
    "retention_days": 30,
    "db_max_bytes": 536870912,
    "db_min_free_bytes": 20971520,
    "db_journal_limit_bytes": 1048576,
    "web_enabled": False,
    "web_host": "127.0.0.1",
    "web_port": 8080,
    "web_max_connections": 3,
    "web_request_timeout_sec": 5.0,
    "web_history_max_points": 1000,
    "devices": [],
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


def _validate_outside_repo_path(path_value, field_name):
    if not isinstance(path_value, STRING_TYPES) or not path_value.strip():
        raise ConfigError("'%s' must be null or a non-empty string" % field_name)
    cleaned = path_value.strip()
    if "\x00" in cleaned:
        raise ConfigError("'%s' contains a null character" % field_name)
    try:
        absolute = os.path.abspath(filesystem_path(cleaned))
        parent = os.path.realpath(os.path.dirname(absolute))
        resolved = os.path.realpath(absolute)
    except (IOError, OSError, ValueError):
        raise ConfigError("Unable to resolve '%s'" % field_name)
    root = os.path.normcase(REPO_ROOT)
    for path in (parent, resolved):
        normalized = os.path.normcase(path)
        if normalized == root or normalized.startswith(root + os.sep):
            raise ConfigError("'%s' must be outside the repository" % field_name)
    return cleaned


def is_valid_ip(ip_str):
    """Validate an IPv4 or IPv6 literal without Python 3 ipaddress."""
    if not isinstance(ip_str, STRING_TYPES):
        return False
    cleaned = ip_str.strip()
    if not cleaned or cleaned.startswith("-"):
        return False
    # Reject shorthand IPv4 forms like '127.1' by requiring 4 dotted octets when '.' is in ip.
    if "." in cleaned and ":" not in cleaned:
        parts = cleaned.split(".")
        if len(parts) != 4:
            return False
        for part in parts:
            if not part.isdigit():
                return False
            if len(part) > 1 and part.startswith("0"):
                return False
        try:
            socket.inet_aton(cleaned)
            return True
        except socket.error:
            return False
    if hasattr(socket, "inet_pton") and hasattr(socket, "AF_INET6"):
        try:
            socket.inet_pton(socket.AF_INET6, cleaned)
            return True
        except socket.error:
            return False
    return False


def _validate_bounded_float(value, field_name, min_val, max_val):
    if not _is_number(value):
        raise ConfigError("'%s' must be a number" % field_name)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        raise ConfigError("'%s' must be finite" % field_name)
    if not min_val <= value <= max_val:
        raise ConfigError(
            "'%s' must be between %s and %s" % (field_name, min_val, max_val)
        )
    return float(value)


def _validate_bounded_int(value, field_name, min_val, max_val):
    if not _is_int(value) or not min_val <= value <= max_val:
        raise ConfigError(
            "'%s' must be an integer between %d and %d"
            % (field_name, min_val, max_val)
        )
    return int(value)


def _validate_devices(raw_devices):
    if not isinstance(raw_devices, list):
        raise ConfigError("'devices' must be a list")
    seen_ids = set()
    validated = []
    for idx, entry in enumerate(raw_devices):
        if not isinstance(entry, dict):
            raise ConfigError("Device entry #%d must be an object" % idx)
        for key in entry:
            if key not in ALLOWED_DEVICE_KEYS:
                raise ConfigError("Unknown device key: '%s'" % key)

        dev_id = entry.get("id")
        if not isinstance(dev_id, STRING_TYPES) or not DEVICE_ID_RE.match(dev_id.strip()):
            raise ConfigError(
                "Device #%d 'id' must match [A-Za-z0-9._-] (1..64 chars)" % idx
            )
        dev_id = str(dev_id.strip())
        if dev_id in seen_ids:
            raise ConfigError("Duplicate device id: '%s'" % dev_id)
        seen_ids.add(dev_id)

        name = entry.get("name")
        if not isinstance(name, STRING_TYPES) or not name.strip():
            raise ConfigError("Device '%s' must have a non-empty 'name'" % dev_id)
        name = name.strip()
        if len(name) > 128:
            raise ConfigError("Device '%s' name exceeds 128 characters" % dev_id)

        ip = entry.get("ip")
        if not isinstance(ip, STRING_TYPES) or not is_valid_ip(ip):
            raise ConfigError("Device '%s' has an invalid 'ip' address" % dev_id)
        ip = str(ip.strip())

        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ConfigError("Device '%s' 'enabled' must be a boolean" % dev_id)

        icmp_enabled = entry.get("icmp_enabled", True)
        if not isinstance(icmp_enabled, bool):
            raise ConfigError("Device '%s' 'icmp_enabled' must be a boolean" % dev_id)

        raw_ports = entry.get("tcp_ports", [])
        if not isinstance(raw_ports, list):
            raise ConfigError("Device '%s' 'tcp_ports' must be a list" % dev_id)
        if len(raw_ports) > MAX_PORTS_PER_DEVICE:
            raise ConfigError(
                "Device '%s' exceeds max %d tcp_ports" % (dev_id, MAX_PORTS_PER_DEVICE)
            )
        ports = []
        seen_ports = set()
        for port in raw_ports:
            if not _is_int(port) or port < 1 or port > 65535:
                raise ConfigError(
                    "Device '%s' has invalid TCP port: %r" % (dev_id, port)
                )
            port_int = int(port)
            if port_int not in seen_ports:
                seen_ports.add(port_int)
                ports.append(port_int)

        validated.append(
            {
                "id": dev_id,
                "name": name,
                "ip": ip,
                "enabled": enabled,
                "icmp_enabled": icmp_enabled,
                "tcp_ports": ports,
            }
        )
    return validated


def validate_config(raw_config):
    """Validate and normalize a configuration dictionary."""
    if not isinstance(raw_config, dict):
        raise ConfigError("Configuration root must be a JSON object")

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    for key, value in raw_config.items():
        if key not in DEFAULT_CONFIG:
            raise ConfigError("Unknown configuration key: '%s'" % key)
        cfg[key] = value

    cfg["interval_sec"] = _validate_bounded_float(
        cfg["interval_sec"], "interval_sec", MIN_INTERVAL_SEC, MAX_INTERVAL_SEC
    )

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
        cfg["log_file"] = _validate_outside_repo_path(log_file, "log_file")

    cfg["log_max_bytes"] = _validate_bounded_int(
        cfg["log_max_bytes"], "log_max_bytes", MIN_LOG_MAX_BYTES, MAX_LOG_MAX_BYTES
    )
    cfg["log_backup_count"] = _validate_bounded_int(
        cfg["log_backup_count"], "log_backup_count", 0, MAX_LOG_BACKUP_COUNT
    )
    if cfg["log_file"] is not None and cfg["log_backup_count"] == 0:
        raise ConfigError("'log_backup_count' must be at least 1 with a log file")

    cfg["active_interval_sec"] = _validate_bounded_float(
        cfg["active_interval_sec"],
        "active_interval_sec",
        MIN_ACTIVE_INTERVAL_SEC,
        MAX_ACTIVE_INTERVAL_SEC,
    )
    cfg["icmp_count"] = _validate_bounded_int(
        cfg["icmp_count"], "icmp_count", MIN_ICMP_COUNT, MAX_ICMP_COUNT
    )
    cfg["icmp_timeout_sec"] = _validate_bounded_float(
        cfg["icmp_timeout_sec"], "icmp_timeout_sec", MIN_TIMEOUT_SEC, MAX_TIMEOUT_SEC
    )
    cfg["tcp_timeout_sec"] = _validate_bounded_float(
        cfg["tcp_timeout_sec"], "tcp_timeout_sec", MIN_TIMEOUT_SEC, MAX_TIMEOUT_SEC
    )
    cfg["max_workers"] = _validate_bounded_int(
        cfg["max_workers"], "max_workers", MIN_WORKERS, MAX_WORKERS
    )
    cfg["alert_failure_threshold"] = _validate_bounded_int(
        cfg["alert_failure_threshold"],
        "alert_failure_threshold",
        MIN_ALERT_THRESHOLD,
        MAX_ALERT_THRESHOLD,
    )

    db_path = cfg["db_path"]
    if db_path is not None:
        cfg["db_path"] = _validate_outside_repo_path(db_path, "db_path")

    cfg["retention_days"] = _validate_bounded_int(
        cfg["retention_days"], "retention_days", MIN_RETENTION_DAYS, MAX_RETENTION_DAYS
    )
    cfg["db_max_bytes"] = _validate_bounded_int(
        cfg["db_max_bytes"], "db_max_bytes", MIN_DB_MAX_BYTES, MAX_DB_MAX_BYTES
    )
    cfg["db_min_free_bytes"] = _validate_bounded_int(
        cfg["db_min_free_bytes"], "db_min_free_bytes", 0, MAX_DB_MAX_BYTES
    )
    cfg["db_journal_limit_bytes"] = _validate_bounded_int(
        cfg["db_journal_limit_bytes"],
        "db_journal_limit_bytes",
        MIN_DB_JOURNAL_LIMIT_BYTES,
        MAX_DB_JOURNAL_LIMIT_BYTES,
    )

    if not isinstance(cfg["web_enabled"], bool):
        raise ConfigError("'web_enabled' must be a boolean")

    web_host = cfg["web_host"]
    if not isinstance(web_host, STRING_TYPES) or web_host.strip() not in VALID_WEB_HOSTS:
        raise ConfigError(
            "'web_host' must be a loopback address (%s)" % ", ".join(VALID_WEB_HOSTS)
        )
    cfg["web_host"] = str(web_host.strip())

    cfg["web_port"] = _validate_bounded_int(
        cfg["web_port"], "web_port", MIN_WEB_PORT, MAX_WEB_PORT
    )
    cfg["web_max_connections"] = _validate_bounded_int(
        cfg["web_max_connections"],
        "web_max_connections",
        MIN_WEB_MAX_CONNECTIONS,
        MAX_WEB_MAX_CONNECTIONS,
    )
    cfg["web_request_timeout_sec"] = _validate_bounded_float(
        cfg["web_request_timeout_sec"],
        "web_request_timeout_sec",
        MIN_WEB_TIMEOUT_SEC,
        MAX_WEB_TIMEOUT_SEC,
    )
    cfg["web_history_max_points"] = _validate_bounded_int(
        cfg["web_history_max_points"],
        "web_history_max_points",
        MIN_WEB_HISTORY_POINTS,
        MAX_WEB_HISTORY_POINTS,
    )

    cfg["devices"] = _validate_devices(cfg["devices"])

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
