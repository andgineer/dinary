# Установка

## Попробовать {#try-it}

Нужны [Docker](https://docs.docker.com/get-started/get-docker/) и
[uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uvx dinary
```

Dinary откроется в браузере. Ctrl+C останавливает его; расходы сохранятся до следующего запуска.

Чтобы покупки из чеков распределялись по категориям, откройте последнюю вкладку ✨, получите по
ссылке бесплатный ключ и вставьте его там.

Чтобы удалить расходы, выполните `docker volume rm dinary-data`.

## Развёртывание на сервере

- [Oracle Cloud Free Tier](deploy-oracle.md) — $0/месяц, всегда включённая VM
- [Свой компьютер](deploy-selfhost.md) — $0, Tailscale Funnel или Cloudflare Tunnel

## Локальный запуск (без Docker)

См. страницу [Локальная разработка](development.md).
