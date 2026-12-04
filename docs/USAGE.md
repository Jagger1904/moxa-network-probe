# Guía de ejecución — MNP v0.3.0 (Monitoreo, persistencia y dashboard web)

Esta guía describe cómo ejecutar **Moxa Network Probe (MNP) v0.3.0**, su servidor web integrado en loopback y sus pruebas unitarias sin privilegios de `root` ni dependencias externas.

## Arquitectura resumida

- **Recolectores locales (`mnp/collectors/`)**: Lectura de `/proc/stat`, `/proc/meminfo`, `os.statvfs()`, `/proc/uptime`, `/proc/loadavg`, `/proc/net/dev` y `/sys/class/net`.
- **Monitoreo activo (`mnp/collectors/icmp.py`, `tcp.py`, `mnp/scheduler.py`, `mnp/alerts.py`)**: Sondeos `ping`/`ping6` y TCP en hasta 4 trabajadores acotados, sin bloquear el ciclo local, con alertas tras 3 fallos consecutivos y recuperación.
- **Persistencia (`mnp/storage_db.py`)**: SQLite 3.7.13 fuera del repositorio con escritor único serializado, retención de 30 días, cuota máxima y control de espacio libre.
- **Interfaz web (`mnp/web/`)**: Servidor HTTP de biblioteca estándar en `127.0.0.1:8080` (máximo 3 conexiones concurrentes), API REST de solo lectura (`/api/*`) y dashboard oscuro sin frameworks ni recursos externos.

## Requisitos

- Python **2.7.3** y SQLite **3.7.13** (objetivo en MOXA UC-8162 / Debian 7.8 / Linux 3.2) o Python 3.x (entorno de desarrollo).
- Comando `ping` (y `ping6` para IPv6) disponible en `PATH` para monitoreo ICMP.
- Únicamente biblioteca estándar de Python.

## Ejecución rápida

```sh
# Consola + monitoreo local (sin servidor web)
python main.py

# Usar configuración JSON con dispositivos y SQLite fuera del repositorio
python main.py --config /var/tmp/mnp-config.json

# Habilitar servidor web local en 127.0.0.1:8080 junto con el monitoreo
python main.py --config /var/tmp/mnp-config.json --web

# Especificar puerto web alternativo (siempre en loopback 127.0.0.1 o ::1)
python main.py --config /var/tmp/mnp-config.json --web --web-port 8081

# Consultar últimos 20 eventos almacenados en SQLite y salir
python main.py --config /var/tmp/mnp-config.json --events 20
```

Para detener tanto el monitoreo como el servidor web de forma limpia, presione `Ctrl+C` (`SIGINT`) o envíe `SIGTERM`.

## Acceso mediante túnel SSH

Por seguridad, en Python 2.7.3 el servidor HTTP está restringido a loopback (`127.0.0.1` o `::1`) y no expone el puerto en las interfaces Ethernet. Para abrir el dashboard desde su equipo de trabajo:

```sh
ssh -N -L 8080:127.0.0.1:8080 <usuario>@<ip-del-moxa>
```

Luego abra en el navegador local:

```text
http://127.0.0.1:8080/
```

El servidor está desactivado por defecto. La autenticación y las sesiones de la
aplicación siguen pendientes. El túnel autentica el acceso SSH y cualquier
proceso con acceso al puerto loopback puede consultar la API. Habilite el
dashboard solo en entornos donde confíe en esos procesos.

## Endpoints de la API REST (solo GET)

- `GET /api/status`: Versión, estado general, resumen de dispositivos/servicios, conteos de tablas y configuración operativa no sensible.
- `GET /api/system`: Últimas métricas de CPU, RAM, almacenamiento, uptime y carga.
- `GET /api/interfaces`: Estado de enlace, tasas RX/TX y contadores acumulados por interfaz.
- `GET /api/devices`: Inventario registrado y estado ICMP/TCP diferenciado (`available`, `unavailable`, `error`, `no_data`, `disabled`).
- `GET /api/history?range=15m|1h|24h&limit=1000&iface=...&device_id=...`: Historial agregado en SQLite. Tiene un máximo de 1000 puntos por conjunto (sistema, interfaces e ICMP) y un presupuesto de ejecución por consulta. Use un rango menor o un filtro si se agota el presupuesto.
- `GET /api/events?limit=50`: Últimos eventos de alerta y recuperación ordenados descendentemente (`1..200`).

## Configuración JSON

Tome [config/example.json](../config/example.json) como base y guárdelo fuera del repositorio (p. ej. `/var/tmp/mnp-config.json`):

```json
{
  "interval_sec": 5,
  "storage_paths": ["/"],
  "interfaces": ["eth0", "eth1"],
  "output_format": "console",
  "log_level": "INFO",
  "log_file": "/var/tmp/mnp.log",
  "log_max_bytes": 1048576,
  "log_backup_count": 3,
  "active_interval_sec": 30,
  "icmp_count": 2,
  "icmp_timeout_sec": 2,
  "tcp_timeout_sec": 2,
  "max_workers": 4,
  "alert_failure_threshold": 3,
  "db_path": "/var/tmp/mnp.db",
  "retention_days": 30,
  "db_max_bytes": 536870912,
  "db_min_free_bytes": 20971520,
  "db_journal_limit_bytes": 1048576,
  "web_enabled": false,
  "web_host": "127.0.0.1",
  "web_port": 8080,
  "web_max_connections": 3,
  "web_request_timeout_sec": 5,
  "web_history_max_points": 1000,
  "devices": [
    {
      "id": "gw-lab",
      "name": "Gateway de laboratorio",
      "ip": "192.0.2.1",
      "enabled": true,
      "icmp_enabled": true,
      "tcp_ports": [22, 80]
    }
  ]
}
```

### Parámetros del servidor web (v0.3)

- `web_enabled`: `true` o `false` (también puede activarse con `--web`).
- `web_host`: Dirección loopback permitida (`"127.0.0.1"` o `"::1"`).
- `web_port`: Puerto TCP no privilegiado (`1024` a `65535`, defecto `8080`).
- `web_max_connections`: Conexiones HTTP concurrentes máximas (`1` a `3`, defecto `3`).
- `web_request_timeout_sec`: Plazo total para leer la línea inicial y las cabeceras (`1.0` a `30.0` segundos, defecto `5.0`). Se admiten hasta 2048 bytes de línea inicial, 8192 bytes de cabeceras y 64 líneas de cabecera.
- `web_history_max_points`: Puntos máximos por serie en `/api/history` (`10` a `1000`, defecto `1000`).

## Datos privados y cuota SQLite

Guarde configuraciones privadas, bases, archivos auxiliares y logs fuera del
repositorio en un directorio accesible solo para el usuario del monitor. Use
datos sintéticos o redacte nombres, direcciones, puertos, rutas y mensajes
antes de publicar salidas de consola, JSON o eventos.

La cuota reserva espacio para el journal y limita las páginas de datos. La
poda por espacio incluye eventos y se ejecuta por lotes. Una base existente
por encima del límite de páginas puede dejar de aceptar muestras mientras se
recupera espacio.

## Pruebas unitarias

### En el MOXA UC-8162 (Python 2.7.3)

```sh
python -m unittest discover -s tests -v
```

### En Windows (Python 3.x)

```powershell
py -m unittest discover -s tests -v
```
