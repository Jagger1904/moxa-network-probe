# -*- coding: utf-8 -*-
"""CLI entry point for Moxa Network Probe (MNP)."""

from __future__ import division, print_function

import argparse
import signal
import sys
import time

from mnp import __version__
from mnp.config import ConfigError, load_config, validate_config
from mnp.logger import configure_logging
from mnp.output import emit_events, emit_snapshot
from mnp.probe import LocalProbe
from mnp.storage_db import StorageDB


def build_parser():
    """Create CLI argument parser compatible with Python 2.7.3+."""
    parser = argparse.ArgumentParser(
        description="Moxa Network Probe (MNP) v%s - Local & Active Monitoring"
        % __version__
    )
    parser.add_argument(
        "-c",
        "--config",
        dest="config_path",
        default=None,
        help="Path to JSON configuration file",
    )
    parser.add_argument(
        "-i",
        "--interval",
        dest="interval_sec",
        type=float,
        default=None,
        help="Local sampling interval in seconds (overrides config)",
    )
    parser.add_argument(
        "-f",
        "--format",
        dest="output_format",
        choices=("console", "json", "both"),
        default=None,
        help="Output format (overrides config)",
    )
    parser.add_argument(
        "-n",
        "--count",
        dest="count",
        type=int,
        default=0,
        help="Number of samples to collect before exiting (0 = unlimited)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Collect one sample and exit (equivalent to --count 1)",
    )
    parser.add_argument(
        "--db-path",
        dest="db_path",
        default=None,
        help="Optional SQLite database path outside the repository",
    )
    parser.add_argument(
        "--web",
        dest="web_enabled",
        action="store_true",
        default=None,
        help="Enable embedded loopback HTTP dashboard and REST API",
    )
    parser.add_argument(
        "--web-host",
        dest="web_host",
        default=None,
        help="Loopback address for web server (127.0.0.1 or ::1)",
    )
    parser.add_argument(
        "--web-port",
        dest="web_port",
        type=int,
        default=None,
        help="TCP port for embedded web server (1024..65535)",
    )
    parser.add_argument(
        "--events",
        dest="events_limit",
        nargs="?",
        const=20,
        type=int,
        default=None,
        help="Query recent stored events (default 20) from SQLite and exit",
    )
    parser.add_argument(
        "--log-file",
        dest="log_file",
        default=None,
        help="Optional log file path outside the repository",
    )
    parser.add_argument(
        "--log-level",
        dest="log_level",
        choices=("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"),
        default=None,
        help="Logging level (overrides config)",
    )
    return parser


def _sleep_interruptible(seconds, stop_state):
    """Sleep in short slices so Ctrl+C / SIGTERM exits promptly on Python 2.7."""
    remaining = seconds
    while remaining > 0 and not stop_state["stop"]:
        sleep_slice = min(0.5, remaining)
        time.sleep(sleep_slice)
        remaining -= sleep_slice


def _run_events_query(cfg):
    if not cfg.get("db_path"):
        sys.stderr.write("Error: db_path must be configured to query events\n")
        return 1
    db = StorageDB(
        db_path=cfg["db_path"],
        retention_days=cfg.get("retention_days", 30),
        max_bytes=cfg.get("db_max_bytes", 536870912),
        min_free_bytes=cfg.get("db_min_free_bytes", 20971520),
        journal_limit_bytes=cfg.get("db_journal_limit_bytes", 1048576),
    )
    try:
        events = db.get_recent_events(limit=cfg["events_limit"])
    finally:
        db.close()
    emit_events(events, output_format=cfg["output_format"])
    return 0


def main(argv=None):
    """Run MNP monitoring loop or query stored events."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.count < 0:
        sys.stderr.write("Error: --count must be >= 0\n")
        return 1
    if args.events_limit is not None and args.events_limit < 1:
        sys.stderr.write("Error: --events limit must be >= 1\n")
        return 1

    try:
        cfg = load_config(args.config_path)
        overrides = dict(cfg)
        if args.interval_sec is not None:
            overrides["interval_sec"] = args.interval_sec
        if args.output_format is not None:
            overrides["output_format"] = args.output_format
        if args.db_path is not None:
            overrides["db_path"] = args.db_path
        if args.web_enabled is not None:
            overrides["web_enabled"] = True
        if args.web_host is not None:
            overrides["web_host"] = args.web_host
        if args.web_port is not None:
            overrides["web_port"] = args.web_port
        if args.log_file is not None:
            overrides["log_file"] = args.log_file
        if args.log_level is not None:
            overrides["log_level"] = args.log_level
        cfg = validate_config(overrides)
    except ConfigError as exc:
        sys.stderr.write("Configuration error: %s\n" % exc)
        return 1

    if args.events_limit is not None:
        cfg_query = dict(cfg)
        cfg_query["events_limit"] = args.events_limit
        return _run_events_query(cfg_query)

    logger = configure_logging(
        level_name=cfg["log_level"],
        log_file=cfg["log_file"],
        max_bytes=cfg["log_max_bytes"],
        backup_count=cfg["log_backup_count"],
    )

    stop_state = {"stop": False}

    def _handle_signal(signum, frame):
        stop_state["stop"] = True

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    max_samples = 1 if args.once else args.count
    probe = LocalProbe(cfg)
    if hasattr(probe, "start"):
        try:
            probe.start()
        except (IOError, OSError) as exc:
            logger.error("Failed to start probe services: %s", exc)
            if hasattr(probe, "stop"):
                probe.stop()
            return 1

    logger.info(
        "Starting MNP v%s (interval=%ss, active_interval=%ss, devices=%d, web=%s, format=%s)",
        __version__,
        cfg["interval_sec"],
        cfg["active_interval_sec"],
        len([d for d in cfg.get("devices", []) if d.get("enabled", True)]),
        ("%s:%d" % (cfg["web_host"], cfg["web_port"])) if cfg["web_enabled"] else "off",
        cfg["output_format"],
    )

    samples_taken = 0
    try:
        while not stop_state["stop"]:
            snapshot = probe.collect_once()
            emit_snapshot(snapshot, output_format=cfg["output_format"])
            samples_taken += 1

            if max_samples > 0 and samples_taken >= max_samples:
                break

            _sleep_interruptible(cfg["interval_sec"], stop_state)
    except KeyboardInterrupt:
        stop_state["stop"] = True
    finally:
        if hasattr(probe, "stop"):
            probe.stop()

    logger.info("Stopping MNP cleanly after %d sample(s)", samples_taken)
    return 0


if __name__ == "__main__":
    sys.exit(main())
