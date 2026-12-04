# Guía de ejecución — MNP v0.2 (Monitoreo local, activo y persistencia)

Esta guía describe cómo ejecutar **Moxa Network Probe (MNP) v0.2** y sus pruebas unitarias sin privilegios de `root` ni dependencias externas.

## Requisitos

- Python **2.7.3** y SQLite **3.7.13** (objetivo en MOXA UC-8162 / Debian 7.8 / Linux 3.2) o Python 3.x (entorno de desarrollo).
- Comando `ping` (y `ping6` para IPv6) disponible en `PATH` para monitoreo ICMP.
- Únicamente biblioteca estándar de Python.

## Ejecución rápida

Desde el directorio raíz del repositorio:

```sh
# Monitoreo local por defecto
python main.py

# Usar configuración JSON con dispositivos y base SQLite fuera del repositorio
python main.py --config /var/tmp/mnp-config.json

# Especificar base SQLite por línea de comandos
python main.py --db-path /var/tmp/mnp.db --interval 5 --format both

# Consultar los últimos 20 eventos almacenados en SQLite y salir
python main.py --config /var/tmp/mnp-config.json --events 20
python main.py --db-path /var/tmp/mnp.db --events 10 --format json
```

Para detener la ejecución de forma limpia en modo continuo, presione `Ctrl+C` (`SIGINT`) o envíe `SIGTERM`.

## Configuración JSON

Puede tomar [config/example.json](../config/example.json) como base y copiarlo fuera del repositorio (por ejemplo a `/var/tmp/mnp-config.json`):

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

### Parámetros locales y de logging (v0.1)

- `interval_sec`: Intervalo de muestreo local en segundos (`0.5` a `3600.0`).
- `storage_paths`: Lista no vacía de puntos de montaje para `os.statvfs()`.
- `interfaces`: Lista de interfaces Ethernet (`[]` descubre las de `/proc/net/dev`).
- `output_format`: `"console"`, `"json"` o `"both"`.
- `log_level`: `"DEBUG"`, `"INFO"`, `"WARNING"`, `"ERROR"` o `"CRITICAL"`.
- `log_file`: Ruta de log rotativo fuera del repositorio Git o `null`.
- `log_max_bytes`: Umbral de rotación (`1024` a `1048576` bytes).
- `log_backup_count`: Respaldos históricos (`1` a `20` con `log_file`, `0` permitido solo en `stderr`).

### Parámetros de monitoreo activo y persistencia (v0.2)

- `active_interval_sec`: Intervalo entre comprobaciones remotas en segundos (`1.0` a `3600.0`, defecto `30.0`).
- `icmp_count`: Paquetes por comprobación `ping` (`1` a `10`, defecto `2`).
- `icmp_timeout_sec`: Timeout por paquete ICMP en segundos (`0.2` a `30.0`, defecto `2.0`).
- `tcp_timeout_sec`: Timeout de conexión TCP en segundos (`0.2` a `30.0`, defecto `2.0`).
- `max_workers`: Máximo de trabajadores concurrentes (`1` a `4`, defecto `4`).
- `alert_failure_threshold`: Fallos consecutivos antes de emitir alerta (`1` a `20`, defecto `3`).
- `db_path`: Ruta de la base SQLite fuera del repositorio Git, o `null` para desactivar persistencia.
- `retention_days`: Días de retención histórica (`1` a `365`, defecto `30`).
- `db_max_bytes`: Cuota máxima aproximada para DB + journal en bytes (defecto `536870912`, 512 MiB).
- `db_min_free_bytes`: Espacio libre mínimo requerido en disco para escribir métricas (defecto `20971520`, 20 MiB).
- `db_journal_limit_bytes`: Límite de tamaño de journal SQLite (`PRAGMA journal_size_limit`, defecto `1048576`).
- `devices`: Lista de destinos autorizados registrados manualmente:
  - `id`: Identificador único (`[A-Za-z0-9._-]`, 1..64 caracteres).
  - `name`: Nombre descriptivo.
  - `ip`: Dirección IPv4 o IPv6 literal válida.
  - `enabled`: `true` o `false`.
  - `icmp_enabled`: `true` o `false`.
  - `tcp_ports`: Lista de puertos TCP (`1` a `65535`, máximo 32 por dispositivo).

## Comportamiento de alertas y almacenamiento

- Las comprobaciones remotas se ejecutan en segundo plano (máximo 4 trabajadores) sin bloquear el monitoreo local y sin superponer comprobaciones de un mismo dispositivo.
- ICMP y cada puerto TCP mantienen contadores independientes; se genera una alerta (`alert`) al alcanzar `alert_failure_threshold` fallos consecutivos y recuperación (`recovery`) al volver a responder, sin repetir eventos en estado estable.
- Los errores internos de ejecución (p. ej., fallo al lanzar `ping`) no generan alertas falsas de desconexión del dispositivo.
- Una falta de respuesta ICMP indica ausencia de respuesta al sondeo, no que el equipo esté apagado.

## Pruebas unitarias

### En el MOXA UC-8162 (Python 2.7.3)

```sh
python -m unittest discover -s tests -v
```

### En Windows (Python 3.x)

```powershell
py -m unittest discover -s tests -v
```
