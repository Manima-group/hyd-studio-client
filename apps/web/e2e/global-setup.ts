import { execFileSync } from "node:child_process";
import path from "node:path";

import { apiEnv } from "../playwright.config";

/** Resets the throwaway e2e database, applies migrations and loads synthetic sample accounts. */
export default function globalSetup() {
  if (!apiEnv.HYD_DATABASE_URL) throw new Error("Set E2E_DATABASE_URL to a PostgreSQL database that can be wiped.");
  if (!/e2e|test/i.test(apiEnv.HYD_DATABASE_URL)) throw new Error("E2E_DATABASE_URL must name an e2e or test database.");
  if (apiEnv.HYD_SECRET_KEY.length < 32) throw new Error("Set HYD_SECRET_KEY (32+ characters).");
  const apiDir = path.resolve(import.meta.dirname, "../../api");
  const py = path.join(apiDir, ".venv/bin/python");
  const env = { ...process.env, ...apiEnv, HYD_DEV_PASSWORD: E2E_PASSWORD };
  execFileSync(py, ["-c", [
    "from sqlalchemy import create_engine, text",
    "import os",
    "e = create_engine(os.environ['HYD_DATABASE_URL'])",
    "with e.begin() as c:",
    "    c.execute(text('DROP SCHEMA public CASCADE'))",
    "    c.execute(text('CREATE SCHEMA public'))",
  ].join("\n")], { cwd: apiDir, env, stdio: "inherit" });
  execFileSync(py, ["-m", "hyd.cli", "migrate"], { cwd: apiDir, env, stdio: "inherit" });
  execFileSync(py, ["-m", "hyd.cli", "dev-fixtures"], { cwd: apiDir, env, stdio: "inherit" });
}

/** Synthetic password for the sample accounts in the throwaway database. Not a real credential. */
export const E2E_PASSWORD = process.env.E2E_PASSWORD ?? "Synthetic-E2E-Pass-42";
