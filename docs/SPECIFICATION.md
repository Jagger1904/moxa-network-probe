# Moxa Network Probe — Especificación técnica

Versión: 1.0

## Objetivo

Desarrollar una plataforma experimental de monitoreo de redes sobre el MOXA UC-8162, utilizando su sistema operativo y herramientas existentes.

## Alcance

- Monitoreo activo y pasivo.
- Registro manual y descubrimiento autorizado.
- Interfaz web minimalista.
- Configuración mediante JSON y, posteriormente, interfaz web.
- Autenticación propia.
- Almacenamiento histórico SQLite.
- Alertas locales.
- Repositorio público.

## Arquitectura

Monolito modular basado en Python 2.7.3, con recolectores independientes, almacenamiento SQLite y una API HTTP/JSON.

El frontend utilizará HTML, CSS y JavaScript nativo.

## Milestone v0.1 — Monitoreo local

### Funcionalidades obligatorias

- Lectura de CPU mediante /proc/stat.
- Lectura de memoria mediante /proc/meminfo.
- Almacenamiento mediante os.statvfs().
- Tiempo de actividad mediante /proc/uptime.
- Carga del sistema mediante /proc/loadavg.
- Estadísticas de interfaces mediante /proc/net/dev.
- Estado del enlace mediante /sys/class/net cuando esté disponible.
- Cálculo de tasas RX y TX mediante diferencias entre muestras.
- Configuración JSON básica.
- Registro de errores.
- Salida de métricas en consola y formato JSON.
- Pruebas unitarias.

### Restricciones

- Python 2.7.3 obligatorio.
- Sin dependencias externas.
- Sin privilegios root.
- Sin modificaciones al sistema operativo.
- Sin servidor web en esta versión.
- Sin base de datos en esta versión.
- Sin descubrimiento de dispositivos.
- Sin captura de paquetes.

### Criterios de aceptación

- Ejecución correcta en el MOXA.
- Métricas reales y coherentes.
- Manejo de archivos o interfaces no disponibles.
- Cálculo correcto de tasas de transferencia.
- Manejo de reinicios o disminución de contadores.
- Primera muestra de tasas marcada como no disponible.
- Terminación limpia mediante Ctrl+C.
- Pruebas unitarias reproducibles.
- Documentación de ejecución.

## Milestone v0.2 — Monitoreo activo

- Registro manual de dispositivos.
- Comprobaciones ICMP y TCP.
- Persistencia SQLite.
- Historial.
- Alertas de desconexión y recuperación.

## Milestone v0.3 — Interfaz web

- API HTTP/JSON.
- Dashboard minimalista.
- Autenticación y sesiones.
- Configuración web.
- Acceso mediante localhost y túnel SSH.

## Milestone v0.4 — Monitoreo avanzado

- Descubrimiento autorizado.
- SNMP.
- Captura pasiva limitada.
- Clasificación básica de protocolos.
- Exportación CSV.

Las funcionalidades incompatibles podrán aplazarse y documentarse.

## Milestone v1.0 — Validación

- Pruebas funcionales.
- Medición de CPU, RAM y almacenamiento.
- Prueba de estabilidad de 24 horas.
- Documentación de despliegue.
- Demostración reproducible.

## Objetivos de rendimiento

- RAM de aplicación inferior a 40 MiB.
- CPU promedio inferior al 15% sin captura intensiva.
- Hasta 20 dispositivos monitoreados inicialmente.
- Retención histórica de hasta 30 días.
- Cuota objetivo de base de datos de 512 MiB.

Los objetivos deberán validarse experimentalmente.

## Exclusiones

- Pasarela IoT.
- IDS/IPS.
- Descifrado de tráfico.
- Escaneo de vulnerabilidades.
- Enrutamiento y firewall.
- Servicios en la nube.
- Compilación cruzada.
- Instalación de Python 3.
- Modificación de firmware o credenciales heredadas.

## Política de desarrollo

Priorizar resultados funcionales. Documentar y aplazar las funcionalidades opcionales que presenten complicaciones importantes.

No omitir requisitos de seguridad ni integridad de datos.