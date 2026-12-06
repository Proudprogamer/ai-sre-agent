import { useCallback, useEffect, useRef, useState } from "react";

export const POLL_MS = 3000; // NFR-23

/** Calls `fn` now and every `ms`; keeps the last good value on errors. `refresh` forces a call. */
export function usePoll<T>(fn: () => Promise<T>, ms = POLL_MS) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<string | undefined>();
  const latest = useRef(fn);
  latest.current = fn;
  const refresh = useCallback(
    () =>
      latest.current().then(
        (d) => (setData(d), setError(undefined)),
        (e) => setError(e instanceof Error ? e.message : String(e)),
      ),
    [],
  );
  useEffect(() => {
    void refresh();
    const t = setInterval(() => void refresh(), ms);
    return () => clearInterval(t);
  }, [refresh, ms]);
  return { data, error, refresh };
}
