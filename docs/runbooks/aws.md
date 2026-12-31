# Going live on AWS

One file, [`infra/aws/launch.yml`](../../infra/aws/launch.yml), creates everything in the AWS account: a server with a fixed address and HTTPS, the database, private file storage, nightly backups and a cost alert. The server then sets itself up. No password, access key or SSH key is created or shared.

> Creating the stack puts the app on the public internet. That needs the owner's approval.

## Before you start

- The AWS account is active and on the **Paid plan**. The Free plan closes the account after 6 months or when its credits run out. Sign-up credits still apply on the Paid plan.
- Two-step sign-in (MFA) is on for the account.
- The version to launch is merged into `main`, and its checks have passed.

## Launch (works in a phone browser)

1. Save `infra/aws/launch.yml` to the phone or computer.
2. Open [CloudFormation in Mumbai](https://ap-south-1.console.aws.amazon.com/cloudformation/home?region=ap-south-1#/stacks/create).
3. Choose **Upload a template file**, pick `launch.yml`, then **Next**.
4. Stack name: `hyd-studio`. Fill in the owner's name and email. Leave the rest as it is, then **Next**.
5. Tick the box that allows IAM resources, then **Next** and **Submit**.
6. Wait for **CREATE_COMPLETE**, usually 10 to 20 minutes.
7. Open the **Outputs** tab. Copy the `https://…` address from `OwnerSignUpLink` (without the surrounding quotes and brackets) and open it to choose the owner's password. It works once, within 7 days.
8. In the app, turn on two-step sign-in, fill **Settings → Organization**, and invite everyone else from **People**.

If the stack fails, its **Events** tab shows the reason with the last lines of the setup log. Delete the stack, delete the leftover `hyd-studio` volume under EC2 → Volumes, and try again. The two storage buckets are kept on purpose; empty ones can be deleted.

## Address

With no domain, the app starts on a temporary address such as `https://13-200-10-20.sslip.io`. It has a real certificate, but it depends on a free public service, so move to your own domain before regular use:

1. At the domain registrar, add an `A` record for the app (for example `app.example.com`) pointing to `ServerAddress` from the Outputs tab.
2. When it resolves, open AWS Systems Manager → Parameter Store → `/<stack name>/domain`, choose **Edit**, and enter `app.example.com`.

The server switches within a few minutes. Links sent earlier, including client portal links, use the old address and must be sent again.

## Updates

Every 3 minutes the server looks at `main`. When a new commit has passed **all** GitHub checks, it backs up the database, builds the new version and switches to it, with a short interruption. If the new version does not start, the server goes back to the previous one and waits for the next commit. So **merging into `main` updates the live app**.

Database changes must only add things, because the previous version must still work after them.

This relies on the repository being public. Before making it private, give the server a read-only deploy key and a token that can read check results.

## Size and cost

Mumbai list prices in December 2026, before 18% GST:

| Item | A month |
|---|---|
| `t4g.small` server, 2 cores, 2 GB | $8.18 |
| 30 GB disk | $2.74 |
| Fixed public address | $3.65 |
| 12 GB of files and backups | $0.30 |
| **Total** | **about $15** |

To grow, update the stack with a bigger `InstanceType` (`t4g.medium` for 4 GB, `t4g.large` for 8 GB). The server restarts and keeps its data.

A load balancer needs at least two servers and a separate shared database, so it starts at roughly $55 a month before that database. It becomes useful when one bigger server is no longer enough, or when the app must survive the loss of a server.

Measured on 2026-12-30 with this stack on two processor cores (not on AWS): about 0.5 GB of memory when idle and 0.85 GB after 60 simulated users, with no failed requests. 95% of requests took under 0.5 s with 5 users and under 1.1 s with 25.

## Load test on the server

Best before real client data is entered, and at a quiet time, because the live app may be slower meanwhile. Open a terminal as described below, then:

```bash
sudo bash /opt/hyd-studio/tests/load/on_server.sh
```

It starts a temporary copy of the app with made-up data and its own database, raises the load to 100 people, prints a table and removes the copy again. It does not touch the live database or files. It ends early if the live app becomes slow or memory runs short, and updates wait until it is finished. It takes about 15 minutes. Ctrl+C stops it safely.

## When something is wrong

Open a terminal in the browser: EC2 → Instances → `hyd-studio` → **Connect** → **Session Manager**. Then `sudo -i` and `cd /opt/hyd-studio`.

| Task | Command |
|---|---|
| What is running | `docker ps` |
| Recent API errors | `docker logs --tail 200 hyd-prod-api-1` |
| Did the last update work? | `journalctl -u hyd-update -n 50` |
| Did last night's backup work? | `journalctl -u hyd-backup -n 20` |
| Back up now | `infra/aws/backup.sh` |
| Check a backup without touching live data | `infra/aws/restore.sh` |
| Go back to a backup | `infra/aws/restore.sh --key db/hyd-….dump --replace` (the current database is kept under another name) |
| First setup log | `less /var/log/hyd-launch.log` |
| New owner link, before a password is set | `docker exec hyd-prod-api-1 hyd invite-admin --email <email> --name "<name>"` |

Backups are kept for 30 days, and the server cannot delete them. Files deleted or overwritten in the app stay recoverable for 30 days through S3 versioning. The app's secrets are in Parameter Store under `/<stack name>/secrets`.

Extra settings, one `NAME=value` a line, go in `/etc/hyd/extra.env`. The server applies them within a few minutes.
