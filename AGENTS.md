# AGENTS.md — Moxa Network Probe

## Objective

Develop a minimal, lightweight network monitoring application for the MOXA UC-8162.

## Target environment

- ARMv7-A Cortex-A8, armhf.
- Debian 7.8.
- Linux kernel 3.2.
- Python 2.7.3.
- SQLite 3.7.13.
- 499 MiB RAM.
- Two 100 Mbps Ethernet interfaces.

## Mandatory rules

1. All target-side Python code must support Python 2.7.3.
2. Maintain Python 3 compatibility whenever practical.
3. Prefer the standard library.
4. Do not use f-strings, pathlib, asyncio, dataclasses, type annotations or unsupported modern syntax.
5. Do not install external dependencies without explicit approval.
6. Keep the architecture minimal and modular.
7. Do not implement features outside the current milestone.
8. Do not modify the target operating system, firmware, users, passwords, SSH configuration or inherited applications.
9. Run the main application without root privileges.
10. Store runtime data outside the Git repository.
11. Never commit credentials, real network inventories, databases, packet captures or institutional information.
12. Validate external command arguments and never use shell=True.
13. Restrict network discovery and capture to authorized environments.
14. Use bounded concurrency, timeouts and storage limits.
15. Do not install Python 3 or initiate cross-compilation.
16. Do not implement IoT gateway functionality.
17. Do not execute git push or deploy to the target without user approval.

## Development strategy

- Read docs/SPECIFICATION.md before implementing changes.
- Implement one milestone at a time.
- Prioritize functional results over sophistication.
- Avoid premature optimization.
- Avoid unnecessary abstractions.
- Do not create placeholder modules for future features.
- If an optional feature is incompatible, document the limitation in docs/LIMITATIONS.md and continue.
- Never bypass security or data integrity requirements.

## Testing

- Use unittest.
- Mock Linux-specific data during Windows development.
- Test parsing and calculations with deterministic fixtures.
- Distinguish desktop tests from actual target-device validation.
- Never claim target compatibility without execution evidence.

## Git workflow

- Keep changes small and reviewable.
- Do not commit generated runtime files.
- Do not modify files unrelated to the current milestone.
- Do not commit automatically unless requested.
- Do not allow multiple coding agents to edit the same files concurrently.

## Completion criteria

The final application should provide local monitoring, active network monitoring, historical data, alerts and a protected minimal web dashboard.

Passive monitoring, SNMP and authorized discovery should be implemented when compatible with the available hardware and permissions.