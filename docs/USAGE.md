# Guía de ejecución — MNP v0.1 (Monitoreo local)

Esta guía describe cómo ejecutar **Moxa Network Probe (MNP) v0.1** y sus pruebas unitarias sin privilegios de `root` ni dependencias externas.

## Requisitos

- Python **2.7.3** (objetivo en MOXA UC-8162 / Debian 7.8 / Linux 3.2) o Python 3.x (entorno de desarrollo).
- Únicamente biblioteca estándar de Python.

## Ejecución rápida (sin archivo de configuración)

Desde el directorio raíz del repositorio:

```sh
python main.py
```

Opciones útiles de línea de comandos:

```sh
# Usar configuración JSON personalizada (almacenada fuera del repositorio)
python main.py --config /var/tmp/mnp-config.json

# Tomar 2 muestras cada 2 segundos en consola (la primera muestra marca CPU y tasas como n/a)
python main.py --count 2 --interval 2 --format console

# Salida en formato JSON (una línea JSON por muestra)
python main.py --interval 5 --format json

# Salida combinada (consola + JSON) y log rotativo fuera del repositorio
python main.py --format both --log-file /var/tmp/mnp.log --log-level INFO

# Capturar una única muestra y salir
python main.py --once --format json
```

Para detener la ejecución de forma limpia en modo continuo, presione `Ctrl+C` (`SIGINT`) o envíe `SIGTERM`.

## Configuración JSON

Puede tomar [config/example.json](../config/example.json) como base y copiarlo fuera del repositorio (por ejemplo a `/var/tmp/mnp-config.json` o `/home/<usuario>/mnp.json`):

```json
{
  "interval_sec": 5,
  "storage_paths": ["/"],
  "interfaces": ["eth0", "eth1"],
  "output_format": "console",
  "log_level": "INFO",
  "log_file": "/var/tmp/mnp.log",
  "log_max_bytes": 1048576,
  "log_backup_count": 3
}
```

Campos disponibles:

- `interval_sec`: Intervalo de muestreo en segundos (`0.5` a `3600.0`).
- `storage_paths`: Lista no vacía de puntos de montaje a consultar con `os.statvfs()`.
- `interfaces`: Lista de interfaces a monitorear (por ejemplo `["eth0", "eth1"]`). Si se deja vacía `[]`, se reportan todas las interfaces presentes en `/proc/net/dev`.
- `output_format`: `"console"`, `"json"` o `"both"`.
- `log_level`: `"DEBUG"`, `"INFO"`, `"WARNING"`, `"ERROR"` o `"CRITICAL"`.
- `log_file`: Ruta del archivo de log rotativo fuera del repositorio Git o `null` para registrar únicamente en `stderr`.
- `log_max_bytes`: Umbral de rotación por archivo, de `1024` a `1048576` bytes.
- `log_backup_count`: De `1` a `20` archivos históricos si se habilita el log en disco. El valor `0` se acepta cuando solo se usa `stderr`.

## Comportamiento de la primera muestra y contadores

- En la **primera muestra** (`sample_index: 1`), el porcentaje de CPU (`usage_pct`) y las tasas RX/TX (`rx_bytes_per_sec`, `tx_bytes_per_sec`, `rx_bps`, `tx_bps`) se reportan como `null` (`n/a` en consola) con estado `initial_sample`, ya que requieren dos muestras para calcular el diferencial.
- Si algún contador disminuye o se reinicia entre muestras, la tasa correspondiente se marca como `null` con estado `counter_reset` y la base se actualiza para recuperarse en la siguiente muestra.
- Si una interfaz desaparece y vuelve a estar disponible, su siguiente lectura se trata como primera muestra. Las tasas usan tiempo monotónico. Si esa fuente falla, los contadores siguen disponibles y las tasas se marcan como `clock_unavailable`.
- Si un archivo de `/proc`, `/sys` o punto de montaje no está disponible, el recolector reporta `available: false` sin detener la aplicación.

## Salidas para publicación

Guarde las salidas reales de consola, JSON y logs fuera del repositorio. Para
ejemplos públicos, use datos sintéticos o retire el hostname, los nombres de
interfaces y las rutas locales que figuren en las métricas o en los errores.

## Pruebas unitarias

### En el MOXA UC-8162 (Python 2.7.3)

```sh
python -m unittest discover -s tests -v
```

### En Windows (Python 3.x)

```powershell
py -m unittest discover -s tests -v
```
