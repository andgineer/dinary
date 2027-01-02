# Installation

## Try it {#try-it}

With [Docker](https://docs.docker.com/get-started/get-docker/) and
[uv](https://docs.astral.sh/uv/getting-started/installation/) installed:

```bash
uvx dinary
```

Dinary opens in your browser. Press Ctrl+C to stop it; your expenses are still there next time.

To have scanned receipts sorted into categories, open the last tab ✨, follow a link to get a
free key and paste it there.

To delete your expenses, run `docker volume rm dinary-data`.

## Production deployment

- [Oracle Cloud Free Tier](deploy-oracle.md) — $0/month, always-on VM
- [Your own computer](deploy-selfhost.md) — $0, Tailscale Funnel or Cloudflare Tunnel

## Financial analyst on your computer

Once your server is running, chat with your spending data and see charts:

```bash
uv tool install dinary
dinary analytics
```

It needs uv but not Docker. [More about the analyst](analytics.md)

## Local run (without Docker)

See the [Development](development.md) page.
