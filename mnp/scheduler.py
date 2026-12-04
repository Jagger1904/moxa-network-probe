# -*- coding: utf-8 -*-
"""Bounded worker-pool scheduler for non-blocking active remote checks."""

from __future__ import division, print_function

import logging
import threading
import time

try:
    import Queue as queue_mod
except ImportError:
    import queue as queue_mod

from mnp.alerts import AlertManager
from mnp.collectors.icmp import monotonic_time

logger = logging.getLogger("mnp.scheduler")

MAX_ALLOWED_WORKERS = 4


class ActiveCheckScheduler(object):
    """Schedules periodic active checks across at most 4 worker threads."""

    def __init__(
        self,
        devices,
        icmp_collector,
        tcp_collector,
        max_workers=4,
        active_interval_sec=30.0,
        alert_manager=None,
        wall_time_fn=None,
        mono_time_fn=None,
    ):
        self.devices = [dev for dev in (devices or []) if dev.get("enabled", True)]
        self.icmp_collector = icmp_collector
        self.tcp_collector = tcp_collector
        self.max_workers = max(1, min(MAX_ALLOWED_WORKERS, int(max_workers)))
        self.active_interval_sec = float(active_interval_sec)
        self.alert_manager = alert_manager or AlertManager()
        self.wall_time_fn = wall_time_fn if wall_time_fn is not None else time.time
        self.mono_time_fn = mono_time_fn if mono_time_fn is not None else monotonic_time

        queue_cap = max(4, len(self.devices))
        self._queue = queue_mod.Queue(maxsize=queue_cap)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        for collector in (self.icmp_collector, self.tcp_collector):
            if hasattr(collector, "stop_event"):
                collector.stop_event = self._stop_event
        self._workers = []
        self._in_flight = set()
        self._completed_checks = []
        self._completed_events = []
        self._latest_by_device = {}
        self._next_run_mono = None
        self._started = False

    def start(self):
        """Start bounded worker threads if enabled devices are configured."""
        if self._started or not self.devices:
            return
        self._stop_event.clear()
        worker_count = min(self.max_workers, len(self.devices))
        for idx in range(worker_count):
            t = threading.Thread(
                target=self._worker_loop,
                name="mnp-active-%d" % (idx + 1),
            )
            t.daemon = True
            t.start()
            self._workers.append(t)
        self._started = True
        logger.info(
            "Started %d active check worker(s) for %d device(s)",
            worker_count,
            len(self.devices),
        )

    def stop(self, timeout=2.0):
        """Signal workers to stop and wait up to timeout seconds."""
        self._stop_event.set()
        if not self._started:
            return
        for _ in self._workers:
            try:
                self._queue.put_nowait(None)
            except queue_mod.Full:
                break
        deadline = float(self.mono_time_fn()) + float(timeout)
        for worker in self._workers:
            remaining = max(0.05, deadline - float(self.mono_time_fn()))
            worker.join(remaining)
        self._workers = [worker for worker in self._workers if worker.is_alive()]
        self._started = bool(self._workers)
        if self._started:
            logger.warning("Active workers still finishing after shutdown deadline")

    def maybe_schedule(self, force=False):
        """Enqueue enabled devices when active_interval_sec has elapsed."""
        if not self.devices or self._stop_event.is_set():
            return 0
        now_mono = float(self.mono_time_fn())
        if not force and self._next_run_mono is not None and now_mono < self._next_run_mono:
            return 0

        self._next_run_mono = now_mono + self.active_interval_sec
        scheduled = 0

        for dev in self.devices:
            dev_id = dev["id"]
            with self._lock:
                if dev_id in self._in_flight:
                    logger.warning(
                        "Skipping overlapping active check for device '%s'", dev_id
                    )
                    continue
                self._in_flight.add(dev_id)

            try:
                self._queue.put_nowait(dev)
                scheduled += 1
            except queue_mod.Full:
                with self._lock:
                    self._in_flight.discard(dev_id)
                logger.warning(
                    "Active check queue full; skipping device '%s'", dev_id
                )

        return scheduled

    def run_device_check(self, dev):
        """Execute ICMP and TCP checks for a single device and evaluate alerts."""
        ts_epoch = round(float(self.wall_time_fn()), 3)
        ts_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts_epoch))
        dev_id = dev["id"]
        dev_name = dev["name"]
        ip = dev["ip"]

        icmp_result = None
        tcp_results = []
        events = []

        if dev.get("icmp_enabled", True):
            icmp_result = self.icmp_collector.check(ip)
            if icmp_result.get("status") == "cancelled":
                return None, []
            with self._lock:
                evt = self.alert_manager.record_result(
                    device_id=dev_id,
                    device_name=dev_name,
                    ip=ip,
                    check_type="icmp",
                    port=None,
                    success=bool(icmp_result.get("reachable")),
                    internal_error=bool(icmp_result.get("internal_error")),
                    status=icmp_result.get("status"),
                    error=icmp_result.get("error"),
                    timestamp_epoch=ts_epoch,
                    timestamp_utc=ts_utc,
                )
            if evt is not None:
                events.append(evt)

        for port in dev.get("tcp_ports", []):
            if self._stop_event.is_set():
                break
            tcp_res = self.tcp_collector.check(ip, port)
            if tcp_res.get("status") == "cancelled":
                break
            tcp_results.append(tcp_res)
            with self._lock:
                evt = self.alert_manager.record_result(
                    device_id=dev_id,
                    device_name=dev_name,
                    ip=ip,
                    check_type="tcp",
                    port=port,
                    success=bool(tcp_res.get("available")),
                    internal_error=bool(tcp_res.get("internal_error")),
                    status=tcp_res.get("status"),
                    error=tcp_res.get("error"),
                    timestamp_epoch=ts_epoch,
                    timestamp_utc=ts_utc,
                )
            if evt is not None:
                events.append(evt)

        record = {
            "device_id": dev_id,
            "name": dev_name,
            "ip": ip,
            "timestamp_epoch": ts_epoch,
            "timestamp": ts_utc,
            "icmp": icmp_result,
            "tcp": tcp_results,
        }
        return record, events

    def _worker_loop(self):
        while not self._stop_event.is_set():
            try:
                dev = self._queue.get(timeout=0.5)
            except queue_mod.Empty:
                continue

            if dev is None:
                self._queue.task_done()
                break

            dev_id = dev["id"]
            try:
                record, events = self.run_device_check(dev)
                if record is None:
                    continue
                with self._lock:
                    self._latest_by_device[dev_id] = record
                    self._completed_checks.append(record)
                    if events:
                        self._completed_events.extend(events)
            except Exception as exc:
                logger.exception(
                    "Unexpected error checking device '%s': %s", dev_id, exc
                )
            finally:
                with self._lock:
                    self._in_flight.discard(dev_id)
                self._queue.task_done()

    def drain_completed(self):
        """Return and clear newly completed checks and events without blocking."""
        with self._lock:
            checks = list(self._completed_checks)
            events = list(self._completed_events)
            self._completed_checks = []
            self._completed_events = []
            latest = [
                self._latest_by_device[dev["id"]]
                for dev in self.devices
                if dev["id"] in self._latest_by_device
            ]
            in_flight = sorted(self._in_flight)
        return {
            "checks": checks,
            "events": events,
            "latest": latest,
            "in_flight": in_flight,
        }
