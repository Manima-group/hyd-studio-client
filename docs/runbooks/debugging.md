# Finding the cause of a production error

Everything here is part of the app and the server. Nothing is sent to an outside service.

## 1. Start from what the person saw

An unexpected error shows a **reference**, for example `Reference: 5c8fd297`. Ask for it, or for the time and the screen.

## 2. Look at App errors

Administrators have **App errors** in the menu (`/errors`). Each row is one cause, not one occurrence:

| Shown | Meaning |
|---|---|
| Title | Kind of error and its message |
| Place | File, line and function in our own code |
| Times, last seen | How often, and when most recently |
| Reference, person | The latest occurrence, to find it in the logs |
| App version | The commit that was running (`HYD_RELEASE`) |
| Trace | The full stack trace |

Search with the reference people see. Only the latest reference of each cause is kept, so for an older one use the logs.
After a fix is live, choose **Mark as fixed**. If it happens again, it opens again by itself.

Errors come from the API, from background jobs (PDFs, thumbnails, bill reading) and from browsers. An answer such as "not
allowed" or "not found" is normal behaviour and is not listed.

## 3. Read the log lines of that request

Each request writes one JSON line with method, path, status, `ms`, `db_ms`, `queries` and user. On the server:

```bash
docker compose -f docker-compose.prod.yml logs --no-log-prefix api worker web | grep 5c8fd297
docker compose -f docker-compose.prod.yml logs --no-log-prefix --since 1h api | grep '"level": "ERROR"'
docker compose -f docker-compose.prod.yml logs --no-log-prefix --since 1h api | grep slow_request
```

A background job carries the reference of the request that started it. `api_unreachable` in the web log means the API was down
or restarting. The audit trail stores the same reference, so it also shows what a person did.

## 4. Something is slow

- `slow_request` marks answers over `HYD_SLOW_REQUEST_MS` (1000).
- Many `queries` means a query for each row. Load the rows together with `hyd/core/bulk.py` and add the list to
  `tests/test_query_counts.py`.
- High `db_ms` with few queries means a missing index. PostgreSQL logs statements over 500 ms.
- In the browser, open the developer tools, Network, a request, Timing: the server's time and query count are there.

## 5. An error in the browser

The trace points into a compressed file. Save it as `trace.txt` and let the same version of the web app translate it:

```bash
docker compose -f docker-compose.prod.yml exec -T web node maps/read-stack.mjs < trace.txt
```

The source maps are in the image but never published.

Failures of browser extensions (translators, AI helpers, password managers) are left out, because the app cannot fix them.
Older entries can still show one as a bare text whose trace only names `report-error.ts`.

## Settings

| Setting | Default | Use |
|---|---|---|
| `HYD_LOG_FORMAT` | `auto` | `json`, `text`, or by environment |
| `HYD_SLOW_REQUEST_MS` | `1000` | When a request counts as slow |
| `HYD_RELEASE` | empty | The commit, set by the deployment |
