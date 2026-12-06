// In-network copy of scripts/ds_proxy.ts (same upstream, same session header, same client name) that
// also records, per model request, the token usage and the tool calls, as one JSON line.
// It runs as the container `openbot-bench-relay` on the OpenBot Docker network, because the host
// firewall drops container -> host traffic and the host relay on :4319 is therefore unreachable
// from the OpenBot containers. `ob.py relay-up` starts it and points the containers at it.
//
// DS_PROXY_LOG        one line per request (same format as ds_proxy.ts)
// DS_PROXY_USAGE_LOG  JSONL: ts, path, status, session, model, usage, request/response tool calls
// DS_PROXY_DUMP_DIR   optional: full request bodies (no headers), one file per request
import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";

const UPSTREAM = "https://opencode.ai/inference/go/openai";
const PORT = Number(process.env.DS_PROXY_PORT ?? 4319);
const LOG = process.env.DS_PROXY_LOG ?? "";
const USAGE_LOG = process.env.DS_PROXY_USAGE_LOG ?? "";
const DUMP_DIR = process.env.DS_PROXY_DUMP_DIR ?? "";
if (DUMP_DIR) mkdirSync(DUMP_DIR, { recursive: true });
let seq = 0;

function text(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map((p: any) => p?.text ?? "").join("");
  return "";
}

// What the model answered, read from either a JSON body or an SSE stream of chat-completion chunks.
function readAnswer(raw: string): { usage: unknown; toolCalls: { name: string; arguments: string }[]; content: string; finish: string | null } {
  const out = { usage: null as unknown, toolCalls: [] as { name: string; arguments: string }[], content: "", finish: null as string | null };
  const byIndex = new Map<number, { name: string; arguments: string }>();
  const take = (j: any) => {
    if (j?.usage) out.usage = j.usage;
    for (const c of j?.choices ?? []) {
      if (c.finish_reason) out.finish = c.finish_reason;
      const m = c.delta ?? c.message ?? {};
      if (typeof m.content === "string") out.content += m.content;
      for (const t of m.tool_calls ?? []) {
        const i = t.index ?? byIndex.size;
        const cur = byIndex.get(i) ?? { name: "", arguments: "" };
        if (t.function?.name) cur.name += t.function.name;
        if (t.function?.arguments) cur.arguments += t.function.arguments;
        byIndex.set(i, cur);
      }
    }
  };
  const trimmed = raw.trimStart();
  if (trimmed.startsWith("{")) {
    try { take(JSON.parse(trimmed)); } catch {}
  } else {
    for (const line of raw.split("\n")) {
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data || data === "[DONE]") continue;
      try { take(JSON.parse(data)); } catch {}
    }
  }
  out.toolCalls = [...byIndex.entries()].sort((a, b) => a[0] - b[0]).map(([, v]) => v);
  return out;
}

Bun.serve({
  port: PORT, hostname: "0.0.0.0", idleTimeout: 255,
  async fetch(req) {
    const url = new URL(req.url);
    const headers = new Headers(req.headers);
    headers.delete("host"); headers.delete("content-length");
    headers.set("user-agent", "openbot-bench/1.0");
    let body: string | undefined;
    let parsed: any = null;
    const n = ++seq;
    const started = new Date().toISOString();
    if (req.method !== "GET") {
      body = await req.text();
      let seed = body.slice(0, 4000);
      try {
        const j = JSON.parse(body);
        parsed = j;
        const msgs = j.messages ?? j.input ?? [];
        const firstUser = Array.isArray(msgs) ? msgs.find((m: any) => m.role === "user") : msgs;
        const sys = Array.isArray(msgs) ? msgs.find((m: any) => m.role === "system" || m.role === "developer") : "";
        seed = JSON.stringify([j.instructions ?? sys?.content ?? "", firstUser?.content ?? firstUser]).slice(0, 20000);
        // Streamed chat completions carry usage only when asked to; ask, so every request is counted.
        if (typeof j.model === "string" && !j.model.startsWith("deepseek")) { j.model = "deepseek-v4-pro"; body = JSON.stringify(j); }
        if (url.pathname.endsWith("/chat/completions") && j.stream === true && !j.stream_options?.include_usage) {
          j.stream_options = { ...(j.stream_options ?? {}), include_usage: true };
          body = JSON.stringify(j);
        }
      } catch {}
      if (!headers.get("x-opencode-session")) headers.set("x-opencode-session", "ses_" + new Bun.CryptoHasher("sha256").update(seed).digest("hex").slice(0, 32));
      if (DUMP_DIR) writeFileSync(`${DUMP_DIR}/${started.replace(/[:.]/g, "-")}-${n}.request.json`, body);
    }
    const session = headers.get("x-opencode-session") ?? "";
    const res = await fetch(UPSTREAM + url.pathname + url.search, { method: req.method, headers, body });
    if (LOG) appendFileSync(LOG, `${new Date().toISOString()} ${req.method} ${url.pathname} ${res.status} ${session}\n`);
    const out = new Headers(res.headers); out.delete("content-encoding"); out.delete("content-length");
    // The provider's listing gives each model's window as limit.context; OpenBot reads context_length. Without it
    // OpenBot takes the window as unknown and clears old tool results from 100,000 tokens on.
    if (req.method === "GET" && url.pathname.endsWith("/models") && res.ok) {
      try {
        const listing = await res.json();
        for (const m of listing?.data ?? []) if (m?.limit?.context && !m.context_length) m.context_length = m.limit.context;
        out.set("content-type", "application/json");
        return new Response(JSON.stringify(listing), { status: res.status, headers: out });
      } catch {
        return new Response("{}", { status: 502, headers: out });
      }
    }
    if (!USAGE_LOG || req.method === "GET" || !res.body) return new Response(res.body, { status: res.status, headers: out });

    const [toClient, toLog] = res.body.tee();
    (async () => {
      let raw = "";
      try { raw = await new Response(toLog).text(); } catch {}
      const answer = readAnswer(raw);
      const msgs: any[] = Array.isArray(parsed?.messages) ? parsed.messages : [];
      const system = text(msgs.find((m) => m.role === "system" || m.role === "developer")?.content);
      const firstUser = text(msgs.find((m) => m.role === "user")?.content);
      const lastUser = text([...msgs].reverse().find((m) => m.role === "user")?.content);
      const line = {
        ts: started, ended: new Date().toISOString(), seq: n, path: url.pathname, status: res.status, session,
        model: parsed?.model ?? null, stream: parsed?.stream === true,
        messages: msgs.length, tools: Array.isArray(parsed?.tools) ? parsed.tools.length : 0,
        systemHead: system.slice(0, 200), firstUser: firstUser.slice(0, 300), lastUser: lastUser.slice(0, 300),
        // Every tool call the model had already made in this conversation, as the request replays them.
        priorToolCalls: msgs.flatMap((m) => (m.role === "assistant" ? (m.tool_calls ?? []) : [])).map((t: any) => ({ id: t.id, name: t.function?.name, arguments: t.function?.arguments })),
        usage: answer.usage, finish: answer.finish, toolCalls: answer.toolCalls, content: answer.content.slice(0, 4000),
        error: res.status >= 400 ? raw.slice(0, 2000) : undefined,
      };
      try { appendFileSync(USAGE_LOG, JSON.stringify(line) + "\n"); } catch {}
    })();
    return new Response(toClient, { status: res.status, headers: out });
  },
});
console.log("ds proxy (in-network, with usage log) on", PORT);
