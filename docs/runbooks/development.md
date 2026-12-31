# Development copy

A full copy of the app with its own database and made-up sample data. Use it to try new features, repeat a problem seen in production, or show the app. It never reads from or writes to the live app. **Never put real client data in it.**

## In the cloud, free (GitHub Codespaces)

1. Sign in to GitHub and open the repository.
2. Choose the branch to try. Then **Code → Codespaces → Create codespace**.
3. Wait for the terminal at the bottom to print **Ready**, with the address, the sample logins and the password. The first start takes several minutes.
4. Open the address. Only you can open it, signed in to the same GitHub account.

To show it to someone else for a short time: **Ports** tab → right-click port 3000 → **Port Visibility → Public**. They still need a sample login. Set it back to **Private** afterwards.

To stop it: [github.com/codespaces](https://github.com/codespaces) → **…** → **Stop codespace**. It also stops by itself when idle. Starting it again keeps the data. GitHub deletes a codespace that has not been used for a while, usually 30 days; create a new one then.

A free personal account includes 120 core hours a month, which is 60 hours on the smallest machine, and 15 GB of storage. Choose the 2-core machine and keep only one codespace. Without a payment method on the account, use is blocked at the limit instead of billed. GitHub's limits can change: [current limits](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).

## On your own computer

With Docker installed:

```bash
scripts/dev_start.sh
```

It prints `http://localhost:3000`, the logins and the password, which is also in the private `.env` file.

- Stop: `docker compose -f infra/docker-compose.yml --env-file .env stop`
- Start over with fresh sample data: `docker compose -f infra/docker-compose.yml --env-file .env down -v`, then the script again

## From an idea to the live app

1. Make the change on its own branch and try it in a development copy.
2. Open a pull request. GitHub runs all the tests.
3. Merge it into `main`. The live server backs up its database and updates itself; see [aws.md](aws.md#updates).

For a problem in production, start from the reference in **App errors** ([debugging.md](debugging.md)), repeat it here with sample data, then follow the same steps.
