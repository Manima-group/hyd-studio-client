# Rollback

1. **Application only (no schema change in the release):** check out the previous release tag and `docker compose ... up -d --build`. Data is untouched.
2. **Release included a migration:**
   - If the migration is additive (new tables/columns), rolling back the application is usually enough; the old code ignores new columns.
   - Otherwise restore the pre-release database backup ([backup-restore.md](backup-restore.md)) and redeploy the previous tag. Any records created since the backup are lost, so tell users and re-enter them from the audit trail if needed.
   - `alembic downgrade` is not used in production: migrations are written forward-only and verified by restore drills.
3. Record the incident and the decision in the audit/incident log ([incident.md](incident.md)).
