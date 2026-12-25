# Primevent

Site of primevent.uz plus the CRM at crm.primevent.uz, run with Docker Compose behind one nginx.

| Folder | What it is |
| --- | --- |
| `frontend/` | public site (React, Vite) and static SEO pages |
| `backend/` | leads API (FastAPI, PostgreSQL) |
| `crm_platform/` | CRM backend and frontend |
| `deploy/` | nginx, certificates, deployment and backups |

`deploy/nginx.conf` also serves lms.primevent.uz and syncvista.uz, which run from other projects on the same server.

## Run

```bash
cp .env.example .env        # set real passwords and keys
docker network create primevent_net
docker volume create party_show_party_show_db_data
docker volume create party_show_crm_platform_db_data
docker volume create party_show_crm_platform_media
./deploy/deploy.sh
```

`deploy.sh` starts every service, including the CRM. To update only the public site:
`docker compose up -d --build --no-deps frontend backend`.

After changing `deploy/nginx.conf` through Git, run `docker compose restart proxy`. A reload is
not enough: Git replaces the file, and the container keeps seeing the old one.

## Tests

```bash
cd backend && pip install -r requirements-test.txt && python -m pytest
cd crm_platform/backend && pip install -r requirements.txt pytest httpx && python -m pytest tests
# API access rules; needs an empty throwaway PostgreSQL, every table in it is dropped
TEST_DATABASE_URL=postgresql://postgres:test@localhost:5432/postgres python -m pytest tests_db
```

## Backups

`./deploy/backup-databases.sh` dumps the running databases to `~/backups/primevent-databases`,
checks each dump and keeps the last 14. Change this with `BACKUP_DIR` and `BACKUP_KEEP`.
Daily run from cron:

```
40 2 * * * /path/to/Primevent/deploy/backup-databases.sh >> $HOME/backups/primevent-backup.log 2>&1
```
