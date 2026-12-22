import { useCallback, useEffect, useState } from "react";

export const POLL_MS = 2000;

interface Polled<T> {
  data: T | undefined;
  failed: boolean;
  refresh: () => void;
}

/** Load data now and again every 2 seconds, until the component unmounts. */
export function usePolling<T>(load: () => Promise<T>): Polled<T> {
  const [data, setData] = useState<T>();
  const [failed, setFailed] = useState(false);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const next = await load();
        if (active) {
          setData(next);
          setFailed(false);
        }
      } catch {
        if (active) setFailed(true);
      }
      if (active) timer = setTimeout(() => void tick(), POLL_MS);
    };
    void tick();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [load, version]);

  const refresh = useCallback(() => {
    setVersion((current) => current + 1);
  }, []);

  return { data, failed, refresh };
}
