import { useEffect } from "react";

const EVERY_MS = 2_000;

// Repite `load` mientras `running`. Espera a que acabe una petición antes de lanzar la siguiente
export function useRfpPolling(running: boolean, load: () => Promise<unknown>) {
  useEffect(() => {
    if (!running) return;
    let timer: ReturnType<typeof setTimeout>;
    let active = true;
    const next = () => {
      timer = setTimeout(async () => {
        await load();
        if (active) next();
      }, EVERY_MS);
    };
    next();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [running, load]);
}
