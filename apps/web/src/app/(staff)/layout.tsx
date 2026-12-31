"use client";

import { Suspense, type ReactNode } from "react";

import { ItemFocus } from "@/components/item-focus";
import { StaffShell } from "@/components/shell";
import { SessionProvider } from "@/lib/session";

export default function StaffLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider>
      <StaffShell>{children}<Suspense><ItemFocus /></Suspense></StaffShell>
    </SessionProvider>
  );
}
