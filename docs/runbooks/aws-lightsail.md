# Going live on AWS Lightsail

One Lightsail server in Mumbai runs everything (`infra/docker-compose.prod.yml`): Caddy for HTTPS, the web app, the API, the worker, PostgreSQL and Redis. Photos, documents and nightly database backups go to private S3 buckets.

> Going live needs the owner's approval. Nothing here runs on its own.

## Size

| Plan | Use it for | `infra/aws/.env` |
|---|---|---|
| 2 GB, $12 a month | up to 5 staff | defaults |
| 4 GB, $24 a month | up to about 25 staff | `PG_SHARED_BUFFERS=1GB` |
| 8 GB, $44 a month | more, after a load test | `PG_SHARED_BUFFERS=2GB` |

Measured on 2026-12-30 with this stack on two processor cores: about 0.5 GB of memory when idle and 0.85 GB after 60 simulated users, with no failed requests. 95% of requests took under 0.5 s with 5 users and under 1.1 s with 25. Lightsail shares its processors (20% baseline on the 2 GB and 4 GB plans), so repeat the test on the server.

## 1. In the AWS console

Use the **Mumbai (ap-south-1)** region throughout, and tag everything `Project = hyd-studio` so the bill can be split by project.

1. **Storage.** CloudFormation → Create stack → upload `infra/aws/storage.yml`. Note the three outputs.
2. **Access key.** IAM → Users → the user from the outputs → Security credentials → Create access key ("Application running outside AWS"). Keep it for step 3 below.
3. **Server.** Lightsail → Create instance → Mumbai, Linux, OS only, **Ubuntu 24.04**, the plan from the table.
4. **Fixed address.** Lightsail → Networking → create a static IP and attach it to the server.
5. **Firewall.** Server → Networking: allow HTTP (80) and HTTPS (443). Limit SSH (22) to your own IP address.
6. **Snapshots.** Server → Snapshots → turn on automatic snapshots.
7. **Domain.** At the domain registrar, add an `A` record for the app address (for example `app.example.com`) pointing to the static IP. Do not start step 3 below until it resolves.

## 2. Prepare the server

```bash
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""   # add the .pub file on GitHub: repository → Settings → Deploy keys, read-only
git clone <SSH address of this repository> hyd-studio && cd hyd-studio
sudo infra/aws/server-setup.sh
```

This installs Docker, adds swap for image builds, turns on automatic security updates and schedules the backup for 02:30 India time.

## 3. Configure and start

```bash
cp infra/aws/env.production.example infra/aws/.env && chmod 600 infra/aws/.env
nano infra/aws/.env                                # replace every <placeholder>
sudo infra/aws/deploy.sh                           # builds, migrates, starts, waits until healthy
alias hydc='sudo docker compose -f infra/docker-compose.prod.yml --env-file infra/aws/.env'
hydc exec api hyd seed-config
hydc exec api hyd create-admin --email <owner email> --name "<display name>"
```

Keep a copy of `infra/aws/.env` in a password manager. Without `HYD_SECRET_KEY`, everyone is signed out and client links stop working.

## 4. Check before giving it to the client

- [ ] `https://<app address>/login` opens with a valid certificate, and `http://` redirects to it
- [ ] Sign in, turn on two-step sign-in, fill **Settings → Organization**
- [ ] Upload a photo from a real phone and open it again
- [ ] `sudo infra/aws/backup.sh` prints a backup name, and `sudo infra/aws/restore.sh` shows matching counts
- [ ] `systemctl list-timers hyd-backup.timer` shows the next run
- [ ] Restart the server from the console; the app comes back by itself

## Day to day

| Task | Command |
|---|---|
| Update to a new version | `git pull && sudo infra/aws/deploy.sh` (backs up first; the app restarts briefly) |
| Did last night's backup work? | `systemctl status hyd-backup.service` |
| Check a backup without touching live data | `sudo infra/aws/restore.sh` |
| Go back to a backup | `sudo infra/aws/restore.sh --key db/hyd-….dump --replace` (the current database is kept under another name) |
| Read logs | `hydc logs --tail 100 api` |

Backups are kept for 30 days. Files deleted or overwritten in the app stay recoverable for 30 days through S3 versioning. The server's key cannot delete backups.

## Moving to a bigger server

1. Turn on a maintenance window and run `sudo infra/aws/backup.sh`, then stop the app with `hydc stop`.
2. Take a manual snapshot, and create a new instance from it on the bigger plan.
3. Move the static IP to the new instance, set `PG_SHARED_BUFFERS`, and run `sudo infra/aws/deploy.sh`.
4. Check sign-in and recent records, then delete the old instance.
