# -*- coding: utf-8 -*-
"""CLI entry point for Moxa Network Probe (MNP) v0.1."""

from __future__ import division, print_function

import argparse
import signal
import sys
import time

from mnp import __version__
from mnp.config import ConfigError, load_config, validate_config
from mnp.logger import configure_logging
from mnp.output import emit_snapshot
from mnp.probe import LocalProbe


def build_parser():
    """Create CLI argument parser compatible with Python 2.7.3+."""
    parser = argparse.ArgumentParser(
        description="Moxa Network Probe (MNP) v%s - Local Monitoring" % __version__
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
        help="Sampling interval in seconds (overrides config)",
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


def main(argv=None):
    """Run MNP v0.1 monitoring loop."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.count < 0:
        sys.stderr.write("Error: --count must be >= 0\n")
        return 1

    try:
        cfg = load_config(args.config_path)
        overrides = dict(cfg)
        if args.interval_sec is not None:
            overrides["interval_sec"] = args.interval_sec
        if args.output_format is not None:
            overrides["output_format"] = args.output_format
        if args.log_file is not None:
            overrides["log_file"] = args.log_file
        if args.log_level is not None:
            overrides["log_level"] = args.log_level
        cfg = validate_config(overrides)
    except ConfigError as exc:
        sys.stderr.write("Configuration error: %s\n" % exc)
        return 1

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
    logger.info(
        "Starting MNP v%s (interval=%ss, format=%s)",
        __version__,
        cfg["interval_sec"],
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

    logger.info("Stopping MNP cleanly after %d sample(s)", samples_taken)
    return 0


if __name__ == "__main__":
    sys.exit(main())
