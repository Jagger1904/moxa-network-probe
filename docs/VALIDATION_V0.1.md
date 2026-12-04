# Validación en hardware real — MNP v0.1.0

Este documento registra los resultados de la validación funcional de **Moxa Network Probe (MNP) v0.1.0** ejecutada sobre el dispositivo objetivo **MOXA UC-8162**.

## Entorno de prueba

- **Dispositivo**: MOXA UC-8162
- **Arquitectura**: ARMv7
- **Sistema operativo**: Debian 7.8
- **Kernel**: Linux 3.2
- **Intérprete**: Python 2.7.3
- **RAM total del sistema**: 499 MiB
- **Privilegios de ejecución**: Usuario sin privilegios `root`
- **Intervalo de muestreo configurado**: 5 segundos

## Resultados observados

- **Consumo de CPU del proceso**: 2.9% promedio.
- **Memoria residente (RSS) del proceso**: 5600 KiB (5.47 MiB), muy por debajo del objetivo de rendimiento (< 40 MiB).
- **Coherencia de métricas**: Las lecturas de CPU, memoria RAM, almacenamiento, uptime y estadísticas de interfaces fueron coherentes con las herramientas nativas de Linux.
- **Interfaces de red**: Contadores RX y TX funcionales, con cálculo diferencial entre muestras tras la muestra inicial.
- **Terminación**: Cierre limpio mediante `Ctrl+C` (`SIGINT`).

## Observaciones

- **Marcas de tiempo en UTC**: Todos los registros emitidos utilizan hora universal coordinada (UTC).
- **Cálculo de almacenamiento vs. `df`**: El porcentaje reportado por MNP difiere del mostrado por `df` debido al criterio de cálculo (`used_bytes / total_bytes`) y a los bloques reservados del sistema de archivos para `root`.
- **Tráfico de sesión SSH**: La salida periódica por consola a través de SSH genera tráfico de red que también es medido por los contadores de la interfaz correspondiente.
- **Alcance temporal**: Las pruebas ejecutadas fueron de corta duración; no constituyen una validación de estabilidad prolongada (planificada para v1.0).
