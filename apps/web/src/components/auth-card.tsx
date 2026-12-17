"use client";

import type { ReactNode } from "react";

import { Brand, LanguageSelect } from "@/components/shell";

export function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-canvas p-4">
      <div className="w-full max-w-sm">
        <div className="mb-4 flex items-center justify-between rounded-xl bg-sidebar px-4 py-3 text-white">
          <Brand compact />
          <LanguageSelect className="[&>span]:text-[#c0c3b8]" />
        </div>
        <section className="panel">
          <h1 className="text-xl font-bold tracking-tight">{title}</h1>
          {subtitle ? <p className="muted mt-1">{subtitle}</p> : null}
          <div className="mt-4">{children}</div>
        </section>
      </div>
    </main>
  );
}
