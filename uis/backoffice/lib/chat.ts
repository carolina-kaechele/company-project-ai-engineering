// Chat con el agente de soporte: WS /chat/ws/{session_id} de services/api.
// Nombres de eventos y campos del BRIEFING (real-time-communication).
import { ApiError } from "@/lib/account";
import { API_URL, apiFetch, failedRequestStatus, statusErrorMessage } from "@/lib/api";
import { clearToken, getToken } from "@/lib/auth";
import { backoffDelay, type ConnectionStatus } from "@/lib/sse";

export const MESSAGE_MAX = 1000;

export interface ChatMessage {
  message_id: string;
  role: "user" | "assistant";
  text: string;
  status: "streaming" | "completed" | "interrupted" | "failed";
}

export type ServerEvent =
  | { event: "session_snapshot"; data: { session_id: string; status: string; messages: ChatMessage[] } }
  | { event: "user_message"; data: { session_id: string; message_id: string; text: string } }
  | { event: "token_chunk"; data: { session_id: string; message_id: string; token: string; sequence: number } }
  | { event: "generation_completed"; data: { session_id: string; message_id: string } }
  | { event: "generation_interrupted"; data: { session_id: string; message_id: string; status: "interrupted" } }
  | { event: "generation_failed"; data: { session_id: string; message_id: string; status: "failed"; text: string } }
  | { event: "error"; data: { session_id: string; code: string; message: string } };

export interface ChatState {
  messages: ChatMessage[];
  // Hay una respuesta en curso, aunque aún no haya llegado su primer token
  answering: boolean;
}

export const EMPTY_CHAT: ChatState = { messages: [], answering: false };

export function applyEvent(state: ChatState, { event, data }: ServerEvent): ChatState {
  const update = (id: string, change: (m: ChatMessage) => Partial<ChatMessage>) =>
    state.messages.map((m) => (m.message_id === id ? { ...m, ...change(m) } : m));

  switch (event) {
    case "session_snapshot":
      return {
        messages: data.messages,
        answering: data.messages.some((m) => m.status === "streaming"),
      };
    case "user_message":
      return {
        messages: [
          ...state.messages,
          { message_id: data.message_id, role: "user", text: data.text, status: "completed" },
        ],
        answering: true,
      };
    case "token_chunk":
      if (!state.messages.some((m) => m.message_id === data.message_id)) {
        return {
          messages: [
            ...state.messages,
            { message_id: data.message_id, role: "assistant", text: data.token, status: "streaming" },
          ],
          answering: true,
        };
      }
      return {
        ...state,
        messages: update(data.message_id, (m) => ({ text: m.text + data.token })),
      };
    case "generation_completed":
      return { messages: update(data.message_id, () => ({ status: "completed" })), answering: false };
    case "generation_interrupted":
      return { messages: update(data.message_id, () => ({ status: "interrupted" })), answering: false };
    case "generation_failed": {
      const failed: ChatMessage = {
        message_id: data.message_id, role: "assistant", text: data.text, status: "failed",
      };
      return {
        messages: [...state.messages.filter((m) => m.message_id !== data.message_id), failed],
        answering: false,
      };
    }
    default:
      return state;
  }
}

export async function createChatSession(clientId: string): Promise<string> {
  let res: Response;
  try {
    res = await apiFetch("/chat/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ client_id: clientId }),
    });
  } catch (e) {
    const status = failedRequestStatus(e);
    throw new ApiError(statusErrorMessage(status), status);
  }
  if (!res.ok) throw new ApiError(statusErrorMessage(res.status), res.status);
  return ((await res.json()) as { session_id: string }).session_id;
}

// Códigos de cierre de la API que no se arreglan reintentando
const UNAUTHORIZED = 4401;
const NOT_FOUND = 4404;

interface ChatOptions {
  onEvent: (event: ServerEvent) => void;
  onStatus: (status: ConnectionStatus) => void;
  onNotFound: () => void;
  // Solo para los tests
  delay?: (attempt: number) => number;
}

export interface ChatConnection {
  sendMessage: (text: string) => void;
  // Aborta la respuesta en curso. Con texto, además abre un turno nuevo
  interrupt: (newInput?: string) => void;
  close: () => void;
}

// Se mantiene conectado con el mismo session_id. Cada conexión empieza con un
// session_snapshot, así que al volver se restaura el hilo entero.
export function connectChat(
  sessionId: string,
  { onEvent, onStatus, onNotFound, delay = backoffDelay }: ChatOptions,
): ChatConnection {
  let socket: WebSocket;
  let attempt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let closed = false;

  function open() {
    clearTimeout(timer);
    timer = undefined;
    const current = new WebSocket(`${API_URL.replace(/^http/, "ws")}/chat/ws/${sessionId}`);
    socket = current;
    // El token va en el primer mensaje: en la URL quedaría en los logs del servidor
    current.onopen = () =>
      current.send(JSON.stringify({ event: "auth", data: { token: getToken() ?? "" } }));
    current.onmessage = ({ data }) => {
      if (current !== socket) return;
      const event = JSON.parse(data as string) as ServerEvent;
      if (event.event === "session_snapshot") {
        attempt = 0;
        onStatus("open");
      }
      onEvent(event);
    };
    current.onclose = ({ code }) => {
      if (closed || current !== socket) return;
      if (code === UNAUTHORIZED) {
        clearToken();
        window.location.replace("/login");
      } else if (code === NOT_FOUND) {
        onNotFound();
      } else {
        onStatus("reconnecting");
        timer = setTimeout(open, delay(attempt));
        attempt += 1;
      }
    };
  }

  // Sin red el navegador puede tardar minutos en cerrar el socket: se da por caído ya
  const offline = () => {
    const dead = socket;
    dead.onclose?.(new CloseEvent("close", { code: 1006 }));
    dead.onclose = null;
    dead.onmessage = null;
    dead.close();
  };
  const online = () => {
    if (timer !== undefined) open();
  };
  window.addEventListener("offline", offline);
  window.addEventListener("online", online);

  const send = (event: string, data: object) =>
    socket.send(JSON.stringify({ event, data: { session_id: sessionId, ...data } }));

  onStatus("connecting");
  open();
  return {
    sendMessage: (text) => send("user_message", { text }),
    interrupt: (newInput = "") => send("interrupt_requested", { new_input: newInput }),
    close: () => {
      closed = true;
      clearTimeout(timer);
      window.removeEventListener("offline", offline);
      window.removeEventListener("online", online);
      socket.close();
    },
  };
}
