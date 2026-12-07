import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { usePoll } from "./usePoll";

describe("usePoll", () => {
  it("ignores a stale, slower response that arrives after a newer one", async () => {
    const pending: ((v: string) => void)[] = [];
    const fn = () => new Promise<string>((r) => pending.push(r));
    const { result } = renderHook(() => usePoll(fn, 60000));
    await waitFor(() => expect(pending.length).toBe(1)); // initial (old) request
    act(() => void result.current.refresh()); // newer request
    expect(pending.length).toBe(2);
    await act(async () => pending[1]("new"));
    await waitFor(() => expect(result.current.data).toBe("new"));
    await act(async () => pending[0]("old"));
    expect(result.current.data).toBe("new");
  });

  it("skips a tick while a request is in flight", async () => {
    let n = 0;
    const fn = () => (n++, new Promise<string>(() => {}));
    renderHook(() => usePoll(fn, 20));
    await new Promise((r) => setTimeout(r, 120));
    expect(n).toBe(1);
  });
});
