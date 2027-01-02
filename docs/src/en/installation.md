# Installation

## Quick start

The simplest way to run dinary locally is with Docker:

```bash
mkdir -p dinary/.deploy && cd dinary
curl -fsSLO https://raw.githubusercontent.com/andgineer/dinary/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/andgineer/dinary/main/.deploy.example/.env -o .deploy/.env
# Edit .deploy/.env if needed (sheet logging, currencies, provider keys)

# Place your Google service account key where docker-compose.yml expects it
mkdir -p ~/.config/gspread
cp /path/to/your-key.json ~/.config/gspread/service_account.json

docker compose up -d
```

This downloads the published image, [andgineer/dinary](https://hub.docker.com/r/andgineer/dinary).
Open <http://localhost:8000>. Your expenses are kept in the `dinary-data` Docker volume, so
updating does not lose them; `docker compose down -v` deletes them.

To update to the latest release, run in the same folder:

```bash
docker compose pull && docker compose up -d
```

!!! tip
    Don't have a service account key yet? See [Google Sheets Setup](google-sheets-setup.md) first.

## Production deployment

- [Oracle Cloud Free Tier](deploy-oracle.md) — $0/month, always-on VM
- [Your own computer](deploy-selfhost.md) — $0, Tailscale Funnel or Cloudflare Tunnel

## Local run (without Docker)

See the [Development](development.md) page.
