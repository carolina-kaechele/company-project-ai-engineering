// lib/chat.ts: reducción de eventos y reconexión con un WebSocket simulado.
import { EMPTY_CHAT, applyEvent, connectChat, type ChatState, type ServerEvent } from "@/lib/chat";

const S = "chat_0157";
const reduce = (events: ServerEvent[], from: ChatState = EMPTY_CHAT) => events.reduce(applyEvent, from);
const chunk = (message_id: string, token: string, sequence: number): ServerEvent => ({
  event: "token_chunk",
  data: { session_id: S, message_id, token, sequence },
});
const user = (message_id: string, text: string): ServerEvent => ({
  event: "user_message",
  data: { session_id: S, message_id, text },
});

test("los tokens se van añadiendo al mismo mensaje", () => {
  const state = reduce([user("msg_1", "Hola"), chunk("msg_2", "Cla", 1), chunk("msg_2", "ro", 2)]);
  expect(state.answering).toBe(true);
  expect(state.messages.at(-1)).toMatchObject({ text: "Claro", status: "streaming" });
});

test("al interrumpir se conserva el parcial y la respuesta nueva es otro mensaje", () => {
  const state = reduce([
    user("msg_1", "Hola"),
    chunk("msg_2", "Claro, sobre", 1),
    { event: "generation_interrupted", data: { session_id: S, message_id: "msg_2", status: "interrupted" } },
    user("msg_3", "la factura"),
    chunk("msg_4", "La factura…", 1),
    { event: "generation_completed", data: { session_id: S, message_id: "msg_4" } },
  ]);
  expect(state.answering).toBe(false);
  expect(state.messages.map((m) => [m.message_id, m.text, m.status])).toEqual([
    ["msg_1", "Hola", "completed"],
    ["msg_2", "Claro, sobre", "interrupted"],
    ["msg_3", "la factura", "completed"],
    ["msg_4", "La factura…", "completed"],
  ]);
});

test("un snapshot sustituye lo que hubiera y dice si hay respuesta en curso", () => {
  const state = reduce(
    [{
      event: "session_snapshot",
      data: {
        session_id: S,
        status: "active",
        messages: [{ message_id: "msg_9", role: "assistant", text: "A medias", status: "streaming" }],
      },
    }],
    reduce([user("msg_1", "vieja")]),
  );
  expect(state).toMatchObject({ answering: true, messages: [{ message_id: "msg_9" }] });
});

class FakeSocket {
  static all: FakeSocket[] = [];
  sent: { event: string; data: Record<string, string> }[] = [];
  onopen?: () => void;
  onmessage?: (e: { data: string }) => void;
  onclose?: (e: { code: number }) => void;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(text: string) {
    this.sent.push(JSON.parse(text));
  }
  close() {}
}

describe("connectChat", () => {
  beforeEach(() => {
    jest.useFakeTimers();
    FakeSocket.all = [];
    window.localStorage.setItem("nexova_token", "jwt");
    Object.assign(global, { WebSocket: FakeSocket });
  });
  afterEach(() => jest.useRealTimers());

  const start = () => {
    const options = { onEvent: jest.fn(), onStatus: jest.fn(), onNotFound: jest.fn(), delay: (n: number) => 100 * 2 ** n };
    return { ...options, connection: connectChat(S, options) };
  };

  test("autentica en el primer frame, no en la URL", () => {
    start();
    FakeSocket.all[0].onopen?.();
    expect(FakeSocket.all[0].url).toMatch(/\/chat\/ws\/chat_0157$/);
    expect(FakeSocket.all[0].sent).toEqual([{ event: "auth", data: { token: "jwt" } }]);
  });

  test("tras una caída reintenta con backoff y con la misma sesión", () => {
    const { onStatus, connection } = start();
    FakeSocket.all[0].onclose?.({ code: 1006 });
    expect(onStatus).toHaveBeenLastCalledWith("reconnecting");
    jest.advanceTimersByTime(100);
    FakeSocket.all[1].onclose?.({ code: 1006 });
    jest.advanceTimersByTime(199);
    expect(FakeSocket.all).toHaveLength(2);
    jest.advanceTimersByTime(1);
    expect(FakeSocket.all.map((s) => s.url)).toEqual(Array(3).fill(FakeSocket.all[0].url));
    connection.close();
  });

  test("una conversación que no existe no se reintenta", () => {
    const { onNotFound } = start();
    FakeSocket.all[0].onclose?.({ code: 4404 });
    jest.advanceTimersByTime(60_000);
    expect(onNotFound).toHaveBeenCalled();
    expect(FakeSocket.all).toHaveLength(1);
  });

  test("interrumpir envía new_input", () => {
    const { connection } = start();
    connection.interrupt("sobre la factura");
    expect(FakeSocket.all[0].sent).toEqual([
      { event: "interrupt_requested", data: { session_id: S, new_input: "sobre la factura" } },
    ]);
  });
});
