# Security

Keep the companion bound to loopback. Do not expose it directly through a tunnel,
reverse proxy or public interface. It controls applications and optional remote
services with your user's permissions. Mutating HTTP requests require both the
same local origin and a per-process token; WebSockets also validate their origin.
Use SSH accounts with the narrowest practical host/container permissions.

Never commit `config.local.toml`, runtime SQLite, logs, live screenshots, SSH keys,
flash backups, printer credentials or actual agent conversation records.

For a sensitive vulnerability, use GitHub's private vulnerability reporting on
this repository when enabled. Avoid including credentials in public issues.
The project is an experimental community release without a security support SLA.
