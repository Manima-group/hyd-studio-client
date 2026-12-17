# Incident response

| Situation | Immediate action |
|---|---|
| A staff account may be compromised | **People** → person → *Sign out all devices*; reset their password link; remove roles if needed; review **Audit trail** for their actions |
| A client link or code was shared with the wrong person | Project → **Client access** → *Replace code* (and *Also replace the link*), or *Revoke*; tell the client through a known channel |
| Secret key leaked | Rotate `HYD_SECRET_KEY` (all sessions end), rotate storage keys, redeploy ([secrets.md](secrets.md)) |
| Suspicious upload | Infected uploads are refused and never stored; if the configured scanner is unreachable, uploads are refused until it is back. For a file already stored, hide it from the client, remove the media record and check scanner logs |
| Wrong payment verified | Request a payment reversal; a second person approves it; the receipt is voided and balances recalculate |
| Data loss or corruption | Stop writers, restore from backup ([backup-restore.md](backup-restore.md)) |
| Site outage | Check `docker compose ps`, `/health`, database and disk space; roll back the last release if it caused the outage |

For every incident record: time, who noticed, impact, actions, and follow-up. The audit trail is append-only and is the primary evidence source.
