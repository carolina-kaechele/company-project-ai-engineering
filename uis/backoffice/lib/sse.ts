// Lectura de Server-Sent Events con fetch + ReadableStream.
// No se usa EventSource: no deja enviar la cabecera Authorization.
import { API_URL } from "@/lib/api";
import { clearToken, getToken } from "@/lib/auth";

export interface SseMessage {
  id?: string;
  event: string;
  data: string;
}

// Trocea el stream en mensajes. Los comentarios (keep-alive) no se entregan, y un frame
// que solo trae id se entrega con data vacío, para poder guardar ese id.
// onBytes avisa de cualquier actividad, también de los keep-alive.
export async function* readSse(
  body: ReadableStream<Uint8Array>,
  onBytes?: () => void,
): AsyncGenerator<SseMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      onBytes?.();
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const message: SseMessage = { event: "message", data: "" };
        const data: string[] = [];
        for (const line of frame.split(/\r?\n/)) {
          const separator = line.indexOf(":");
          if (separator <= 0) continue; // comentario o línea sin campo
          const value = line.slice(separator + 1).replace(/^ /, "");
          const field = line.slice(0, separator);
          if (field === "data") data.push(value);
          else if (field === "event") message.event = value;
          else if (field === "id") message.id = value;
        }
        message.data = data.join("\n");
        if (message.data || message.id !== undefined) yield message;
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined);
  }
}

// El servidor manda algo al menos cada 15 s (keep-alive). Tres seguidos sin llegar: la
// conexión está muerta aunque el navegador no lo sepa (Wi-Fi caído, portátil suspendido)
export const SILENCE_TIMEOUT_MS = 45_000;

export const BACKOFF_BASE_MS = 1_000;
export const BACKOFF_MAX_MS = 30_000;

// 1 s, 2 s, 4 s… hasta 30 s, con ±20 % al azar para que no vuelvan todos los clientes a la vez
export function backoffDelay(attempt: number, random: () => number = Math.random): number {
  const delay = Math.min(BACKOFF_BASE_MS * 2 ** attempt, BACKOFF_MAX_MS);
  return Math.round(delay * (0.8 + 0.4 * random()));
}

export type ConnectionStatus = "connecting" | "open" | "reconnecting";

interface SseOptions {
  onMessage: (message: SseMessage) => void;
  onStatus?: (status: ConnectionStatus) => void;
  // Solo para los tests
  silenceMs?: number;
  delay?: (attempt: number) => number;
}

// Conecta y se mantiene conectado hasta que se llama a la función que devuelve.
// Al reconectar envía Last-Event-ID: el servidor reenvía lo que se perdió.
export function connectSse(path: string, {
  onMessage,
  onStatus,
  silenceMs = SILENCE_TIMEOUT_MS,
  delay = backoffDelay,
}: SseOptions): () => void {
  const stopped = new AbortController();
  let lastEventId: string | undefined;

  async function run() {
    let attempt = 0;
    onStatus?.("connecting");
    while (!stopped.signal.aborted) {
      const connection = new AbortController();
      const drop = () => connection.abort();
      let silence = setTimeout(drop, silenceMs);
      const alive = () => {
        clearTimeout(silence);
        silence = setTimeout(drop, silenceMs);
      };
      stopped.signal.addEventListener("abort", drop);
      window.addEventListener("offline", drop);
      try {
        const headers = new Headers({ Accept: "text/event-stream" });
        const token = getToken();
        if (token) headers.set("Authorization", `Bearer ${token}`);
        if (lastEventId !== undefined) headers.set("Last-Event-ID", lastEventId);
        const res = await fetch(`${API_URL}${path}`, {
          headers,
          signal: connection.signal,
        });
        if (res.status === 401) {
          // La sesión ha caducado: reintentar no sirve de nada
          clearToken();
          window.location.replace("/login");
          return;
        }
        if (!res.ok || !res.body) throw new Error(`SSE ${res.status}`);
        onStatus?.("open");
        for await (const message of readSse(res.body, alive)) {
          attempt = 0; // el servidor responde de verdad: el backoff vuelve a empezar
          if (message.id !== undefined) lastEventId = message.id;
          if (message.data) onMessage(message);
        }
      } catch {
        // Caída de red o error del servidor: se reintenta abajo
      } finally {
        clearTimeout(silence);
        stopped.signal.removeEventListener("abort", drop);
        window.removeEventListener("offline", drop);
      }
      if (stopped.signal.aborted) return;
      onStatus?.("reconnecting");
      await wait(delay(attempt), stopped.signal);
      attempt += 1;
    }
  }

  void run();
  return () => stopped.abort();
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(() => now(), ms);
    const now = () => {
      clearTimeout(timer);
      window.removeEventListener("online", now);
      resolve();
    };
    signal.addEventListener("abort", now, { once: true });
    // Ha vuelto la red: no hace falta esperar el resto del backoff
    window.addEventListener("online", now, { once: true });
  });
}
