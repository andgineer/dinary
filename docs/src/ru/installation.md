# Установка

## Быстрый старт

Простейший способ запустить dinary локально — через Docker:

```bash
mkdir -p dinary/.deploy && cd dinary
curl -fsSLO https://raw.githubusercontent.com/andgineer/dinary/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/andgineer/dinary/main/.deploy.example/.env -o .deploy/.env
# Отредактируйте .deploy/.env при необходимости (запись в таблицу, валюты, ключи провайдеров)

# Поместите ключ сервисного аккаунта Google туда, где его ждёт docker-compose.yml
mkdir -p ~/.config/gspread
cp /path/to/your-key.json ~/.config/gspread/service_account.json

docker compose up -d
```

Команда скачает готовый образ [andgineer/dinary](https://hub.docker.com/r/andgineer/dinary).
Откройте <http://localhost:8000>. Расходы хранятся в Docker-томе `dinary-data` и не теряются при
обновлении; `docker compose down -v` их удаляет.

Чтобы обновиться до последнего релиза, выполните в той же папке:

```bash
docker compose pull && docker compose up -d
```

!!! tip
    Нет ключа сервисного аккаунта? См. [Настройка Google Sheets](google-sheets-setup.md).

## Развёртывание на сервере

- [Oracle Cloud Free Tier](deploy-oracle.md) — $0/месяц, всегда включённая VM
- [Свой компьютер](deploy-selfhost.md) — $0, Tailscale Funnel или Cloudflare Tunnel

## Локальный запуск (без Docker)

См. страницу [Локальная разработка](development.md).
