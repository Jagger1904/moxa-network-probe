# Limitaciones conocidas

- Python 2.7.3 sin soporte oficial.
- Debian 7.8 sin soporte de seguridad vigente.
- Recursos de hardware limitados.
- Interfaces Ethernet de 100 Mbps.
- Visibilidad pasiva limitada al tráfico observable.
- Captura de paquetes sujeta a permisos autorizados.
- Compatibilidad de nuevas dependencias no garantizada.

## Funcionalidades aplazadas

Ninguna por el momento.

## Limitaciones técnicas y observaciones de v0.1

- **Memoria disponible en Linux 3.2**: `/proc/meminfo` en kernel 3.2 no expone `MemAvailable`, por lo que v0.1 estima la memoria disponible como `MemFree + Buffers + Cached` cuando `MemAvailable` no está presente (`available_source: "estimated"`).
- **Lectura de `carrier` en `/sys/class/net`**: En Linux 3.2, leer `carrier` en una interfaz administrativamente caída puede devolver error de E/S (`EINVAL`); el recolector maneja esta condición sin fallar y reporta `carrier: null`.
- **Marcas de tiempo en UTC**: Las salidas en consola y JSON utilizan marcas de tiempo en UTC.
- **Criterio de porcentaje de almacenamiento**: El porcentaje de uso reportado (`used_bytes / total_bytes`) difiere del calculado por `df`, ya que `df` descuenta los bloques reservados para `root` en el denominador.
- **Observación de tráfico de administración (SSH)**: Al ejecutar el monitor de forma interactiva por SSH, la propia salida periódica por consola genera tráfico TX/RX contabilizado sobre la interfaz activa.
- **Alcance de validación actual**: La versión v0.1.0 fue validada en pruebas de corta duración sobre el MOXA UC-8162; queda pendiente la validación de estabilidad prolongada (milestone v1.0).
- **Plataforma de desarrollo Windows**: `os.statvfs()` y `/proc` / `/sys` no existen de forma nativa en Windows; las pruebas locales de desarrollo en Windows utilizan fixtures y dobles deterministas.

## Limitaciones técnicas y observaciones de v0.2

- **Interpretación de ICMP**: La ausencia de respuesta a `ping` (`no_response` o `timeout`) solo indica que no se recibió respuesta ICMP; puede deberse a firewall, filtrado o pérdida en tránsito y no implica que el dispositivo esté apagado.
- **Dependencia de binario externo `ping` / `ping6`**: El monitoreo ICMP invoca `ping` (o `ping6` para IPv6) de `iputils-ping` con `LC_ALL=C` y argumentos validados; en plataformas sin ese formato (como Windows), el parser reportará salida no reconocida o error de ejecución.
- **Pendiente de validación en MOXA para v0.2**: Las pruebas unitarias de v0.2 (ICMP, TCP, concurrencia, alertas y persistencia SQLite) se ejecutaron en Windows sobre Python 3.14.3 con fixtures simulados; queda pendiente validar en el MOXA UC-8162 con Python 2.7.3, SQLite 3.7.13 y `ping` de Debian 7.8.

## Limitaciones técnicas y observaciones de v0.3

- **Autenticación propia pendiente**: Python 2.7.3 no incluye `hashlib.pbkdf2_hmac` (introducido en 2.7.8) ni `hmac.compare_digest` (introducido en 2.7.7). Para evitar mecanismos débiles o criptografía improvisada, el servidor web de v0.3 permanece restringido a direcciones loopback (`127.0.0.1` / `::1`) y el acceso remoto se realiza exclusivamente mediante túnel SSH.
- **Edición de configuración desde la web**: La sección de configuración del dashboard es de solo lectura en v0.3 para mantener baja la superficie de ataque y la complejidad.
- **Límite de 3 conexiones HTTP concurrentes**: El servidor HTTP rechaza con `503 Service Unavailable` solicitudes simultáneas por encima de `web_max_connections` (máximo 3), y el frontend limita sus peticiones en paralelo a 2 para evitar saturación.
- **Pendiente de validación en MOXA para v0.2 y v0.3**: Las pruebas unitarias de v0.2 y v0.3 se ejecutaron en Windows sobre Python 3.14.3 con fixtures y solicitudes locales; queda pendiente validar consumo de RAM/CPU y ejecución bajo Python 2.7.3, SQLite 3.7.13 y Linux 3.2 en el MOXA UC-8162.

## Problemas detectados

Sin fallos bloqueantes en v0.1.0 durante la validación de corta duración sobre hardware real MOXA UC-8162 (Debian 7.8, Linux 3.2, Python 2.7.3). Validación en hardware real de v0.2.0 y v0.3.0 pendiente.
