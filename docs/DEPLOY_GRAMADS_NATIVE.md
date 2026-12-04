# GramAds native deployment — Ubuntu 24.04 / existing MySQL and Apache

Do not deploy until the MySQL CI suite and browser checks pass. No Docker or PostgreSQL service is needed. The GitHub repository retains its historical name. The only new daemon dependencies are a private Redis instance and GramAds web/worker/beat. Do not restart MySQL, existing bots, or reboot.

## Prepare manually as root
- Check ports 8010 and 6381 are unused, MySQL version is supported (MySQL 8.0.16+; prefer 8.4), available RAM and disk. Do not upgrade system packages as part of deployment. Review apt simulation before installing python3-venv, python3-dev, build-essential, pkg-config, default-libmysqlclient-dev, redis-server, ffmpeg. Package installation may start services; review before proceeding.
- Clone into /root/GramAds. Create dedicated system user/group gramads without shell or home. Keep /root permissions unchanged. Systemd uses a private mount namespace to expose only the project as /srv/gramads. Create /srv/gramads as an empty mount target.
- Keep source and venv owned by root, readable by group gramads, not writable by the application. Create media, logs, redis directories owned by gramads; backups root-only. Use a root-owned .env readable only by group gramads.
- Create venv from /root/GramAds/.venv and install requirements.mysql.txt. Do not install into global Python.
- Use existing MySQL root administration to create database gramads CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs; create a dedicated gramads@127.0.0.1 account with unique password and grant privileges ONLY on gramads.*. Do not change root credentials or global MySQL configuration. Check InnoDB and strict mode. Load MySQL timezone tables only after assessing existing server configuration.
- Copy deploy/production.env.example to .env; fill real secret values, percent-encode database password, verify domain and payment credentials. Never commit secrets.
- Run manage.py check --deploy, migrate --plan, migrate --noinput, collectstatic --noinput with production settings. Do not seed demo data. For existing data take a verified backup before migration. MySQL conditional unique constraints are implemented by core migration 0002; verify all 12 unique indexes exist before serving requests.
- Install only the named GramAds systemd units/slice from deploy/systemd; run systemd-analyze verify and daemon-reload. Start private Redis and web only first. Verify with curl -H 'Host: gramads.ir' -H 'X-Forwarded-Proto: https' http://127.0.0.1:8010/health/. Start one worker and one beat after verification. Never run multiple beat instances.
- Review Apache existing virtual hosts using apache2ctl -S. Configure only a new GramAds virtual host with valid certificate, existing proxy modules and overwritten X-Forwarded-Proto. Do not expose port 8010 or 6381 externally. Never alias private media. Run apache2ctl configtest before graceful reload. Keep other sites intact.
- Monitor systemctl status gramads-web gramads-worker gramads-beat gramads-redis, systemd-cgtop, free -h, vmstat, and existing bot response times. Slice cap 1152 MiB / 0.8 CPU excludes shared MySQL and Apache, so verify their load separately. Stop GramAds if memory pressure or bot latency rises. Only enable boot startup after acceptance.
- Backup database with mysqldump --single-transaction using protected credentials and private media into /root/GramAds/backups; verify restore on a separate test database. Set retention and off-host encrypted copies. Never delete existing bot data.

## Rollback
Stop gramads-beat, gramads-worker, gramads-web, gramads-redis only. Disable only the GramAds virtual host and validate Apache before graceful reload. Leave database and media intact. Do not reverse database migrations without a reviewed restore plan.

Production credentials, TLS, live payment authorization, load testing and successful CI remain release gates. This repository change is not a live deployment.
