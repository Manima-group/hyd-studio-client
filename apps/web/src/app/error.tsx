"use client";

import { Problem } from "@/components/problem";

export default function PageError({ error, reset }: { error: Error; reset: () => void }) {
  return <Problem error={error} retry={reset} />;
}
