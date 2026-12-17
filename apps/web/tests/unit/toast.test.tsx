import { act, render, screen } from "@testing-library/react";
import { useEffect } from "react";

import { ToastProvider, useToast } from "@/components/toast";
import { I18nProvider } from "@/lib/i18n";

const ref: { current: ReturnType<typeof useToast> | null } = { current: null };
function Grab() {
  const api = useToast();
  useEffect(() => { ref.current = api; }, [api]);
  return null;
}
const toast = new Proxy({} as ReturnType<typeof useToast>, { get: (_, k) => ref.current![k as keyof ReturnType<typeof useToast>] });

function setup() {
  render(<I18nProvider><ToastProvider><Grab /></ToastProvider></I18nProvider>);
}

describe("toasts", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("shows at most four, newest first", () => {
    setup();
    act(() => { for (let i = 1; i <= 6; i++) toast.success(`Saved ${i}`); });
    const shown = screen.getAllByRole("status").filter((n) => n.textContent?.includes("Saved"));
    expect(shown).toHaveLength(4);
    expect(shown[0]).toHaveTextContent("Saved 6");
    expect(screen.queryByText("Saved 1")).toBeNull();
  });

  it("dismisses after 5.5 seconds", () => {
    setup();
    act(() => toast.info("Heads up"));
    act(() => { vi.advanceTimersByTime(5400); });
    expect(screen.getByText("Heads up")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(200); });
    expect(screen.queryByText("Heads up")).toBeNull();
  });

  it("renders errors as alerts with a translated message", () => {
    setup();
    act(() => toast.error({ messageKey: "errors.forbidden", message: "x" }));
    expect(screen.getByRole("alert")).toHaveTextContent("You do not have permission for this action.");
  });
});
