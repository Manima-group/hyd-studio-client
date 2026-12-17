"use client";

import type { ReactNode } from "react";

import { StaffShell } from "@/components/shell";
import { SessionProvider } from "@/lib/session";

export default function StaffLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <StaffShell>{children}</StaffShell>
    </SessionProvider>
  );
}
