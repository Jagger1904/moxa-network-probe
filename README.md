\# Moxa Network Probe (MNP)



Plataforma ligera de monitoreo y diagnóstico de redes para sistemas Linux embebidos con recursos limitados.



\## Objetivo



Demostrar las capacidades del dispositivo MOXA UC-8162 mediante una aplicación de monitoreo activo y pasivo de redes, optimizada para hardware antiguo.



\## Plataforma objetivo



\- MOXA UC-8162.

\- ARMv7-A Cortex-A8.

\- Debian 7.8 Wheezy.

\- Linux 3.2.

\- Python 2.7.3.

\- SQLite 3.7.13.

\- 499 MiB de RAM.

\- Dos interfaces Ethernet de 100 Mbps.



\## Funcionalidades planificadas



\- Monitoreo de recursos del sistema.

\- Estadísticas de interfaces Ethernet.

\- Monitoreo activo mediante ICMP y TCP.

\- Almacenamiento histórico.

\- Alertas de conectividad.

\- Dashboard web minimalista.

\- Monitoreo SNMP.

\- Análisis pasivo de tráfico.

\- Descubrimiento autorizado de dispositivos.



\## Roadmap



\- \[x] v0.1 - Monitoreo local (validada en hardware real).

\- \[ ] v0.2 - Monitoreo activo y persistencia.

\- \[ ] v0.3 - Dashboard y autenticación.

\- \[ ] v0.4 - Monitoreo avanzado.

\- \[ ] v1.0 - Validación y demostración técnica.



\## Principios de desarrollo



\- Simplicidad.

\- Bajo consumo de recursos.

\- Dependencias mínimas.

\- Compatibilidad con sistemas embebidos.

\- Desarrollo incremental.

\- Despliegue reproducible.



\## Estado

Proyecto experimental en desarrollo.

La versión **v0.1.0 (monitoreo local)** ha sido validada sobre hardware real **MOXA UC-8162** (Debian 7.8, Linux 3.2, Python 2.7.3) en pruebas de corta duración sin privilegios `root`. Ver resultados en [docs/VALIDATION_V0.1.md](docs/VALIDATION_V0.1.md).

La versión **v0.2.0 (monitoreo activo ICMP/TCP, alertas y persistencia SQLite)** está implementada y probada con pruebas unitarias en escritorio, pendiente de validación sobre el hardware objetivo.

La versión **v0.3.0 (servidor HTTP integrado en loopback, API REST y dashboard web minimalista)** está implementada y probada en escritorio, pendiente de validación sobre el hardware objetivo. El acceso recomendado es mediante túnel SSH y la autenticación propia se mantiene aplazada hasta contar con primitivas criptográficas seguras o aprobación explícita. Ver guía de uso y despliegue en [docs/USAGE.md](docs/USAGE.md).

No está destinado a entornos de producción ni a exposición directa a Internet. La plataforma objetivo utiliza software sin soporte de seguridad vigente.



\## Aviso



Proyecto independiente, sin afiliación oficial con MOXA.

