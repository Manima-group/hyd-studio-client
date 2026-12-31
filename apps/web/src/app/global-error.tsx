"use client";

import { useEffect } from "react";

import { reportError } from "@/lib/report-error";

/** The last stop, when even the frame of the app failed. No translations here, because they may be what failed. */
export default function GlobalError({ error }: { error: Error }) {
  useEffect(() => reportError(error), [error]);
  return (
    <html lang="en">
      <body style={{ fontFamily: "system-ui", padding: 32, textAlign: "center" }}>
        <h1 style={{ fontSize: 20 }}>Something went wrong</h1>
        <p>The problem has been recorded.</p>
        <button type="button" onClick={() => window.location.reload()}>Try again</button>
      </body>
    </html>
  );
}
