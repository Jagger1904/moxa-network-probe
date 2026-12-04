# -*- coding: utf-8 -*-
"""Console and JSON output formatters for MNP v0.1."""

from __future__ import division, print_function

import json
import sys


def _bytes_to_mib(num_bytes):
    if num_bytes is None:
        return None
    return num_bytes / (1024.0 * 1024.0)


def _format_duration(seconds):
    if seconds is None:
        return "n/a"
    total_sec = int(seconds)
    days, rem = divmod(total_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days > 0:
        return "%dd %02dh %02dm %02ds" % (days, hours, minutes, secs)
    return "%02dh %02dm %02ds" % (hours, minutes, secs)


def _format_rate(bytes_per_sec, bps):
    if bytes_per_sec is None or bps is None:
        return "n/a"
    if bps >= 1000000.0:
        return "%.2f B/s (%.2f Mbps)" % (bytes_per_sec, bps / 1000000.0)
    if bps >= 1000.0:
        return "%.2f B/s (%.2f kbps)" % (bytes_per_sec, bps / 1000.0)
    return "%.2f B/s (%.0f bps)" % (bytes_per_sec, bps)


def format_json(snapshot, pretty=False):
    """Serialize a metrics snapshot as a JSON string."""
    if pretty:
        return json.dumps(snapshot, sort_keys=True, indent=2)
    return json.dumps(snapshot, sort_keys=True)


def format_console(snapshot):
    """Format a metrics snapshot as a concise human-readable text block."""
    lines = []
    lines.append(
        "[%s] MNP v%s | host=%s | sample=#%s"
        % (
            snapshot.get("timestamp", "unknown"),
            snapshot.get("version", "?"),
            snapshot.get("hostname", "unknown"),
            snapshot.get("sample_index", "?"),
        )
    )

    cpu = snapshot.get("cpu", {})
    if not cpu.get("available"):
        lines.append("  CPU     : unavailable (%s)" % cpu.get("error", "error"))
    elif cpu.get("usage_pct") is None:
        lines.append("  CPU     : n/a (%s)" % cpu.get("status", "pending"))
    else:
        lines.append("  CPU     : %.2f%%" % cpu["usage_pct"])

    mem = snapshot.get("memory", {})
    if not mem.get("available"):
        lines.append("  Memory  : unavailable (%s)" % mem.get("error", "error"))
    else:
        used_mib = _bytes_to_mib(mem.get("used_bytes"))
        total_mib = _bytes_to_mib(mem.get("total_bytes"))
        avail_mib = _bytes_to_mib(mem.get("available_bytes"))
        used_pct = mem.get("used_pct")
        pct_str = "%.2f%%" % used_pct if used_pct is not None else "n/a"
        lines.append(
            "  Memory  : %.1f / %.1f MiB (%s) | avail=%.1f MiB (%s)"
            % (
                used_mib if used_mib is not None else 0.0,
                total_mib if total_mib is not None else 0.0,
                pct_str,
                avail_mib if avail_mib is not None else 0.0,
                mem.get("available_source", "unknown"),
            )
        )

    up = snapshot.get("uptime", {})
    if not up.get("available"):
        lines.append("  Uptime  : unavailable (%s)" % up.get("error", "error"))
    else:
        l1 = up.get("load_1m")
        l5 = up.get("load_5m")
        l15 = up.get("load_15m")
        load_str = (
            "%.2f, %.2f, %.2f" % (l1, l5, l15)
            if (l1 is not None and l5 is not None and l15 is not None)
            else "n/a"
        )
        lines.append(
            "  Uptime  : %s | Load: %s"
            % (_format_duration(up.get("uptime_seconds")), load_str)
        )

    storage = snapshot.get("storage", {})
    paths = storage.get("paths", [])
    if not paths:
        lines.append("  Storage : unavailable (%s)" % storage.get("error", "none"))
    else:
        for entry in paths:
            path = entry.get("path", "?")
            if not entry.get("available"):
                lines.append(
                    "  Storage [%s]: unavailable (%s)"
                    % (path, entry.get("error", "error"))
                )
            else:
                used_mib = _bytes_to_mib(entry.get("used_bytes"))
                total_mib = _bytes_to_mib(entry.get("total_bytes"))
                used_pct = entry.get("used_pct")
                pct_str = "%.2f%%" % used_pct if used_pct is not None else "n/a"
                lines.append(
                    "  Storage [%s]: %.1f / %.1f MiB (%s)"
                    % (path, used_mib, total_mib, pct_str)
                )

    network = snapshot.get("network", {})
    ifaces = network.get("interfaces", [])
    if not ifaces:
        lines.append("  Net     : unavailable (%s)" % network.get("error", "none"))
    else:
        for iface in ifaces:
            name = iface.get("name", "?")
            state = iface.get("operstate")
            state_str = state if state is not None else "n/a"
            carrier = iface.get("carrier")
            if carrier is True:
                carrier_str = "up"
            elif carrier is False:
                carrier_str = "down"
            else:
                carrier_str = "n/a"

            if not iface.get("available"):
                lines.append(
                    "  Net [%s]: state=%s carrier=%s | unavailable (%s)"
                    % (name, state_str, carrier_str, iface.get("error", "error"))
                )
                continue

            rate_status = iface.get("rate_status", "unknown")
            if rate_status in ("ok", "counter_reset"):
                rx_rate = _format_rate(
                    iface.get("rx_bytes_per_sec"), iface.get("rx_bps")
                )
                tx_rate = _format_rate(
                    iface.get("tx_bytes_per_sec"), iface.get("tx_bps")
                )
                rate_part = "RX=%s TX=%s" % (rx_rate, tx_rate)
                if rate_status == "counter_reset":
                    rate_part += " [counter_reset]"
            else:
                rate_part = "rates=n/a (%s)" % rate_status

            lines.append(
                "  Net [%s]: state=%s carrier=%s | %s | total RX=%sB TX=%sB err=%s/%s drop=%s/%s"
                % (
                    name,
                    state_str,
                    carrier_str,
                    rate_part,
                    iface.get("rx_bytes"),
                    iface.get("tx_bytes"),
                    iface.get("rx_errors"),
                    iface.get("tx_errors"),
                    iface.get("rx_drop"),
                    iface.get("tx_drop"),
                )
            )

    devices = snapshot.get("devices", [])
    for dev in devices:
        dev_name = dev.get("name", dev.get("device_id", "?"))
        ip = dev.get("ip", "?")
        parts = []
        icmp = dev.get("icmp")
        if icmp is not None:
            if icmp.get("reachable"):
                avg_ms = icmp.get("rtt_avg_ms")
                rtt_str = ("%.2fms" % avg_ms) if avg_ms is not None else "n/a"
                parts.append(
                    "ICMP=ok(loss=%.0f%%,avg=%s)"
                    % (icmp.get("loss_pct", 0.0), rtt_str)
                )
            else:
                parts.append("ICMP=%s" % icmp.get("status", "unavailable"))
        tcp_list = dev.get("tcp", [])
        if tcp_list:
            tcp_parts = []
            for tcp in tcp_list:
                port = tcp.get("port")
                if tcp.get("available"):
                    lat = tcp.get("latency_ms")
                    lat_str = ("%.1fms" % lat) if lat is not None else "ok"
                    tcp_parts.append("%s:ok(%s)" % (port, lat_str))
                else:
                    tcp_parts.append("%s:%s" % (port, tcp.get("status", "fail")))
            parts.append("TCP=[" + ", ".join(tcp_parts) + "]")
        summary = " ".join(parts) if parts else "no checks"
        lines.append("  Device [%s | %s]: %s" % (dev_name, ip, summary))

    events = snapshot.get("events", [])
    for evt in events:
        lines.append(
            "  Event [%s]: %s"
            % (evt.get("event_type", "info").upper(), evt.get("message", ""))
        )

    return "\n".join(lines)


def format_events_console(events):
    """Format stored events list for CLI query output."""
    if not events:
        return "No events recorded."
    lines = []
    for evt in events:
        port = evt.get("port")
        target = (
            "%s:%s" % (evt.get("check_type"), port)
            if port is not None
            else str(evt.get("check_type"))
        )
        lines.append(
            "[%s] %-8s | %s (%s) | %s | %s"
            % (
                evt.get("timestamp_utc", ""),
                str(evt.get("event_type", "")).upper(),
                evt.get("device_id", ""),
                evt.get("ip", ""),
                target,
                evt.get("message", ""),
            )
        )
    return "\n".join(lines)


def emit_events(events, output_format="console", stream=None):
    """Write stored events to the target stream."""
    out = stream if stream is not None else sys.stdout
    fmt = str(output_format).lower()
    if fmt in ("console", "both"):
        text = format_events_console(events) + "\n"
        if sys.version_info[0] == 2 and out is sys.stdout and not isinstance(text, bytes):
            text = text.encode(out.encoding or "utf-8", "backslashreplace")
        out.write(text)
    if fmt in ("json", "both"):
        out.write(json.dumps(events, sort_keys=True) + "\n")
    if fmt not in ("console", "json", "both"):
        raise ValueError("Unsupported output_format: %s" % output_format)
    out.flush()


def emit_snapshot(snapshot, output_format="console", stream=None):
    """Write formatted snapshot to the target stream."""
    out = stream if stream is not None else sys.stdout
    fmt = str(output_format).lower()
    if fmt in ("console", "both"):
        console = format_console(snapshot) + "\n"
        if sys.version_info[0] == 2 and out is sys.stdout and not isinstance(console, bytes):
            console = console.encode(out.encoding or "utf-8", "backslashreplace")
        out.write(console)
    if fmt in ("json", "both"):
        out.write(format_json(snapshot) + "\n")
    if fmt not in ("console", "json", "both"):
        raise ValueError("Unsupported output_format: %s" % output_format)
    out.flush()
