"use client";

import { useId, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";

/*
 * Token Budget – how many tokens an agent's runs take against a limit, run by run, in a single self-contained file.
 *   · a soft gray tray with the title and an Open button; a white card on it with the average per run large, the limit in
 *     a pill on a hairline and whether the runs stay under it, then every run as a bar and a small legend
 *   · every bar has its model's color; the part above the limit line turns pink; new runs come in on the right and
 *     the others glide along
 *   · point at a bar (or move with the arrow keys) for its run, model, tokens and how far it went over
 * Pass the runs, the limit and the models; it draws what it gets. The styles are injected below.
 */

export type BudgetModel = {
  id: string;
  name: string;
  /** Its bars' color – defaults to green, cyan, purple, amber, blue in order */
  color?: string;
};

export type BudgetRun = {
  /** One of its own – it keeps the bar in place as new runs come in */
  id: string;
  tokens: number;
  /** A model id – picks the bar's color */
  model?: string;
  /** A short name for the run in its window, e.g. "#1284" */
  label?: string;
};

export type TokenBudgetProps = {
  /** Oldest first – the last one is the latest */
  runs: BudgetRun[];
  /** Tokens per run to stay under – the pink line */
  limit: number;
  models?: BudgetModel[];
  title?: string;
  /** A small mark before the title – defaults to a coin */
  icon?: ReactNode;
  /** The button on the top right – it shows when onAction is given */
  actionLabel?: string;
  onAction?: () => void;
  /** Formats tokens – defaults to "184k" / "1.2M" */
  formatTokens?: (n: number) => string;
  className?: string;
};

/* ---------- Helpers ---------- */

/** The library's loud accents for the models – green, cyan, purple, amber, blue; pink stays for over the limit */
const PALETTE = [0, 1, 2, 3, 4].map((i) => `var(--ui-tbg-c${i})`);
const ok = (n: number) => Number.isFinite(n) && n >= 0;
const compact = (n: number) => {
  if (!ok(n)) return "–";
  if (n < 1000) return String(Math.round(n));
  if (n < 1_000_000) return `${n < 10_000 ? (n / 1000).toFixed(1) : Math.round(n / 1000)}k`;
  return `${(n / 1_000_000).toFixed(n < 10_000_000 ? 1 : 0)}M`;
};

/* ---------- Icons ---------- */

/* A coin (drawn for affectUI) */
const CoinIcon = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <ellipse cx="8" cy="5" rx="5.25" ry="2.5" stroke="currentColor" strokeWidth="1.5" />
    <path d="M2.75 5v6c0 1.38 2.35 2.5 5.25 2.5s5.25-1.12 5.25-2.5V5M2.75 8c0 1.38 2.35 2.5 5.25 2.5s5.25-1.12 5.25-2.5" stroke="currentColor" strokeWidth="1.5" />
  </svg>
);
/* Arrow: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */
const ArrowIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M20 12L4 12M20 12L15 17M20 12L15 7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

export function TokenBudget({ runs: raw, limit, models = [], title = "Token Budget", icon, actionLabel = "Open", onAction, formatTokens = compact, className }: TokenBudgetProps) {
  const tipId = `${useId()}-tip`;
  const [hover, setHover] = useState<number | null>(null);
  const [active, setActive] = useState<number | null>(null);

  const runs = raw.filter((r) => ok(r.tokens));
  const n = runs.length;
  const cap = ok(limit) && limit > 0 ? limit : undefined;
  const modelAt = new Map(models.map((m, i) => [m.id, i]));
  const color = (r: BudgetRun) => {
    const i = r.model !== undefined ? modelAt.get(r.model) : undefined;
    return i === undefined ? "var(--ui-tbg-plain)" : (models[i].color ?? PALETTE[i % PALETTE.length]);
  };
  // The scale: room above the limit and the tallest run
  // The scale follows the usual runs, not a single outlier: room above the 90th percentile and the limit – a bar
  // that runs past it is cut at the top with a small break, its real count in the window
  const sorted = runs.map((r) => r.tokens).sort((a, b) => a - b);
  const q90 = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.9))] : 0;
  const top = Math.max(cap ? cap * 1.25 : 0, q90 * 1.2, 1);
  const y = (t: number) => (Math.min(t, top) / top) * 100;
  const avg = n ? runs.reduce((s, r) => s + r.tokens, 0) / n : 0;
  const over = cap ? runs.filter((r) => r.tokens > cap).length : 0;
  const shown = hover ?? active;
  const pick = shown !== null && shown < n ? runs[shown] : undefined;
  const pickModel = pick?.model !== undefined ? models[modelAt.get(pick.model) ?? -1] : undefined;

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!n) return;
    const at = active ?? n - 1;
    const to = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: n - 1 }[e.key];
    if (to !== undefined) {
      e.preventDefault();
      setActive(Math.max(0, Math.min(n - 1, active === null ? n - 1 : to)));
    } else if (e.key === "Escape") setActive(null);
  };

  return (
    <div className={["ui-tbg", className].filter(Boolean).join(" ")}>
      <style href="ui-token-budget" precedence="default">
        {css}
      </style>

      <header className="ui-tbg__head">
        <span className="ui-tbg__icon">{icon ?? <CoinIcon />}</span>
        <span className="ui-tbg__title" title={title}>
          {title}
        </span>
        {onAction && (
          <button type="button" className="ui-tbg__btn" onClick={onAction}>
            {actionLabel}
            <ArrowIcon />
          </button>
        )}
      </header>

      <div className="ui-tbg__panel">
        {/* The average, the limit on a hairline, and whether the runs stay under it */}
        <div className="ui-tbg__top">
          <span className="ui-tbg__value">
            {n ? formatTokens(avg) : "–"} <span className="ui-tbg__unit">avg / run</span>
          </span>
          <span className="ui-tbg__way" aria-hidden="true">
            {cap && (
              <span className="ui-tbg__pill">
                Limit<span className="ui-tbg__sep">·</span>
                <b>{formatTokens(cap)}</b>
              </span>
            )}
          </span>
          <span className="ui-tbg__state" data-over={over ? "" : undefined}>
            {!n ? "No runs yet" : !cap ? `${n} ${n === 1 ? "run" : "runs"}` : over ? `${over} over budget` : "All within budget"}
          </span>
        </div>

        {/* Every run as a bar – arrow keys walk them */}
        <div
          className="ui-tbg__chart"
          style={{ "--n": Math.max(1, n) } as CSSProperties}
          role="group"
          tabIndex={n ? 0 : -1}
          aria-label={`Tokens per run, ${n} ${n === 1 ? "run" : "runs"}${cap ? `, ${over} over the limit` : ""} – arrow keys show each one`}
          aria-describedby={pick ? tipId : undefined}
          onKeyDown={onKeyDown}
          onBlur={() => setActive(null)}
          onMouseLeave={() => setHover(null)}
          data-picking={pick ? "" : undefined}
        >
          {cap && (
            <span className="ui-tbg__axis" style={{ bottom: `${y(cap)}%` }} aria-hidden="true">
              {formatTokens(cap)}
            </span>
          )}
          <span className="ui-tbg__axis" data-zero="" aria-hidden="true">
            0
          </span>
          <div className="ui-tbg__plot">
            <div className="ui-tbg__bars">
              {cap && <span className="ui-tbg__limit" style={{ bottom: `${y(cap)}%` }} aria-hidden="true" />}
              {runs.map((r, i) => {
                const h = Math.max(y(r.tokens), 3);
                // Where the limit cuts the bar, from its bottom – the part above it is pink
                const cut = cap && r.tokens > cap ? (y(cap) / h) * 100 : 100;
                return (
                  <span
                    key={r.id}
                    className="ui-tbg__bar"
                    data-over={cut < 100 ? "" : undefined}
                    data-clip={r.tokens > top ? "" : undefined}
                    data-on={shown === i ? "" : undefined}
                    style={{ "--x": `${((i + 0.5) / n) * 100}%`, "--h": `${h}%`, "--cut": `${cut}%`, "--c": color(r), "--d": `${Math.max(0, i - n + 24) * 22}ms` } as CSSProperties}
                    onMouseEnter={() => setHover(i)}
                  />
                );
              })}
            </div>
            {pick && (
              <span
                id={tipId}
                role="tooltip"
                className="ui-tbg__tip"
                data-side={shown! > n / 2 ? "left" : "right"}
                style={{ "--x": `${((shown! + 0.5) / n) * 100}%`, "--y": `${Math.min(100, y(pick.tokens))}%`, "--c": color(pick) } as CSSProperties}
                key={pick.id}
              >
                <span className="ui-tbg__tip-head">
                  <i aria-hidden="true" />
                  <span dir="auto">{pick.label ?? `Run ${shown! + 1}`}</span>
                  {pickModel && <span className="ui-tbg__tip-muted"> · {pickModel.name}</span>}
                </span>
                <span className="ui-tbg__tip-row">
                  <span>Tokens</span>
                  <b>{formatTokens(pick.tokens)}</b>
                </span>
                {cap && pick.tokens > cap && (
                  <span className="ui-tbg__tip-row" data-over="">
                    <span>Over by</span>
                    <b>{formatTokens(pick.tokens - cap)}</b>
                  </span>
                )}
              </span>
            )}
          </div>
          {!n && <span className="ui-tbg__empty">No runs yet</span>}
        </div>

        {models.length > 0 && (
          <div className="ui-tbg__legend" aria-hidden="true">
            {/* Four models at most – the rest as a count, so none goes missing without a word */}
            <span className="ui-tbg__keys">
              {models.slice(0, models.length > 4 ? 3 : 4).map((m, i) => (
                <span key={m.id} style={{ "--c": m.color ?? PALETTE[i % PALETTE.length] } as CSSProperties} title={m.name}>
                  <i />
                  {m.name}
                </span>
              ))}
            </span>
            {models.length > 4 && <span className="ui-tbg__more">+{models.length - 3} more</span>}
          </div>
        )}
      </div>
    </div>
  );
}

const css = /* css */ `
/* Colors, sizes and motion as variables – override them on .ui-tbg – the classic style: a gray tray, a white card */
.ui-tbg {
  --ui-tbg-frame: var(--aui-subtle, #f0f0f0);
  --ui-tbg-card: #ffffff;
  --ui-tbg-strong: var(--aui-ink, #171717);
  --ui-tbg-ink: var(--aui-ink, #171717);
  --ui-tbg-text: var(--aui-muted, #6b6b6b);
  --ui-tbg-muted: var(--aui-muted, #8a8a8a);
  --ui-tbg-faint: var(--aui-placeholder, #b8b8b8);
  --ui-tbg-line: var(--aui-border, #ececec);
  --ui-tbg-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-tbg-pink: #ee3e9e;
  /* This card's accent for its icon – every agent chart card has one of its own */
  --ui-tbg-icon: #3db872;
  /* The models' colors, in order – pink stays for over the limit */
  --ui-tbg-c0: #5fc88a;
  --ui-tbg-c1: #14b3f0;
  --ui-tbg-c2: #a651f0;
  --ui-tbg-c3: #e8b000;
  --ui-tbg-c4: #0190fe;
  --ui-tbg-plain: rgba(0, 0, 0, 0.14);
  --ui-tbg-limit: color-mix(in srgb, #ee3e9e 50%, transparent);
  --ui-tbg-shadow: var(--aui-shadow-card, 0 0 0 1px #ececec, 0 1px 2px rgba(0, 0, 0, 0.04));
  --ui-tbg-pop: var(--aui-shadow-popover, 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 12px 28px -10px rgba(0, 0, 0, 0.18), 0 1px 2px rgba(0, 0, 0, 0.05));
  /* Every agent chart card has the same white card height, so they line up in a grid */
  --ui-tbg-panel: 150px;
  --ui-tbg-glide: 620ms;
  --ui-tbg-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  position: relative;
  box-sizing: border-box;
  display: grid;
  width: 100%;
  min-width: 0;
  padding: 4px;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-tbg-frame);
  container: ui-tbg / inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  font-weight: 400;
  line-height: 20px;
  letter-spacing: -0.006em;
  color: var(--ui-tbg-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-tbg *, .ui-tbg *::before, .ui-tbg *::after { box-sizing: border-box; }
:where(.ui-tbg) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-tbg button:focus-visible { outline: 2px solid var(--ui-tbg-focus); outline-offset: 2px; }
.ui-tbg svg { display: block; flex: none; }

/* ----- On the frame: a small mark, the title and Open – as in Run Transit ----- */
.ui-tbg__head { display: flex; align-items: center; gap: 10px; min-width: 0; height: 48px; padding: 0 10px 0 12px; }
.ui-tbg__icon { display: grid; flex: none; place-items: center; width: 28px; height: 28px; border-radius: 8px; background: var(--aui-surface, var(--ui-tbg-card)); box-shadow: var(--ui-tbg-shadow); color: var(--ui-tbg-icon); }
.ui-tbg__title { min-width: 0; overflow: hidden; font-size: 14px; font-weight: 600; color: var(--ui-tbg-strong); white-space: nowrap; text-overflow: ellipsis; }
.ui-tbg__btn { display: inline-flex; flex: none; align-items: center; gap: 6px; height: 28px; margin-left: auto; padding: 0 8px 0 10px; border-radius: 999px; background: var(--aui-surface, var(--ui-tbg-card)); box-shadow: var(--ui-tbg-shadow); font-size: 13px; font-weight: 500; color: var(--ui-tbg-strong); transition: background-color 160ms ease; }
.ui-tbg__btn svg { color: var(--ui-tbg-muted); transition: transform 200ms var(--ui-tbg-ease); }
.ui-tbg__btn:hover { background: color-mix(in srgb, var(--aui-surface, var(--ui-tbg-card)) 96%, var(--ui-tbg-strong)); }
.ui-tbg__btn:hover svg { transform: translateX(2px); }
.ui-tbg__btn:active { transform: scale(0.97); }

/* ----- The white card: the numbers on top, the runs, the legend ----- */
.ui-tbg__panel { display: grid; align-content: center; gap: 8px; min-width: 0; height: var(--ui-tbg-panel); padding: 0 18px; border-radius: calc(var(--aui-radius-lg, 16px) - 4px); background: var(--aui-surface, var(--ui-tbg-card)); box-shadow: var(--ui-tbg-shadow); }
.ui-tbg__top { display: grid; grid-template-columns: minmax(0, auto) minmax(40px, 1fr) minmax(0, auto); align-items: center; gap: 12px; min-width: 0; }
.ui-tbg__value { min-width: 0; overflow: hidden; font-size: 18px; font-weight: 600; line-height: 24px; letter-spacing: -0.2px; color: var(--ui-tbg-strong); font-variant-numeric: tabular-nums; white-space: nowrap; text-overflow: ellipsis; }
.ui-tbg__unit { font-size: 12px; font-weight: 400; letter-spacing: 0; color: var(--ui-tbg-muted); }
/* A hairline between the numbers, fading out at both of its ends, the limit on it */
.ui-tbg__way { position: relative; display: grid; place-items: center; min-width: 0; height: 24px; }
.ui-tbg__way::before { content: ""; position: absolute; inset: 50% 0 auto; height: 0.5px; background: linear-gradient(90deg, transparent, var(--ui-tbg-faint) 30%, var(--ui-tbg-faint) 70%, transparent); }
.ui-tbg__pill { position: relative; display: inline-flex; align-items: center; gap: 4px; max-width: 100%; height: 22px; padding: 0 8px; overflow: hidden; border-radius: 999px; background: var(--aui-surface, var(--ui-tbg-card)); box-shadow: var(--ui-tbg-shadow); font-size: 10px; font-weight: 500; line-height: 16px; letter-spacing: 0.5px; text-transform: uppercase; color: var(--ui-tbg-ink); white-space: nowrap; }
.ui-tbg__pill b { font-weight: 500; color: var(--ui-tbg-pink); font-variant-numeric: tabular-nums; }
.ui-tbg__sep { color: var(--ui-tbg-faint); }
.ui-tbg__state { min-width: 0; overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-tbg-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-tbg__state[data-over] { color: var(--ui-tbg-pink); }

/* The runs: the limit's number on the left, the bars right of it */
.ui-tbg__chart { position: relative; display: grid; min-width: 0; height: 56px; padding-left: 32px; border-radius: 6px; outline: none; }
.ui-tbg__chart:focus-visible { outline: 2px solid var(--ui-tbg-focus); outline-offset: 2px; }
.ui-tbg__axis { position: absolute; left: 0; width: 26px; font-size: 10px; line-height: 12px; color: var(--ui-tbg-pink); font-variant-numeric: tabular-nums; transform: translateY(50%); transition: bottom var(--ui-tbg-glide) var(--ui-tbg-ease); }
.ui-tbg__axis[data-zero] { bottom: 0; color: var(--ui-tbg-faint); }
.ui-tbg__plot { position: relative; height: 100%; }
/* The bars and the window over them – the window sits beside the faded bars, so the fade never cuts it */
.ui-tbg__bars { position: absolute; inset: 0; -webkit-mask-image: linear-gradient(90deg, transparent, #000 18px); mask-image: linear-gradient(90deg, transparent, #000 18px); }
.ui-tbg__limit { position: absolute; right: 0; left: 0; height: 1px; background: var(--ui-tbg-limit); transition: bottom var(--ui-tbg-glide) var(--ui-tbg-ease); }
.ui-tbg__bar {
  position: absolute;
  bottom: 0;
  left: var(--x);
  /* 5px, narrower when many runs share the width */
  width: min(5px, calc(100% / var(--n) * 0.55));
  height: var(--h);
  translate: -50% 0;
  border-radius: 2.5px 2.5px 1px 1px;
  /* The model's color up to the limit, pink above it */
  background: linear-gradient(to top, color-mix(in srgb, var(--c) 70%, transparent) var(--cut), var(--ui-tbg-pink) var(--cut));
  cursor: pointer;
  transform-origin: bottom;
  transition: left var(--ui-tbg-glide) var(--ui-tbg-ease), height var(--ui-tbg-glide) var(--ui-tbg-ease), opacity 200ms ease;
  animation: ui-tbg-grow 520ms var(--ui-tbg-ease) var(--d) both;
}
/* A bar past the top of the scale: cut, with a small break near its end */
.ui-tbg__bar[data-clip]::after { content: ""; position: absolute; top: 5px; right: -2px; left: -2px; height: 2px; background: var(--aui-surface, var(--ui-tbg-card)); transform: skewY(-20deg); }
.ui-tbg__bar[data-on] { background: linear-gradient(to top, var(--c) var(--cut), var(--ui-tbg-pink) var(--cut)); }
.ui-tbg__bar::before { content: ""; position: absolute; inset: -6px -4px 0; }
.ui-tbg__chart[data-picking] .ui-tbg__bar:not([data-on]) { opacity: 0.3; }
.ui-tbg__empty { position: absolute; inset: 0; display: grid; place-items: center; font-size: 12px; color: var(--ui-tbg-faint); }

/* The small window over a bar */
.ui-tbg__tip { position: absolute; z-index: 2; bottom: var(--y); left: var(--x); display: grid; gap: 2px; min-width: 132px; padding: 8px 10px; border-radius: 8px; background: var(--aui-overlay, var(--ui-tbg-card)); box-shadow: var(--ui-tbg-pop); font-size: 12px; line-height: 16px; pointer-events: none; transform: translate(10px, 50%); animation: ui-tbg-tip 160ms var(--ui-tbg-ease) both; }
.ui-tbg__tip[data-side="left"] { transform: translate(calc(-100% - 10px), 50%); }
.ui-tbg__tip-head { display: flex; align-items: center; gap: 6px; min-width: 0; font-weight: 500; color: var(--ui-tbg-ink); white-space: nowrap; }
.ui-tbg__tip-head > i { flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--c); }
.ui-tbg__tip-muted { font-weight: 400; color: var(--ui-tbg-muted); }
.ui-tbg__tip-row { display: flex; justify-content: space-between; gap: 12px; color: var(--ui-tbg-muted); }
.ui-tbg__tip-row b { font-weight: 500; color: var(--ui-tbg-ink); font-variant-numeric: tabular-nums; }
.ui-tbg__tip-row[data-over] b { color: var(--ui-tbg-pink); }

/* The models, small, under the runs */
.ui-tbg__legend { display: flex; gap: 0 16px; height: 16px; margin-top: 8px; overflow: hidden; padding-left: 32px; }
/* A long model name ends in an ellipsis; the count of the rest never gives way */
/* Keys that don't fit on the line wrap out of sight instead of squeezing into dots; the count stays */
.ui-tbg__keys { display: flex; flex-wrap: wrap; flex: 0 1 auto; min-width: 0; gap: 0 16px; height: 16px; overflow: hidden; }
.ui-tbg__keys > span, .ui-tbg__more { flex: none; max-width: 140px; overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-tbg-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-tbg__legend i { display: inline-block; width: 8px; height: 8px; margin-right: 6px; border-radius: 2px; background: var(--c); vertical-align: -0.5px; }
.ui-tbg__legend > .ui-tbg__more { color: var(--ui-tbg-faint); }

/* ----- Narrow: a little tighter – the card keeps its height ----- */
@container ui-tbg (max-width: 420px) {
  .ui-tbg__panel { padding: 0 14px; }
  .ui-tbg__value { font-size: 16px; line-height: 22px; }
  .ui-tbg__top { grid-template-columns: minmax(0, auto) minmax(0, 1fr); }
  .ui-tbg__way { display: none; }
  .ui-tbg__state { text-align: right; }
}

@keyframes ui-tbg-grow { from { opacity: 0; transform: scaleY(0.1); } }
@keyframes ui-tbg-tip { from { opacity: 0; } }

@media (prefers-reduced-motion: reduce) {
  .ui-tbg *, .ui-tbg *::before, .ui-tbg *::after { animation: none !important; transition: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-tbg {
  --ui-tbg-frame: var(--aui-subtle, #1a1a1c);
  --ui-tbg-card: #232326;
  --ui-tbg-strong: var(--aui-ink, #f5f5f5);
  --ui-tbg-ink: var(--aui-ink, #f0f0f0);
  --ui-tbg-text: var(--aui-muted, #a1a1a1);
  --ui-tbg-muted: var(--aui-muted, #8a8a8a);
  --ui-tbg-faint: var(--aui-placeholder, #5c5c5c);
  --ui-tbg-line: var(--aui-border, #2e2e31);
  --ui-tbg-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-tbg-pink: #f45cae;
  --ui-tbg-icon: #6fd398;
  --ui-tbg-c0: #6fd398;
  --ui-tbg-c1: #3cc2f4;
  --ui-tbg-c2: #b77cf5;
  --ui-tbg-c3: #f0c23a;
  --ui-tbg-c4: #2f9bff;
  --ui-tbg-plain: rgba(255, 255, 255, 0.2);
  --ui-tbg-limit: color-mix(in srgb, #f45cae 55%, transparent);
  --ui-tbg-shadow: var(--aui-shadow-card, 0 0 0 1px #2e2e31, 0 1px 2px rgba(0, 0, 0, 0.3));
  --ui-tbg-pop: var(--aui-shadow-popover, 0 0 0 0.5px rgba(255, 255, 255, 0.12), 0 12px 28px -10px rgba(0, 0, 0, 0.6));
}
`;
