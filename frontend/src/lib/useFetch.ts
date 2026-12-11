import { DependencyList, useCallback, useEffect, useRef, useState } from "react";

/** Fetch helper. Only the LATEST request may update the state: a slow older answer (for example a reload started
 * before the filters changed) must never overwrite a newer one. */
export function useFetch<T>(fn: () => Promise<T>, deps: DependencyList) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const latest = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps);
  const reload = useCallback(() => {
    const id = ++latest.current;
    setLoading(true); setError("");
    run()
      .then((d) => { if (id === latest.current) setData(d); })
      .catch((e: Error) => { if (id === latest.current) setError(e.message); })
      .finally(() => { if (id === latest.current) setLoading(false); });
  }, [run]);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload };
}
