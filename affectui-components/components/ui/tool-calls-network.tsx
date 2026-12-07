"use client";

import { memo, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";

/*
 * Tool Calls Network – every LLM and tool call of an agent run as rows, in a single self-contained file. The classic
 * style: rounder card with a hairline border, pill-shaped filters, search, chips and badges, firmer headings.
 * Like the Network tab of the browser's developer tools, made for agents: one row per call with its status, its name
 * and logo, the agent that made it, its size and how long it took – and on the right a small waterfall where every
 * call is a bar on the run's timeline, split into its phases.
 *   · bars are tinted by kind – LLM calls indigo, tool calls teal, failures red; queued time is a thin line,
 *     waiting for the first token is hatched, streaming and tool execution are the full tint
 *   · while the run is live the waterfall follows its leading edge (the last ~36s, framed on the strip), so short
 *     calls stay readable; a finished run shows whole
 *   · the run is live: new calls stream in at the bottom, running bars grow at the "now" edge with a soft sheen,
 *     and the list follows the newest call – scroll up and a small "3 new" pill takes you back down
 *   · the strip on top is the whole run as a histogram – drag across it to look at a stretch of time only;
 *     the rows' waterfall zooms to it
 *   · filter by kind (LLM, tools, errors, retries) or search by name, sort by name, time or size like DevTools
 *   · click a row (or press Enter) and the details slide in from the right – the request and the response as
 *     pretty JSON, the timing phase by phase, and every retry
 * Keyboard: the list is one tab stop – ↑ ↓ Home End move, Enter opens the details, ← → switch their tabs, Esc closes.
 * Narrow containers drop the agent and size columns and the details take the whole width. The styles are injected
 * below, so no extra files are needed.
 */

export type NetworkCallKind = "llm" | "tool";
export type NetworkCallStatus = "queued" | "running" | "done" | "failed";

export type NetworkAgent = {
  id: string;
  name: string;
  /** The agent's color for its pixel mark – defaults to blue for the first agent, then a palette */
  color?: string;
};

/** An earlier attempt of a call that was retried – the call itself is the last attempt */
export type NetworkAttempt = {
  /** When it started, in ms from the start of the run */
  start: number;
  duration: number;
  /** The status it came back with, e.g. 429 */
  code?: number | string;
  /** What went wrong, e.g. "Too Many Requests – retry after 2s" */
  error?: string;
};

export type NetworkCall = {
  id: string;
  /** What was called – "github.search_code", "claude-opus-5.5" */
  name: string;
  /** A few muted words after the name – "completion", the repo, the query */
  detail?: string;
  kind: NetworkCallKind;
  status: NetworkCallStatus;
  /** The id of the agent that made the call */
  agent: string;
  /** When the call was made, in ms from the start of the run (for a retried call: its last attempt) */
  start: number;
  /** When it ended – leave it out while it runs */
  end?: number;
  /**
   * How the time was spent, in ms. LLM calls: queued → waiting (time to first token) → streaming; tool calls:
   * queued → exec. The last phase is whatever is left of the duration, so a running call grows in it
   */
  phases?: { queued?: number; waiting?: number };
  /** LLM calls: tokens in and out */
  tokensIn?: number;
  tokensOut?: number;
  /** Tool calls: the size of the response, in bytes */
  bytes?: number;
  /** The status it came back with, e.g. 200 or 401 */
  code?: number | string;
  /** A small logo – the tool's or the model maker's; defaults to the agent's pixel mark for LLM calls */
  icon?: ReactNode;
  /** What was sent and what came back – an object, or a string (JSON strings are pretty-printed) */
  request?: unknown;
  response?: unknown;
  /** What went wrong – shown in the response of a failed call */
  error?: string;
  /** Earlier attempts, oldest first */
  retries?: NetworkAttempt[];
};

export type ToolCallsNetworkProps = {
  calls: NetworkCall[];
  agents?: NetworkAgent[];
  /** The clock, in ms from the start of the run – e.g. a faster one for a demo */
  now?: number;
  /** When the run started (epoch ms) – without `now`, the component keeps its own clock from here while it runs */
  startedAt?: number;
  /** Whether the run is still going – defaults to true while any call is queued or running */
  live?: boolean;
  /** Controlled id of the call whose details are open */
  openId?: string | null;
  defaultOpenId?: string | null;
  onOpenChange?: (id: string | null, call?: NetworkCall) => void;
  /** How many rows the list shows before it scrolls (default 12) – the height stays fixed */
  rows?: number;
  /** Names the list for screen readers */
  title?: string;
  className?: string;
};

/* ---------- Helpers ---------- */

const SEC = 1000;
const ROW = 28;
const RANGES = [10, 15, 20, 30, 45, 60, 90, 120, 150, 180, 240, 300, 450, 600, 900, 1200, 1800, 2700, 3600, 5400, 7200, 10800, 21600, 43200, 86400].map((s) => s * SEC);
const STEPS = [1, 2, 5, 10, 15, 20, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200].map((s) => s * SEC);
/** How much of a live run the rows' waterfall shows – the last ~36s */
const FOLLOW = 36 * SEC;
/** Twinkle order of a pixel mark – a diagonal wave */
const WAVE = [0, 120, 240, 120, 240, 360, 240, 360, 480];
const PALETTE = ["rgba(166, 81, 240, 0.85)", "rgba(20, 160, 120, 0.85)", "rgba(242, 138, 46, 0.9)", "rgba(238, 62, 158, 0.8)", "rgba(20, 179, 240, 0.85)"];
/** A JSON block longer than this shows its start, with a button for the rest */
const LIMIT = 20_000;

type Filter = "all" | "llm" | "tool" | "errors" | "retries";
type SortKey = "start" | "name" | "time" | "size";
type Tab = "request" | "response" | "timing" | "retries";
const FILTERS: { id: Filter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "llm", label: "LLM" },
  { id: "tool", label: "Tools" },
  { id: "errors", label: "Errors" },
  { id: "retries", label: "Retries" },
];
const TABS: { id: Tab; label: string }[] = [
  { id: "request", label: "Request" },
  { id: "response", label: "Response" },
  { id: "timing", label: "Timing" },
  { id: "retries", label: "Retries" },
];
const STATUS: Record<NetworkCallStatus, string> = { queued: "Queued", running: "Running", done: "Done", failed: "Failed" };

const fin = (n: unknown): number | undefined => (typeof n === "number" && Number.isFinite(n) ? n : undefined);
const pos = (n: unknown) => Math.max(0, fin(n) ?? 0);
const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));
/** 840 · 12.4K · 182.4K · 2.4M – never cut, only shortened */
const compact = (raw: unknown) => {
  const n = pos(raw);
  if (n < 1000) return String(Math.round(n));
  const U = [[1e3, "K"], [1e6, "M"], [1e9, "B"], [1e12, "T"]] as const;
  let i = 0;
  while (i < U.length - 1 && n / U[i][0] >= 999.95) i++;
  return `${(n / U[i][0]).toFixed(1).replace(/\.0$/, "")}${U[i][1]}`;
};
const bytes = (raw: unknown) => {
  const n = pos(raw);
  if (n < 1000) return `${Math.round(n)} B`;
  const U = ["KB", "MB", "GB", "TB", "PB"];
  let i = 0;
  let x = n / 1000;
  while (i < U.length - 1 && x >= 999.95) {
    x /= 1000;
    i++;
  }
  return `${x.toFixed(1).replace(/\.0$/, "")} ${U[i]}`;
};
const took = (raw: number) => {
  const ms = pos(raw);
  if (ms < SEC) return `${Math.round(ms)}ms`;
  if (ms < 10 * SEC) return `${(ms / SEC).toFixed(1)}s`;
  const s = Math.round(ms / SEC);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h ${String(m % 60).padStart(2, "0")}m` : `${Math.floor(h / 24)}d ${h % 24}h`;
};
const tickLabel = (v: number) => {
  const s = Math.round(v / SEC);
  if (s < 60) return `${s}s`;
  if (s >= 3600) return s % 3600 ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m` : `${s / 3600}h`;
  return s % 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s / 60}m`;
};
const reduced = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const nameOf = (c: NetworkCall) => c.name?.trim() || "Untitled call";

/** Each agent's own 3×3 pattern, mirrored left to right, from its id – never fewer than five squares */
const pattern = (id: string) => {
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  for (let k = 0; k < 64; k++) {
    const bits = (h >> (k % 26)) & 63;
    const cells = [0, 1, 2].flatMap((r) => {
      const a = (bits >> (r * 2)) & 1;
      const b = (bits >> (r * 2 + 1)) & 1;
      return [a, b, a];
    });
    if (cells.filter(Boolean).length >= 5) return cells;
    h = (h * 1103515245 + 12345) >>> 0;
  }
  return [1, 0, 1, 0, 1, 0, 1, 0, 1];
};

/** Pretty JSON for an object or a JSON string; anything else as it is – remembered, so a live run doesn't redo a big body every tick */
const prettyObjects = new WeakMap<object, string>();
const prettyStrings = new Map<string, string>();
const pretty = (v: unknown): string => {
  if (typeof v === "object" && v !== null) {
    let out = prettyObjects.get(v);
    if (out === undefined) prettyObjects.set(v, (out = format(v)));
    return out;
  }
  if (typeof v !== "string" || v.length < 2000) return format(v);
  let out = prettyStrings.get(v);
  if (out === undefined) {
    if (prettyStrings.size > 16) prettyStrings.clear();
    prettyStrings.set(v, (out = format(v)));
  }
  return out;
};
const format = (v: unknown): string => {
  if (v === undefined || v === null) return "";
  if (typeof v === "string") {
    const t = v.trim();
    if (/^[{[]/.test(t)) {
      try {
        return JSON.stringify(JSON.parse(t), null, 2);
      } catch {
        /* not JSON – shown as it is */
      }
    }
    return v;
  }
  try {
    return JSON.stringify(v, (_k, x) => (typeof x === "bigint" ? String(x) : x), 2) ?? String(v);
  } catch {
    return String(v);
  }
};
/** Light syntax tint for JSON – keys a step quieter than their values, nothing colored */
const JSON_TOKEN = /("(?:\\.|[^"\\])*")(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
const highlight = (text: string): ReactNode[] => {
  const out: ReactNode[] = [];
  let last = 0;
  let k = 0;
  for (const m of text.matchAll(JSON_TOKEN)) {
    const i = m.index ?? 0;
    if (i > last) out.push(text.slice(last, i));
    const key = m[2] !== undefined;
    let shown = m[1] ?? m[0];
    // A value with line breaks – a log, a diff – reads as lines, indented under its key; Copy keeps the real JSON
    if (!key && m[1] && shown.includes("\\n")) {
      const line = text.slice(text.lastIndexOf("\n", i) + 1, i);
      const indent = " ".repeat((/^ */.exec(line)?.[0].length ?? 0) + 2);
      shown = shown.replace(/\\n/g, `\n${indent}`);
    }
    out.push(
      <span key={k++} data-t={key ? "key" : m[1] ? "str" : "lit"}>
        {shown}
      </span>,
    );
    if (m[2]) out.push(m[2]);
    last = i + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
};

/** A call, measured against the clock */
type Item = {
  c: NetworkCall;
  i: number;
  /** When it was first tried – the earliest attempt */
  first: number;
  start: number;
  end: number;
  dur: number;
  /** Queued and waiting ms, and the rest – streaming or exec */
  q: number;
  w: number;
  rest: number;
  running: boolean;
  failed: boolean;
  retried: boolean;
  tokens: number;
  /** For sorting by size: bytes, or about four bytes a token */
  size: number;
};
const measure = (c: NetworkCall, i: number, now: number): Item => {
  const start = fin(c.start) ?? 0;
  const running = c.status === "running" || c.status === "queued";
  const end = Math.max(start, fin(c.end) ?? (running ? Math.max(now, start) : start));
  const dur = end - start;
  const q = c.status === "queued" ? dur : clamp(pos(c.phases?.queued), 0, dur);
  const w = c.kind === "llm" ? (c.status === "running" && c.phases?.waiting === undefined ? dur - q : clamp(pos(c.phases?.waiting), 0, dur - q)) : 0;
  const retries = (c.retries ?? []).filter((r) => fin(r.start) !== undefined);
  const first = Math.min(start, ...retries.map((r) => r.start));
  const tokens = pos(c.tokensIn) + pos(c.tokensOut);
  return { c, i, first, start, end, dur, q, w, rest: Math.max(0, dur - q - w), running, failed: c.status === "failed", retried: retries.length > 0, tokens, size: c.kind === "llm" ? tokens * 4 : pos(c.bytes) };
};

/* ---------- Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) ---------- */

const SearchIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M17.5 17.5L22 22" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M20 11C20 6.02944 15.9706 2 11 2C6.02944 2 2 6.02944 2 11C2 15.9706 6.02944 20 11 20C15.9706 20 20 15.9706 20 11Z" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
  </svg>
);
const Cancel = ({ size = 14 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M19 5L5 19M5 5L19 19" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.8" />
  </svg>
);
const ArrowDown = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M12 4V20" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M17 15C17 15 13.3176 20 12 20C10.6824 20 7 15 7 15" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const SortArrow = () => (
  <svg width="10" height="10" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const CopyIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M9 15C9 12.1716 9 10.7574 9.87868 9.87868C10.7574 9 12.1716 9 15 9L16 9C18.8284 9 20.2426 9 21.1213 9.87868C22 10.7574 22 12.1716 22 15V16C22 18.8284 22 20.2426 21.1213 21.1213C20.2426 22 18.8284 22 16 22H15C12.1716 22 10.7574 22 9.87868 21.1213C9 20.2426 9 18.8284 9 16L9 15Z" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M16.9999 9C16.9975 6.04291 16.9528 4.51121 16.092 3.46243C15.9258 3.25989 15.7401 3.07418 15.5376 2.90796C14.4312 2 12.7875 2 9.5 2C6.21252 2 4.56878 2 3.46243 2.90796C3.25989 3.07417 3.07418 3.25989 2.90796 3.46243C2 4.56878 2 6.21252 2 9.5C2 12.7875 2 14.4312 2.90796 15.5376C3.07417 15.7401 3.25989 15.9258 3.46243 16.092C4.51121 16.9528 6.04291 16.9975 9 16.9999" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const Tick = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M5 14L8.5 17.5L19 6.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/* The footer's marks – calls, failed, tokens, time: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */
const CallsIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M19 9H6.65856C5.65277 9 5.14987 9 5.02472 8.69134C4.89957 8.38268 5.25517 8.01942 5.96637 7.29289L8.21091 5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M5 15H17.3414C18.3472 15 18.8501 15 18.9753 15.3087C19.1004 15.6173 18.7448 15.9806 18.0336 16.7071L15.7891 19" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const FailedIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="9.25" stroke="currentColor" strokeWidth="1.8" />
    <path d="M14.5 9.5L9.5 14.5M9.5 9.5L14.5 14.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
const TokensIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <ellipse cx="12" cy="6.5" rx="7.5" ry="3" stroke="currentColor" strokeWidth="1.8" />
    <path d="M4.5 6.5V12C4.5 13.66 7.86 15 12 15C16.14 15 19.5 13.66 19.5 12V6.5" stroke="currentColor" strokeWidth="1.8" />
    <path d="M4.5 12V17.5C4.5 19.16 7.86 20.5 12 20.5C16.14 20.5 19.5 19.16 19.5 17.5V12" stroke="currentColor" strokeWidth="1.8" />
  </svg>
);
const ClockIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="9.25" stroke="currentColor" strokeWidth="1.8" />
    <path d="M12 8V12L14.5 14.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/* ---------- The agent's pixel mark ---------- */

function Mark({ id, color, busy }: { id: string; color?: string; busy?: boolean }) {
  return (
    <span className="ui-tcn__mark" data-busy={busy ? "" : undefined} style={color ? ({ "--ui-tcn-c": color } as CSSProperties) : undefined} aria-hidden="true">
      {pattern(id).map((on, i) => (
        <i key={i} data-on={on ? "" : undefined} style={{ animationDelay: `${WAVE[i]}ms` }} />
      ))}
    </span>
  );
}

/* ---------- One row – memoized, so a live run re-renders only the rows whose clock runs ---------- */

type Who = { name: string; color?: string; busy: boolean };
type RowHandlers = {
  click: (id: string) => void;
  focus: (id: string) => void;
  key: (e: KeyboardEvent<HTMLDivElement>, id: string) => void;
  el: (id: string, el: HTMLDivElement | null) => void;
};
type RowProps = {
  it: Item;
  index: number;
  who: Who;
  open: boolean;
  focusable: boolean;
  /** The delay of its entrance – undefined for rows that only scroll into view */
  enter?: number;
  on: { current: RowHandlers | null };
};

const CallRow = memo(
  function CallRow({ it, index, who, open, focusable, enter, on }: RowProps) {
    const { c } = it;
    // Decided once: a row that streams in slides in, one that only scrolls into view just is there
    const [entrance] = useState(enter);
    const tries = (c.retries ?? []).filter((r) => fin(r.start) !== undefined);
    const state = c.status === "failed" ? "failed" : it.retried ? "retried" : c.status;
    const size = c.kind === "llm" ? (it.tokens > 0 ? `${compact(it.tokens)} tok` : undefined) : fin(c.bytes) !== undefined ? bytes(c.bytes) : undefined;
    const badge = c.status === "failed" ? String(c.code ?? "Error") : it.retried ? `×${tries.length + 1}` : undefined;
    return (
      <div
        ref={(el) => on.current?.el(c.id, el)}
        className="ui-tcn__row"
        role="row"
        aria-rowindex={index + 2}
        aria-selected={open}
        aria-label={`${nameOf(c)}${c.detail ? ` ${c.detail}` : ""}, ${c.kind === "llm" ? "LLM call" : "Tool call"} by ${who.name}, ${STATUS[c.status]}${c.code !== undefined ? ` ${c.code}` : ""}${it.retried ? `, retried ${tries.length}×` : ""}, ${took(it.dur)}`}
        tabIndex={focusable ? 0 : -1}
        data-kind={c.kind}
        data-state={state}
        data-open={open ? "" : undefined}
        data-enter={entrance !== undefined ? "" : undefined}
        style={{ top: index * ROW, animationDelay: entrance ? `${entrance}ms` : undefined }}
        onClick={() => on.current?.click(c.id)}
        onFocus={(e) => e.target === e.currentTarget && on.current?.focus(c.id)}
        onKeyDown={(e) => on.current?.key(e, c.id)}
      >
        <span className="ui-tcn__cell ui-tcn__state" role="gridcell" aria-hidden="true">
          <span className="ui-tcn__dot" data-state={state} />
        </span>
        <span className="ui-tcn__cell ui-tcn__name" role="gridcell">
          <span className="ui-tcn__icon">{c.icon ?? (c.kind === "llm" ? <Mark id={c.agent} color={who.color} busy={it.running} /> : <span className="ui-tcn__swatch" />)}</span>
          <span className="ui-tcn__label" title={`${nameOf(c)}${c.detail ? ` · ${c.detail}` : ""}`}>
            <span className="ui-tcn__title" dir="auto" data-live={c.status === "running" ? "" : undefined}>
              {nameOf(c)}
            </span>
            {c.detail && (
              <span className="ui-tcn__detail" dir="auto">
                {c.detail}
              </span>
            )}
          </span>
          {badge && (
            <span className="ui-tcn__badge" data-state={state}>
              {badge}
            </span>
          )}
        </span>
        <span className="ui-tcn__cell ui-tcn__agent" role="gridcell" data-col="agent" title={who.name}>
          <Mark id={c.agent} color={who.color} busy={who.busy} />
          <span dir="auto">{who.name}</span>
        </span>
        <span className="ui-tcn__cell ui-tcn__num" role="gridcell" data-col="size" data-none={size ? undefined : ""}>
          {size ?? "–"}
        </span>
        <span className="ui-tcn__cell ui-tcn__num" role="gridcell" data-col="time">
          <span className="ui-tcn__amount" data-live={it.running ? "" : undefined}>
            {took(it.dur)}
          </span>
        </span>
        <span className="ui-tcn__cell ui-tcn__track" role="gridcell" aria-hidden="true">
          {tries.map((r, k) => {
            const next = k + 1 < tries.length ? tries[k + 1].start : it.start;
            const end = r.start + pos(r.duration);
            return (
              <span key={k}>
                <span className="ui-tcn__try" style={{ "--s": r.start, "--w": pos(r.duration) } as CSSProperties} />
                {next > end && <span className="ui-tcn__gap" style={{ "--s": end, "--w": next - end } as CSSProperties} />}
              </span>
            );
          })}
          {it.q > 0 && <span className="ui-tcn__queue" style={{ "--s": it.start, "--w": it.q } as CSSProperties} />}
          {c.status !== "queued" && (
            <span
              className="ui-tcn__bar"
              data-kind={c.kind}
              data-status={c.status}
              style={{ "--s": it.start + it.q, "--w": it.w + it.rest, "--wp": `${it.w + it.rest > 0 ? (it.w / (it.w + it.rest)) * 100 : 0}%`, animationDelay: entrance ? `${entrance + 60}ms` : undefined } as CSSProperties}
            />
          )}
        </span>
      </div>
    );
  },
  (a, b) =>
    a.it.c === b.it.c &&
    a.it.dur === b.it.dur &&
    a.index === b.index &&
    a.open === b.open &&
    a.focusable === b.focusable &&
    a.who.name === b.who.name &&
    a.who.color === b.who.color &&
    a.who.busy === b.who.busy &&
    a.on === b.on,
);

/* ---------- A JSON block with a copy button ---------- */

const Code = memo(function Code({ text, bad, label }: { text: string; bad?: boolean; label: string }) {
  const [all, setAll] = useState(false);
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 1400);
    return () => window.clearTimeout(t);
  }, [copied]);
  const cut = !all && text.length > LIMIT;
  const shown = cut ? text.slice(0, LIMIT) : text;
  return (
    <div className="ui-tcn__code" data-bad={bad ? "" : undefined}>
      <pre tabIndex={0} aria-label={label}>
        <code>{text.length > 200_000 ? shown : highlight(shown)}</code>
        {cut && "\n…"}
      </pre>
      <button
        type="button"
        className="ui-tcn__copy"
        aria-label={copied ? "Copied" : `Copy ${label.toLowerCase()}`}
        onClick={() => {
          navigator.clipboard?.writeText(text).then(
            () => setCopied(true),
            () => undefined,
          );
        }}
      >
        {copied ? <Tick /> : <CopyIcon />}
      </button>
      {cut && (
        <button type="button" className="ui-tcn__more" onClick={() => setAll(true)}>
          Show all {bytes(text.length)}
        </button>
      )}
    </div>
  );
});

/* ---------- The component ---------- */

export function ToolCallsNetwork({
  calls,
  agents = [],
  now: nowProp,
  startedAt,
  live: liveProp,
  openId,
  defaultOpenId = null,
  onOpenChange,
  rows: rowsProp = 12,
  title = "Tool calls",
  className,
}: ToolCallsNetworkProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const rootRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const stripRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const rowEls = useRef(new Map<string, HTMLDivElement>());
  const visible = Math.max(3, Math.round(fin(rowsProp) ?? 12));

  /* ---------- The clock ---------- */

  const anyRunning = calls.some((c) => c.status === "running" || c.status === "queued");
  const live = liveProp ?? anyRunning;
  const [tick, setTick] = useState(() => Date.now());
  useEffect(() => {
    if (nowProp !== undefined || startedAt === undefined || !live) return;
    const t = window.setInterval(() => setTick(Date.now()), 100);
    return () => window.clearInterval(t);
  }, [live, nowProp, startedAt]);
  const lastEnd = Math.max(0, ...calls.map((c) => fin(c.end) ?? fin(c.start) ?? 0));
  const now = Math.max(0, fin(nowProp) ?? (startedAt !== undefined && live ? tick - startedAt : lastEnd));

  /* ---------- Agents: a name, a color and whether one of their calls runs ---------- */

  const items = calls.map((c, i) => measure(c, i, now));
  const busy = new Set(items.filter((it) => it.running).map((it) => it.c.agent));
  const whoCache = useRef(new Map<string, Who>());
  const whoOf = (id: string): Who => {
    const k = agents.findIndex((a) => a.id === id);
    const a = agents[k];
    const next: Who = { name: a?.name?.trim() || id || "Agent", color: a?.color ?? (k > 0 ? PALETTE[(k - 1) % PALETTE.length] : undefined), busy: busy.has(id) };
    const was = whoCache.current.get(id);
    if (was && was.name === next.name && was.color === next.color && was.busy === next.busy) return was;
    whoCache.current.set(id, next);
    return next;
  };

  /* ---------- The axis: a range that snaps to round numbers and glides when it grows ---------- */

  const latest = Math.max(live ? now : 0, ...items.map((it) => it.end));
  const want = Math.max(10 * SEC, latest * 1.08);
  const range = RANGES.find((r) => r >= want) ?? Math.ceil(want / 86_400_000) * 86_400_000;
  const [stripW, setStripW] = useState(0);
  const fit = Math.min(8, Math.max(2, Math.round((stripW || 600) / 110)));
  const step = STEPS.find((s) => range / s <= fit) ?? range / fit;
  const ticks: number[] = [];
  for (let v = step; v < range - step * 0.35 && ticks.length < 12; v += step) ticks.push(v);

  /* ---------- Filters, the time window, search and sort ---------- */

  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [brush, setBrush] = useState<[number, number] | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "start", dir: 1 });
  const q = query.trim().toLowerCase();
  const inQuery = (it: Item) => !q || [nameOf(it.c), it.c.detail, whoOf(it.c.agent).name, it.c.code !== undefined ? String(it.c.code) : ""].some((t) => t?.toLowerCase().includes(q));
  const inBrush = (it: Item) => !brush || (it.first <= brush[1] && it.end >= brush[0]);
  const inFilter = (it: Item, f: Filter) => f === "all" || (f === "llm" ? it.c.kind === "llm" : f === "tool" ? it.c.kind === "tool" : f === "errors" ? it.failed : it.retried);
  const counts = Object.fromEntries(FILTERS.map((f) => [f.id, items.filter((it) => inFilter(it, f.id)).length])) as Record<Filter, number>;
  const shown = items.filter((it) => inFilter(it, filter) && inQuery(it) && inBrush(it));
  const sortVal = (it: Item) => (sort.key === "time" ? it.dur : sort.key === "size" ? it.size : it.first);
  const ordered =
    sort.key === "name"
      ? [...shown].sort((a, b) => sort.dir * nameOf(a.c).localeCompare(nameOf(b.c)) || a.i - b.i)
      : [...shown].sort((a, b) => sort.dir * (sortVal(a) - sortVal(b)) || sort.dir * (a.first - b.first) || a.i - b.i);
  const newestLast = sort.key === "start" && sort.dir === 1;
  const changeSort = (key: SortKey) =>
    setSort((s) => (s.key === key ? (key === "start" && s.dir === -1 ? { key, dir: 1 } : { key, dir: s.dir === 1 ? -1 : 1 }) : { key, dir: key === "time" || key === "size" ? -1 : 1 }));

  /* ---------- The window the rows' waterfall shows – the whole run, or the brushed stretch; it glides ---------- */

  const followView = useRef(true);
  // While the run is live the rows' waterfall follows its leading edge – the last ~36s, "now" a little in from the
  // right – so short calls are wide enough to read; a finished run shows whole, a brushed window wins over both
  // Scrolled up to older calls, or sorted another way, the rows show the whole run again
  const following = live && !brush && range > FOLLOW && followView.current;
  const span = brush ? Math.max(1, brush[1] - brush[0]) : following ? FOLLOW : range;
  const from = brush ? brush[0] : following ? Math.max(0, now + FOLLOW * 0.08 - FOLLOW) : 0;
  const shownAxis = useRef<[number, number, number]>([range, from, span]);
  const target = useRef<[number, number, number]>([range, from, span]);
  target.current = [range, from, span];
  const axisRaf = useRef(0);
  const lastFrame = useRef(0);
  const firstAxis = useRef(true);
  const dragging = useRef(false);
  useLayoutEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const set = (v: [number, number, number]) => {
      shownAxis.current = v;
      el.style.setProperty("--ui-tcn-range", String(v[0]));
      el.style.setProperty("--ui-tcn-from", String(v[1]));
      el.style.setProperty("--ui-tcn-span", String(v[2]));
    };
    // While the brush is dragged the rows follow it at once – a glide would lag behind the pointer
    if (firstAxis.current || reduced() || dragging.current || document.hidden) {
      firstAxis.current = false;
      cancelAnimationFrame(axisRaf.current);
      axisRaf.current = 0;
      set(target.current);
      return;
    }
    // No frames at all (a throttled or hidden page): land on the target instead of hanging halfway
    const t = window.setTimeout(() => {
      if (!axisRaf.current || performance.now() - lastFrame.current < 500) return;
      cancelAnimationFrame(axisRaf.current);
      axisRaf.current = 0;
      set(target.current);
    }, 600);
    const stop = () => window.clearTimeout(t);
    // A glide already chases the target – unless its frames stopped coming (a background tab), then jump
    if (axisRaf.current && performance.now() - lastFrame.current < 400) return stop;
    cancelAnimationFrame(axisRaf.current);
    // One glide that chases a moving target: the live edge slides on smoothly between clock ticks, and a new
    // range, a brush or the end of the run eases over in the same motion
    let last = performance.now();
    lastFrame.current = last;
    const frame = (ts: number) => {
      lastFrame.current = performance.now();
      const k = 1 - Math.exp(-Math.max(0, ts - last) / 110);
      last = ts;
      const a = shownAxis.current;
      const to = target.current;
      const next = a.map((v, n) => v + (to[n] - v) * k) as [number, number, number];
      const done = next.every((v, n) => Math.abs(v - to[n]) < Math.max(1, to[n] / 4000));
      set(done ? to : next);
      axisRaf.current = done ? 0 : requestAnimationFrame(frame);
    };
    axisRaf.current = requestAnimationFrame(frame);
    return stop;
  }, [range, from, span]);
  useEffect(() => () => cancelAnimationFrame(axisRaf.current), []);

  /* ---------- The overview strip: every call a thin line on the run's timeline, packed into lanes ---------- */

  // A call keeps its lane for good – a running one holds it until it ends, so nothing jumps when calls finish
  const lanesRef = useRef(new Map<string, number>());
  const laneEnds: number[] = [];
  const gapMs = range / 160;
  const placed = [...items].sort((a, b) => a.first - b.first || a.i - b.i);
  const laneOf = new Map<string, number>();
  for (const it of placed) {
    let lane = lanesRef.current.get(it.c.id);
    if (lane === undefined || (laneEnds[lane] ?? -Infinity) > it.first) {
      lane = laneEnds.findIndex((e) => e <= it.first);
      if (lane < 0) lane = laneEnds.length;
      lanesRef.current.set(it.c.id, lane);
    }
    laneEnds[lane] = it.running ? Infinity : Math.max(laneEnds[lane] ?? 0, it.end + gapMs);
    laneOf.set(it.c.id, lane);
  }
  if (lanesRef.current.size > items.length * 2 + 64) for (const id of [...lanesRef.current.keys()]) if (!laneOf.has(id)) lanesRef.current.delete(id);
  const lanes = Math.max(4, laneEnds.length);

  useLayoutEffect(() => {
    const el = stripRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setStripW(el.offsetWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Drag across the strip for a window; drag its edges to resize it, its middle to move it; a click clears it
  const drag = useRef<{ mode: "new" | "a" | "b" | "move"; x0: number; t0: number; was: [number, number] | null } | null>(null);
  const msAt = (clientX: number) => {
    const r = stripRef.current!.getBoundingClientRect();
    return clamp((clientX - r.left) / Math.max(1, r.width), 0, 1) * shownAxis.current[0];
  };
  const pxPerMs = () => (stripRef.current?.getBoundingClientRect().width ?? 1) / Math.max(1, shownAxis.current[0]);
  const minWin = range / 60;
  const onStripDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || (e.target as HTMLElement).closest("button")) return;
    const t = msAt(e.clientX);
    const near = 8 / pxPerMs();
    let mode: "new" | "a" | "b" | "move" = "new";
    if (brush && Math.abs(t - brush[0]) <= near) mode = "a";
    else if (brush && Math.abs(t - brush[1]) <= near) mode = "b";
    else if (brush && t > brush[0] && t < brush[1]) mode = "move";
    drag.current = { mode, x0: e.clientX, t0: t, was: brush };
    dragging.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onStripMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const t = msAt(e.clientX);
    const max = shownAxis.current[0];
    if (d.mode === "new") {
      if (Math.abs(e.clientX - d.x0) < 4) return;
      setBrush([Math.min(d.t0, t), Math.max(d.t0, t)]);
    } else if (d.mode === "move" && d.was) {
      const w = d.was[1] - d.was[0];
      const a = clamp(d.was[0] + (t - d.t0), 0, max - w);
      setBrush([a, a + w]);
    } else if (d.was) {
      const [a, b] = d.mode === "a" ? [t, d.was[1]] : [d.was[0], t];
      setBrush([Math.min(a, b), Math.max(a, b)]);
    }
  };
  const onStripUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    drag.current = null;
    dragging.current = false;
    if (!d) return;
    if (d.mode === "new" && Math.abs(e.clientX - d.x0) < 4) return setBrush(null);
    setBrush((b) => (b && b[1] - b[0] < minWin ? [b[0], Math.min(shownAxis.current[0], b[0] + minWin)] : b));
  };
  const onStripKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const stepMs = range / 50;
    if (e.key === "Escape" || e.key === "Backspace" || e.key === "Delete") {
      if (!brush) return;
      e.preventDefault();
      return setBrush(null);
    }
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const dir = e.key === "ArrowLeft" ? -1 : 1;
    const b = brush ?? [0, range / 5];
    if (!brush) return setBrush(b);
    if (e.shiftKey) return setBrush([b[0], clamp(b[1] + dir * stepMs, b[0] + minWin, range)]);
    const w = b[1] - b[0];
    const a = clamp(b[0] + dir * stepMs, 0, range - w);
    setBrush([a, a + w]);
  };

  /* ---------- The details, controlled or not ---------- */

  const [innerOpen, setInnerOpen] = useState<string | null>(defaultOpenId);
  const wantOpen = openId === undefined ? innerOpen : openId;
  const openItem = wantOpen ? items.find((it) => it.c.id === wantOpen) : undefined;
  const setOpen = (id: string | null) => {
    setInnerOpen(id);
    onOpenChange?.(id, id ? calls.find((c) => c.id === id) : undefined);
  };
  const [tab, setTab] = useState<Tab>("request");
  // The details close with a short slide – the last call stays drawn while they go
  const [closing, setClosing] = useState<Item | null>(null);
  const lastOpen = useRef<Item | undefined>(undefined);
  useLayoutEffect(() => {
    const was = lastOpen.current;
    lastOpen.current = openItem;
    if (was && !openItem && !reduced()) {
      setClosing(was);
      const t = window.setTimeout(() => setClosing(null), 180);
      return () => window.clearTimeout(t);
    }
    if (openItem) setClosing(null);
  }, [openItem?.c.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const panelItem = openItem ?? closing ?? undefined;
  const [wide, setWide] = useState(true);
  useLayoutEffect(() => {
    const el = rootRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWide(el.offsetWidth > 480));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  /* ---------- Scrolling: only the rows in view are drawn; the list follows the newest call ---------- */

  const [scrollTop, setScrollTop] = useState(0);
  const follow = useRef(true);
  const autoUntil = useRef(0);
  const [unseen, setUnseen] = useState<string[]>([]);
  const atBottom = (el: HTMLElement) => el.scrollHeight - el.scrollTop - el.clientHeight < ROW / 2;
  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    setScrollTop(el.scrollTop);
    const bottom = atBottom(el);
    if (performance.now() < autoUntil.current && !bottom) return;
    follow.current = bottom;
    if (bottom) setUnseen((u) => (u.length ? [] : u));
  };
  const toBottom = (smooth: boolean) => {
    const el = scrollRef.current;
    if (!el) return;
    autoUntil.current = performance.now() + 700;
    follow.current = true;
    el.scrollTo({ top: el.scrollHeight, behavior: smooth && !reduced() ? "smooth" : "auto" });
    setUnseen([]);
  };

  // Calls that arrived since the last picture – they slide in; the first picture comes in row by row
  const seen = useRef<Set<string> | null>(null);
  const arrived = useRef(new Map<string, number>());
  const mountedAt = useRef(0);
  const ids = calls.map((c) => c.id);
  const idKey = ids.join("\u0001");
  useLayoutEffect(() => {
    if (!seen.current) {
      seen.current = new Set(ids);
      mountedAt.current = performance.now();
      if (newestLast) toBottom(false);
      return;
    }
    const added = ids.filter((id) => !seen.current!.has(id));
    seen.current = new Set(ids);
    if (!added.length) return;
    const t = performance.now();
    for (const id of added) arrived.current.set(id, t);
    for (const [id, at] of arrived.current) if (t - at > 2000) arrived.current.delete(id);
    const inList = added.filter((id) => ordered.some((it) => it.c.id === id));
    if (!inList.length || !newestLast) return;
    const el = scrollRef.current;
    if (!el) return;
    // While the details are open the list holds still – the new calls wait behind the pill
    if (follow.current && !lastOpen.current) toBottom(true);
    else setUnseen((u) => [...u, ...inList.filter((id) => !u.includes(id))]);
  }, [idKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // A new filter, window, search or sort starts at the top – or at the newest call when that is at the bottom
  const viewKey = `${filter}|${q}|${brush ? "b" : ""}|${sort.key}${sort.dir}`;
  const lastView = useRef(viewKey);
  useLayoutEffect(() => {
    if (lastView.current === viewKey) return;
    lastView.current = viewKey;
    setUnseen([]);
    const el = scrollRef.current;
    if (!el) return;
    if (newestLast) toBottom(false);
    else {
      follow.current = false;
      el.scrollTop = 0;
    }
  });

  // A list that mounts hidden (a tab, a lazy preview) gets its size later – it starts at the newest call then
  const followNewest = useRef(newestLast);
  followNewest.current = newestLast;
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    let h = el.clientHeight;
    const ro = new ResizeObserver(() => {
      if (el.clientHeight !== h && follow.current && followNewest.current) el.scrollTop = el.scrollHeight;
      h = el.clientHeight;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  followView.current = follow.current && newestLast;

  const total = ordered.length;
  const firstRow = Math.max(0, Math.floor(scrollTop / ROW) - 6);
  const lastRow = Math.min(total, Math.ceil((scrollTop + visible * ROW) / ROW) + 6);

  /* ---------- Keyboard: one row in the tab order ---------- */

  const [active, setActive] = useState<string | null>(null);
  // Until a row is picked, the tab stop is the first row in view – Tab never yanks the list away from the newest call
  const picked = ordered.findIndex((it) => it.c.id === active);
  const activeIdx = picked >= 0 ? picked : clamp(Math.ceil(scrollTop / ROW), 0, Math.max(0, ordered.length - 1));
  const activeId = ordered[activeIdx]?.c.id;
  const pendingFocus = useRef<string | null>(null);
  const reveal = (i: number) => {
    const el = scrollRef.current;
    if (!el) return;
    const top = i * ROW;
    if (top < el.scrollTop) el.scrollTop = top;
    else if (top + ROW > el.scrollTop + el.clientHeight) el.scrollTop = top + ROW - el.clientHeight;
    setScrollTop(el.scrollTop);
  };
  const focusAt = (i: number) => {
    const it = ordered[clamp(i, 0, ordered.length - 1)];
    if (!it) return;
    setActive(it.c.id);
    reveal(ordered.indexOf(it));
    pendingFocus.current = it.c.id;
    if (openItem) setOpen(it.c.id);
  };
  useLayoutEffect(() => {
    const id = pendingFocus.current;
    if (!id) return;
    const el = rowEls.current.get(id);
    if (el) {
      pendingFocus.current = null;
      el.focus({ preventScroll: true });
    }
  });
  const toggleOpen = (id: string) => {
    setActive(id);
    setOpen(wantOpen === id ? null : id);
  };
  const closeTo = (id: string) => {
    setOpen(null);
    const i = ordered.findIndex((it) => it.c.id === id);
    if (i < 0) return;
    setActive(id);
    reveal(i);
    pendingFocus.current = id;
  };
  // On a narrow screen the details cover the list – the focus moves into them
  const focusPanel = useRef(false);
  useEffect(() => {
    if (!focusPanel.current || !openItem) return;
    focusPanel.current = false;
    panelRef.current?.querySelector<HTMLElement>("[role='tab'][aria-selected='true']")?.focus();
  });

  const on = useRef<RowHandlers | null>(null);
  on.current = {
    click: (id) => toggleOpen(id),
    focus: (id) => setActive(id),
    key: (e, id) => {
      if (e.target !== e.currentTarget) return;
      const i = ordered.findIndex((it) => it.c.id === id);
      const page = visible - 1;
      const keys: Record<string, () => void> = {
        ArrowDown: () => focusAt(i + 1),
        ArrowUp: () => focusAt(i - 1),
        PageDown: () => focusAt(i + page),
        PageUp: () => focusAt(i - page),
        Home: () => focusAt(0),
        End: () => focusAt(ordered.length - 1),
        Enter: () => {
          if (!wide && wantOpen !== id) focusPanel.current = true;
          toggleOpen(id);
        },
        " ": () => toggleOpen(id),
        Escape: () => wantOpen && setOpen(null),
      };
      if (!keys[e.key]) return;
      e.preventDefault();
      keys[e.key]();
    },
    el: (id, el) => {
      if (el) rowEls.current.set(id, el);
      else rowEls.current.delete(id);
    },
  };

  /* ---------- What is drawn ---------- */

  const windowItems = ordered.slice(firstRow, lastRow);
  // The row that holds the tab stop stays drawn even when it scrolled away, so the list keeps its tab stop
  if (activeId && activeIdx < firstRow) windowItems.unshift(ordered[activeIdx]);
  if (activeId && activeIdx >= lastRow) windowItems.push(ordered[activeIdx]);
  const sinceMount = performance.now() - mountedAt.current;
  const enterOf = (it: Item, pos: number): number | undefined => {
    if (!seen.current || sinceMount < 50) return Math.min(360, pos * 22);
    const at = arrived.current.get(it.c.id);
    return at !== undefined && performance.now() - at < 900 ? 0 : undefined;
  };

  const failed = items.filter((it) => it.failed).length;
  const tokens = items.reduce((s, it) => s + it.tokens, 0);
  const shownTokens = shown.reduce((s, it) => s + it.tokens, 0);
  const narrowed = shown.length !== items.length;
  const runFor = live ? now : Math.max(0, ...items.map((it) => it.end)) - Math.min(0, ...items.map((it) => it.first));
  const failedShown = narrowed ? shown.filter((it) => it.failed).length : failed;
  // The unit word steps aside on phones – the mark says it, and screen readers still hear it
  const summary: { id: string; icon: ReactNode; text: string; unit?: string; bad?: boolean; live?: boolean }[] = [
    { id: "calls", icon: <CallsIcon />, text: narrowed ? `${shown.length.toLocaleString("en-US")}/${items.length.toLocaleString("en-US")}` : items.length.toLocaleString("en-US"), unit: items.length === 1 ? "call" : "calls" },
    { id: "failed", icon: <FailedIcon />, text: `${failedShown.toLocaleString("en-US")} failed`, bad: failedShown > 0 },
    { id: "tokens", icon: <TokensIcon />, text: compact(narrowed ? shownTokens : tokens), unit: "tokens" },
    { id: "time", icon: <ClockIcon />, text: took(runFor), live },
  ];

  /* ---------- The details panel ---------- */

  const panel = (it: Item) => {
    const c = it.c;
    const who = whoOf(c.agent);
    const tries = (c.retries ?? []).filter((r) => fin(r.start) !== undefined);
    const req = pretty(c.request);
    const res = pretty(c.response);
    const main = c.kind === "llm" ? "Streaming" : "Tool exec";
    const phases = [
      { id: "queued", label: "Queued", ms: it.q, at: it.start },
      ...(c.kind === "llm" ? [{ id: "waiting", label: "Waiting (TTFT)", ms: it.w, at: it.start + it.q }] : []),
      { id: c.kind === "llm" ? "streaming" : "exec", label: main, ms: it.rest, at: it.start + it.q + it.w },
    ];
    const dur = Math.max(1, it.dur);
    const speed = c.kind === "llm" && it.rest > 300 && pos(c.tokensOut) > 0 ? Math.round(pos(c.tokensOut) / (it.rest / SEC)) : undefined;
    const meta = [c.kind === "llm" ? "LLM call" : "Tool call", who.name, c.code !== undefined ? String(c.code) : undefined, took(it.dur)].filter(Boolean).join(" · ");
    const onTabKey = (e: KeyboardEvent<HTMLButtonElement>) => {
      const i = TABS.findIndex((t) => t.id === tab);
      const next = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : null;
      if (next === null) return;
      e.preventDefault();
      const t = TABS[(next + TABS.length) % TABS.length].id;
      setTab(t);
      panelRef.current?.querySelector<HTMLElement>(`#${uid}-tab-${t}`)?.focus();
    };
    return (
      <div
        ref={panelRef}
        className="ui-tcn__panel"
        role="region"
        aria-label={`${nameOf(c)} details`}
        data-closing={openItem ? undefined : ""}
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.stopPropagation();
          closeTo(c.id);
        }}
      >
        <div className="ui-tcn__panel-head">
          <span className="ui-tcn__icon ui-tcn__icon--lg">{c.icon ?? (c.kind === "llm" ? <Mark id={c.agent} color={who.color} busy={it.running} /> : <span className="ui-tcn__swatch" data-kind={c.kind} />)}</span>
          <span className="ui-tcn__panel-who">
            <span className="ui-tcn__panel-name" dir="auto" title={nameOf(c)}>
              {nameOf(c)}
              {c.detail && <span> {c.detail}</span>}
            </span>
            <span className="ui-tcn__panel-meta">{meta}</span>
          </span>
          <span className="ui-tcn__pill" data-status={c.status}>
            {STATUS[c.status]}
          </span>
          <button type="button" className="ui-tcn__close" aria-label="Close details" onClick={() => closeTo(c.id)}>
            <Cancel />
          </button>
        </div>
        <div className="ui-tcn__tabs" role="tablist" aria-label="Call details">
          {TABS.map((t) => (
            <button
              key={t.id}
              id={`${uid}-tab-${t.id}`}
              type="button"
              role="tab"
              className="ui-tcn__seg"
              aria-selected={tab === t.id}
              aria-controls={`${uid}-tabpanel`}
              tabIndex={tab === t.id ? 0 : -1}
              onClick={() => setTab(t.id)}
              onKeyDown={onTabKey}
            >
              {t.label}
              {t.id === "retries" && tries.length > 0 && <span className="ui-tcn__count">{tries.length}</span>}
            </button>
          ))}
        </div>
        <div className="ui-tcn__panel-body" id={`${uid}-tabpanel`} role="tabpanel" aria-labelledby={`${uid}-tab-${tab}`} key={`${c.id}-${tab}`}>
          {tab === "request" &&
            (req ? (
              <Code text={req} label="Request" />
            ) : (
              <p className="ui-tcn__empty-note">{c.status === "queued" ? "Not sent yet – the call is queued." : "No request body."}</p>
            ))}
          {tab === "response" &&
            (c.status === "failed" ? (
              <>
                {c.error && (
                  <p className="ui-tcn__error" dir="auto">
                    {c.error}
                  </p>
                )}
                {res ? <Code text={res} label="Response" bad /> : !c.error && <p className="ui-tcn__empty-note">The call failed without a response.</p>}
              </>
            ) : res ? (
              <Code text={res} label="Response" />
            ) : (
              <p className="ui-tcn__empty-note">{it.running ? "Waiting for the response…" : "No response body."}</p>
            ))}
          {tab === "timing" && (
            <div className="ui-tcn__timing">
              <span className="ui-tcn__timing-start">Started at +{took(it.start)} into the run</span>
              {phases.map((p) => (
                <div key={p.id} className="ui-tcn__phase" data-phase={p.id} data-kind={c.kind} data-status={c.status}>
                  <span className="ui-tcn__phase-label">{p.label}</span>
                  <span className="ui-tcn__phase-track">
                    <span className="ui-tcn__phase-bar" style={{ "--a": (p.at - it.start) / dur, "--b": p.ms / dur } as CSSProperties} />
                  </span>
                  <span className="ui-tcn__phase-ms">
                    <span className="ui-tcn__amount" data-live={it.running && p.ms === phases[phases.length - 1].ms && p.id === phases[phases.length - 1].id ? "" : undefined}>
                      {took(p.ms)}
                    </span>
                  </span>
                </div>
              ))}
              <div className="ui-tcn__phase ui-tcn__phase--total">
                <span className="ui-tcn__phase-label">Total</span>
                <span className="ui-tcn__phase-note">
                  {c.kind === "llm" && it.tokens > 0 ? `${compact(c.tokensIn)} in · ${compact(c.tokensOut)} out${speed ? ` · ${compact(speed)} tok/s` : ""}` : c.kind === "tool" && fin(c.bytes) !== undefined ? bytes(c.bytes) : ""}
                </span>
                <span className="ui-tcn__phase-ms">{took(it.dur)}</span>
              </div>
            </div>
          )}
          {tab === "retries" &&
            (tries.length ? (
              <ol className="ui-tcn__tries">
                {[...tries.map((r) => ({ start: r.start, duration: pos(r.duration), code: r.code, error: r.error, last: false })), { start: it.start, duration: it.dur, code: c.code, error: c.status === "failed" ? c.error : undefined, last: true }].map((r, k, all) => {
                  const next = all[k + 1];
                  const wait = next ? next.start - (r.start + r.duration) : 0;
                  const bad = !r.last || c.status === "failed";
                  return (
                    <li key={k}>
                      <span className="ui-tcn__try-n">{k + 1}</span>
                      <span className="ui-tcn__try-main">
                        <span className="ui-tcn__try-line">
                          <span className="ui-tcn__badge" data-state={bad ? (r.last ? "failed" : "retried") : "ok"}>
                            {r.code ?? (bad ? "Error" : r.last && it.running ? "…" : "OK")}
                          </span>
                          <span className="ui-tcn__try-what" dir="auto">
                            {r.error ?? (r.last ? (it.running ? "In flight" : c.status === "failed" ? "Failed" : "Went through") : "Failed")}
                          </span>
                        </span>
                        <span className="ui-tcn__try-when">
                          +{took(r.start)} · took {took(r.duration)}
                          {wait > 0 ? ` · waited ${took(wait)}` : ""}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ol>
            ) : (
              <p className="ui-tcn__empty-note">No retries – it went through on the first try.</p>
            ))}
        </div>
      </div>
    );
  };

  /* ---------- The picture ---------- */

  const stripTicks = ticks.map((v) => (
    <span key={v} className="ui-tcn__tick" style={{ "--v": v } as CSSProperties}>
      <span>{tickLabel(v)}</span>
    </span>
  ));
  const head = (key: SortKey | null, label: string, col?: string) => {
    if (!key)
      return (
        <span className="ui-tcn__th" role="columnheader" data-col={col}>
          {label}
        </span>
      );
    const on = sort.key === key;
    return (
      <span className="ui-tcn__th" role="columnheader" data-col={col} aria-sort={on ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
        <button type="button" className="ui-tcn__sort" data-on={on ? "" : undefined} data-dir={sort.dir === 1 ? "up" : "down"} onClick={() => changeSort(key)}>
          {label}
          <SortArrow />
        </button>
      </span>
    );
  };

  return (
    <div ref={rootRef} className={["ui-tcn", className].filter(Boolean).join(" ")} data-live={live ? "" : undefined} data-panel={openItem ? "" : undefined} style={{ "--ui-tcn-at": now, "--ui-tcn-rows": visible } as CSSProperties}>
      <style href="ui-tool-calls-network" precedence="default">
        {css}
      </style>

      {/* ----- Filters and search ----- */}
      <div className="ui-tcn__toolbar">
        <div
          className="ui-tcn__filters"
          role="radiogroup"
          aria-label="Show"
          onKeyDown={(e) => {
            const i = FILTERS.findIndex((f) => f.id === filter);
            const next = e.key === "ArrowRight" || e.key === "ArrowDown" ? i + 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? i - 1 : null;
            if (next === null) return;
            e.preventDefault();
            const f = FILTERS[(next + FILTERS.length) % FILTERS.length].id;
            setFilter(f);
            (e.currentTarget.querySelector(`[data-id="${f}"]`) as HTMLElement | null)?.focus();
          }}
        >
          {FILTERS.map((f) => (
            <button key={f.id} type="button" role="radio" data-id={f.id} className="ui-tcn__seg" aria-checked={filter === f.id} tabIndex={filter === f.id ? 0 : -1} onClick={() => setFilter(f.id)}>
              {f.label}
              <span className="ui-tcn__count">{counts[f.id].toLocaleString("en-US")}</span>
            </button>
          ))}
        </div>
        <label className="ui-tcn__search">
          <SearchIcon />
          <input type="search" placeholder="Filter calls" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Filter calls by name or agent" onKeyDown={(e) => e.key === "Escape" && query && (e.preventDefault(), setQuery(""))} />
          {query && (
            <button type="button" className="ui-tcn__clear" aria-label="Clear filter" onClick={() => setQuery("")}>
              <Cancel size={12} />
            </button>
          )}
        </label>
      </div>

      {/* ----- The run over time – drag for a window ----- */}
      <div className="ui-tcn__overview">
        <div
          ref={stripRef}
          className="ui-tcn__strip"
          role="group"
          tabIndex={0}
          aria-label={brush ? `Time range ${tickLabel(brush[0])} to ${tickLabel(brush[1])} – arrows move it, Shift arrows resize it, Escape clears it` : "Timeline – drag to pick a time range, or press an arrow key"}
          data-brush={brush ? "" : undefined}
          onPointerDown={onStripDown}
          onPointerMove={onStripMove}
          onPointerUp={onStripUp}
          onPointerCancel={onStripUp}
          onKeyDown={onStripKey}
        >
          <div className="ui-tcn__bins" aria-hidden="true">
            {stripTicks}
            {placed.map((it) => (
              <span
                key={it.c.id}
                className="ui-tcn__line"
                data-kind={it.c.kind}
                data-status={it.failed ? "failed" : it.running ? "running" : undefined}
                style={{ "--s": it.first, "--w": it.end - it.first, "--l": laneOf.get(it.c.id) ?? 0, "--n": lanes } as CSSProperties}
              />
            ))}
            {following && <span className="ui-tcn__window" />}
            {live && <span className="ui-tcn__now" />}
          </div>
          {brush && (
            <>
              <span className="ui-tcn__shade" data-side="a" style={{ "--a": brush[0], "--b": brush[1] } as CSSProperties} aria-hidden="true" />
              <span className="ui-tcn__shade" data-side="b" style={{ "--a": brush[0], "--b": brush[1] } as CSSProperties} aria-hidden="true" />
              <span className="ui-tcn__brush" style={{ "--a": brush[0], "--b": brush[1] } as CSSProperties} aria-hidden="true">
                <span className="ui-tcn__grip" data-side="a" />
                <span className="ui-tcn__grip" data-side="b" />
              </span>
            </>
          )}
        </div>
        {brush && (
          <button type="button" className="ui-tcn__chip" onClick={() => setBrush(null)} aria-label={`Clear time range ${tickLabel(brush[0])} to ${tickLabel(brush[1])}`}>
            <span>
              {tickLabel(brush[0])} – {tickLabel(brush[1])}
            </span>
            <span className="ui-tcn__chip-x">
              Clear
              <Cancel size={11} />
            </span>
          </button>
        )}
      </div>

      {/* ----- The calls ----- */}
      <div className="ui-tcn__body">
        <div className="ui-tcn__grid" role="treegrid" aria-label={title} aria-rowcount={total + 1} aria-colcount={6}>
          <div className="ui-tcn__head" role="row" aria-rowindex={1}>
            <span className="ui-tcn__th" role="columnheader" aria-label="Status" />
            {head("name", "Name")}
            {head(null, "Agent", "agent")}
            {head("size", "Size", "size")}
            {head("time", "Time", "time")}
            <span className="ui-tcn__th ui-tcn__th--wf" role="columnheader" aria-sort={sort.key === "start" ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
              <button type="button" className="ui-tcn__sort" data-on={sort.key === "start" ? "" : undefined} data-dir={sort.dir === 1 ? "up" : "down"} onClick={() => changeSort("start")} aria-describedby={`${uid}-legend`}>
                Waterfall
                <SortArrow />
              </button>
            </span>
          </div>
          <div ref={scrollRef} className="ui-tcn__scroll" role="rowgroup" onScroll={onScroll}>
          <div className="ui-tcn__rows" style={{ height: total * ROW }}>
            {windowItems.map((it) => {
              const index = ordered.indexOf(it);
              return (
                <CallRow
                  key={it.c.id}
                  it={it}
                  index={index}
                  who={whoOf(it.c.agent)}
                  open={wantOpen === it.c.id}
                  focusable={activeId === it.c.id}
                  enter={enterOf(it, index - firstRow)}
                  on={on}
                />
              );
            })}
          </div>
          {total === 0 && (
            <div className="ui-tcn__empty">
              {items.length === 0 ? (
                <>
                  <b>No calls yet</b>
                  <span>Calls show up here as the agents make them.</span>
                </>
              ) : (
                <>
                  <b>No calls match</b>
                  <button
                    type="button"
                    className="ui-tcn__button"
                    onClick={() => {
                      setFilter("all");
                      setQuery("");
                      setBrush(null);
                    }}
                  >
                    Clear filters
                  </button>
                </>
              )}
            </div>
          )}
          </div>
        </div>
        {/* The phases, explained where they are drawn – on hover or focus of the Waterfall head, not as a permanent row */}
        <span className="ui-tcn__legend" id={`${uid}-legend`} role="tooltip">
          <span data-phase="queued">Queued</span>
          <span data-phase="waiting">Waiting / TTFT</span>
          <span data-phase="streaming">Streaming</span>
          <span data-phase="exec">Tool exec</span>
          <span data-phase="error">Failed</span>
        </span>
        {unseen.length > 0 && !openItem && (
          <button type="button" className="ui-tcn__new" onClick={() => toBottom(true)}>
            <ArrowDown />
            {unseen.length.toLocaleString("en-US")} new
          </button>
        )}
        {panelItem && panel(panelItem)}
      </div>

      {/* ----- The run in one line ----- */}
      <div className="ui-tcn__foot">
        <span className="ui-tcn__summary" aria-live="polite">
          {summary.map((s) => (
            <span key={s.id} className="ui-tcn__stat" data-bad={s.bad ? "" : undefined}>
              {s.icon}
              <span className={s.live ? "ui-tcn__amount" : undefined} data-live={s.live ? "" : undefined}>
                {s.text}
                {s.unit && <span className="ui-tcn__unit"> {s.unit}</span>}
              </span>
            </span>
          ))}
        </span>
        {live && (
          <span className="ui-tcn__pill ui-tcn__live" data-status="running" title="Live">
            <span className="ui-tcn__pulse" aria-hidden="true" />
            <span className="ui-tcn__live-label">Live</span>
          </span>
        )}
      </div>
    </div>
  );
}

export default ToolCallsNetwork;

const css = /* css */ `
/* Colors, sizes and motion as variables – override them on .ui-tcn */
.ui-tcn {
  --ui-tcn-card: #ffffff;
  --ui-tcn-ink: rgba(0, 0, 0, 0.88);
  --ui-tcn-text: rgba(0, 0, 0, 0.61);
  --ui-tcn-muted: rgba(0, 0, 0, 0.45);
  --ui-tcn-faint: rgba(0, 0, 0, 0.27);
  --ui-tcn-line: rgba(0, 0, 0, 0.06);
  --ui-tcn-hover: rgba(0, 0, 0, 0.025);
  --ui-tcn-selected: rgba(0, 0, 0, 0.05);
  --ui-tcn-track: rgba(0, 0, 0, 0.045);
  --ui-tcn-fill: rgba(0, 0, 0, 0.06);
  --ui-tcn-code: rgba(0, 0, 0, 0.03);
  --ui-tcn-dim: rgba(0, 0, 0, 0.035);
  --ui-tcn-window-edge: rgba(0, 0, 0, 0.14);
  --ui-tcn-mark: rgba(0, 96, 226, 0.78);
  --ui-tcn-now: rgba(0, 96, 226, 0.45);
  --ui-tcn-dot: rgba(0, 0, 0, 0.2);
  --ui-tcn-running: rgba(0, 96, 226, 0.78);
  /* Bars by kind: a tint, its edge, the ink on it, the hatch of the wait and the histogram's fill */
  --ui-tcn-llm-bg: rgba(91, 91, 214, 0.1);
  --ui-tcn-llm-edge: rgba(91, 91, 214, 0.3);
  --ui-tcn-llm-ink: #4a4ac2;
  --ui-tcn-llm-hatch: rgba(91, 91, 214, 0.2);
  --ui-tcn-llm-fill: rgba(91, 91, 214, 0.42);
  --ui-tcn-tool-bg: rgba(0, 123, 172, 0.085);
  --ui-tcn-tool-edge: rgba(0, 123, 172, 0.28);
  --ui-tcn-tool-ink: #006a94;
  --ui-tcn-tool-hatch: rgba(0, 123, 172, 0.18);
  --ui-tcn-tool-fill: rgba(0, 123, 172, 0.36);
  --ui-tcn-error-bg: #f52b0018;
  --ui-tcn-error-edge: rgba(215, 36, 0, 0.34);
  --ui-tcn-error-ink: #d72400da;
  --ui-tcn-error-fill: rgba(215, 36, 0, 0.5);
  --ui-tcn-error-dot: #e5371b;
  --ui-tcn-amber-bg: #ff9c0029;
  --ui-tcn-amber-fg: #b25e00;
  --ui-tcn-amber-dot: #f29100;
  --ui-tcn-brand-bg: #008ff519;
  --ui-tcn-brand-fg: #006dcbf2;
  --ui-tcn-ok-bg: #00a43319;
  --ui-tcn-ok-fg: #007d2ee0;
  --ui-tcn-focus: rgba(0, 96, 226, 0.7);
  --ui-tcn-shine: rgba(0, 0, 0, 0.22);
  --ui-tcn-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.06), 0 1px 1px -1px rgba(0, 0, 0, 0.1), 0 1px 2px 0 rgba(0, 0, 0, 0.05);
  --ui-tcn-raised: 0 0 0 0.5px rgba(0, 0, 0, 0.06), 0 1px 2px rgba(0, 0, 0, 0.08);
  --ui-tcn-panel: -0.5px 0 0 rgba(0, 0, 0, 0.08), -16px 0 32px -18px rgba(0, 0, 0, 0.22);
  --ui-tcn-pop: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 10px 24px -8px rgba(0, 0, 0, 0.18), 0 1px 2px rgba(0, 0, 0, 0.05);
  --ui-tcn-mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
  --ui-tcn-row: 28px;
  --ui-tcn-bar: 12px;
  --ui-tcn-pad: 12px;
  --ui-tcn-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  --ui-tcn-range: 10000;
  --ui-tcn-from: 0;
  --ui-tcn-span: 10000;
  position: relative;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  overflow: hidden;
  border-radius: calc(var(--aui-radius-lg, 10px) + 4px);
  background: var(--aui-surface, var(--ui-tcn-card));
  box-shadow: var(--aui-shadow-card, var(--ui-tcn-shadow));
  container: ui-tcn / inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  font-weight: 400;
  line-height: 20px;
  color: var(--ui-tcn-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-tcn *, .ui-tcn *::before, .ui-tcn *::after { box-sizing: border-box; }
:where(.ui-tcn) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-tcn button:focus-visible { outline: 2px solid var(--ui-tcn-focus); outline-offset: 2px; }
.ui-tcn :is(p, ol, pre) { margin: 0; }
.ui-tcn svg { display: block; flex: none; }

/* ----- Filters and search ----- */
.ui-tcn__toolbar { display: flex; align-items: center; gap: 8px; padding: 10px var(--ui-tcn-pad); }
.ui-tcn__filters, .ui-tcn__tabs { display: flex; flex: none; gap: 2px; padding: 2px; border-radius: 8px; background: var(--ui-tcn-track); }
.ui-tcn__seg { display: inline-flex; flex: none; align-items: center; gap: 5px; height: 24px; padding: 0 9px; border-radius: 6px; font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; transition: background-color 160ms ease, color 160ms ease, box-shadow 160ms ease; }
.ui-tcn__seg:hover { color: var(--ui-tcn-ink); }
.ui-tcn__seg:is([aria-checked="true"], [aria-selected="true"]) { background: var(--aui-surface, var(--ui-tcn-card)); color: var(--ui-tcn-ink); box-shadow: var(--ui-tcn-raised); }
.ui-tcn .ui-tcn__seg:focus-visible { outline-offset: -2px; }
.ui-tcn__count { font-weight: 400; color: var(--ui-tcn-muted); font-variant-numeric: tabular-nums; }
.ui-tcn__search { display: flex; flex: 1 1 160px; align-items: center; gap: 6px; min-width: 0; max-width: 240px; height: 28px; margin-left: auto; padding: 0 4px 0 9px; border-radius: 8px; background: var(--ui-tcn-track); color: var(--ui-tcn-muted); box-shadow: inset 0 0 0 0.5px transparent; transition: box-shadow 160ms ease, background-color 160ms ease; cursor: text; }
.ui-tcn__search:focus-within { background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.18); }
.ui-tcn__search > input { flex: 1 1 auto; min-width: 0; height: 100%; padding: 0; border: 0; outline: none; background: none; font: inherit; font-size: 13px; color: var(--ui-tcn-ink); -webkit-appearance: none; appearance: none; }
.ui-tcn__search > input::placeholder { color: var(--ui-tcn-muted); }
.ui-tcn__search > input::-webkit-search-cancel-button { -webkit-appearance: none; }
.ui-tcn__clear { display: grid; flex: none; place-items: center; width: 20px; height: 20px; border-radius: 5px; color: var(--ui-tcn-muted); }
.ui-tcn__clear:hover { background: var(--ui-tcn-fill); color: var(--ui-tcn-ink); }

/* ----- The overview strip ----- */
.ui-tcn__overview { position: relative; padding: 0 var(--ui-tcn-pad) 10px; }
.ui-tcn__strip { position: relative; height: 52px; border-radius: 8px; background: var(--ui-tcn-code); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-line); outline: none; cursor: crosshair; touch-action: pan-y; user-select: none; -webkit-user-select: none; }
.ui-tcn__strip:focus-visible { outline: 2px solid var(--ui-tcn-focus); outline-offset: 2px; }
.ui-tcn__bins { position: absolute; inset: 0 0 0 0; overflow: hidden; border-radius: inherit; }
.ui-tcn__tick { position: absolute; top: 0; bottom: 0; left: calc(var(--v) * 100% / var(--ui-tcn-range)); width: 0.5px; background: var(--ui-tcn-line); }
.ui-tcn__tick > span { position: absolute; top: 3px; left: 5px; font-size: 11px; line-height: 14px; color: var(--ui-tcn-muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
/* Lanes fill the strip under the tick labels; many calls at once make them thinner, never taller than 4px */
.ui-tcn__line { --p: min(7px, calc(28px / var(--n))); position: absolute; top: calc(19px + (28px - var(--n) * var(--p)) / 2 + var(--l) * var(--p)); left: calc(var(--s) * 100% / var(--ui-tcn-range)); width: max(2px, calc(var(--w) * 100% / var(--ui-tcn-range))); height: max(1px, calc(var(--p) - 2.5px)); border-radius: 1.5px; background: var(--ui-tcn-tool-fill); animation: ui-tcn-fade 360ms ease both; }
.ui-tcn__line[data-kind="llm"] { background: var(--ui-tcn-llm-fill); }
.ui-tcn__line[data-status="failed"] { background: var(--ui-tcn-error-fill); }
.ui-tcn__now { position: absolute; top: 0; bottom: 0; left: calc(var(--ui-tcn-at) * 100% / var(--ui-tcn-range)); width: 1px; background: var(--ui-tcn-now); }
/* The stretch the rows' waterfall follows while the run is live – a quiet frame that slides along with "now" */
.ui-tcn__window { position: absolute; top: 0; bottom: 0; left: calc(var(--ui-tcn-from) * 100% / var(--ui-tcn-range)); width: calc(var(--ui-tcn-span) * 100% / var(--ui-tcn-range)); border-radius: 4px; background: var(--ui-tcn-dim); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-window-edge); pointer-events: none; animation: ui-tcn-fade 360ms ease both; }
/* The window: the rest fades back, two small grips on its edges */
.ui-tcn__shade { position: absolute; top: 0; bottom: 0; background: color-mix(in srgb, var(--aui-surface, var(--ui-tcn-card)) 62%, transparent); pointer-events: none; }
.ui-tcn__shade[data-side="a"] { left: 0; width: calc(var(--a) * 100% / var(--ui-tcn-range)); border-radius: 8px 0 0 8px; }
.ui-tcn__shade[data-side="b"] { right: 0; left: calc(var(--b) * 100% / var(--ui-tcn-range)); border-radius: 0 8px 8px 0; }
.ui-tcn__brush { position: absolute; top: 0; bottom: 0; left: calc(var(--a) * 100% / var(--ui-tcn-range)); width: max(2px, calc((var(--b) - var(--a)) * 100% / var(--ui-tcn-range))); border-radius: 4px; box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.22); cursor: grab; }
.ui-tcn__grip { position: absolute; top: calc(50% - 8px); width: 4px; height: 16px; border-radius: 2px; background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.3), 0 1px 2px rgba(0, 0, 0, 0.12); cursor: ew-resize; }
.ui-tcn__grip[data-side="a"] { left: -2px; }
.ui-tcn__grip[data-side="b"] { right: -2px; }
.ui-tcn__chip { position: absolute; top: 5px; right: calc(var(--ui-tcn-pad) + 5px); z-index: 1; display: inline-flex; align-items: center; gap: 6px; height: 22px; padding: 0 4px 0 8px; border-radius: 6px; background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: var(--ui-tcn-raised); font-size: 12px; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; font-variant-numeric: tabular-nums; animation: ui-tcn-pop 200ms var(--ui-tcn-ease) both; }
.ui-tcn__chip-x { display: inline-flex; align-items: center; gap: 3px; height: 16px; padding: 0 5px; border-radius: 4px; background: var(--ui-tcn-track); font-weight: 500; color: var(--ui-tcn-ink); }
.ui-tcn__chip:hover .ui-tcn__chip-x { background: var(--ui-tcn-fill); }

/* ----- The list: a fixed height, the column head stays on top ----- */
.ui-tcn__body {
  --ui-tcn-cols: 16px minmax(0, 1fr) minmax(0, 116px) 64px 52px var(--ui-tcn-wf);
  --ui-tcn-wf: clamp(140px, 32%, 300px);
  position: relative;
  border-top: 0.5px solid var(--ui-tcn-line);
}
/* The column head sits above the scroller; the same gutter keeps its columns over the rows' */
.ui-tcn__head { overflow: hidden; scrollbar-width: thin; scrollbar-gutter: stable; }
.ui-tcn__scroll { position: relative; height: calc(var(--ui-tcn-rows) * var(--ui-tcn-row) + 4px); overflow-x: hidden; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; scrollbar-gutter: stable; }
.ui-tcn__head, .ui-tcn__row { display: grid; grid-template-columns: var(--ui-tcn-cols); column-gap: 10px; align-items: center; height: var(--ui-tcn-row); padding: 0 var(--ui-tcn-pad) 0 calc(var(--ui-tcn-pad) - 2px); }
.ui-tcn__head { position: relative; box-shadow: inset 0 -0.5px 0 var(--ui-tcn-line); }
.ui-tcn__th { display: flex; align-items: center; min-width: 0; height: 100%; font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-muted); white-space: nowrap; }
.ui-tcn__th:is([data-col="size"], [data-col="time"]) { justify-content: flex-end; }
.ui-tcn__sort { display: inline-flex; align-items: center; gap: 3px; height: 20px; margin: 0 -5px; padding: 0 5px; border-radius: 5px; transition: background-color 140ms ease, color 140ms ease; }
.ui-tcn__sort:hover { background: var(--ui-tcn-track); color: var(--ui-tcn-ink); }
.ui-tcn .ui-tcn__sort:focus-visible { outline-offset: -2px; }
.ui-tcn__sort > svg { opacity: 0; transition: opacity 140ms ease, transform 200ms var(--ui-tcn-ease); }
.ui-tcn__sort[data-on] { color: var(--ui-tcn-ink); }
.ui-tcn__sort[data-on] > svg { opacity: 0.7; }
.ui-tcn__sort[data-dir="up"] > svg { transform: rotate(180deg); }
/* The legend: what the phases look like, on hover or focus of the column head */
.ui-tcn__legend { position: absolute; top: calc(var(--ui-tcn-row) - 2px); right: var(--ui-tcn-pad); z-index: 4; display: grid; gap: 6px; width: max-content; padding: 10px 12px; border-radius: 10px; background: var(--aui-overlay, var(--ui-tcn-card)); box-shadow: var(--aui-shadow-popover, var(--ui-tcn-pop)); font-size: 12px; font-weight: 400; line-height: 16px; color: var(--ui-tcn-text); opacity: 0; visibility: hidden; transform: translateY(-2px); transition: opacity 160ms ease, transform 160ms var(--ui-tcn-ease), visibility 0s 160ms; pointer-events: none; }
.ui-tcn__body:has(.ui-tcn__th--wf :is(:hover, :focus-visible)) .ui-tcn__legend { opacity: 1; visibility: visible; transform: none; transition-delay: 240ms, 240ms, 0s; }
.ui-tcn__legend > span { display: flex; align-items: center; gap: 8px; }
.ui-tcn__legend > span::before { content: ""; flex: none; width: 22px; height: 10px; border-radius: 3px; }
.ui-tcn__legend > [data-phase="queued"]::before { height: 1px; border-radius: 0; background: var(--ui-tcn-faint); }
.ui-tcn__legend > [data-phase="waiting"]::before { background: repeating-linear-gradient(-45deg, var(--ui-tcn-llm-hatch) 0 1.5px, transparent 1.5px 4px), var(--ui-tcn-llm-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-llm-edge); }
.ui-tcn__legend > [data-phase="streaming"]::before { background: var(--ui-tcn-llm-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-llm-edge); }
.ui-tcn__legend > [data-phase="exec"]::before { background: var(--ui-tcn-tool-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-tool-edge); }
.ui-tcn__legend > [data-phase="error"]::before { background: var(--ui-tcn-error-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-error-edge); }

.ui-tcn__rows { position: relative; }
.ui-tcn__row { position: absolute; left: 0; right: 0; outline: none; cursor: pointer; transition: top 280ms var(--ui-tcn-ease), background-color 140ms ease; }
.ui-tcn__row:hover { background: var(--ui-tcn-hover); }
.ui-tcn__row[data-open] { background: var(--ui-tcn-selected); }
.ui-tcn__row:focus-visible { outline: 2px solid var(--ui-tcn-focus); outline-offset: -2px; }
/* A call that streams in: a short slide and fade, its bar grows in from the left */
.ui-tcn__row[data-enter] { animation: ui-tcn-row 380ms var(--ui-tcn-ease) backwards; }
.ui-tcn__row[data-enter] .ui-tcn__bar { animation: ui-tcn-grow 520ms var(--ui-tcn-ease) backwards; animation-delay: inherit; }
.ui-tcn__cell { display: flex; align-items: center; min-width: 0; height: 100%; }
.ui-tcn__state { justify-content: center; }
/* Status – quiet: a gray dot, red when it failed, amber when it was retried, blue and breathing while it runs */
.ui-tcn__dot { width: 6px; height: 6px; border-radius: 50%; background: var(--ui-tcn-dot); }
.ui-tcn__dot[data-state="failed"] { background: var(--ui-tcn-error-dot); }
.ui-tcn__dot[data-state="retried"] { background: var(--ui-tcn-amber-dot); }
.ui-tcn__dot[data-state="queued"] { background: none; box-shadow: inset 0 0 0 1px var(--ui-tcn-faint); }
.ui-tcn__dot[data-state="running"] { background: var(--ui-tcn-running); animation: ui-tcn-breathe 1400ms ease-in-out infinite; }
.ui-tcn__name { gap: 8px; }
.ui-tcn__icon { display: grid; flex: none; place-items: center; width: 18px; height: 18px; border-radius: 5px; background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: var(--ui-tcn-raised); }
.ui-tcn__icon > svg { width: 11px; height: 11px; }
.ui-tcn__icon > .ui-tcn__mark { width: 14px; height: 14px; grid-template-columns: repeat(3, 2.5px); grid-auto-rows: 2.5px; gap: 1.25px; }
.ui-tcn__swatch { width: 6px; height: 6px; border-radius: 1.5px; background: var(--ui-tcn-tool-fill); }
.ui-tcn__label { display: flex; flex: 0 1 auto; align-items: baseline; gap: 6px; min-width: 0; overflow: hidden; white-space: nowrap; }
.ui-tcn__title { flex: 0 1 auto; min-width: 0; overflow: hidden; color: var(--ui-tcn-ink); text-overflow: ellipsis; }
.ui-tcn__detail { flex: 0 10000 auto; min-width: 0; overflow: hidden; font-size: 12px; color: var(--ui-tcn-muted); text-overflow: ellipsis; }
.ui-tcn__badge { display: inline-flex; flex: none; align-items: center; height: 16px; padding: 0 5px; border-radius: 4px; background: var(--ui-tcn-fill); font-size: 11px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; font-variant-numeric: tabular-nums; }
.ui-tcn__badge[data-state="failed"] { background: var(--ui-tcn-error-bg); color: var(--ui-tcn-error-ink); }
.ui-tcn__badge[data-state="retried"] { background: var(--ui-tcn-amber-bg); color: var(--ui-tcn-amber-fg); }
.ui-tcn__badge[data-state="ok"] { background: var(--ui-tcn-ok-bg); color: var(--ui-tcn-ok-fg); }
.ui-tcn__agent { gap: 6px; font-size: 12px; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; }
.ui-tcn__agent > span:last-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-tcn__num { justify-content: flex-end; font-size: 12px; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; font-variant-numeric: tabular-nums; }
.ui-tcn__num[data-none] { color: var(--ui-tcn-faint); }
.ui-tcn__row[data-state="failed"] [data-col="time"] { color: var(--ui-tcn-error-ink); }

/* ----- The agent's pixel mark ----- */
.ui-tcn__mark { display: grid; flex: none; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; place-content: center; width: 16px; height: 16px; }
.ui-tcn__mark i { border-radius: 0.75px; background: var(--ui-tcn-c, var(--ui-tcn-mark)); opacity: 0; transition: opacity 240ms ease; }
.ui-tcn__mark i[data-on] { opacity: 1; }
.ui-tcn__mark[data-busy] i { animation: ui-tcn-pixel 1.2s ease-in-out infinite both; }
.ui-tcn__mark[data-busy] i:not([data-on]) { opacity: 0.16; }

/* ----- The waterfall: every call a bar on the run's timeline ----- */
.ui-tcn [data-kind] { --k-bg: var(--ui-tcn-tool-bg); --k-edge: var(--ui-tcn-tool-edge); --k-hatch: var(--ui-tcn-tool-hatch); }
.ui-tcn [data-kind="llm"] { --k-bg: var(--ui-tcn-llm-bg); --k-edge: var(--ui-tcn-llm-edge); --k-hatch: var(--ui-tcn-llm-hatch); }
.ui-tcn [data-kind][data-status="failed"] { --k-bg: var(--ui-tcn-error-bg); --k-edge: var(--ui-tcn-error-edge); --k-hatch: var(--ui-tcn-error-edge); }
.ui-tcn__track { position: relative; overflow: hidden; }
/* "Now" – one faint line down the column while the run is live */
.ui-tcn[data-live] .ui-tcn__track::after { content: ""; position: absolute; top: 0; bottom: 0; left: calc((var(--ui-tcn-at) - var(--ui-tcn-from)) * 100% / var(--ui-tcn-span)); width: 1px; background: var(--ui-tcn-now); opacity: 0.55; pointer-events: none; }
.ui-tcn__bar, .ui-tcn__try { position: absolute; top: calc(50% - var(--ui-tcn-bar) / 2); left: calc((var(--s) - var(--ui-tcn-from)) * 100% / var(--ui-tcn-span)); width: max(3px, calc(var(--w) * 100% / var(--ui-tcn-span))); height: var(--ui-tcn-bar); overflow: hidden; border-radius: 4px; }
/* The wait for the first token is hatched, streaming and tool execution are the full tint */
.ui-tcn__bar { background-color: var(--k-bg); background-image: repeating-linear-gradient(-45deg, var(--k-hatch) 0 1.5px, transparent 1.5px 4px); background-size: var(--wp) 100%; background-repeat: no-repeat; box-shadow: inset 0 0 0 0.5px var(--k-edge); transition: box-shadow 160ms ease; }
.ui-tcn__row:is(:hover, [data-open]) .ui-tcn__bar { box-shadow: inset 0 0 0 1px var(--k-edge); }
.ui-tcn__try { background: var(--ui-tcn-error-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-error-edge); }
/* Queued time and the wait between attempts: a thin line */
.ui-tcn__queue, .ui-tcn__gap { position: absolute; top: calc(50% - 0.5px); left: calc((var(--s) - var(--ui-tcn-from)) * 100% / var(--ui-tcn-span)); width: calc(var(--w) * 100% / var(--ui-tcn-span)); height: 1px; background: var(--ui-tcn-faint); }
.ui-tcn__gap { background: repeating-linear-gradient(90deg, var(--ui-tcn-faint) 0 2px, transparent 2px 4px); }
/* Still running: a sheen sweeps along and the leading edge glows */
.ui-tcn__bar[data-status="running"]::before { content: ""; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, var(--aui-surface, var(--ui-tcn-card)), transparent) -60px 0 / 60px 100% no-repeat; opacity: 0.7; animation: ui-tcn-sweep 1500ms linear infinite; }
.ui-tcn__bar[data-status="running"]::after { content: ""; position: absolute; top: 0; right: 0; bottom: 0; width: min(24px, 100%); background: linear-gradient(90deg, transparent, var(--k-edge)); animation: ui-tcn-glow 1100ms ease-in-out infinite alternate; }
/* Numbers that still climb: a light shimmer runs over them */
:is(.ui-tcn__amount, .ui-tcn__title)[data-live] {
  background: linear-gradient(90deg, currentColor 0%, currentColor 38%, var(--ui-tcn-shine) 50%, currentColor 62%, currentColor 100%) 0 0 / 300% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
  animation: ui-tcn-shine 1400ms linear infinite;
}

/* ----- Empty, and the pill back to the newest call ----- */
.ui-tcn__empty { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: 8px; padding: 16px; text-align: center; }
.ui-tcn__empty > b { font-weight: 500; color: var(--ui-tcn-ink); }
.ui-tcn__empty > span { margin-top: -6px; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); }
.ui-tcn__button { display: inline-flex; align-items: center; height: 28px; padding: 0 10px; border-radius: 6px; background: var(--ui-tcn-track); font-size: 13px; font-weight: 500; color: var(--ui-tcn-ink); transition: background-color 140ms ease; }
.ui-tcn__button:hover { background: var(--ui-tcn-fill); }
.ui-tcn__new { position: absolute; bottom: 10px; left: 50%; z-index: 3; display: inline-flex; align-items: center; gap: 5px; height: 26px; padding: 0 10px 0 8px; border-radius: 13px; background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: var(--ui-tcn-pop); font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-ink); white-space: nowrap; font-variant-numeric: tabular-nums; transform: translateX(-50%); animation: ui-tcn-up 240ms var(--ui-tcn-ease) both; }

/* ----- The details: slide in from the right over the list ----- */
.ui-tcn__panel { position: absolute; top: 0; right: 0; bottom: 0; z-index: 5; display: flex; flex-direction: column; width: min(440px, calc(100% - 200px)); min-width: 0; background: var(--aui-surface, var(--ui-tcn-card)); box-shadow: var(--ui-tcn-panel); animation: ui-tcn-in 260ms var(--ui-tcn-ease) both; }
.ui-tcn__panel[data-closing] { animation: ui-tcn-out 170ms ease forwards; pointer-events: none; }
.ui-tcn__panel-head { display: flex; flex: none; align-items: center; gap: 10px; min-width: 0; padding: 10px 8px 8px 14px; }
.ui-tcn__icon--lg { width: 26px; height: 26px; border-radius: 7px; }
.ui-tcn__icon--lg > svg { width: 14px; height: 14px; }
.ui-tcn__icon--lg > .ui-tcn__mark { width: 16px; height: 16px; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; }
.ui-tcn__panel-who { display: grid; flex: 1 1 auto; min-width: 0; }
.ui-tcn__panel-name { overflow: hidden; font-weight: 500; line-height: 18px; color: var(--ui-tcn-ink); white-space: nowrap; text-overflow: ellipsis; }
.ui-tcn__panel-name > span { font-weight: 400; color: var(--ui-tcn-muted); }
.ui-tcn__panel-meta { overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
.ui-tcn__pill { display: inline-flex; flex: none; align-items: center; gap: 5px; height: 20px; padding: 0 7px; border-radius: 5px; background: var(--ui-tcn-fill); font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; }
.ui-tcn__pill[data-status="running"] { background: var(--ui-tcn-brand-bg); color: var(--ui-tcn-brand-fg); }
.ui-tcn__pill[data-status="done"] { background: var(--ui-tcn-ok-bg); color: var(--ui-tcn-ok-fg); }
.ui-tcn__pill[data-status="failed"] { background: var(--ui-tcn-error-bg); color: var(--ui-tcn-error-ink); }
.ui-tcn__pulse { width: 6px; height: 6px; border-radius: 50%; background: currentColor; animation: ui-tcn-breathe 1400ms ease-in-out infinite; }
.ui-tcn__close { display: grid; flex: none; place-items: center; width: 28px; height: 28px; border-radius: 6px; color: var(--ui-tcn-muted); transition: background-color 140ms ease, color 140ms ease; }
.ui-tcn__close:hover { background: var(--ui-tcn-track); color: var(--ui-tcn-ink); }
.ui-tcn__tabs { align-self: flex-start; margin: 2px 14px 10px; }
.ui-tcn__panel-body { flex: 1 1 auto; min-height: 0; padding: 0 14px 14px; overflow: auto; overscroll-behavior: contain; scrollbar-width: thin; animation: ui-tcn-fade 180ms ease both; }
.ui-tcn__code { position: relative; }
.ui-tcn__code > pre { max-width: 100%; padding: 10px 40px 10px 12px; border-radius: 8px; background: var(--ui-tcn-code); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-line); font: 12px/18px var(--ui-tcn-mono); color: var(--ui-tcn-ink); white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 2; outline: none; }
.ui-tcn__code > pre:focus-visible { outline: 2px solid var(--ui-tcn-focus); outline-offset: -2px; }
.ui-tcn__code [data-t="key"] { color: var(--ui-tcn-text); }
.ui-tcn__code [data-t="lit"] { color: var(--ui-tcn-ink); }
.ui-tcn__code[data-bad] > pre { background: var(--ui-tcn-error-bg); box-shadow: inset 0 0 0 0.5px var(--ui-tcn-error-edge); color: var(--ui-tcn-error-ink); }
.ui-tcn__code[data-bad] [data-t] { color: inherit; }
.ui-tcn__copy { position: absolute; top: 6px; right: 6px; display: grid; place-items: center; width: 26px; height: 26px; border-radius: 6px; color: var(--ui-tcn-muted); transition: background-color 140ms ease, color 140ms ease; }
.ui-tcn__copy:hover { background: var(--ui-tcn-fill); color: var(--ui-tcn-ink); }
.ui-tcn__more { display: inline-flex; align-items: center; height: 28px; margin-top: 8px; padding: 0 10px; border-radius: 6px; background: var(--ui-tcn-track); font-size: 12px; font-weight: 500; color: var(--ui-tcn-ink); }
.ui-tcn__error { margin-bottom: 8px !important; padding: 8px 10px; border-radius: 8px; background: var(--ui-tcn-error-bg); font-size: 12px; line-height: 16px; color: var(--ui-tcn-error-ink); overflow-wrap: anywhere; }
.ui-tcn__empty-note { padding: 18px 0; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); text-align: center; }
/* Timing: every phase on the call's own timeline, with its time */
.ui-tcn__timing { display: grid; gap: 2px; }
.ui-tcn__timing-start { margin-bottom: 6px; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); font-variant-numeric: tabular-nums; }
.ui-tcn__phase { display: grid; grid-template-columns: 112px minmax(0, 1fr) 56px; align-items: center; gap: 10px; height: 28px; }
.ui-tcn__phase-label { overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-tcn-text); white-space: nowrap; text-overflow: ellipsis; }
.ui-tcn__phase-track { position: relative; height: 12px; }
.ui-tcn__phase-bar { position: absolute; top: 0; bottom: 0; left: calc(var(--a) * 100%); width: max(2px, calc(var(--b) * 100%)); border-radius: 4px; background: var(--k-bg); box-shadow: inset 0 0 0 0.5px var(--k-edge); animation: ui-tcn-grow 480ms var(--ui-tcn-ease) backwards; }
.ui-tcn__phase[data-phase="queued"] .ui-tcn__phase-bar { top: calc(50% - 0.5px); bottom: auto; height: 1px; border-radius: 0; background: var(--ui-tcn-faint); box-shadow: none; }
.ui-tcn__phase[data-phase="waiting"] .ui-tcn__phase-bar { background: repeating-linear-gradient(-45deg, var(--k-hatch) 0 1.5px, transparent 1.5px 4px), var(--k-bg); }
.ui-tcn__phase-ms { font-size: 12px; line-height: 16px; color: var(--ui-tcn-ink); text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.ui-tcn__phase--total { margin-top: 4px; border-top: 0.5px solid var(--ui-tcn-line); padding-top: 4px; height: 33px; }
.ui-tcn__phase--total .ui-tcn__phase-label, .ui-tcn__phase--total .ui-tcn__phase-ms { font-weight: 500; color: var(--ui-tcn-ink); }
.ui-tcn__phase-note { overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
/* Retries: every attempt, and the wait before the next */
.ui-tcn__tries { display: grid; gap: 10px; padding: 0; list-style: none; }
.ui-tcn__tries > li { display: flex; gap: 10px; min-width: 0; }
.ui-tcn__try-n { display: grid; flex: none; place-items: center; width: 20px; height: 20px; border-radius: 50%; background: var(--ui-tcn-track); font-size: 11px; font-weight: 500; line-height: 16px; color: var(--ui-tcn-text); font-variant-numeric: tabular-nums; }
.ui-tcn__try-main { display: grid; gap: 2px; min-width: 0; }
.ui-tcn__try-line { display: flex; align-items: center; gap: 8px; min-width: 0; min-height: 20px; }
.ui-tcn__try-what { min-width: 0; overflow: hidden; color: var(--ui-tcn-ink); white-space: nowrap; text-overflow: ellipsis; }
.ui-tcn__try-when { font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); font-variant-numeric: tabular-nums; }

/* ----- The run in one line ----- */
.ui-tcn__foot { display: flex; align-items: center; gap: 10px; min-height: 40px; padding: 8px 12px 8px 14px; border-top: 0.5px solid var(--ui-tcn-line); }
.ui-tcn__summary { display: flex; flex: 1 1 auto; flex-wrap: wrap; align-items: center; gap: 4px 13px; min-width: 0; font-size: 12px; line-height: 16px; color: var(--ui-tcn-muted); font-variant-numeric: tabular-nums; }
/* Each number after a small gray mark; a failure tints only its mark */
.ui-tcn__stat { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.ui-tcn__stat > svg { width: 14px; height: 14px; color: var(--ui-tcn-muted); }
.ui-tcn__stat[data-bad] > svg { color: var(--ui-tcn-error-dot); }

/* ----- Narrower: the agent goes, then the size; the details take the whole width ----- */
@container ui-tcn (max-width: 700px) {
  .ui-tcn__body { --ui-tcn-cols: 16px minmax(0, 1fr) 60px 52px var(--ui-tcn-wf); --ui-tcn-wf: clamp(110px, 30%, 220px); }
  .ui-tcn [data-col="agent"] { display: none; }
}
@container ui-tcn (max-width: 520px) {
  .ui-tcn__toolbar { flex-wrap: wrap; }
  /* Very big counts: the track scrolls inside itself rather than pushing the card wider */
  .ui-tcn__filters { flex: 1 1 100%; min-width: 0; overflow-x: auto; scrollbar-width: none; }
  .ui-tcn__filters::-webkit-scrollbar { display: none; }
  .ui-tcn__filters > .ui-tcn__seg { flex: 1 1 auto; justify-content: center; padding: 0 6px; }
  .ui-tcn__search { flex: 1 1 100%; max-width: none; margin-left: 0; }
  .ui-tcn__body { --ui-tcn-cols: 16px minmax(0, 1fr) 48px var(--ui-tcn-wf); --ui-tcn-wf: clamp(72px, 28%, 140px); }
  .ui-tcn__head, .ui-tcn__row { column-gap: 8px; }
  .ui-tcn [data-col="size"] { display: none; }
  .ui-tcn__detail { display: none; }
  .ui-tcn__panel { width: 100%; box-shadow: none; }
  .ui-tcn__phase { grid-template-columns: 96px minmax(0, 1fr) 52px; }
}
@container ui-tcn (max-width: 400px) {
  /* Phones: "Live" is its breathing dot alone, so the summary keeps one line */
  .ui-tcn__live { justify-content: center; width: 20px; padding: 0; }
  .ui-tcn__live-label { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .ui-tcn__foot { padding-right: 10px; }
  .ui-tcn__summary { column-gap: 11px; }
  .ui-tcn__unit { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
}
@container ui-tcn (max-width: 360px) {
  .ui-tcn__filters > .ui-tcn__seg { gap: 3px; padding: 0 4px; }
  .ui-tcn__tick:nth-child(even) > span { display: none; }
}

@keyframes ui-tcn-row { from { opacity: 0; transform: translateY(6px); } }
@keyframes ui-tcn-grow { from { clip-path: inset(0 100% 0 0 round 4px); } to { clip-path: inset(0 0 0 0 round 4px); } }
@keyframes ui-tcn-sweep { to { background-position: calc(100% + 60px) 0; } }
@keyframes ui-tcn-glow { from { opacity: 0.45; } to { opacity: 1; } }
@keyframes ui-tcn-breathe { 50% { opacity: 0.35; } }
@keyframes ui-tcn-pixel { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
@keyframes ui-tcn-shine { from { background-position: 100% 0; } to { background-position: 0 0; } }
@keyframes ui-tcn-pop { from { opacity: 0; transform: scale(0.94); } }
@keyframes ui-tcn-up { from { opacity: 0; transform: translate(-50%, 6px); } }
@keyframes ui-tcn-in { from { opacity: 0; transform: translateX(24px); } }
@keyframes ui-tcn-out { to { opacity: 0; transform: translateX(16px); } }
@keyframes ui-tcn-fade { from { opacity: 0; } }

@media (pointer: coarse) {
  .ui-tcn__grip { width: 8px; height: 22px; top: calc(50% - 11px); }
  .ui-tcn__grip[data-side="a"] { left: -4px; }
  .ui-tcn__grip[data-side="b"] { right: -4px; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-tcn *, .ui-tcn *::before, .ui-tcn *::after { animation: none !important; transition: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-tcn {
  --ui-tcn-card: #1c1c1f;
  --ui-tcn-ink: rgba(255, 255, 255, 0.9);
  --ui-tcn-text: rgba(255, 255, 255, 0.62);
  --ui-tcn-muted: rgba(255, 255, 255, 0.45);
  --ui-tcn-faint: rgba(255, 255, 255, 0.28);
  --ui-tcn-line: rgba(255, 255, 255, 0.08);
  --ui-tcn-hover: rgba(255, 255, 255, 0.03);
  --ui-tcn-selected: rgba(255, 255, 255, 0.07);
  --ui-tcn-track: rgba(255, 255, 255, 0.07);
  --ui-tcn-fill: rgba(255, 255, 255, 0.1);
  --ui-tcn-code: rgba(255, 255, 255, 0.035);
  --ui-tcn-dim: rgba(255, 255, 255, 0.04);
  --ui-tcn-window-edge: rgba(255, 255, 255, 0.18);
  --ui-tcn-mark: rgba(77, 141, 255, 0.85);
  --ui-tcn-now: rgba(77, 141, 255, 0.55);
  --ui-tcn-dot: rgba(255, 255, 255, 0.25);
  --ui-tcn-running: rgba(77, 141, 255, 0.9);
  --ui-tcn-llm-bg: rgba(140, 140, 255, 0.15);
  --ui-tcn-llm-edge: rgba(140, 140, 255, 0.38);
  --ui-tcn-llm-ink: #b4b4ff;
  --ui-tcn-llm-hatch: rgba(140, 140, 255, 0.26);
  --ui-tcn-llm-fill: rgba(140, 140, 255, 0.42);
  --ui-tcn-tool-bg: rgba(92, 198, 238, 0.13);
  --ui-tcn-tool-edge: rgba(92, 198, 238, 0.34);
  --ui-tcn-tool-ink: #5cc6ee;
  --ui-tcn-tool-hatch: rgba(92, 198, 238, 0.24);
  --ui-tcn-tool-fill: rgba(92, 198, 238, 0.38);
  --ui-tcn-error-bg: #ff35232b;
  --ui-tcn-error-edge: rgba(255, 107, 95, 0.4);
  --ui-tcn-error-ink: #ff8a7a;
  --ui-tcn-error-fill: rgba(255, 107, 95, 0.55);
  --ui-tcn-error-dot: #ff6b5f;
  --ui-tcn-amber-bg: #fb6a0025;
  --ui-tcn-amber-fg: #ffb35c;
  --ui-tcn-amber-dot: #ffa53d;
  --ui-tcn-brand-bg: #0077ff3a;
  --ui-tcn-brand-fg: #70b8ff;
  --ui-tcn-ok-bg: #00f04a1f;
  --ui-tcn-ok-fg: #5fc88a;
  --ui-tcn-focus: rgba(77, 141, 255, 0.8);
  --ui-tcn-shine: rgba(255, 255, 255, 0.35);
  --ui-tcn-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 1px 2px 0 rgba(0, 0, 0, 0.4);
  --ui-tcn-raised: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-tcn-panel: -0.5px 0 0 rgba(255, 255, 255, 0.1), -16px 0 32px -18px rgba(0, 0, 0, 0.7);
  --ui-tcn-pop: 0 0 0 0.5px rgba(255, 255, 255, 0.12), 0 10px 24px -8px rgba(0, 0, 0, 0.6);
}
:where(.dark, [data-theme="dark"]) .ui-tcn__search:focus-within { box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.24); }
:where(.dark, [data-theme="dark"]) .ui-tcn__brush { box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.3); }
:where(.dark, [data-theme="dark"]) .ui-tcn__grip { box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.35), 0 1px 2px rgba(0, 0, 0, 0.5); background: #3a3a3f; }
/* ----- The classic style ----- */
.ui-tcn {
  --ui-tcn-ink: var(--aui-ink, #171717);
  --ui-tcn-text: var(--aui-muted, #6b6b6b);
  --ui-tcn-muted: var(--aui-muted, #8a8a8a);
  --ui-tcn-faint: var(--aui-placeholder, #b5b5b5);
  --ui-tcn-line: var(--aui-border, #ececec);
  --ui-tcn-track: #f3f3f3;
  --ui-tcn-fill: #ececec;
  --ui-tcn-selected: #f3f3f3;
  --ui-tcn-shadow: 0 0 0 1px var(--ui-tcn-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-tcn-raised: 0 0 0 1px var(--ui-tcn-line), 0 1px 2px rgba(0, 0, 0, 0.06);
  --ui-tcn-pop: 0 0 0 1px var(--ui-tcn-line), 0 16px 32px -12px rgba(0, 0, 0, 0.2);
  border-radius: var(--aui-radius-lg, 16px);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  letter-spacing: -0.006em;
}
.ui-tcn__th, .ui-tcn__panel-name, .ui-tcn__empty > b, .ui-tcn__phase--total .ui-tcn__phase-label { font-weight: 600; }
.ui-tcn__seg:is([aria-checked="true"], [aria-selected="true"]) { font-weight: 600; }
.ui-tcn__filters, .ui-tcn__tabs, .ui-tcn__seg, .ui-tcn__search, .ui-tcn__clear, .ui-tcn__button, .ui-tcn__more, .ui-tcn__badge, .ui-tcn__pill, .ui-tcn__chip, .ui-tcn__chip-x, .ui-tcn__sort { border-radius: 999px; }
/* Wider pills only where there is room – narrow cards keep the clean style's tighter filters */
@container ui-tcn (min-width: 521px) { .ui-tcn__seg { padding: 0 10px; } }
.ui-tcn__search { padding: 0 6px 0 12px; }
.ui-tcn__button, .ui-tcn__more { padding: 0 14px; }
.ui-tcn__badge { padding: 0 6px; }
.ui-tcn__strip { border-radius: 10px; }
.ui-tcn__shade[data-side="a"] { border-radius: 10px 0 0 10px; }
.ui-tcn__shade[data-side="b"] { border-radius: 0 10px 10px 0; }
.ui-tcn__icon { border-radius: 6px; }
.ui-tcn__icon--lg { border-radius: 8px; }
.ui-tcn__code > pre, .ui-tcn__error { border-radius: 10px; }
.ui-tcn__legend { border-radius: 12px; }
:where(.dark, [data-theme="dark"]) .ui-tcn {
  --ui-tcn-card: #232326;
  --ui-tcn-ink: var(--aui-ink, #ededed);
  --ui-tcn-text: var(--aui-muted, #a1a1a6);
  --ui-tcn-muted: var(--aui-muted, #7c7c82);
  --ui-tcn-faint: var(--aui-placeholder, #5c5c62);
  --ui-tcn-line: var(--aui-border, #2a2a2e);
  --ui-tcn-track: #2f2f33;
  --ui-tcn-fill: #38383d;
  --ui-tcn-selected: #2c2c30;
  --ui-tcn-shadow: 0 0 0 1px var(--ui-tcn-line), 0 1px 2px rgba(0, 0, 0, 0.3);
  --ui-tcn-raised: 0 0 0 1px var(--ui-tcn-line), 0 1px 2px rgba(0, 0, 0, 0.3);
  --ui-tcn-pop: 0 0 0 1px var(--ui-tcn-line), 0 16px 32px -12px rgba(0, 0, 0, 0.6);
}
`;
