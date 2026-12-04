(function () {
  "use strict";

  var SECTION_TITLES = {
    summary: "Resumen del sistema",
    devices: "Dispositivos y servicios",
    interfaces: "Interfaces Ethernet",
    history: "Historial de métricas",
    events: "Eventos y alertas",
    config: "Configuración operativa"
  };

  var state = {
    activeSection: "summary",
    historyRange: "15m",
    ifaceRange: "15m",
    selectedIface: "",
    eventsLimit: 50,
    liveInFlight: false,
    eventsInFlight: false,
    historyInFlight: false,
    lastStatus: null,
    lastSystem: null,
    lastInterfaces: null,
    lastDevices: null,
    lastHistory: null,
    lastIfaceHistory: null,
    lastEvents: null,
    lastSuccessMs: 0,
    pollIntervalSec: 5
  };

  function el(id) {
    return document.getElementById(id);
  }

  function clearNode(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function createEl(tag, className, text) {
    var node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function formatBytesMiB(bytes) {
    if (bytes === null || bytes === undefined) {
      return "n/a";
    }
    return (bytes / (1024 * 1024)).toFixed(1) + " MiB";
  }

  function formatBytesHuman(bytes) {
    if (bytes === null || bytes === undefined) {
      return "n/a";
    }
    if (bytes >= 1073741824) {
      return (bytes / 1073741824).toFixed(2) + " GiB";
    }
    if (bytes >= 1048576) {
      return (bytes / 1048576).toFixed(1) + " MiB";
    }
    if (bytes >= 1024) {
      return (bytes / 1024).toFixed(1) + " KiB";
    }
    return String(bytes) + " B";
  }

  function formatRate(bpsBytes, bpsBits) {
    if (bpsBytes === null || bpsBytes === undefined) {
      return "n/a";
    }
    var kb = bpsBytes / 1024;
    if (bpsBits !== null && bpsBits !== undefined && bpsBits >= 1000000) {
      return kb.toFixed(1) + " KiB/s (" + (bpsBits / 1000000).toFixed(2) + " Mbps)";
    }
    if (bpsBits !== null && bpsBits !== undefined && bpsBits >= 1000) {
      return kb.toFixed(1) + " KiB/s (" + (bpsBits / 1000).toFixed(1) + " kbps)";
    }
    return bpsBytes.toFixed(1) + " B/s";
  }

  function formatDuration(sec) {
    if (sec === null || sec === undefined) {
      return "n/a";
    }
    var s = Math.floor(sec);
    var d = Math.floor(s / 86400);
    var h = Math.floor((s % 86400) / 3600);
    var m = Math.floor((s % 3600) / 60);
    if (d > 0) {
      return d + "d " + h + "h " + m + "m";
    }
    return h + "h " + m + "m";
  }

  function stateBadgeClass(st) {
    if (st === "available" || st === "recovery" || st === "ok") {
      return "badge badge-ok";
    }
    if (st === "unavailable" || st === "degraded" || st === "alert") {
      return "badge badge-down";
    }
    if (st === "error") {
      return "badge badge-err";
    }
    return "badge badge-nodata";
  }

  function stateLabel(st) {
    var labels = {
      available: "Disponible",
      unavailable: "No disponible",
      degraded: "Parcial",
      error: "Error",
      no_data: "Sin datos",
      disabled: "Deshabilitado",
      alert: "Alerta",
      recovery: "Recuperado"
    };
    return labels[st] || String(st || "Sin datos");
  }

  var requestQueue = [];
  var activeRequests = 0;
  var MAX_CLIENT_CONCURRENT = 2;

  function _drainQueue() {
    while (activeRequests < MAX_CLIENT_CONCURRENT && requestQueue.length > 0) {
      var job = requestQueue.shift();
      activeRequests += 1;
      _runXhr(job.url, job.onSuccess, job.onError, job.onFinally);
    }
  }

  function _runXhr(url, onSuccess, onError, onFinally) {
    var xhr = new XMLHttpRequest();
    xhr.open("GET", url, true);
    xhr.timeout = 4500;
    var finished = false;
    function finish() {
      if (finished) {
        return;
      }
      finished = true;
      activeRequests = Math.max(0, activeRequests - 1);
      if (onFinally) {
        onFinally();
      }
      _drainQueue();
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) {
        return;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          var data = JSON.parse(xhr.responseText);
          onSuccess(data);
        } catch (err) {
          onError("Respuesta JSON inválida");
        }
      } else {
        onError("HTTP " + String(xhr.status || "error"));
      }
      finish();
    };
    xhr.ontimeout = function () {
      onError("Timeout de comunicación");
      finish();
    };
    xhr.onerror = function () {
      onError("Error de red");
      finish();
    };
    xhr.send();
  }

  function fetchJson(url, onSuccess, onError, onFinally) {
    requestQueue.push({
      url: url,
      onSuccess: onSuccess,
      onError: onError,
      onFinally: onFinally
    });
    _drainQueue();
  }

  function setErrorBanner(msg) {
    var banner = el("error-banner");
    if (msg) {
      banner.textContent = msg;
      banner.hidden = false;
      el("conn-dot").className = "dot err";
      el("conn-text").textContent = "Error de comunicación";
    } else {
      banner.hidden = true;
      el("conn-dot").className = "dot ok";
      el("conn-text").textContent = "En línea";
    }
  }

  function updateStaleIndicator() {
    var stalePill = el("pill-stale");
    if (!state.lastSuccessMs) {
      stalePill.hidden = true;
      return;
    }
    var ageSec = (Date.now() - state.lastSuccessMs) / 1000;
    var threshold = Math.max(12, state.pollIntervalSec * 2.5);
    stalePill.hidden = ageSec <= threshold;
  }

  function renderSummary() {
    var st = state.lastStatus;
    var sys = state.lastSystem;
    if (!st || !sys) {
      return;
    }

    el("brand-version").textContent = "v" + String(st.version || "0.3.0") + " • Solo lectura";
    el("sidebar-host").textContent = "Host: " + String(st.hostname || "—");
    el("sidebar-updated").textContent = "Muestra: " + String(st.timestamp || "—");

    var sysPill = el("pill-system-state");
    if (st.status === "running") {
      sysPill.textContent = "Activo";
      sysPill.className = "pill";
    } else {
      sysPill.textContent = "Inicializando";
      sysPill.className = "pill pill-muted";
    }

    var cpu = sys.cpu || {};
    if (!cpu.available) {
      el("sum-cpu").textContent = "n/d";
      el("sum-cpu-sub").textContent = cpu.error || "No disponible";
    } else if (cpu.usage_pct === null || cpu.usage_pct === undefined) {
      el("sum-cpu").textContent = "—";
      el("sum-cpu-sub").textContent = "Primera muestra (" + String(cpu.status || "pendiente") + ")";
    } else {
      el("sum-cpu").textContent = cpu.usage_pct.toFixed(1) + "%";
      el("sum-cpu-sub").textContent = "Uso agregado (/proc/stat)";
    }

    var mem = sys.memory || {};
    if (!mem.available) {
      el("sum-mem").textContent = "n/d";
      el("sum-mem-sub").textContent = mem.error || "No disponible";
    } else {
      el("sum-mem").textContent = (mem.used_pct !== null && mem.used_pct !== undefined)
        ? mem.used_pct.toFixed(1) + "%"
        : "n/d";
      el("sum-mem-sub").textContent = formatBytesMiB(mem.used_bytes) + " / " + formatBytesMiB(mem.total_bytes);
    }

    var storage = sys.storage || {};
    var paths = storage.paths || [];
    if (!paths.length || !paths[0].available) {
      el("sum-storage").textContent = "n/d";
      el("sum-storage-sub").textContent = storage.error || "No disponible";
    } else {
      var root = paths[0];
      el("sum-storage").textContent = (root.used_pct !== null && root.used_pct !== undefined)
        ? root.used_pct.toFixed(1) + "%"
        : "n/d";
      el("sum-storage-sub").textContent = root.path + ": " + formatBytesHuman(root.used_bytes) + " / " + formatBytesHuman(root.total_bytes);
    }

    var up = sys.uptime || {};
    if (!up.available) {
      el("sum-uptime").textContent = "n/d";
      el("sum-load").textContent = "Carga: n/d";
    } else {
      el("sum-uptime").textContent = formatDuration(up.uptime_seconds);
      if (up.load_1m !== null && up.load_1m !== undefined) {
        el("sum-load").textContent = "Carga: " + up.load_1m.toFixed(2) + ", " + up.load_5m.toFixed(2) + ", " + up.load_15m.toFixed(2);
      } else {
        el("sum-load").textContent = "Carga: n/d";
      }
    }

    var summary = st.summary || {};
    el("sum-devices").textContent = String(summary.devices_available || 0) + " / " + String(summary.devices_enabled || 0);
    el("sum-devices-sub").textContent = "Total registrados: " + String(summary.devices_total || 0);
    el("sum-services").textContent = String(summary.services_available || 0) + " / " + String(summary.services_total || 0);
    el("sum-services-sub").textContent = "Eventos guardados: " + String(summary.recent_events_count || 0);

    el("sum-sample-meta").textContent = "Muestra #" + String(st.sample_index || 0);
    var grid = el("sum-meta-grid");
    clearNode(grid);
    var items = [
      ["Host", st.hostname || "—"],
      ["Última actualización (UTC)", st.timestamp || "—"],
      ["Persistencia SQLite", st.db_enabled ? "Habilitada" : "Deshabilitada"],
      ["Eventos recientes", String(summary.recent_events_count || 0)]
    ];
    for (var i = 0; i < items.length; i++) {
      var kv = createEl("div", "kv-item");
      kv.appendChild(createEl("div", "kv-key", items[i][0]));
      kv.appendChild(createEl("div", "kv-val", items[i][1]));
      grid.appendChild(kv);
    }
  }

  function renderDevices() {
    var data = state.lastDevices;
    var tbody = el("devices-tbody");
    clearNode(tbody);
    if (!data || !data.devices || !data.devices.length) {
      var trEmpty = createEl("tr");
      var tdEmpty = createEl("td", "muted", "No hay dispositivos registrados en la configuración.");
      tdEmpty.colSpan = 7;
      trEmpty.appendChild(tdEmpty);
      tbody.appendChild(trEmpty);
      return;
    }

    for (var i = 0; i < data.devices.length; i++) {
      var dev = data.devices[i];
      var tr = createEl("tr");
      tr.appendChild(createEl("td", "", dev.name + " (" + dev.id + ")"));
      tr.appendChild(createEl("td", "", dev.ip));

      var tdOverall = createEl("td");
      tdOverall.appendChild(createEl("span", stateBadgeClass(dev.overall_status), stateLabel(dev.overall_status)));
      tr.appendChild(tdOverall);

      var icmp = dev.icmp || {};
      var tdIcmp = createEl("td");
      tdIcmp.appendChild(createEl("span", stateBadgeClass(icmp.state), stateLabel(icmp.state)));
      if (icmp.error && icmp.state !== "available") {
        tdIcmp.appendChild(createEl("div", "muted", icmp.status || icmp.error));
      }
      tr.appendChild(tdIcmp);

      var lossStr = (icmp.loss_pct !== null && icmp.loss_pct !== undefined) ? (icmp.loss_pct.toFixed(0) + "%") : "—";
      var rttStr = (icmp.rtt_avg_ms !== null && icmp.rtt_avg_ms !== undefined) ? (icmp.rtt_avg_ms.toFixed(2) + " ms") : "—";
      tr.appendChild(createEl("td", "", lossStr + " / " + rttStr));

      var tdTcp = createEl("td");
      if (!dev.tcp || !dev.tcp.length) {
        tdTcp.appendChild(createEl("span", "muted", "Sin puertos"));
      } else {
        for (var j = 0; j < dev.tcp.length; j++) {
          var svc = dev.tcp[j];
          var txt = String(svc.port) + ": " + stateLabel(svc.state);
          if (svc.latency_ms !== null && svc.latency_ms !== undefined) {
            txt += " (" + svc.latency_ms.toFixed(1) + " ms)";
          }
          tdTcp.appendChild(createEl("span", stateBadgeClass(svc.state), txt));
        }
      }
      tr.appendChild(tdTcp);

      tr.appendChild(createEl("td", "muted", dev.last_check || "Sin datos"));
      tbody.appendChild(tr);
    }
  }

  function renderInterfaces() {
    var data = state.lastInterfaces;
    var tbody = el("interfaces-tbody");
    clearNode(tbody);

    var ifaces = (data && data.interfaces) ? data.interfaces : [];
    var select = el("iface-select");
    var previousVal = state.selectedIface || select.value;
    clearNode(select);

    if (!ifaces.length) {
      var trEmpty = createEl("tr");
      var tdEmpty = createEl("td", "muted", (data && data.error) ? data.error : "Sin interfaces disponibles.");
      tdEmpty.colSpan = 7;
      trEmpty.appendChild(tdEmpty);
      tbody.appendChild(trEmpty);
      return;
    }

    for (var i = 0; i < ifaces.length; i++) {
      var iface = ifaces[i];
      var opt = createEl("option", "", iface.name);
      opt.value = iface.name;
      select.appendChild(opt);

      var tr = createEl("tr");
      tr.appendChild(createEl("td", "", iface.name));

      var carrierTxt = iface.carrier === true ? "portadora: sí" : (iface.carrier === false ? "portadora: no" : "portadora: n/d");
      var tdState = createEl("td");
      var badgeCls = iface.available ? (iface.operstate === "up" ? "badge badge-ok" : "badge badge-down") : "badge badge-err";
      tdState.appendChild(createEl("span", badgeCls, iface.operstate || (iface.available ? "desconocido" : "no disponible")));
      tdState.appendChild(createEl("div", "muted", carrierTxt));
      tr.appendChild(tdState);

      var rxRate = (iface.rate_status === "ok" || iface.rate_status === "counter_reset")
        ? formatRate(iface.rx_bytes_per_sec, iface.rx_bps)
        : ("n/d (" + String(iface.rate_status || "sin datos") + ")");
      var txRate = (iface.rate_status === "ok" || iface.rate_status === "counter_reset")
        ? formatRate(iface.tx_bytes_per_sec, iface.tx_bps)
        : ("n/d (" + String(iface.rate_status || "sin datos") + ")");

      tr.appendChild(createEl("td", "", rxRate));
      tr.appendChild(createEl("td", "", txRate));
      tr.appendChild(createEl("td", "", formatBytesHuman(iface.rx_bytes) + " / " + formatBytesHuman(iface.tx_bytes)));
      tr.appendChild(createEl("td", "", String(iface.rx_errors !== null ? iface.rx_errors : "—") + " / " + String(iface.tx_errors !== null ? iface.tx_errors : "—")));
      tr.appendChild(createEl("td", "", String(iface.rx_drop !== null ? iface.rx_drop : "—") + " / " + String(iface.tx_drop !== null ? iface.tx_drop : "—")));
      tbody.appendChild(tr);
    }

    if (previousVal) {
      select.value = previousVal;
    }
    if (!select.value && ifaces.length) {
      select.value = ifaces[0].name;
    }
    state.selectedIface = select.value;
  }

  function drawLineChart(canvasId, emptyId, seriesList, sinceEpoch, untilEpoch, stepSec, fixedMax) {
    var canvas = el(canvasId);
    var emptyEl = el(emptyId);
    if (!canvas || !canvas.getContext) {
      return;
    }
    var ctx = canvas.getContext("2d");
    var w = canvas.width;
    var h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    var padL = 44;
    var padR = 14;
    var padT = 16;
    var padB = 24;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;

    var hasAnyPoint = false;
    var maxVal = fixedMax !== null && fixedMax !== undefined ? fixedMax : 0;
    for (var s = 0; s < seriesList.length; s++) {
      var pts = seriesList[s].points || [];
      for (var p = 0; p < pts.length; p++) {
        var v = pts[p].v;
        if (v !== null && v !== undefined && !isNaN(v)) {
          hasAnyPoint = true;
          if ((fixedMax === null || fixedMax === undefined) && v > maxVal) {
            maxVal = v;
          }
        }
      }
    }

    if (!hasAnyPoint) {
      emptyEl.hidden = false;
      return;
    }
    emptyEl.hidden = true;
    if (maxVal <= 0) {
      maxVal = 1;
    }

    // Grid lines and Y-axis labels
    ctx.strokeStyle = "#1f2933";
    ctx.lineWidth = 1;
    ctx.fillStyle = "#8b98a5";
    ctx.font = "11px sans-serif";
    for (var g = 0; g <= 4; g++) {
      var gy = padT + (plotH * g) / 4;
      ctx.beginPath();
      ctx.moveTo(padL, gy);
      ctx.lineTo(w - padR, gy);
      ctx.stroke();
      var labelVal = maxVal * (1 - g / 4);
      ctx.fillText(labelVal >= 100 ? labelVal.toFixed(0) : labelVal.toFixed(1), 4, gy + 4);
    }

    // Time span and gap threshold
    var span = untilEpoch - sinceEpoch;
    if (span <= 0) {
      span = 1;
    }
    var gapThreshold = Math.max(stepSec * 3.5, span / 40);

    for (var si = 0; si < seriesList.length; si++) {
      var ser = seriesList[si];
      var points = ser.points || [];
      ctx.strokeStyle = ser.color || "#3b82f6";
      ctx.lineWidth = 2;
      ctx.beginPath();
      var penDown = false;
      var prevT = null;

      for (var k = 0; k < points.length; k++) {
        var pt = points[k];
        if (pt.v === null || pt.v === undefined || isNaN(pt.v)) {
          penDown = false;
          prevT = null;
          continue;
        }
        var x = padL + ((pt.t - sinceEpoch) / span) * plotW;
        if (x < padL) {
          x = padL;
        }
        if (x > w - padR) {
          x = w - padR;
        }
        var y = padT + plotH - (Math.min(maxVal, Math.max(0, pt.v)) / maxVal) * plotH;

        if (!penDown || (prevT !== null && (pt.t - prevT) > gapThreshold)) {
          ctx.moveTo(x, y);
          penDown = true;
        } else {
          ctx.lineTo(x, y);
        }
        prevT = pt.t;
      }
      ctx.stroke();

      // Legend label at top
      ctx.fillStyle = ser.color || "#3b82f6";
      ctx.fillText(ser.label || "", padL + si * 110, 11);
    }
  }

  function renderHistoryCharts() {
    var hist = state.lastHistory;
    if (!hist) {
      return;
    }
    if (!hist.available) {
      el("history-meta").textContent = hist.reason || "Persistencia SQLite deshabilitada";
      drawLineChart("chart-cpu", "empty-cpu", [], 0, 1, 5, 100);
      drawLineChart("chart-mem", "empty-mem", [], 0, 1, 5, 100);
      drawLineChart("chart-net", "empty-net", [], 0, 1, 5, null);
      drawLineChart("chart-icmp", "empty-icmp", [], 0, 1, 5, null);
      return;
    }

    var since = hist.since_epoch;
    var until = hist.until_epoch;
    var step = hist.interval_sec || 5;
    var sysRows = hist.system || [];
    el("history-meta").textContent = "Rango: " + hist.range + " • Puntos sistema: " + String(sysRows.length);

    var cpuPts = [];
    var memPts = [];
    for (var i = 0; i < sysRows.length; i++) {
      cpuPts.push({ t: sysRows[i].timestamp_epoch, v: sysRows[i].cpu_pct });
      memPts.push({ t: sysRows[i].timestamp_epoch, v: sysRows[i].mem_used_pct });
    }
    drawLineChart("chart-cpu", "empty-cpu", [{ label: "CPU %", color: "#3b82f6", points: cpuPts }], since, until, step, 100);
    drawLineChart("chart-mem", "empty-mem", [{ label: "RAM %", color: "#22c55e", points: memPts }], since, until, step, 100);

    // Aggregate RX / TX KB/s across interfaces by timestamp
    var rxByTs = {};
    var txByTs = {};
    var ifMap = hist.interfaces || {};
    var ifNames = Object.keys(ifMap);
    for (var n = 0; n < ifNames.length; n++) {
      var rows = ifMap[ifNames[n]] || [];
      for (var r = 0; r < rows.length; r++) {
        var key = String(rows[r].timestamp_epoch);
        if (rows[r].rx_bytes_per_sec !== null && rows[r].rx_bytes_per_sec !== undefined) {
          rxByTs[key] = (rxByTs[key] || 0) + rows[r].rx_bytes_per_sec / 1024;
        }
        if (rows[r].tx_bytes_per_sec !== null && rows[r].tx_bytes_per_sec !== undefined) {
          txByTs[key] = (txByTs[key] || 0) + rows[r].tx_bytes_per_sec / 1024;
        }
      }
    }
    var tsKeys = Object.keys(rxByTs).sort(function (a, b) { return parseFloat(a) - parseFloat(b); });
    var rxPts = [];
    var txPts = [];
    for (var tk = 0; tk < tsKeys.length; tk++) {
      var kTs = tsKeys[tk];
      rxPts.push({ t: parseFloat(kTs), v: rxByTs[kTs] });
      txPts.push({ t: parseFloat(kTs), v: txByTs[kTs] !== undefined ? txByTs[kTs] : null });
    }
    drawLineChart(
      "chart-net",
      "empty-net",
      [
        { label: "RX KB/s", color: "#38bdf8", points: rxPts },
        { label: "TX KB/s", color: "#f59e0b", points: txPts }
      ],
      since,
      until,
      step,
      null
    );

    // ICMP average RTT per device (up to 3 series)
    var colors = ["#a78bfa", "#34d399", "#fb7185", "#fbbf24"];
    var icmpSeries = [];
    var icmpMap = hist.icmp || {};
    var devIds = Object.keys(icmpMap);
    for (var d = 0; d < devIds.length && d < 4; d++) {
      var devRows = icmpMap[devIds[d]] || [];
      var devPts = [];
      for (var dr = 0; dr < devRows.length; dr++) {
        devPts.push({ t: devRows[dr].timestamp_epoch, v: devRows[dr].rtt_avg_ms });
      }
      icmpSeries.push({ label: devIds[d], color: colors[d % colors.length], points: devPts });
    }
    drawLineChart("chart-icmp", "empty-icmp", icmpSeries, since, until, Math.max(step, 30), null);
  }

  function renderIfaceHistoryChart() {
    var hist = state.lastIfaceHistory;
    if (!hist || !hist.available) {
      drawLineChart("chart-iface-detail", "empty-iface-detail", [], 0, 1, 5, null);
      return;
    }
    var name = state.selectedIface;
    var rows = (hist.interfaces && name) ? (hist.interfaces[name] || []) : [];
    var rxPts = [];
    var txPts = [];
    for (var i = 0; i < rows.length; i++) {
      rxPts.push({
        t: rows[i].timestamp_epoch,
        v: rows[i].rx_bytes_per_sec !== null && rows[i].rx_bytes_per_sec !== undefined ? rows[i].rx_bytes_per_sec / 1024 : null
      });
      txPts.push({
        t: rows[i].timestamp_epoch,
        v: rows[i].tx_bytes_per_sec !== null && rows[i].tx_bytes_per_sec !== undefined ? rows[i].tx_bytes_per_sec / 1024 : null
      });
    }
    drawLineChart(
      "chart-iface-detail",
      "empty-iface-detail",
      [
        { label: "RX KB/s", color: "#38bdf8", points: rxPts },
        { label: "TX KB/s", color: "#f59e0b", points: txPts }
      ],
      hist.since_epoch,
      hist.until_epoch,
      hist.interval_sec || 5,
      null
    );
  }

  function renderEvents() {
    var data = state.lastEvents;
    var tbody = el("events-tbody");
    clearNode(tbody);
    if (!data) {
      return;
    }
    if (!data.available) {
      var trNoDb = createEl("tr");
      var tdNoDb = createEl("td", "muted", data.reason || "Persistencia SQLite deshabilitada.");
      tdNoDb.colSpan = 5;
      trNoDb.appendChild(tdNoDb);
      tbody.appendChild(trNoDb);
      return;
    }
    var events = data.events || [];
    if (!events.length) {
      var trEmpty = createEl("tr");
      var tdEmpty = createEl("td", "muted", "No hay eventos registrados.");
      tdEmpty.colSpan = 5;
      trEmpty.appendChild(tdEmpty);
      tbody.appendChild(trEmpty);
      return;
    }

    for (var i = 0; i < events.length; i++) {
      var evt = events[i];
      var tr = createEl("tr");
      tr.appendChild(createEl("td", "muted", evt.timestamp_utc || "—"));
      var tdSev = createEl("td");
      tdSev.appendChild(createEl("span", stateBadgeClass(evt.event_type), stateLabel(evt.event_type)));
      tr.appendChild(tdSev);
      tr.appendChild(createEl("td", "", String(evt.device_name || evt.device_id || "—") + " (" + String(evt.ip || "—") + ")"));
      var svc = evt.port ? (String(evt.check_type) + ":" + String(evt.port)) : String(evt.check_type || "—");
      tr.appendChild(createEl("td", "", svc));
      tr.appendChild(createEl("td", "", evt.message || ""));
      tbody.appendChild(tr);
    }
  }

  function renderConfig() {
    var st = state.lastStatus;
    var grid = el("config-grid");
    clearNode(grid);
    if (!st || !st.config) {
      return;
    }
    var cfg = st.config;
    var entries = [
      ["Intervalo local (s)", cfg.interval_sec],
      ["Intervalo activo (s)", cfg.active_interval_sec],
      ["Rutas de almacenamiento", String(cfg.storage_paths_count || 0)],
      ["Interfaces configuradas", cfg.interfaces_count ? String(cfg.interfaces_count) : "Todas (/proc/net/dev)"],
      ["Formato consola", cfg.output_format],
      ["Nivel de log", cfg.log_level],
      ["Paquetes ICMP", cfg.icmp_count],
      ["Timeout ICMP (s)", cfg.icmp_timeout_sec],
      ["Timeout TCP (s)", cfg.tcp_timeout_sec],
      ["Trabajadores activos máx.", cfg.max_workers],
      ["Umbral de alerta (fallos)", cfg.alert_failure_threshold],
      ["Persistencia SQLite", cfg.db_enabled ? "Habilitada" : "Deshabilitada"],
      ["Retención (días)", cfg.retention_days],
      ["Cuota máx. DB", formatBytesHuman(cfg.db_max_bytes)],
      ["Espacio libre mín.", formatBytesHuman(cfg.db_min_free_bytes)],
      ["Servidor web", String(cfg.web_host) + ":" + String(cfg.web_port)],
      ["Conexiones web máx.", cfg.web_max_connections],
      ["Puntos históricos máx.", cfg.web_history_max_points],
      ["Dispositivos registrados", cfg.devices_count]
    ];
    for (var i = 0; i < entries.length; i++) {
      var item = createEl("div", "kv-item");
      item.appendChild(createEl("div", "kv-key", entries[i][0]));
      item.appendChild(createEl("div", "kv-val", String(entries[i][1])));
      grid.appendChild(item);
    }
  }

  function refreshLive() {
    if (state.liveInFlight) {
      return;
    }
    state.liveInFlight = true;
    var errors = [];
    var pending = 4;

    function doneOne() {
      pending -= 1;
      if (pending > 0) {
        return;
      }
      state.liveInFlight = false;
      if (errors.length) {
        setErrorBanner("Error al actualizar métricas: " + errors[0]);
      } else {
        state.lastSuccessMs = Date.now();
        setErrorBanner(null);
      }
      updateStaleIndicator();
      renderSummary();
      renderDevices();
      renderInterfaces();
      renderConfig();
    }

    fetchJson(
      "/api/status",
      function (d) {
        state.lastStatus = d;
        if (d && d.config && d.config.interval_sec) {
          state.pollIntervalSec = d.config.interval_sec;
        }
      },
      function (e) { errors.push(e); },
      doneOne
    );
    fetchJson(
      "/api/system",
      function (d) { state.lastSystem = d; },
      function (e) { errors.push(e); },
      doneOne
    );
    fetchJson(
      "/api/interfaces",
      function (d) { state.lastInterfaces = d; },
      function (e) { errors.push(e); },
      doneOne
    );
    fetchJson(
      "/api/devices",
      function (d) { state.lastDevices = d; },
      function (e) { errors.push(e); },
      doneOne
    );
  }

  function refreshEvents() {
    if (state.eventsInFlight) {
      return;
    }
    state.eventsInFlight = true;
    fetchJson(
      "/api/events?limit=" + encodeURIComponent(String(state.eventsLimit)),
      function (d) {
        state.lastEvents = d;
        renderEvents();
      },
      function (e) {
        setErrorBanner("Error al consultar eventos: " + e);
      },
      function () {
        state.eventsInFlight = false;
      }
    );
  }

  function refreshHistory() {
    if (state.historyInFlight) {
      return;
    }
    state.historyInFlight = true;
    fetchJson(
      "/api/history?range=" + encodeURIComponent(state.historyRange),
      function (d) {
        state.lastHistory = d;
        renderHistoryCharts();
      },
      function (e) {
        setErrorBanner("Error al consultar historial: " + e);
      },
      function () {
        state.historyInFlight = false;
      }
    );
  }

  function refreshIfaceHistory() {
    if (!state.selectedIface) {
      return;
    }
    var url = "/api/history?range=" + encodeURIComponent(state.ifaceRange) +
      "&iface=" + encodeURIComponent(state.selectedIface);
    fetchJson(
      url,
      function (d) {
        state.lastIfaceHistory = d;
        renderIfaceHistoryChart();
      },
      function () {},
      null
    );
  }

  function switchSection(section) {
    state.activeSection = section;
    el("section-title").textContent = SECTION_TITLES[section] || section;
    var navBtns = document.querySelectorAll(".nav-btn");
    for (var i = 0; i < navBtns.length; i++) {
      var btn = navBtns[i];
      if (btn.getAttribute("data-section") === section) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    }
    var panels = document.querySelectorAll(".panel");
    for (var p = 0; p < panels.length; p++) {
      var panel = panels[p];
      if (panel.id === "section-" + section) {
        panel.classList.add("active");
      } else {
        panel.classList.remove("active");
      }
    }
    if (section === "history") {
      refreshHistory();
    } else if (section === "events") {
      refreshEvents();
    } else if (section === "interfaces") {
      refreshIfaceHistory();
    }
  }

  function bindEvents() {
    var navBtns = document.querySelectorAll(".nav-btn");
    for (var i = 0; i < navBtns.length; i++) {
      navBtns[i].addEventListener("click", function () {
        switchSection(this.getAttribute("data-section"));
      });
    }

    var histBtns = document.querySelectorAll("#history-range-group .range-btn");
    for (var h = 0; h < histBtns.length; h++) {
      histBtns[h].addEventListener("click", function () {
        for (var j = 0; j < histBtns.length; j++) {
          histBtns[j].classList.remove("active");
        }
        this.classList.add("active");
        state.historyRange = this.getAttribute("data-range");
        refreshHistory();
      });
    }

    var ifaceBtns = document.querySelectorAll("#iface-range-group .range-btn");
    for (var k = 0; k < ifaceBtns.length; k++) {
      ifaceBtns[k].addEventListener("click", function () {
        for (var j = 0; j < ifaceBtns.length; j++) {
          ifaceBtns[j].classList.remove("active");
        }
        this.classList.add("active");
        state.ifaceRange = this.getAttribute("data-range");
        refreshIfaceHistory();
      });
    }

    el("iface-select").addEventListener("change", function () {
      state.selectedIface = this.value;
      refreshIfaceHistory();
    });

    el("events-limit").addEventListener("change", function () {
      state.eventsLimit = parseInt(this.value, 10) || 50;
      refreshEvents();
    });
  }

  function init() {
    bindEvents();
    refreshLive();
    refreshEvents();
    refreshHistory();
    setInterval(refreshLive, 5000);
    setInterval(refreshEvents, 15000);
    setInterval(function () {
      if (state.activeSection === "history") {
        refreshHistory();
      } else if (state.activeSection === "interfaces") {
        refreshIfaceHistory();
      }
    }, 30000);
    setInterval(updateStaleIndicator, 2000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
}());
