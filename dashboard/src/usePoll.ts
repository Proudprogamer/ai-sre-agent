import { useCallback, useEffect, useRef, useState } from "react";

export const POLL_MS = 3000; // NFR-23

/**
 * Calls `fn` now and every `ms`; keeps the last good value on errors. `refresh` forces a call.
 * Only the latest request's response is applied; interval ticks are skipped while a request is in flight.
 */
export function usePoll<T>(fn: () => Promise<T>, ms = POLL_MS) {
  const [data, setData] = useState<T | undefined>();
  const [error, setError] = useState<string | undefined>();
  const latest = useRef(fn);
  latest.current = fn;
  const seq = useRef(0);
  const inFlight = useRef(0);
  const dead = useRef(false);
  const refresh = useCallback(() => {
    const mine = ++seq.current;
    inFlight.current++;
    return latest.current().then(
      (d) => {
        if (!dead.current && mine === seq.current) (setData(d), setError(undefined));
      },
      (e) => {
        if (!dead.current && mine === seq.current) setError(e instanceof Error ? e.message : String(e));
      },
    ).finally(() => void inFlight.current--);
  }, []);
  useEffect(() => {
    dead.current = false;
    void refresh();
    const t = setInterval(() => {
      if (inFlight.current === 0) void refresh();
    }, ms);
    return () => {
      dead.current = true;
      clearInterval(t);
    };
  }, [refresh, ms]);
  return { data, error, refresh };
}
