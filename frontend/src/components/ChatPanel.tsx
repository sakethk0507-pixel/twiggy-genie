"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, streamAgentChat } from "@/lib/api";
import type { ChatMessage, ToolActivity } from "@/lib/types";

interface ChatPanelProps {
  token: string;
  onToolCompleted: () => void;
}

const STARTER_PROMPTS = [
  "Find open South Indian restaurants in Bengaluru",
  "Show me Jain-friendly dishes with spice level 0",
  "What is currently in my cart?",
  "Preview my order",
];

function makeId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function ChatPanel({ token, onToolCompleted }: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function sendMessage(rawText?: string) {
    const text = (rawText ?? input).trim();
    if (!text || streaming) return;

    const history = messages
      .filter((m) => m.text.trim().length > 0 && !m.error)
      .slice(-20)
      .map((m) => ({ role: m.role, text: m.text }));

    const userMsg: ChatMessage = { id: makeId(), role: "user", text, tools: [] };
    const assistantId = makeId();
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      text: "",
      tools: [],
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setInput("");
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (updater: (msg: ChatMessage) => ChatMessage) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? updater(m) : m))
      );
    };

    try {
      await streamAgentChat(
        token,
        text,
        history,
        (ev) => {
          if (ev.event === "tool_call") {
            const tool: ToolActivity = {
              name: String(ev.data.name ?? "tool"),
              arguments: (ev.data.arguments as Record<string, unknown>) ?? {},
              status: "running",
            };
            updateAssistant((m) => ({ ...m, tools: [...m.tools, tool] }));
          } else if (ev.event === "tool_result") {
            const name = String(ev.data.name ?? "");
            const isError = Boolean(ev.data.is_error);
            const result = (ev.data.result as Record<string, unknown>) ?? {};
            updateAssistant((m) => {
              const tools = [...m.tools];
              for (let i = tools.length - 1; i >= 0; i--) {
                if (tools[i].name === name && tools[i].status === "running") {
                  tools[i] = { ...tools[i], status: isError ? "error" : "ok", result };
                  break;
                }
              }
              return { ...m, tools };
            });
            if (
              ["add_to_cart", "place_order", "cancel_order", "preview_order"].includes(name)
            ) {
              onToolCompleted();
            }
          } else if (ev.event === "delta") {
            const chunk = String(ev.data.text ?? "");
            updateAssistant((m) => ({ ...m, text: m.text + chunk }));
          } else if (ev.event === "done") {
            const finalText = String(ev.data.text ?? "");
            updateAssistant((m) => ({ ...m, text: m.text || finalText }));
          } else if (ev.event === "error") {
            const detail = String(ev.data.detail ?? "Assistant error.");
            updateAssistant((m) => ({ ...m, error: detail }));
          }
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        const message =
          err instanceof ApiError ? err.message : "Failed to reach Genie chat stream.";
        updateAssistant((m) => ({ ...m, error: message }));
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  return (
    <section className="flex h-[calc(100vh-4rem)] flex-col rounded-2xl border border-slate-800 bg-slate-900/60">
      <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
        <div>
          <h2 className="text-sm font-semibold text-white">Genie Assistant</h2>
          <p className="text-[11px] text-slate-400">
            Streaming MCP tool calling · Diet & allergen checks enforced server-side
          </p>
        </div>
        {messages.length > 0 && (
          <button
            type="button"
            disabled={streaming}
            onClick={() => setMessages([])}
            className="rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800 disabled:opacity-50"
          >
            Clear chat
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-amber-500/15 text-amber-400 font-bold">
              TG
            </div>
            <h3 className="text-base font-medium text-white">
              What are you craving today?
            </h3>
            <p className="mt-1 max-w-sm text-xs text-slate-400">
              Ask in plain English. I will search open restaurants, respect your diet and
              allergens, and always ask for confirmation before placing an order.
            </p>
            <div className="mt-5 flex max-w-lg flex-wrap justify-center gap-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => sendMessage(prompt)}
                  className="rounded-full border border-slate-700 bg-slate-950/70 px-3 py-1.5 text-xs text-slate-200 transition hover:border-amber-500/60 hover:text-amber-300"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                  msg.role === "user"
                    ? "bg-amber-500 text-slate-950 font-medium"
                    : "border border-slate-800 bg-slate-950/80 text-slate-100"
                }`}
              >
                {msg.tools.length > 0 && (
                  <div className="mb-2 space-y-1.5">
                    {msg.tools.map((tool, idx) => (
                      <details
                        key={`${tool.name}-${idx}`}
                        className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
                          tool.status === "error"
                            ? "border-red-500/40 bg-red-950/40 text-red-200"
                            : tool.status === "ok"
                              ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-200"
                              : "border-amber-500/30 bg-amber-950/30 text-amber-200"
                        }`}
                      >
                        <summary className="cursor-pointer font-mono">
                          {tool.status === "running"
                            ? "⏳"
                            : tool.status === "ok"
                              ? "✓"
                              : "✕"}{" "}
                          mcp:{tool.name}
                        </summary>
                        <pre className="mt-1.5 max-h-40 overflow-auto whitespace-pre-wrap text-[10px] text-slate-300">
                          {JSON.stringify(
                            { arguments: tool.arguments, result: tool.result },
                            null,
                            2
                          )}
                        </pre>
                      </details>
                    ))}
                  </div>
                )}

                {msg.text ? (
                  <div className="whitespace-pre-wrap">{msg.text}</div>
                ) : !msg.error && msg.role === "assistant" && streaming ? (
                  <span className="text-xs text-slate-400">Thinking…</span>
                ) : null}

                {msg.error && (
                  <div className="mt-1.5 rounded-lg border border-red-500/40 bg-red-950/50 px-2.5 py-1.5 text-xs text-red-200">
                    {msg.error}
                  </div>
                )}
              </div>
            </div>
          ))
        )}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage();
        }}
        className="flex gap-2 border-t border-slate-800 p-3"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Order spicy veg under ₹300, no peanuts..."
          disabled={streaming}
          className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:border-amber-500 focus:outline-none disabled:opacity-60"
        />
        {streaming ? (
          <button
            type="button"
            onClick={() => abortRef.current?.abort()}
            className="rounded-xl border border-slate-700 px-4 py-2.5 text-sm font-medium text-slate-200 hover:bg-slate-800"
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={!input.trim()}
            className="rounded-xl bg-amber-500 px-5 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-amber-400 disabled:opacity-40"
          >
            Send
          </button>
        )}
      </form>
    </section>
  );
}
