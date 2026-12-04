# -*- coding: utf-8 -*-
"""REST API handlers for MNP v0.3."""

from __future__ import division, print_function

import logging
import re
import time

from mnp import __version__
from mnp.config import DEVICE_ID_RE

logger = logging.getLogger("mnp.web.api")

RANGE_SECONDS = {
    "15m": 900.0,
    "1h": 3600.0,
    "24h": 86400.0,
}

IFACE_NAME_RE = re.compile(r"^[A-Za-z0-9._:@-]{1,32}$")
MAX_EVENTS_LIMIT = 200


def sanitize_public_config(cfg):
    """Return non-sensitive operational config fields for read-only display."""
    devices = cfg.get("devices", [])
    return {
        "interval_sec": cfg.get("interval_sec"),
        "active_interval_sec": cfg.get("active_interval_sec"),
        "storage_paths_count": len(cfg.get("storage_paths", [])),
        "interfaces_count": len(cfg.get("interfaces", [])),
        "output_format": cfg.get("output_format"),
        "log_level": cfg.get("log_level"),
        "icmp_count": cfg.get("icmp_count"),
        "icmp_timeout_sec": cfg.get("icmp_timeout_sec"),
        "tcp_timeout_sec": cfg.get("tcp_timeout_sec"),
        "max_workers": cfg.get("max_workers"),
        "alert_failure_threshold": cfg.get("alert_failure_threshold"),
        "retention_days": cfg.get("retention_days"),
        "db_enabled": bool(cfg.get("db_path")),
        "db_max_bytes": cfg.get("db_max_bytes"),
        "db_min_free_bytes": cfg.get("db_min_free_bytes"),
        "web_enabled": bool(cfg.get("web_enabled")),
        "web_host": cfg.get("web_host"),
        "web_port": cfg.get("web_port"),
        "web_max_connections": cfg.get("web_max_connections"),
        "web_request_timeout_sec": cfg.get("web_request_timeout_sec"),
        "web_history_max_points": cfg.get("web_history_max_points"),
        "devices_count": len(devices),
    }


def build_devices_view(cfg, snapshot):
    """Merge configured devices with latest check results and state classes."""
    latest_map = {}
    if snapshot:
        for entry in snapshot.get("devices", []):
            latest_map[entry["device_id"]] = entry

    result = []
    for dev in cfg.get("devices", []):
        dev_id = dev["id"]
        enabled = bool(dev.get("enabled", True))
        icmp_enabled = bool(dev.get("icmp_enabled", True))
        tcp_ports = list(dev.get("tcp_ports", []))
        latest = latest_map.get(dev_id)

        if not enabled:
            icmp_view = {
                "enabled": icmp_enabled,
                "state": "disabled",
                "reachable": None,
                "status": "disabled",
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": None,
            }
            tcp_views = [
                {
                    "port": port,
                    "state": "disabled",
                    "available": None,
                    "status": "disabled",
                    "latency_ms": None,
                    "error": None,
                }
                for port in tcp_ports
            ]
            result.append(
                {
                    "id": dev_id,
                    "name": dev["name"],
                    "ip": dev["ip"],
                    "enabled": False,
                    "overall_status": "disabled",
                    "last_check": None,
                    "icmp": icmp_view,
                    "tcp": tcp_views,
                }
            )
            continue

        check_states = []

        if not icmp_enabled:
            icmp_view = {
                "enabled": False,
                "state": "disabled",
                "reachable": None,
                "status": "disabled",
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": None,
            }
        elif latest is None or latest.get("icmp") is None:
            icmp_view = {
                "enabled": True,
                "state": "no_data",
                "reachable": None,
                "status": "no_data",
                "loss_pct": None,
                "rtt_min_ms": None,
                "rtt_avg_ms": None,
                "rtt_max_ms": None,
                "error": None,
            }
            check_states.append("no_data")
        else:
            icmp_raw = latest["icmp"]
            if icmp_raw.get("internal_error"):
                icmp_state = "error"
            elif icmp_raw.get("reachable"):
                icmp_state = "available"
            else:
                icmp_state = "unavailable"
            check_states.append(icmp_state)
            icmp_view = {
                "enabled": True,
                "state": icmp_state,
                "reachable": icmp_raw.get("reachable"),
                "status": icmp_raw.get("status"),
                "loss_pct": icmp_raw.get("loss_pct"),
                "rtt_min_ms": icmp_raw.get("rtt_min_ms"),
                "rtt_avg_ms": icmp_raw.get("rtt_avg_ms"),
                "rtt_max_ms": icmp_raw.get("rtt_max_ms"),
                "error": icmp_raw.get("error"),
            }

        tcp_map = {}
        if latest is not None:
            for item in latest.get("tcp", []):
                tcp_map[item.get("port")] = item

        tcp_views = []
        for port in tcp_ports:
            raw_tcp = tcp_map.get(port)
            if raw_tcp is None:
                tcp_state = "no_data"
                tcp_views.append(
                    {
                        "port": port,
                        "state": tcp_state,
                        "available": None,
                        "status": "no_data",
                        "latency_ms": None,
                        "error": None,
                    }
                )
            else:
                if raw_tcp.get("internal_error"):
                    tcp_state = "error"
                elif raw_tcp.get("available"):
                    tcp_state = "available"
                else:
                    tcp_state = "unavailable"
                tcp_views.append(
                    {
                        "port": port,
                        "state": tcp_state,
                        "available": raw_tcp.get("available"),
                        "status": raw_tcp.get("status"),
                        "latency_ms": raw_tcp.get("latency_ms"),
                        "error": raw_tcp.get("error"),
                    }
                )
            check_states.append(tcp_state)

        if not check_states or all(s == "no_data" for s in check_states):
            overall = "no_data"
        elif all(s == "available" for s in check_states):
            overall = "available"
        elif all(s == "error" for s in check_states):
            overall = "error"
        elif any(s == "available" for s in check_states):
            overall = "degraded"
        elif any(s == "error" for s in check_states):
            overall = "error"
        else:
            overall = "unavailable"

        result.append(
            {
                "id": dev_id,
                "name": dev["name"],
                "ip": dev["ip"],
                "enabled": True,
                "overall_status": overall,
                "last_check": latest.get("timestamp") if latest else None,
                "icmp": icmp_view,
                "tcp": tcp_views,
            }
        )

    return result


def _parse_int_param(query_params, name, default_val, min_val, max_val):
    values = query_params.get(name)
    if not values:
        return default_val, None
    if len(values) > 1:
        return None, "Duplicate query parameter '%s'" % name
    raw = values[0].strip()
    try:
        parsed = int(raw)
    except ValueError:
        return None, "Parameter '%s' must be an integer" % name
    if parsed < min_val or parsed > max_val:
        return None, "Parameter '%s' must be between %d and %d" % (
            name,
            min_val,
            max_val,
        )
    return parsed, None


def dispatch_api(probe, path, query_params):
    """Dispatch an API GET request and return (status_code, payload_dict)."""
    snapshot_keys = {
        "/api/status": ("sample_index", "timestamp", "timestamp_epoch", "hostname", "devices"),
        "/api/system": ("sample_index", "timestamp", "timestamp_epoch", "hostname",
                        "cpu", "memory", "storage", "uptime"),
        "/api/interfaces": ("timestamp", "timestamp_epoch", "network"),
        "/api/devices": ("timestamp", "timestamp_epoch", "devices"),
        "/api/history": ("timestamp_epoch",),
    }
    keys = snapshot_keys.get(path)
    snapshot = probe.get_latest_snapshot(keys) if keys else None
    cfg = probe.config
    db = getattr(probe, "storage_db", None)

    if path == "/api/status":
        devices_view = build_devices_view(cfg, snapshot)
        enabled_devs = [d for d in devices_view if d["enabled"]]
        avail_devs = [
            d for d in enabled_devs if d["overall_status"] in ("available", "degraded")
        ]
        services_total = 0
        services_avail = 0
        for d in enabled_devs:
            for tcp in d["tcp"]:
                services_total += 1
                if tcp["state"] == "available":
                    services_avail += 1

        db_stats = {}
        recent_events_count = 0
        if db is not None:
            try:
                db_stats = db.get_cached_table_counts()
                recent_events_count = db_stats.get("events", 0)
            except Exception as exc:
                logger.warning("Failed to read DB stats for /api/status: %s", exc)

        return 200, {
            "version": __version__,
            "status": "running" if snapshot else "initializing",
            "sample_index": snapshot.get("sample_index") if snapshot else 0,
            "timestamp": snapshot.get("timestamp") if snapshot else None,
            "timestamp_epoch": snapshot.get("timestamp_epoch") if snapshot else None,
            "hostname": snapshot.get("hostname") if snapshot else None,
            "db_enabled": db is not None,
            "db_stats": db_stats,
            "summary": {
                "devices_total": len(devices_view),
                "devices_enabled": len(enabled_devs),
                "devices_available": len(avail_devs),
                "services_total": services_total,
                "services_available": services_avail,
                "recent_events_count": recent_events_count,
            },
            "config": sanitize_public_config(cfg),
        }

    if path == "/api/system":
        if not snapshot:
            return 200, {
                "available": False,
                "sample_index": 0,
                "timestamp": None,
                "timestamp_epoch": None,
                "hostname": None,
                "cpu": {"available": False},
                "memory": {"available": False},
                "storage": {"available": False, "paths": []},
                "uptime": {"available": False},
            }
        return 200, {
            "available": True,
            "sample_index": snapshot.get("sample_index"),
            "timestamp": snapshot.get("timestamp"),
            "timestamp_epoch": snapshot.get("timestamp_epoch"),
            "hostname": snapshot.get("hostname"),
            "cpu": snapshot.get("cpu", {}),
            "memory": snapshot.get("memory", {}),
            "storage": snapshot.get("storage", {}),
            "uptime": snapshot.get("uptime", {}),
        }

    if path == "/api/interfaces":
        if not snapshot:
            return 200, {
                "available": False,
                "timestamp": None,
                "timestamp_epoch": None,
                "interfaces": [],
            }
        net = snapshot.get("network", {})
        return 200, {
            "available": bool(net.get("available")),
            "timestamp": snapshot.get("timestamp"),
            "timestamp_epoch": snapshot.get("timestamp_epoch"),
            "interfaces": net.get("interfaces", []),
            "error": net.get("error"),
        }

    if path == "/api/devices":
        return 200, {
            "timestamp": snapshot.get("timestamp") if snapshot else None,
            "timestamp_epoch": snapshot.get("timestamp_epoch") if snapshot else None,
            "devices": build_devices_view(cfg, snapshot),
        }

    if path == "/api/history":
        range_vals = query_params.get("range", ["15m"])
        if len(range_vals) > 1:
            return 400, {"error": "Duplicate query parameter 'range'"}
        range_key = range_vals[0].strip()
        if range_key not in RANGE_SECONDS:
            return 400, {"error": "Invalid 'range' (allowed: 15m, 1h, 24h)"}

        max_cfg_points = min(1000, int(cfg.get("web_history_max_points", 1000)))
        limit_val, err = _parse_int_param(
            query_params, "limit", max_cfg_points, 1, max_cfg_points
        )
        if err:
            return 400, {"error": err}

        iface_filter = None
        if "iface" in query_params:
            vals = query_params["iface"]
            if len(vals) > 1:
                return 400, {"error": "Duplicate query parameter 'iface'"}
            candidate = vals[0].strip()
            if not IFACE_NAME_RE.match(candidate):
                return 400, {"error": "Invalid 'iface' parameter"}
            iface_filter = candidate

        device_filter = None
        if "device_id" in query_params:
            vals = query_params["device_id"]
            if len(vals) > 1:
                return 400, {"error": "Duplicate query parameter 'device_id'"}
            candidate = vals[0].strip()
            if not DEVICE_ID_RE.match(candidate):
                return 400, {"error": "Invalid 'device_id' parameter"}
            device_filter = candidate

        until_epoch = float(time.time())
        if snapshot and snapshot.get("timestamp_epoch"):
            until_epoch = max(until_epoch, float(snapshot["timestamp_epoch"]))
        since_epoch = until_epoch - RANGE_SECONDS[range_key]

        if db is None:
            return 200, {
                "available": False,
                "reason": "SQLite persistence is disabled",
                "range": range_key,
                "since_epoch": since_epoch,
                "until_epoch": until_epoch,
                "max_points": limit_val,
                "interval_sec": cfg.get("interval_sec", 5.0),
                "system": [],
                "interfaces": {},
                "icmp": {},
            }

        try:
            system_series = db.get_system_history(
                since_epoch, until_epoch, max_points=limit_val
            )
            iface_series = db.get_interface_history(
                since_epoch, until_epoch, iface=iface_filter, max_points=limit_val
            )
            icmp_series = db.get_icmp_history(
                since_epoch, until_epoch, device_id=device_filter, max_points=limit_val
            )
        except Exception as exc:
            logger.error("History query failed: %s", exc)
            return 500, {"error": "Failed to query historical metrics"}

        return 200, {
            "available": True,
            "range": range_key,
            "since_epoch": since_epoch,
            "until_epoch": until_epoch,
            "max_points": limit_val,
            "interval_sec": cfg.get("interval_sec", 5.0),
            "system": system_series,
            "interfaces": iface_series,
            "icmp": icmp_series,
        }

    if path == "/api/events":
        limit_val, err = _parse_int_param(
            query_params, "limit", 50, 1, MAX_EVENTS_LIMIT
        )
        if err:
            return 400, {"error": err}

        if db is None:
            return 200, {
                "available": False,
                "reason": "SQLite persistence is disabled",
                "limit": limit_val,
                "events": [],
            }

        try:
            events = db.get_recent_events(limit=limit_val)
        except Exception as exc:
            logger.error("Events query failed: %s", exc)
            return 500, {"error": "Failed to query stored events"}

        return 200, {
            "available": True,
            "limit": limit_val,
            "events": events,
        }

    return 404, {"error": "API endpoint not found"}
