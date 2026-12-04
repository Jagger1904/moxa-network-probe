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

## Limitaciones técnicas detectadas en v0.1

- **Memoria disponible en Linux 3.2**: `/proc/meminfo` en kernel 3.2 no expone `MemAvailable`, por lo que v0.1 estima la memoria disponible como `MemFree + Buffers + Cached` cuando `MemAvailable` no está presente (`available_source: "estimated"`).
- **Lectura de `carrier` en `/sys/class/net`**: En Linux 3.2, leer `carrier` en una interfaz administrativamente caída puede devolver error de E/S (`EINVAL`); el recolector maneja esta condición sin fallar y reporta `carrier: null`.
- **Plataforma de desarrollo Windows**: `os.statvfs()` y `/proc` / `/sys` no existen de forma nativa en Windows; la ejecución directa de `main.py` en Windows reporta dichas métricas como no disponibles, mientras que las pruebas unitarias utilizan fixtures y dobles deterministas.

## Problemas detectados

Pendiente de pruebas sobre hardware real (MOXA UC-8162 con Python 2.7.3 y Linux 3.2); las pruebas locales se ejecutaron únicamente en Windows sobre Python 3.14.3.
