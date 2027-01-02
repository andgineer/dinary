# Save local Dinary configuration and analysis data

Status: waiting for confirmation. Nothing below has been done. This file is itself uncommitted.

## Problem
Git ignores these, so a fresh clone does not have them:

- **`.deploy/.env`**: server addresses and API keys. `.deploy.example/README.md` calls the operator's local copy the authoritative source, so losing it blocks deployment.
- **`.deploy/import_sources.json`**: 15 configured import sources; the committed example has 2.
- **`data/` analysis results**: `recurrence-replay-20261220` (51 MB), `family-replay-20261212`, `family-validation-20261214`, `issue-15-*` and `income_extract.json`. They contain real financial data, and this repository is public.
- **`local/`** (44 KB): test receipts and two visualizations.

Already safe: the production database, archived daily to OneDrive (latest 2027-01-02). `data/dinary.db`, the `before-restore` copies and `data/backups` (71 MB) are older local copies of it.

## Options
- **Bitwarden for configuration, one OneDrive archive for analysis:** deployment works on the new laptop and the analysis stays available privately.
- **Configuration only:** deployment works, but the analysis has to be run again.
- **Leave as is:** rebuild the configuration from the servers and Google Sheets.

| Situation | Configuration and analysis | Configuration only | Leave as is |
|---|---|---|---|
| Deploying from the new laptop | Works | Works | Blocked until rebuilt |
| Continuing the recurring payments work | Earlier results available | Repeat the runs | Repeat the runs |
| Cost | One archive, under 60 MB for the main folder | Two secure notes | None now |

## Recommendation
**Save both.** The configuration is essential, and `recurring-predictions-analytics.md` is still an open plan that may need the December results. Never commit any of this data.

## Steps after confirmation
1. You save `.deploy/.env` and `.deploy/import_sources.json` in Bitwarden.
2. Create an encrypted `dinary-analysis-<date>.tar.zst.gpg` in the OneDrive backup folder from the analysis items above and `local/`.
3. Verify: decrypt it, list the files and compare counts.
4. Leave local database copies out of the move; `inv restore-primary` provides a current one.

## Confirm
Save the configuration in Bitwarden and the analysis data as one encrypted OneDrive archive?
