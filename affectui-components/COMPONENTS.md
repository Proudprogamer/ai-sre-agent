# affectUI components

### Data Table
- Tier: Pro
- File path it installs to: components/ui/data-table.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type ClipboardEvent, type KeyboardEvent, type PointerEvent as ReactPointerEvent, type ReactNode, type RefObject } from "react";

/*
 * Data Table – a database-style table that works like a small spreadsheet, in a single self-contained file.
 * Select a cell or a range, edit in place, copy and paste with Excel or Sheets, undo, sort, and check rows.
 * The styles are injected below, so no extra files are needed.
 */

export type DataColumn = {
  key: string;
  label: string;
  icon?: ReactNode;
  /** title: logo and name · tag: colored pill with a picker · link: underlined URL · number · text */
  type?: "title" | "tag" | "link" | "number" | "text";
  /** Column width, any CSS length */
  width?: string;
  /** false makes the column read only – edits, pastes and clears skip it */
  editable?: boolean;
  /** Choices for a tag column – defaults to the tags already in the column */
  options?: string[];
  /** Shows the values of a number column, e.g. (n) => `$${n}` – defaults to grouped digits */
  format?: (value: number) => string;
};

export type DataRow = {
  id: string;
  /** Small logo in front of the title cell */
  logo?: ReactNode;
  [key: string]: ReactNode;
};

export type TagTone = "blue" | "violet" | "pink" | "green" | "amber" | "gray";

export type DataTableProps = {
  title: string;
  /** Icon in front of the title */
  icon?: ReactNode;
  columns: DataColumn[];
  rows: DataRow[];
  /** Tag colors by tag text – falls back to blue */
  tagTones?: Record<string, TagTone>;
  /** false turns the table read only (selection and copy still work) */
  editable?: boolean;
  /** Called with all rows after every edit, paste, clear, delete, undo or redo */
  onRowsChange?: (rows: DataRow[]) => void;
  onSelectionChange?: (ids: string[]) => void;
  className?: string;
};

type Cell = { r: number; c: number };
type Sort = { key: string; dir: "asc" | "desc" } | null;

// NaN and Infinity read as empty – a cell never shows "NaN"
const text = (v: ReactNode) => (typeof v === "string" ? v : typeof v === "number" && Number.isFinite(v) ? String(v) : "");
// Grouped digits with a real minus sign: 12,345,679 · 4.25 · −4,200 – cents only below 1,000
const short = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const full = new Intl.NumberFormat("en-US", { maximumFractionDigits: 10 });
const minus = (s: string) => s.replace(/^-/, "\u2212");
const formatNumber = (n: number) => minus((Math.abs(n) >= 1000 ? whole : short).format(n));
const letter = (c: number) => String.fromCharCode(65 + (c % 26));
const isMac = () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

/** Reads typed or pasted text for a column: numbers accept commas, spaces and currency signs */
function parse(value: string, column: DataColumn): string | number {
  const v = value.trim();
  if (column.type !== "number") return v;
  if (v === "") return "";
  // A real minus sign (−) counts as a minus too
  const signed = v.replace(/\u2212/g, "-");
  const n = Number(signed.replace(/[^\d.,-]/g, "").replace(/,/g, ""));
  return Number.isFinite(n) ? n : v;
}

const NO_TONES: Record<string, TagTone> = {};

export function DataTable({
  title,
  icon,
  columns,
  rows: initialRows,
  tagTones = NO_TONES,
  editable = true,
  onRowsChange,
  onSelectionChange,
  className,
}: DataTableProps) {
  const [rows, setRowsState] = useState(initialRows);
  const history = useRef<{ past: DataRow[][]; future: DataRow[][] }>({ past: [], future: [] });
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [sort, setSort] = useState<Sort>(null);
  const [active, setActiveState] = useState<Cell | null>(null);
  const [anchor, setAnchorState] = useState<Cell | null>(null);
  // The latest selection, readable right away – key presses can arrive faster than React re-renders
  const sel = useRef<{ active: Cell | null; anchor: Cell | null }>({ active: null, anchor: null });
  const setActive = (cell: Cell | null) => {
    sel.current.active = cell;
    setActiveState(cell);
  };
  const setAnchor = (cell: Cell | null) => {
    sel.current.anchor = cell;
    setAnchorState(cell);
  };
  const [editing, setEditing] = useState<{ cell: Cell; value: string } | null>(null);
  const [dragging, setDragging] = useState(false);
  const [, force] = useState(0);
  const gridRef = useRef<HTMLDivElement>(null);
  const morphRef = useSmoothHeight(gridRef);
  const added = useRef(0);

  // Rows as shown: sorted copy of the data, positions refer to this order
  const view = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    const dir = sort.dir === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const x = a[sort.key];
      const y = b[sort.key];
      if (text(x) === "") return 1;
      if (text(y) === "") return -1;
      if (col?.type === "number") return (Number(x) - Number(y)) * dir;
      return text(x).localeCompare(text(y), undefined, { numeric: true }) * dir;
    });
  }, [rows, sort, columns]);

  const canEdit = (c: number) => editable && columns[c]?.editable !== false;

  /** Every data change goes through here so it can be undone */
  const commitRows = (next: DataRow[]) => {
    history.current.past.push(rows);
    if (history.current.past.length > 100) history.current.past.shift();
    history.current.future = [];
    setRowsState(next);
    onRowsChange?.(next);
  };
  const undo = () => {
    const prev = history.current.past.pop();
    if (!prev) return;
    history.current.future.push(rows);
    setRowsState(prev);
    onRowsChange?.(prev);
  };
  const redo = () => {
    const next = history.current.future.pop();
    if (!next) return;
    history.current.past.push(rows);
    setRowsState(next);
    onRowsChange?.(next);
  };

  const range = useMemo(() => {
    if (!active) return null;
    const a = anchor ?? active;
    return {
      r1: Math.min(a.r, active.r),
      r2: Math.max(a.r, active.r),
      c1: Math.min(a.c, active.c),
      c2: Math.max(a.c, active.c),
    };
  }, [active, anchor]);

  /** Write values into a block of cells, starting at a cell – used by edit, paste and clear */
  const writeBlock = (start: Cell, matrix: string[][]) => {
    const updates = new Map<string, Record<string, string | number>>();
    matrix.forEach((line, dr) =>
      line.forEach((value, dc) => {
        const row = view[start.r + dr];
        const c = start.c + dc;
        const col = columns[c];
        if (!row || !col || !canEdit(c)) return;
        updates.set(row.id, { ...updates.get(row.id), [col.key]: parse(value, col) });
      }),
    );
    if (updates.size) commitRows(rows.map((row) => (updates.has(row.id) ? { ...row, ...updates.get(row.id) } : row)));
  };

  const select = (cell: Cell, extend = false) => {
    const r = Math.max(0, Math.min(view.length - 1, cell.r));
    const c = Math.max(0, Math.min(columns.length - 1, cell.c));
    if (!extend) setAnchor(null);
    else if (!sel.current.anchor) setAnchor(sel.current.active ?? { r, c });
    setActive({ r, c });
  };

  const startEdit = (cell: Cell, initial?: string) => {
    if (!canEdit(cell.c) || !view[cell.r]) return;
    setEditing({ cell, value: initial ?? text(view[cell.r][columns[cell.c].key]) });
  };
  const finishEdit = (save: boolean, move?: Cell, picked?: string) => {
    if (editing && save) {
      const value = picked ?? editing.value;
      const current = text(view[editing.cell.r]?.[columns[editing.cell.c].key]);
      if (value !== current) writeBlock(editing.cell, [[value]]);
    }
    setEditing(null);
    if (move) select(move);
    requestAnimationFrame(() => gridRef.current?.focus({ preventScroll: true }));
  };

  // Keep the active cell in view while moving with the keyboard
  useEffect(() => {
    if (!active) return;
    gridRef.current
      ?.querySelector(`[data-cell="${active.r}-${active.c}"]`)
      ?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [active]);

  // A drag selection ends wherever the pointer is released
  useEffect(() => {
    if (!dragging) return;
    const stop = () => setDragging(false);
    window.addEventListener("pointerup", stop);
    return () => window.removeEventListener("pointerup", stop);
  }, [dragging]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (editing) return;
    const mod = isMac() ? e.metaKey : e.ctrlKey;
    if (mod && e.key.toLowerCase() === "z") {
      e.preventDefault();
      return e.shiftKey ? redo() : undo();
    }
    if (mod && e.key.toLowerCase() === "y") {
      e.preventDefault();
      return redo();
    }
    if (mod && e.key.toLowerCase() === "a") {
      e.preventDefault();
      setAnchor({ r: 0, c: 0 });
      setActive({ r: view.length - 1, c: columns.length - 1 });
      return;
    }
    const current = sel.current.active;
    if (!current) {
      if (e.key.startsWith("Arrow") || e.key === "Enter") {
        e.preventDefault();
        select({ r: 0, c: 0 });
      }
      return;
    }
    const { r, c } = current;
    const jump = mod;
    const moves: Record<string, Cell> = {
      ArrowUp: { r: jump ? 0 : r - 1, c },
      ArrowDown: { r: jump ? view.length - 1 : r + 1, c },
      ArrowLeft: { r, c: jump ? 0 : c - 1 },
      ArrowRight: { r, c: jump ? columns.length - 1 : c + 1 },
      Home: { r: mod ? 0 : r, c: 0 },
      End: { r: mod ? view.length - 1 : r, c: columns.length - 1 },
    };
    if (moves[e.key]) {
      e.preventDefault();
      return select(moves[e.key], e.shiftKey);
    }
    if (e.key === "Tab") {
      e.preventDefault();
      return select({ r, c: c + (e.shiftKey ? -1 : 1) });
    }
    if (e.key === "Enter" || e.key === "F2") {
      e.preventDefault();
      return startEdit(current);
    }
    if (e.key === "Escape") return setAnchor(null);
    if ((e.key === "Delete" || e.key === "Backspace") && range) {
      e.preventDefault();
      const blank = Array.from({ length: range.r2 - range.r1 + 1 }, () =>
        Array.from({ length: range.c2 - range.c1 + 1 }, () => ""),
      );
      return writeBlock({ r: range.r1, c: range.c1 }, blank);
    }
    // Typing a character starts editing with it, like a spreadsheet
    if (e.key.length === 1 && !mod && !e.altKey && columns[c].type !== "tag") {
      e.preventDefault();
      startEdit(current, e.key);
    }
  };

  // Clipboard: tab separated values, the format Excel and Google Sheets use
  const rangeText = () => {
    if (!range) return "";
    return view
      .slice(range.r1, range.r2 + 1)
      .map((row) =>
        columns
          .slice(range.c1, range.c2 + 1)
          .map((col) => text(row[col.key]).replace(/[\t\n]/g, " "))
          .join("\t"),
      )
      .join("\n");
  };
  const onCopy = (e: ClipboardEvent) => {
    if (editing || !range) return;
    e.preventDefault();
    e.clipboardData.setData("text/plain", rangeText());
  };
  const onCut = (e: ClipboardEvent) => {
    if (editing || !range) return;
    onCopy(e);
    const blank = Array.from({ length: range.r2 - range.r1 + 1 }, () =>
      Array.from({ length: range.c2 - range.c1 + 1 }, () => ""),
    );
    writeBlock({ r: range.r1, c: range.c1 }, blank);
  };
  const onPaste = (e: ClipboardEvent) => {
    if (editing || !active) return;
    e.preventDefault();
    const raw = e.clipboardData.getData("text/plain").replace(/\r/g, "").replace(/\n$/, "");
    if (!raw) return;
    const matrix = raw.split("\n").map((line) => line.split("\t"));
    // One value pasted into a range fills the whole range
    if (matrix.length === 1 && matrix[0].length === 1 && range) {
      const fill = Array.from({ length: range.r2 - range.r1 + 1 }, () =>
        Array.from({ length: range.c2 - range.c1 + 1 }, () => matrix[0][0]),
      );
      return writeBlock({ r: range.r1, c: range.c1 }, fill);
    }
    writeBlock(range ? { r: range.r1, c: range.c1 } : active, matrix);
  };

  const toggleSort = (key: string) =>
    setSort((s) => (s?.key !== key ? { key, dir: "asc" } : s.dir === "asc" ? { key, dir: "desc" } : null));

  const updateChecked = (next: Set<string>) => {
    setChecked(next);
    onSelectionChange?.(rows.filter((r) => next.has(r.id)).map((r) => r.id));
  };
  const all = view.length > 0 && checked.size === view.length;
  const some = checked.size > 0 && !all;

  const addRow = () => {
    added.current += 1;
    const key = columns.find((c) => c.type === "title")?.key ?? columns[0].key;
    const row: DataRow = { id: `new-${added.current}`, [key]: "" };
    commitRows([...rows, row]);
    setSort(null);
    const cell = { r: rows.length, c: Math.max(0, columns.findIndex((c) => c.key === key)) };
    setActive(cell);
    setAnchor(null);
    setEditing({ cell, value: "" });
  };

  const deleteChecked = () => {
    commitRows(rows.filter((r) => !checked.has(r.id)));
    updateChecked(new Set());
    setActive(null);
    setAnchor(null);
  };

  const tagOptions = (col: DataColumn) =>
    col.options ?? [...new Set(rows.map((r) => text(r[col.key])).filter(Boolean))];

  // Footer summary: the active cell, or count and sum for a range – like the status bar of a spreadsheet
  const summary = (() => {
    if (!range || !active) return null;
    const cells = (range.r2 - range.r1 + 1) * (range.c2 - range.c1 + 1);
    if (cells === 1) return `${letter(active.c)}${active.r + 1}`;
    let filled = 0;
    let sum = 0;
    let numeric = false;
    for (let r = range.r1; r <= range.r2; r++)
      for (let c = range.c1; c <= range.c2; c++) {
        const v = view[r]?.[columns[c].key];
        if (text(v) !== "") filled++;
        if (columns[c].type === "number" && typeof v === "number") {
          numeric = true;
          sum += v;
        }
      }
    return `${filled.toLocaleString("en-US")} ${filled === 1 ? "value" : "values"}${numeric ? ` · Sum ${formatNumber(sum)}` : ""}`;
  })();

  // What a row can do – read through a ref, so rows that didn't change skip re-rendering (1,000 rows stay quick)
  const api = useRef<RowApi>(null!);
  api.current = {
    down: (e, r, c, isEditing) => {
      if (isEditing || e.button !== 0) return;
      if ((e.target as HTMLElement).closest("a")) return;
      e.preventDefault();
      gridRef.current?.focus({ preventScroll: true });
      if (editing) finishEdit(true);
      select({ r, c }, e.shiftKey);
      setDragging(true);
    },
    enter: (r, c) => {
      if (!dragging) return;
      if (!sel.current.anchor) setAnchor(sel.current.active);
      setActive({ r, c });
    },
    edit: (r, c) => startEdit({ r, c }),
    toggle: (id) => {
      const next = new Set(checked);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      updateChecked(next);
    },
    change: (value) => editing && setEditing({ cell: editing.cell, value }),
    done: (r, c, save, move, picked) =>
      finishEdit(save, move ? { r: r + (move === "down" ? 1 : 0), c: c + (move === "right" ? 1 : 0) } : undefined, picked),
    options: tagOptions,
  };
  const mod = isMac() ? "⌘" : "Ctrl";

  return (
    <>
      <style href="ui-data-table" precedence="default">
        {css}
      </style>
      <section className={["ui-dt", className].filter(Boolean).join(" ")} aria-label={title}>
        <header className="ui-dt__head">
          {icon && <span className="ui-dt__title-icon">{icon}</span>}
          <h3 className="ui-dt__title" title={title}>
            {title}
          </h3>
          {editable && (
            <div className="ui-dt__tools">
              <button
                type="button"
                className="ui-dt__tool"
                aria-label={`Undo (${mod} Z)`}
                title={`Undo · ${mod} Z`}
                disabled={!history.current.past.length}
                onClick={() => {
                  undo();
                  force((n) => n + 1);
                }}
              >
                <UndoIcon />
              </button>
              <button
                type="button"
                className="ui-dt__tool"
                aria-label={`Redo (${mod} Shift Z)`}
                title={`Redo · ${mod} ⇧ Z`}
                disabled={!history.current.future.length}
                onClick={() => {
                  redo();
                  force((n) => n + 1);
                }}
              >
                <RedoIcon />
              </button>
            </div>
          )}
        </header>

        <div className="ui-dt__card">
          <div className="ui-dt__morph" ref={morphRef}>
          <div
            ref={gridRef}
            className="ui-dt__scroll"
            role="grid"
            aria-label={title}
            aria-rowcount={view.length + 1}
            aria-multiselectable="true"
            tabIndex={0}
            onKeyDown={onKeyDown}
            onCopy={onCopy}
            onCut={onCut}
            onPaste={onPaste}
            data-dragging={dragging || undefined}
          >
            <table className="ui-dt__table" role="presentation">
              <colgroup>
                <col style={{ width: 44 }} />
                {columns.map((c) => (
                  <col key={c.key} style={c.width ? { width: c.width } : undefined} />
                ))}
              </colgroup>
              <thead>
                <tr role="row">
                  <th className="ui-dt__select" role="columnheader">
                    <Checkbox
                      checked={all}
                      mixed={some}
                      label="Select all rows"
                      onChange={() => updateChecked(all ? new Set() : new Set(view.map((r) => r.id)))}
                    />
                  </th>
                  {columns.map((col, c) => {
                    const dir = sort?.key === col.key ? sort.dir : null;
                    return (
                      <th
                        key={col.key}
                        role="columnheader"
                        aria-sort={dir === "asc" ? "ascending" : dir === "desc" ? "descending" : "none"}
                        data-type={col.type}
                        data-col-active={(range && c >= range.c1 && c <= range.c2) || undefined}
                      >
                        <button type="button" className="ui-dt__th" onClick={() => toggleSort(col.key)}>
                          {col.icon && <span className="ui-dt__col-icon">{col.icon}</span>}
                          <span className="ui-dt__th-label" title={col.label}>
                            {col.label}
                          </span>
                          <span className="ui-dt__sort" data-dir={dir ?? undefined} aria-hidden="true">
                            <SortIcon />
                          </span>
                        </button>
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {view.map((row, r) => {
                  const inRows = !!range && r >= range.r1 && r <= range.r2;
                  const editsHere = editing?.cell.r === r;
                  return (
                    <Row
                      key={row.id}
                      row={row}
                      r={r}
                      columns={columns}
                      tones={tagTones}
                      editable={editable}
                      checked={checked.has(row.id)}
                      activeC={active?.r === r ? active.c : -1}
                      c1={inRows ? range.c1 : -1}
                      c2={inRows ? range.c2 : -1}
                      editC={editsHere ? editing.cell.c : -1}
                      editValue={editsHere ? editing.value : ""}
                      api={api}
                    />
                  );
                })}
              </tbody>
            </table>
            {view.length === 0 && <p className="ui-dt__empty">No rows yet</p>}
          </div>
          </div>
        </div>

        <footer className="ui-dt__foot">
          {checked.size > 0 ? (
            <div className="ui-dt__bulk" role="status">
              <span>{checked.size.toLocaleString("en-US")} selected</span>
              {editable && (
                <button type="button" className="ui-dt__add ui-dt__add--danger" onClick={deleteChecked}>
                  <TrashIcon />
                  Delete
                </button>
              )}
              <button type="button" className="ui-dt__add" onClick={() => updateChecked(new Set())}>
                Clear
              </button>
            </div>
          ) : editable ? (
            <button type="button" className="ui-dt__add" onClick={addRow}>
              <PlusIcon />
              Add row
            </button>
          ) : (
            <span />
          )}
          <span className="ui-dt__summary" aria-live="polite">
            {summary ?? (editable ? "Double-click a cell to edit" : "")}
          </span>
        </footer>
      </section>
    </>
  );
}

type RowApi = {
  down: (e: ReactPointerEvent, r: number, c: number, isEditing: boolean) => void;
  enter: (r: number, c: number) => void;
  edit: (r: number, c: number) => void;
  toggle: (id: string) => void;
  change: (value: string) => void;
  done: (r: number, c: number, save: boolean, move?: "down" | "right", picked?: string) => void;
  options: (col: DataColumn) => string[];
};

/** One row – only re-renders when its data, check, selection or edit changes */
const Row = memo(function Row({
  row,
  r,
  columns,
  tones,
  editable,
  checked,
  activeC,
  c1,
  c2,
  editC,
  editValue,
  api,
}: {
  row: DataRow;
  r: number;
  columns: DataColumn[];
  tones: Record<string, TagTone>;
  editable: boolean;
  checked: boolean;
  activeC: number;
  c1: number;
  c2: number;
  editC: number;
  editValue: string;
  api: RefObject<RowApi>;
}) {
  const titleKey = columns.find((x) => x.type === "title")?.key ?? columns[0].key;
  return (
    <tr role="row" data-selected={checked || undefined}>
      <td className="ui-dt__select" role="gridcell">
        <Checkbox checked={checked} label={`Select ${text(row[titleKey]) || "row"}`} onChange={() => api.current.toggle(row.id)} />
      </td>
      {columns.map((col, c) => {
        const isActive = activeC === c;
        const isEditing = editC === c;
        const inRange = c >= c1 && c <= c2;
        return (
          <td
            key={col.key}
            role="gridcell"
            data-cell={`${r}-${c}`}
            data-type={col.type}
            data-active={isActive || undefined}
            data-in-range={(inRange && !isActive) || undefined}
            data-editing={isEditing || undefined}
            aria-selected={inRange}
            aria-readonly={!(editable && col.editable !== false) || undefined}
            onPointerDown={(e) => api.current.down(e, r, c, isEditing)}
            onPointerEnter={() => api.current.enter(r, c)}
            onDoubleClick={() => api.current.edit(r, c)}
          >
            {isEditing ? (
              <Editor
                column={col}
                value={editValue}
                options={col.type === "tag" ? api.current.options(col) : undefined}
                onChange={(value) => api.current.change(value)}
                onDone={(save, move, picked) => api.current.done(r, c, save, move, picked)}
              />
            ) : (
              <Value column={col} row={row} tone={tones} />
            )}
          </td>
        );
      })}
    </tr>
  );
});

function Value({ column, row, tone }: { column: DataColumn; row: DataRow; tone: Record<string, TagTone> }) {
  const value = row[column.key];
  if (column.type === "title") {
    return (
      <span className="ui-dt__name">
        {row.logo ? <span className="ui-dt__logo">{row.logo}</span> : <span className="ui-dt__logo ui-dt__logo--empty" />}
        <span className="ui-dt__name-text" data-empty={text(value) === "" || undefined} dir="auto" title={text(value) || undefined}>
          {text(value) || "Untitled"}
        </span>
      </span>
    );
  }
  if (text(value) === "") return null;
  if (column.type === "tag") {
    return (
      <span className="ui-dt__tag" data-tone={tone[text(value)] ?? "blue"} dir="auto" title={text(value)}>
        {value}
      </span>
    );
  }
  if (column.type === "link") {
    const href = /^https?:\/\//.test(text(value)) ? text(value) : `https://${text(value)}`;
    return (
      <a className="ui-dt__link" href={href} target="_blank" rel="noreferrer" tabIndex={-1} title={href}>
        {text(value).replace(/^https?:\/\//, "")}
      </a>
    );
  }
  if (column.type === "number" && typeof value === "number") {
    // A custom format that throws falls back to the default
    let n: string;
    try {
      n = column.format ? String(column.format(value)) : formatNumber(value);
    } catch {
      n = formatNumber(value);
    }
    return (
      <span className="ui-dt__text" title={minus(full.format(value))}>
        {n}
      </span>
    );
  }
  return (
    <span className="ui-dt__text" dir="auto" title={text(value) || undefined}>
      {value}
    </span>
  );
}

/** In-place editor: a text field, or a list of choices for tag columns */
function Editor({
  column,
  value,
  options,
  onChange,
  onDone,
}: {
  column: DataColumn;
  value: string;
  options?: string[];
  onChange: (value: string) => void;
  onDone: (save: boolean, move?: "down" | "right", picked?: string) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus();
    const end = el.value.length;
    el.setSelectionRange(end, end);
  }, []);

  if (options) return <TagPicker label={column.label} value={value} options={options} onChange={onChange} onDone={onDone} />;

  return (
    <input
      ref={ref}
      className="ui-dt__input"
      value={value}
      inputMode={column.type === "number" ? "decimal" : undefined}
      aria-label={column.label}
      onChange={(e) => onChange(e.target.value)}
      onBlur={() => onDone(true)}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          onDone(true, "down");
        } else if (e.key === "Tab") {
          e.preventDefault();
          onDone(true, "right");
        } else if (e.key === "Escape") {
          e.preventDefault();
          onDone(false);
        }
      }}
    />
  );
}

/**
 * Tag choices for a cell. Drawn in a fixed layer lined up with the cell, so neither the scrolling table nor the
 * rounded card can cut it off – it may overlap the gray footer or anything below. Opens upwards when there's
 * no room below, follows the cell on scroll and resize.
 */
function TagPicker({
  label,
  value,
  options,
  onChange,
  onDone,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
  onDone: (save: boolean, move?: "down" | "right", picked?: string) => void;
}) {
  const anchorRef = useRef<HTMLSpanElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; width: number } | null>(null);

  useLayoutEffect(() => {
    const place = () => {
      const cell = anchorRef.current?.closest("td");
      const menu = menuRef.current;
      if (!cell || !menu) return;
      const box = cell.getBoundingClientRect();
      const height = menu.offsetHeight;
      const below = window.innerHeight - box.top - 4;
      const top = below >= height + 8 ? box.top + 4 : Math.max(8, box.bottom - 4 - height);
      setPos({ left: box.left + 6, top, width: Math.max(box.width - 12, 160) });
    };
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, []);

  // A click anywhere else keeps the cell as it was
  useEffect(() => {
    const away = (e: PointerEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) onDone(false);
    };
    window.addEventListener("pointerdown", away, true);
    return () => window.removeEventListener("pointerdown", away, true);
  }, [onDone]);

  return (
    <span ref={anchorRef} className="ui-dt__picker-anchor">
      <div
        ref={menuRef}
        className="ui-dt__picker"
        role="listbox"
        aria-label={label}
        style={pos ? { left: pos.left, top: pos.top, minWidth: pos.width } : { visibility: "hidden" }}
      >
        {options.map((o) => (
          <button
            key={o}
            type="button"
            role="option"
            aria-selected={o === value}
            className="ui-dt__option"
            autoFocus={o === value || (!value && o === options[0])}
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => {
              onChange(o);
              onDone(true, undefined, o);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onDone(false);
              const items = [...(e.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>("button") ?? [])];
              const i = items.indexOf(e.currentTarget);
              if (e.key === "ArrowDown") items[Math.min(items.length - 1, i + 1)]?.focus();
              if (e.key === "ArrowUp") items[Math.max(0, i - 1)]?.focus();
              if (e.key.startsWith("Arrow")) e.preventDefault();
            }}
          >
            {o}
          </button>
        ))}
      </div>
    </span>
  );
}

function Checkbox({
  checked,
  mixed,
  label,
  onChange,
}: {
  checked: boolean;
  mixed?: boolean;
  label: string;
  onChange: () => void;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={mixed ? "mixed" : checked}
      aria-label={label}
      className="ui-dt__check"
      onPointerDown={(e) => e.stopPropagation()}
      onClick={onChange}
    >
      <svg viewBox="0 0 16 16" aria-hidden="true">
        {mixed ? <path d="M4.5 8h7" /> : <path d="m4.25 8.25 2.5 2.5 5-5.5" />}
      </svg>
    </button>
  );
}

/* ---------- Icons ---------- */

const PlusIcon = () => (
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
    <path d="M8 3v10M3 8h10" />
  </svg>
);
const TrashIcon = () => (
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5" />
  </svg>
);
const UndoIcon = () => (
  <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5.5 3.5 2.5 6.5l3 3M2.5 6.5h7a4 4 0 0 1 0 8H7" />
  </svg>
);
const RedoIcon = () => (
  <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="m10.5 3.5 3 3-3 3M13.5 6.5h-7a4 4 0 0 0 0 8H9" />
  </svg>
);
const SortIcon = () => (
  <svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 2.5v7M3.5 7l2.5 2.5L8.5 7" />
  </svg>
);

const col = (d: string) => (
  <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={d} />
  </svg>
);
export const TextColumnIcon = () => col("M3 4h10M3 7h10M3 10h10M3 13h6");
export const TagColumnIcon = () => col("M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 9h4v4H9z");
export const LinkColumnIcon = () => col("M6.5 9.5l3-3M7.25 4.75l1-1a2.5 2.5 0 0 1 3.5 3.5l-1 1M8.75 11.25l-1 1a2.5 2.5 0 0 1-3.5-3.5l1-1");
export const NumberColumnIcon = () => col("M6 2.5 4.5 13.5M11.5 2.5 10 13.5M2.5 6h11M2 10.5h11");
export const DateColumnIcon = () => col("M3 4.5h10v9H3zM3 7.5h10M6 2.5v3M10 2.5v3");

/**
 * Lets a box glide to the height of its content instead of jumping: the outer box follows the inner one
 * with a height transition whenever the content grows or shrinks.
 */
function useSmoothHeight(inner: RefObject<HTMLElement | null>) {
  const outer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const o = outer.current;
    const i = inner.current;
    if (!o || !i) return;
    const sync = () => {
      o.style.height = `${i.offsetHeight}px`;
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(i);
    // Transitions switch on after the first measurement, so the first render doesn't animate
    const frame = requestAnimationFrame(() => o.setAttribute("data-smooth", ""));
    return () => {
      ro.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [inner]);
  return outer;
}

/* ---------- Styles ---------- */

const css = /* css */ `
.ui-dt {
  --ui-dt-card: var(--aui-surface, #ffffff);
  --ui-dt-line: #ececec;
  --ui-dt-grid: #f0f0f0;
  --ui-dt-ink: var(--aui-ink, #171717);
  --ui-dt-text: var(--aui-ink, #404040);
  --ui-dt-muted: var(--aui-muted, #8f8f8f);
  --ui-dt-faint: var(--aui-placeholder, #b5b5b5);
  --ui-dt-hover: var(--aui-subtle, #fafafa);
  --ui-dt-selected: #f5f8ff;
  --ui-dt-accent: var(--aui-blue, #4fb0fe);
  --ui-dt-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-dt-range: color-mix(in srgb, var(--aui-blue, #0190fe) 7%, transparent);
  --ui-dt-tray: var(--aui-subtle, #f0f0f0);
  --ui-dt-accent-ink: var(--aui-blue, #4fb0fe);
  --ui-dt-border: var(--aui-border, #e5e5e5);
  --ui-dt-col-active: #fafbff;
  --ui-dt-th-hover: var(--aui-subtle, #f6f6f6);
  --ui-dt-active-blur: #a9d9ff;
  --ui-dt-edit: var(--aui-surface, #fff);
  --ui-dt-pop: var(--aui-overlay, #fff);
  --ui-dt-pop-ring: var(--aui-border, #e5e5e5);
  --ui-dt-option-hover: var(--aui-subtle, #f5f5f5);
  --ui-dt-check-bg: var(--aui-surface, #fff);
  --ui-dt-check-border: var(--aui-border-strong, #d4d4d4);
  --ui-dt-check-border-hover: #a3a3a3;
  --ui-dt-check-mark: var(--aui-on-primary, #fff);
  --ui-dt-underline: #d4d4d4;
  --ui-dt-wash: var(--aui-subtle, rgba(0, 0, 0, 0.05));
  --ui-dt-wash-soft: var(--aui-subtle, rgba(0, 0, 0, 0.04));
  --ui-dt-danger: var(--aui-red, #f04438);
  --ui-dt-danger-hover: var(--aui-red, #f04438);
  --ui-dt-danger-wash: color-mix(in srgb, var(--aui-red, #f04438) 8%, transparent);
  --ui-dt-card-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
  --ui-dt-pop-shadow: 0 10px 28px -8px rgba(0, 0, 0, 0.18);
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  /* Like the Chat Composer: a gray tray with the title, the white table card sits on top of it */
  background: var(--ui-dt-tray);
  /* The gray tray frames the white card on every side */
  padding: 6px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 6px);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  color: var(--ui-dt-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-dt *, .ui-dt *::before, .ui-dt *::after { box-sizing: border-box; }
.ui-dt button { margin: 0; font: inherit; color: inherit; cursor: pointer; }

.ui-dt__head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px 8px 18px;
  min-height: 46px;
}
.ui-dt__title {
  margin: 0;
  font-size: 15px;
  font-weight: 500;
  line-height: 22px;
  letter-spacing: -0.01em;
}
.ui-dt__title-icon { display: grid; }
.ui-dt__title-icon svg { width: 18px; height: 18px; }
.ui-dt__tools {
  display: flex;
  gap: 2px;
  margin-left: auto;
}
.ui-dt__tool {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: transparent;
  color: var(--ui-dt-text) !important;
  transition: background-color 140ms ease, opacity 140ms ease;
}
.ui-dt__tool:hover:not(:disabled) { background: var(--ui-dt-wash); }
.ui-dt__tool:disabled { opacity: 0.35; cursor: default; }
.ui-dt__tool:focus-visible { outline: 2px solid var(--ui-dt-focus); outline-offset: 2px; }

.ui-dt__card {
  overflow: hidden;
  background: var(--ui-dt-card);
  border: 1px solid var(--ui-dt-border);
  border-radius: var(--aui-radius-lg, 16px);
  box-shadow: var(--ui-dt-card-shadow);
}
.ui-dt__scroll {
  overflow-x: auto;
  scrollbar-width: thin;
  outline: none;
}
.ui-dt__scroll[data-dragging] { cursor: cell; user-select: none; }

.ui-dt__table {
  width: 100%;
  min-width: 640px;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: 14px;
  line-height: 20px;
}
/* Every row is 44px high and the selection column 44px wide, so its cells are squares */
.ui-dt__table th,
.ui-dt__table td {
  position: relative;
  height: 44px;
  padding: 0 14px;
  border-top: 1px solid var(--aui-border, var(--ui-dt-grid));
  border-left: 1px solid var(--aui-border, var(--ui-dt-grid));
  text-align: left;
  vertical-align: middle;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ui-dt__table th:first-child,
.ui-dt__table td:first-child { border-left: 0; }
.ui-dt__table th {
  padding: 0 6px;
  font-weight: 450;
  color: var(--ui-dt-muted);
  border-top: 0;
  transition: background-color 140ms ease;
}
.ui-dt__table th[data-col-active] { background: var(--ui-dt-col-active); }
.ui-dt__th {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 32px;
  padding: 0 8px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: transparent;
  color: inherit !important;
  text-align: left;
  transition: background-color 140ms ease, color 140ms ease;
}
.ui-dt__th:hover { background: var(--ui-dt-th-hover); color: var(--ui-dt-text) !important; }
.ui-dt__th:focus-visible { outline: 2px solid var(--ui-dt-focus); outline-offset: -2px; }
.ui-dt__th-label { overflow: hidden; text-overflow: ellipsis; }
.ui-dt__col-icon { display: grid; color: var(--ui-dt-faint); }
.ui-dt__sort {
  display: grid;
  margin-left: auto;
  color: var(--ui-dt-faint);
  opacity: 0;
  transition: opacity 140ms ease, transform 220ms var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
}
.ui-dt__th:hover .ui-dt__sort { opacity: 1; }
.ui-dt__sort[data-dir] { opacity: 1; color: var(--ui-dt-accent-ink); }
.ui-dt__sort[data-dir="asc"] { transform: rotate(180deg); }

/* Selection column: one checkbox per row, centered */
.ui-dt__table .ui-dt__select { padding: 0; text-align: center; }
.ui-dt__select .ui-dt__check { margin: 0 auto; }

.ui-dt__table tbody tr { transition: background-color 140ms ease; }
.ui-dt__table tbody tr:hover { background: var(--ui-dt-hover); }
.ui-dt__table tbody tr[data-selected] { background: var(--ui-dt-selected); }

/* Cell selection: a blue frame on the active cell, a soft tint on the rest of the range */
.ui-dt__table td[data-cell] { cursor: cell; }
.ui-dt__table td[data-in-range] { background: var(--ui-dt-range); }
.ui-dt__table td[data-active]::after {
  content: "";
  position: absolute;
  inset: 0;
  border: 2px solid var(--ui-dt-accent);
  border-radius: 3px;
  pointer-events: none;
}
.ui-dt__scroll:not(:focus-within) td[data-active]::after { border-color: var(--ui-dt-active-blur); }
.ui-dt__table td[data-editing] {
  padding: 0;
  overflow: visible;
  background: var(--ui-dt-edit);
}

.ui-dt__input {
  width: 100%;
  height: 100%;
  padding: 0 14px;
  border: 0;
  outline: none;
  background: transparent;
  font: inherit;
  color: var(--ui-dt-ink);
}
.ui-dt__table td[data-type="number"] .ui-dt__input { font-variant-numeric: tabular-nums; }

/* Tag picker: a fixed layer lined up with the cell, above the card and the gray footer */
.ui-dt__picker-anchor { display: block; }
.ui-dt__picker {
  position: fixed;
  z-index: 50;
  display: grid;
  gap: 2px;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) - 4px);
  background: var(--ui-dt-pop);
  box-shadow: var(--aui-shadow-popover, 0 0 0 1px var(--ui-dt-pop-ring), var(--ui-dt-pop-shadow));
  animation: ui-dt-drop 180ms var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
}
.ui-dt__option {
  height: 30px;
  padding: 0 10px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: transparent;
  font-size: 13px !important;
  text-align: left;
  color: var(--ui-dt-text) !important;
}
.ui-dt__option:hover,
.ui-dt__option:focus-visible { background: var(--ui-dt-option-hover); outline: none; }
.ui-dt__option[aria-selected="true"] { color: var(--ui-dt-accent-ink) !important; font-weight: 500; }

.ui-dt__name {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.ui-dt__name-text { overflow: hidden; text-overflow: ellipsis; color: var(--ui-dt-ink); }
.ui-dt__name-text[data-empty] { color: var(--ui-dt-faint); }
.ui-dt__logo {
  display: grid;
  place-items: center;
  flex: none;
  width: 18px;
  height: 18px;
}
.ui-dt__logo svg { width: 100%; height: 100%; }
.ui-dt__logo--empty { border-radius: 5px; background: var(--ui-dt-grid); }

.ui-dt__check {
  display: grid;
  place-items: center;
  flex: none;
  width: 16px;
  height: 16px;
  padding: 0;
  border: 1px solid var(--ui-dt-check-border);
  border-radius: 5px;
  background: var(--ui-dt-check-bg);
  transition: background-color 140ms ease, border-color 140ms ease;
}
.ui-dt__check:hover { border-color: var(--ui-dt-check-border-hover); }
.ui-dt__check:focus-visible { outline: 2px solid var(--ui-dt-focus); outline-offset: 2px; }
.ui-dt__check svg {
  width: 12px;
  height: 12px;
  fill: none;
  stroke: var(--ui-dt-check-mark);
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0;
  transform: scale(0.6);
  transition: opacity 140ms ease, transform 220ms cubic-bezier(0.34, 1.56, 0.64, 1);
}
.ui-dt__check[aria-checked="true"],
.ui-dt__check[aria-checked="mixed"] { background: var(--aui-primary, var(--ui-dt-ink)); border-color: var(--aui-primary, var(--ui-dt-ink)); }
.ui-dt__check[aria-checked="true"] svg,
.ui-dt__check[aria-checked="mixed"] svg { opacity: 1; transform: none; }

/* Tags: soft fill with a hairline in the same hue */
.ui-dt__tag {
  display: inline-block;
  max-width: 100%;
  padding: 2px 9px;
  border-radius: var(--aui-radius-sm, 7px);
  font-size: 13px;
  font-weight: 450;
  line-height: 20px;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: middle;
}
.ui-dt__tag[data-tone="blue"] { background: #eef7ff; color: var(--aui-blue, #4fb0fe); box-shadow: inset 0 0 0 1px #dcefff; }
.ui-dt__tag[data-tone="violet"] { background: #f4f0ff; color: var(--aui-purple, #a651f0); box-shadow: inset 0 0 0 1px #eee3fb; }
.ui-dt__tag[data-tone="pink"] { background: #fff0f6; color: #c21f78; box-shadow: inset 0 0 0 1px #fce1f0; }
.ui-dt__tag[data-tone="green"] { background: #eef9f3; color: var(--aui-success, #1e8a4f); box-shadow: inset 0 0 0 1px #d7f0e1; }
.ui-dt__tag[data-tone="amber"] { background: #fff4e8; color: var(--aui-warning, #b25e00); box-shadow: inset 0 0 0 1px #f8eecd; }
.ui-dt__tag[data-tone="gray"] { background: #f5f5f5; color: #525252; box-shadow: inset 0 0 0 1px #ebebeb; }

.ui-dt__link {
  color: var(--ui-dt-text);
  text-decoration: underline;
  text-decoration-color: var(--ui-dt-underline);
  text-underline-offset: 3px;
  transition: text-decoration-color 140ms ease, color 140ms ease;
}
.ui-dt__link:hover { color: var(--ui-dt-ink); text-decoration-color: currentColor; }
.ui-dt__text { color: var(--ui-dt-text); font-variant-numeric: tabular-nums; }
.ui-dt__empty {
  margin: 0;
  padding: 24px;
  font-size: 14px;
  text-align: center;
  color: var(--ui-dt-muted);
}

/* Gray extension under the card: add row or bulk actions on the left, the selection summary on the right */
.ui-dt__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 44px;
  padding: 6px 16px 7px 8px;
}
.ui-dt__bulk {
  display: flex;
  align-items: center;
  gap: 4px;
  padding-left: 10px;
  font-size: 14px;
  font-weight: 500;
}
.ui-dt__bulk > span { margin-right: 6px; }
.ui-dt__add {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 10px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: none;
  font-size: 14px;
  color: var(--ui-dt-muted) !important;
  transition: background-color 140ms ease, color 140ms ease;
}
.ui-dt__add:hover { background: var(--ui-dt-wash-soft); color: var(--ui-dt-ink) !important; }
.ui-dt__add--danger { color: var(--ui-dt-danger) !important; }
.ui-dt__add--danger:hover { background: var(--ui-dt-danger-wash); color: var(--ui-dt-danger-hover) !important; }
.ui-dt__add:focus-visible { outline: 2px solid var(--ui-dt-focus); outline-offset: 2px; }
.ui-dt__summary {
  overflow: hidden;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--ui-dt-muted);
}

@keyframes ui-dt-drop {
  from { opacity: 0; transform: translateY(-4px) scale(0.98); }
}

@media (prefers-reduced-motion: reduce) {
  .ui-dt__table tbody tr, .ui-dt__check, .ui-dt__check svg, .ui-dt__sort { transition: none; }
  .ui-dt__picker { animation: none; }
}

/* Height changes glide instead of jumping */
.ui-dt__morph { overflow: hidden; }
.ui-dt__morph[data-smooth] { transition: height 380ms var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1)); }
@media (prefers-reduced-motion: reduce) { .ui-dt__morph[data-smooth] { transition: none; } }

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html>.
   The fixed tag picker stays inside .ui-dt in the DOM, so it inherits these values too. */

/* Text fields: no focus box while typing – also against global :focus-visible rules of the host page */
.ui-dt input:not([type="checkbox"]):not([type="radio"]):focus-visible,
.ui-dt textarea:focus-visible,
.ui-dt [contenteditable]:focus-visible { outline: none; }
:where(.dark, [data-theme="dark"]) .ui-dt {
  --ui-dt-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-dt-card: var(--aui-surface, #232326);
  --ui-dt-line: rgba(255, 255, 255, 0.08);
  --ui-dt-grid: rgba(255, 255, 255, 0.07);
  --ui-dt-ink: var(--aui-ink, #ededed);
  --ui-dt-text: var(--aui-ink, #c4c4c4);
  --ui-dt-muted: var(--aui-muted, #8f8f8f);
  --ui-dt-faint: var(--aui-placeholder, #6b6b70);
  --ui-dt-hover: var(--aui-subtle, rgba(255, 255, 255, 0.03));
  --ui-dt-selected: color-mix(in srgb, var(--aui-blue, #4fb0fe) 12%, transparent);
  --ui-dt-range: color-mix(in srgb, var(--aui-blue, #4fb0fe) 16%, transparent);
  --ui-dt-tray: var(--aui-subtle, #161618);
  --ui-dt-accent-ink: var(--aui-info, #4fb0fe);
  --ui-dt-border: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-dt-col-active: color-mix(in srgb, var(--aui-blue, #4fb0fe) 8%, transparent);
  --ui-dt-th-hover: var(--aui-subtle, rgba(255, 255, 255, 0.06));
  --ui-dt-active-blur: color-mix(in srgb, var(--aui-blue, #4fb0fe) 55%, transparent);
  --ui-dt-edit: var(--aui-surface, #2a2a2d);
  --ui-dt-pop: var(--aui-overlay, #2a2a2d);
  --ui-dt-pop-ring: var(--aui-border, rgba(255, 255, 255, 0.1));
  --ui-dt-option-hover: var(--aui-subtle, #313135);
  --ui-dt-check-bg: var(--aui-surface, #2a2a2d);
  --ui-dt-check-border: var(--aui-border-strong, rgba(255, 255, 255, 0.2));
  --ui-dt-check-border-hover: rgba(255, 255, 255, 0.36);
  --ui-dt-check-mark: var(--aui-on-primary, #121213);
  --ui-dt-underline: rgba(255, 255, 255, 0.22);
  --ui-dt-wash: var(--aui-subtle, rgba(255, 255, 255, 0.06));
  --ui-dt-wash-soft: var(--aui-subtle, rgba(255, 255, 255, 0.06));
  --ui-dt-danger: var(--aui-red, #ff6b5f);
  --ui-dt-danger-hover: var(--aui-danger, #ff8a7a);
  --ui-dt-danger-wash: color-mix(in srgb, var(--aui-red, #ff6b5f) 14%, transparent);
  --ui-dt-card-shadow: 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-dt-pop-shadow: 0 12px 30px -8px rgba(0, 0, 0, 0.55);
}
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="blue"] { background: color-mix(in srgb, var(--aui-blue, #4fb0fe) 16%, transparent); color: #8bcbfe; box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--aui-blue, #4fb0fe) 28%, transparent); }
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="violet"] { background: color-mix(in srgb, var(--aui-purple, #b98af0) 18%, transparent); color: var(--aui-purple, #b98af0); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--aui-purple, #b98af0) 30%, transparent); }
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="pink"] { background: color-mix(in srgb, var(--aui-pink, #f06db5) 16%, transparent); color: var(--aui-pink, #f06db5); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--aui-pink, #f06db5) 28%, transparent); }
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="green"] { background: color-mix(in srgb, var(--aui-green, #7dcf9f) 14%, transparent); color: var(--aui-green, #5fc88a); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--aui-green, #7dcf9f) 26%, transparent); }
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="amber"] { background: color-mix(in srgb, var(--aui-amber, #e6c24d) 14%, transparent); color: var(--aui-amber, #e6c24d); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--aui-amber, #e6c24d) 26%, transparent); }
:where(.dark, [data-theme="dark"]) .ui-dt__tag[data-tone="gray"] { background: #2a2a2d; color: #c4c4c4; box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.08); }
`;
```

### Badge
- Tier: Free
- File path it installs to: components/ui/badge.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { createElement, type ComponentPropsWithRef, type ReactNode } from "react";

/*
 * Badge – a single self-contained file.
 * A small status pill – the one place a status gets its color: a soft tint with matching text, a leading dot or icon,
 * a live dot that pulses softly while something runs, or a round count like 3 or 99+.
 * The styles are injected below, so no extra files are needed.
 */

/** An icon from Hugeicons (e.g. `import { Clock01Icon } from "@hugeicons/core-free-icons"`) – drawn inline */
export type HugeIcon = readonly (readonly [string, { readonly [key: string]: string | number }])[];

export type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger" | "purple";

export type BadgeProps = ComponentPropsWithRef<"span"> & {
  /** neutral: gray, the default · info: blue, running · success: green, done · warning: orange, needs you · danger: red, failed · purple: a kind, like Beta */
  tone?: BadgeTone;
  /** sm: 20px high, 11px text · md: 22px high, 12px text */
  size?: "sm" | "md";
  /** A small dot in the tone's color before the text */
  dot?: boolean;
  /** The dot pulses softly – for running, live and recording states */
  live?: boolean;
  /** An icon before the text: any element (an inline SVG) or a Hugeicons icon object */
  icon?: ReactNode | HugeIcon;
  /** Makes it a round count: the number in place of the text, "99+" above max */
  count?: number;
  /** The highest count shown in full – above it the badge reads max+ */
  max?: number;
};

export function Badge({ tone = "neutral", size = "sm", dot, live, icon, count, max = 99, className, children, ...rest }: BadgeProps) {
  // Unknown values fall back to the defaults instead of an unstyled badge
  const hue = TONES.includes(tone) ? tone : "neutral";
  const scale = size === "md" ? "md" : "sm";
  const isCount = typeof count === "number" && Number.isFinite(count);
  const lead = isCount ? null : live || dot ? "dot" : icon != null && icon !== false ? "icon" : null;
  // Nothing to say – no text, no count, no mark: no empty pill either (e.g. count={NaN} from missing data)
  const empty = !isCount && !lead && (children == null || children === false || children === "");
  if (empty) return null;

  return (
    <>
      {/* React 19 hoists this into <head> once, no matter how many badges render */}
      <style href="ui-badge" precedence="default">
        {css}
      </style>
      <span
        className={["ui-bdg", className].filter(Boolean).join(" ")}
        data-tone={hue}
        data-size={scale}
        data-count={isCount ? "" : undefined}
        data-lead={lead ?? undefined}
        {...rest}
      >
        {lead === "dot" && <span className="ui-bdg__dot" data-live={live ? "" : undefined} aria-hidden="true" />}
        {lead === "icon" && (
          <span className="ui-bdg__icon" aria-hidden="true">
            <Glyph icon={icon} />
          </span>
        )}
        {isCount ? formatCount(count, max) : <span className="ui-bdg__label">{children}</span>}
      </span>
    </>
  );
}

const TONES: BadgeTone[] = ["neutral", "info", "success", "warning", "danger", "purple"];

/** 7 · 1,234 · 99+ – whole numbers, never below zero, in the reader's own digits */
const formatCount = (count: number, max: number) => {
  const n = Math.max(0, Math.floor(count));
  const top = Math.max(0, Math.floor(Number.isFinite(max) ? max : 99));
  const format = (v: number) => new Intl.NumberFormat().format(v);
  return n > top ? `${format(top)}+` : format(n);
};

const isHugeIcon = (icon: unknown): icon is HugeIcon =>
  Array.isArray(icon) && icon.length > 0 && icon.every((part) => Array.isArray(part) && typeof part[0] === "string");

/** Draws a Hugeicons icon object as an inline SVG at the badge's stroke; anything else is shown as it is */
function Glyph({ icon }: { icon: ReactNode | HugeIcon }) {
  if (!isHugeIcon(icon)) return <>{icon}</>;
  return (
    <svg viewBox="0 0 24 24" fill="none" focusable="false">
      {icon.map(([tag, { key, ...attrs }], i) =>
        createElement(tag, { ...attrs, key: String(key ?? i), ...("strokeWidth" in attrs ? { strokeWidth: STROKE } : null) }),
      )}
    </svg>
  );
}
const STROKE = 2;

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors as variables – override them on .ui-bdg (see Theming in the docs) */
.ui-bdg {
  --ui-bdg-neutral-bg: var(--aui-subtle, #f0f0f0);
  --ui-bdg-neutral-fg: #616161;
  --ui-bdg-neutral-dot: #a3a3a3;
  --ui-bdg-info-bg: var(--aui-info-soft, #eaf1ff);
  --ui-bdg-info-fg: var(--aui-info, #2456d6);
  --ui-bdg-success-bg: var(--aui-success-soft, #e6f6ed);
  --ui-bdg-success-fg: var(--aui-success, #1e8a4f);
  --ui-bdg-warning-bg: var(--aui-warning-soft, #fff1e0);
  --ui-bdg-warning-fg: var(--aui-warning, #b25e00);
  --ui-bdg-danger-bg: var(--aui-danger-soft, #fdecea);
  --ui-bdg-danger-fg: var(--aui-danger, #c4320a);
  --ui-bdg-purple-bg: #f4ebfd;
  --ui-bdg-purple-fg: #8a35d6;

  --bg: var(--ui-bdg-neutral-bg);
  --fg: var(--ui-bdg-neutral-fg);
  --dot: currentColor;
  --h: 20px;
  --pad: 8px;
  --lead: 6px;
  --mark: 12px;

  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 4px;
  box-sizing: border-box;
  max-width: 100%;
  height: var(--h);
  padding: 0 var(--pad);
  border-radius: 999px;
  background: var(--bg);
  color: var(--fg);
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 11px;
  font-weight: 500;
  line-height: 16px;
  letter-spacing: 0;
  white-space: nowrap;
  vertical-align: middle;
  font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased;
}
.ui-bdg[data-size="md"] {
  --h: 22px;
  --pad: 9px;
  --lead: 7px;
  --mark: 13px;
  gap: 5px;
  font-size: 12px;
}
/* A dot or icon in front sits a little closer to the edge, so it looks as far in as the text on the other side */
.ui-bdg[data-lead] {
  padding-inline-start: var(--lead);
}

.ui-bdg[data-tone="neutral"] { --dot: var(--ui-bdg-neutral-dot); }
.ui-bdg[data-tone="info"] { --bg: var(--ui-bdg-info-bg); --fg: var(--ui-bdg-info-fg); }
.ui-bdg[data-tone="success"] { --bg: var(--ui-bdg-success-bg); --fg: var(--ui-bdg-success-fg); }
.ui-bdg[data-tone="warning"] { --bg: var(--ui-bdg-warning-bg); --fg: var(--ui-bdg-warning-fg); }
.ui-bdg[data-tone="danger"] { --bg: var(--ui-bdg-danger-bg); --fg: var(--ui-bdg-danger-fg); }
.ui-bdg[data-tone="purple"] { --bg: var(--ui-bdg-purple-bg); --fg: var(--ui-bdg-purple-fg); }

/* Long text ends in … instead of pushing the row wider */
.ui-bdg__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ui-bdg__dot {
  position: relative;
  flex: none;
  width: 6px;
  height: 6px;
  margin: 0 1px;
  border-radius: 50%;
  background: var(--dot);
}
/* Live: a soft halo grows out of the dot and fades, over and over */
.ui-bdg__dot[data-live]::after {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: var(--dot);
  animation: ui-bdg-live 1.8s cubic-bezier(0.22, 1, 0.36, 1) infinite;
}
@keyframes ui-bdg-live {
  0% { transform: scale(1); opacity: 0.5; }
  70%, 100% { transform: scale(2.6); opacity: 0; }
}

.ui-bdg__icon {
  display: grid;
  flex: none;
  place-items: center;
  width: var(--mark);
  height: var(--mark);
}
.ui-bdg__icon > svg,
.ui-bdg__icon > img {
  display: block;
  width: 100%;
  height: 100%;
}

/* Count: round, at least as wide as it is high, the number centred */
.ui-bdg[data-count] {
  justify-content: center;
  min-width: var(--h);
  padding: 0 6px;
}

@media (prefers-reduced-motion: reduce) {
  .ui-bdg__dot[data-live]::after {
    animation: none;
    opacity: 0;
  }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-bdg {
  --ui-bdg-neutral-bg: var(--aui-subtle, #26262a);
  --ui-bdg-neutral-fg: #a1a1a6;
  --ui-bdg-neutral-dot: #6b6b72;
  --ui-bdg-info-bg: var(--aui-info-soft, #16243f);
  --ui-bdg-info-fg: var(--aui-info, #8ab4ff);
  --ui-bdg-success-bg: var(--aui-success-soft, #123020);
  --ui-bdg-success-fg: var(--aui-success, #5fc88a);
  --ui-bdg-warning-bg: var(--aui-warning-soft, #3a2610);
  --ui-bdg-warning-fg: var(--aui-warning, #ffb35c);
  --ui-bdg-danger-bg: var(--aui-danger-soft, #3b1c14);
  --ui-bdg-danger-fg: var(--aui-danger, #ff8a7a);
  --ui-bdg-purple-bg: #2a1c3d;
  --ui-bdg-purple-fg: #c9a2f5;
}
`;
```

### Running Now
- Tier: Pro
- File path it installs to: components/ui/running-now.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type FocusEvent, type KeyboardEvent, type ReactNode } from "react";

/*
 * Running Now – a live status of background agent tasks, in a single self-contained file.
 * Collapsed it is one quiet pill for a header or a sidebar – "3 running · 2 need you". Open, a popover lists the tasks:
 * a ring that fills as the task moves on, the title, the step it is on, "2/4", and Pause / Resume – a task that waits
 * on you says so with a small badge and an Open button instead.
 * Classic style: the popover is a gray tray with the tasks on a white card, the way to all tasks on the tray below it.
 * Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com). The styles are injected below, so no extra files are needed.
 */

export type RunningTaskState = "running" | "paused" | "needs-you" | "done";

export type RunningTask = {
  id: string;
  title: string;
  /** The step it is on right now, e.g. "Embedding 1,284 chunks" – or what it waits for */
  step: string;
  /** Steps finished */
  done: number;
  /** Steps in all */
  total: number;
  state: RunningTaskState;
};

export type RunningNowLabels = {
  title: string;
  running: string;
  needsYou: string;
  /** The same for exactly one task – "1 needs you" */
  needsYouOne: string;
  needsYouBadge: string;
  paused: string;
  /** The trigger when nothing runs or waits but some tasks are paused – "5 paused" */
  pausedCount: string;
  done: string;
  pause: string;
  resume: string;
  open: string;
  openAll: string;
  empty: string;
  idle: string;
};

export type RunningNowProps = {
  tasks: RunningTask[];
  onPause?: (id: string) => void;
  onResume?: (id: string) => void;
  /** Open a task – the row itself, or the Open button of a task that needs you */
  onOpen?: (id: string) => void;
  /** Open the full list – shows the footer link when set */
  onOpenAll?: () => void;
  defaultOpen?: boolean;
  /** Control the popover from outside */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  /** Which edge of the trigger the popover lines up with */
  align?: "start" | "end";
  labels?: Partial<RunningNowLabels>;
  className?: string;
};

const defaults: RunningNowLabels = {
  title: "Background tasks",
  running: "running",
  needsYou: "need you",
  needsYouOne: "needs you",
  needsYouBadge: "Needs you",
  paused: "Paused",
  pausedCount: "paused",
  done: "Done",
  pause: "Pause",
  resume: "Resume",
  open: "Open",
  openAll: "Open Tasks",
  empty: "Nothing running right now",
  idle: "No tasks running",
};

/* ---------- Helpers ---------- */

const num = new Intl.NumberFormat("en-US");
const finite = (n: unknown) => (typeof n === "number" && Number.isFinite(n) ? n : 0);
/** Steps as a ratio 0…1 – a done task is always full */
const progressOf = (t: RunningTask) => {
  if (t.state === "done") return 1;
  const total = Math.max(0, finite(t.total));
  return total > 0 ? Math.min(1, Math.max(0, finite(t.done) / total)) : 0;
};
/** How far a task is, as a color – orange for the first quarter, amber for the second, teal for the rest, blue once done */
const progressColor = (t: RunningTask, value: number) =>
  t.state === "done"
    ? "var(--ui-rn-blue)"
    : t.state === "paused"
      ? "var(--ui-rn-muted)"
      : value <= 0.25
        ? "var(--ui-rn-orange)"
        : value <= 0.5
          ? "var(--ui-rn-amber)"
          : "var(--ui-rn-teal)";

/* ---------- Component ---------- */

export function RunningNow({
  tasks,
  onPause,
  onResume,
  onOpen,
  onOpenAll,
  defaultOpen = false,
  open: openProp,
  onOpenChange,
  align = "end",
  labels: labelsProp,
  className,
}: RunningNowProps) {
  // A custom needsYou without its singular is used for one task too, so the words never mix
  const labels: RunningNowLabels = { ...defaults, ...(labelsProp?.needsYou && !labelsProp.needsYouOne ? { needsYouOne: labelsProp.needsYou } : null), ...labelsProp };
  const list = (Array.isArray(tasks) ? tasks : []).filter((t): t is RunningTask => !!t && typeof t === "object" && !!t.id);
  const [openState, setOpenState] = useState(defaultOpen);
  const open = openProp ?? openState;
  const setOpen = (next: boolean) => {
    if (openProp === undefined) setOpenState(next);
    onOpenChange?.(next);
  };

  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const panelId = useId();

  const running = list.filter((t) => t.state === "running").length;
  const waiting = list.filter((t) => t.state === "needs-you").length;
  const waitingWord = waiting === 1 ? labels.needsYouOne : labels.needsYou;
  // Nothing runs or waits, but tasks are paused: the trigger says so instead of "No tasks running"
  const paused = list.filter((t) => t.state === "paused").length;

  // A click outside closes it; so does focus leaving it (Tab past the last row)
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  });

  // The popover stays on screen: on a narrow one it slides sideways until it clears both edges by 16px
  const panelRef = useRef<HTMLDivElement>(null);
  const [shift, setShift] = useState(0);
  useLayoutEffect(() => {
    if (!open) return;
    const fit = () => {
      const el = panelRef.current;
      const root = rootRef.current;
      if (!el || !root) return;
      // Measured from the trigger, not the panel – its opening animation scales it a little
      const box = root.getBoundingClientRect();
      const w = el.offsetWidth;
      // In a right-to-left page "start" is the right edge
      const rtl = getComputedStyle(root).direction === "rtl";
      const left = (align === "start") !== rtl ? box.left : box.right - w;
      const vw = document.documentElement.clientWidth;
      const next = left < 16 ? 16 - left : left + w > vw - 16 ? Math.max(16 - left, vw - 16 - left - w) : 0;
      setShift(Math.round(next));
    };
    fit();
    window.addEventListener("resize", fit);
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(fit);
    if (rootRef.current) ro?.observe(rootRef.current);
    return () => {
      window.removeEventListener("resize", fit);
      ro?.disconnect();
    };
  }, [open, align]);

  // Changes worth hearing: a task that starts waiting on you, a task that finishes
  const [announce, setAnnounce] = useState("");
  const seen = useRef<Map<string, RunningTaskState> | null>(null);
  useEffect(() => {
    const before = seen.current;
    const now = new Map(list.map((t) => [t.id, t.state]));
    seen.current = now;
    if (!before) return;
    const said: string[] = [];
    for (const t of list) {
      const was = before.get(t.id);
      if (was === t.state || was === undefined) continue;
      if (t.state === "needs-you") said.push(`${t.title} ${labels.needsYouBadge.toLowerCase()}`);
      if (t.state === "done") said.push(`${t.title}: ${labels.done.toLowerCase()}`);
    }
    if (said.length) setAnnounce(said.join(". "));
  });

  const rows = () => [...(listRef.current?.querySelectorAll<HTMLButtonElement>(".ui-rn__main") ?? [])];
  /** Into the list: the first (or last) task – the footer link or the panel itself when there are none */
  const focusIn = (last = false) =>
    requestAnimationFrame(() => {
      const all = rows();
      (all[last ? all.length - 1 : 0] ?? panelRef.current?.querySelector<HTMLButtonElement>("button") ?? panelRef.current)?.focus();
    });
  const onTriggerKey = (e: KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    if (!open) setOpen(true);
    focusIn(e.key === "ArrowUp");
  };
  const onPanelKey = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
      return;
    }
    const all = rows();
    // From a row or from its Pause / Resume / Open button
    const li = (e.target as HTMLElement).closest?.(".ui-rn__row");
    const i = all.findIndex((b) => b.parentElement === li);
    if (i < 0) return;
    const next = e.key === "ArrowDown" ? Math.min(all.length - 1, i + 1) : e.key === "ArrowUp" ? Math.max(0, i - 1) : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : null;
    if (next === null) return;
    e.preventDefault();
    all[next]?.focus();
  };

  const lastFocus = useRef<{ el: HTMLElement; id?: string; index: number } | null>(null);
  const onPanelFocus = (e: FocusEvent<HTMLDivElement>) => {
    const li = (e.target as HTMLElement).closest<HTMLElement>(".ui-rn__row");
    lastFocus.current = { el: e.target as HTMLElement, id: li?.dataset.id, index: li ? rows().findIndex((b) => b.parentElement === li) : -1 };
  };
  useLayoutEffect(() => {
    const f = lastFocus.current;
    if (!open || !f || f.el.isConnected) return;
    lastFocus.current = null;
    const active = document.activeElement;
    if (active && active !== document.body && active !== f.el) return;
    const all = rows();
    const same = all.find((b) => b.parentElement?.dataset.id === f.id);
    (same ?? all[Math.min(f.index, all.length - 1)] ?? panelRef.current?.querySelector<HTMLButtonElement>("button") ?? panelRef.current)?.focus();
  });

  const summary =
    running || waiting
      ? [running ? `${num.format(running)} ${labels.running}` : "", waiting ? `${num.format(waiting)} ${waitingWord}` : ""].filter(Boolean).join(", ")
      : paused
        ? `${num.format(paused)} ${labels.pausedCount}`
        : labels.idle;

  return (
    <>
      <style href="ui-running-now" precedence="default">
        {css}
      </style>
      <div
        ref={rootRef}
        className={["ui-rn", className].filter(Boolean).join(" ")}
        data-open={open || undefined}
        data-align={align}
        data-both={(running > 0 && waiting > 0) || undefined}
        data-long={num.format(running).length + num.format(waiting).length > 4 || undefined}
        onKeyDown={(e) => {
          if (e.key === "Escape" && open && e.target === triggerRef.current) setOpen(false);
        }}
        onBlur={(e) => {
          if (open && e.relatedTarget && !rootRef.current?.contains(e.relatedTarget as Node)) setOpen(false);
        }}
      >
        <button
          ref={triggerRef}
          type="button"
          className="ui-rn__trigger"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={`${labels.title}: ${summary}`}
          onClick={(e) => {
            setOpen(!open);
            // Enter or Space (a click without a pointer) takes focus into the list, as ↓ does
            if (!open && e.detail === 0) focusIn();
          }}
          onKeyDown={onTriggerKey}
        >
          {running || waiting ? (
            <>
              {running > 0 && (
                <span className="ui-rn__part">
                  <span className="ui-rn__ring" aria-hidden="true" />
                  <Swap className="ui-rn__n" value={num.format(running)} />
                  <span className="ui-rn__word">{labels.running}</span>
                </span>
              )}
              {running > 0 && waiting > 0 && (
                <span className="ui-rn__sep" aria-hidden="true">
                  ·
                </span>
              )}
              {waiting > 0 && (
                <span className="ui-rn__part">
                  <span className="ui-rn__dot" aria-hidden="true" />
                  <Swap className="ui-rn__n" value={num.format(waiting)} />
                  <span className="ui-rn__word">{waitingWord}</span>
                </span>
              )}
            </>
          ) : paused > 0 ? (
            <span className="ui-rn__part">
              <span className="ui-rn__ring" data-idle="" aria-hidden="true" />
              <Swap className="ui-rn__n" value={num.format(paused)} />
              <span className="ui-rn__word">{labels.pausedCount}</span>
            </span>
          ) : (
            <span className="ui-rn__part">
              <span className="ui-rn__ring" data-idle="" aria-hidden="true" />
              <span className="ui-rn__word">{labels.idle}</span>
            </span>
          )}
          <ChevronDown />
        </button>

        <div ref={panelRef} id={panelId} className="ui-rn__panel" style={shift ? { translate: `${shift}px 0` } : undefined} role="dialog" aria-label={labels.title} tabIndex={-1} hidden={!open} onKeyDown={onPanelKey} onFocus={onPanelFocus}>
          <div className="ui-rn__head">
            <span className="ui-rn__label">{labels.title}</span>
            <span className="ui-rn__count">{num.format(list.length)}</span>
          </div>
          <div className="ui-rn__body">
            {list.length ? (
              <ul ref={listRef} className="ui-rn__list">
                {list.map((t) => (
                  <Row key={t.id} task={t} labels={labels} onPause={onPause} onResume={onResume} onOpen={onOpen} />
                ))}
              </ul>
            ) : (
              <p className="ui-rn__empty">{labels.empty}</p>
            )}
          </div>
          {onOpenAll && (
            <div className="ui-rn__foot">
              <button type="button" className="ui-rn__all" onClick={onOpenAll}>
                <TasksIcon />
                <span>{labels.openAll}</span>
                <ChevronRight />
              </button>
            </div>
          )}
        </div>

        <span className="ui-rn__sr" role="status" aria-live="polite">
          {announce}
        </span>
      </div>
    </>
  );
}

/** One task: ring, title, the step it is on, its steps or the Needs you badge, and its one action */
function Row({
  task: t,
  labels,
  onPause,
  onResume,
  onOpen,
}: {
  task: RunningTask;
  labels: RunningNowLabels;
  onPause?: (id: string) => void;
  onResume?: (id: string) => void;
  onOpen?: (id: string) => void;
}) {
  const value = progressOf(t);
  const total = Math.max(0, finite(t.total));
  const done = t.state === "done" ? total : Math.min(total, Math.max(0, finite(t.done)));
  const step = t.state === "done" ? labels.done : t.state === "paused" ? `${labels.paused} · ${t.step}` : t.step;
  const state = t.state === "needs-you" ? labels.needsYouBadge : t.state === "paused" ? labels.paused : t.state === "done" ? labels.done : labels.running;
  return (
    <li className="ui-rn__row" data-state={t.state} data-id={t.id}>
      <button
        type="button"
        className="ui-rn__main"
        aria-label={`${t.title} – ${state}. ${t.state === "done" || !t.step ? "" : `${t.step}. `}${num.format(done)} of ${num.format(total)} steps`}
        onClick={() => onOpen?.(t.id)}
      >
        <Ring value={value} color={progressColor(t, value)} />
        <span className="ui-rn__text">
          <span className="ui-rn__title" dir="auto" title={t.title}>
            {t.title}
          </span>
          <Swap className="ui-rn__step" value={step} />
        </span>
        {t.state === "needs-you" ? (
          <span className="ui-rn__badge">{labels.needsYouBadge}</span>
        ) : (
          <span className="ui-rn__steps">
            {num.format(done)}/{num.format(total)}
          </span>
        )}
      </button>
      <span className="ui-rn__act">
        {t.state === "needs-you" ? (
          <button type="button" className="ui-rn__btn ui-rn__btn--text" aria-label={`${labels.open} ${t.title} – ${labels.needsYouBadge.toLowerCase()}`} onClick={() => onOpen?.(t.id)}>
            {labels.open}
          </button>
        ) : t.state === "running" ? (
          <button type="button" className="ui-rn__btn" aria-label={`${labels.pause} ${t.title}`} title={labels.pause} onClick={() => onPause?.(t.id)}>
            <PauseIcon />
          </button>
        ) : t.state === "paused" ? (
          <button type="button" className="ui-rn__btn" aria-label={`${labels.resume} ${t.title}`} title={labels.resume} onClick={() => onResume?.(t.id)}>
            <PlayIcon />
          </button>
        ) : (
          <span className="ui-rn__btn" aria-hidden="true">
            <CheckIcon />
          </span>
        )}
      </span>
    </li>
  );
}

/** Linear's "In progress" circle: a ring with a pie inside that fills as the steps go by */
function Ring({ value, color }: { value: number; color: string }) {
  const r = 2;
  const c = 2 * Math.PI * r;
  return (
    <svg className="ui-rn__mark" viewBox="0 0 14 14" width="14" height="14" aria-hidden="true" style={{ color }}>
      <circle cx="7" cy="7" r="6" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <circle className="ui-rn__pie" cx="7" cy="7" r={r} fill="none" stroke="currentColor" strokeWidth={r * 2} style={{ strokeDasharray: `${c * value} ${c}` } as CSSProperties} transform="rotate(-90 7 7)" />
    </svg>
  );
}

/** Text that crossfades when it changes – the old line slides up and out while the new one comes in */
function Swap({ value, className }: { value: string; className?: string }) {
  const [items, setItems] = useState<{ k: number; v: string; out?: boolean; fresh?: boolean }[]>([{ k: 0, v: value }]);
  const last = useRef(value);
  const n = useRef(0);
  useEffect(() => {
    if (value === last.current) return;
    last.current = value;
    const k = ++n.current;
    setItems((list) => [{ k, v: value, fresh: true }, ...list.filter((i) => !i.out).slice(0, 1).map((i) => ({ ...i, out: true, fresh: false }))]);
    const timer = setTimeout(() => setItems((list) => list.filter((i) => !i.out)), 360);
    return () => clearTimeout(timer);
  }, [value]);
  return (
    <span className={["ui-rn__swap", className].filter(Boolean).join(" ")}>
      {items.map((i) => (
        <span key={i.k} data-out={i.out || undefined} data-fresh={i.fresh || undefined} aria-hidden={i.out || undefined} dir="auto" title={i.out ? undefined : i.v}>
          {i.v}
        </span>
      ))}
    </span>
  );
}

/* ---------- Icons – Hugeicons Free (MIT, © Hugeicons, hugeicons.com) ---------- */

const Svg = ({ children }: { children: ReactNode }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);
const PauseIcon = () => (
  <Svg>
    <path d="M4 7C4 5.59 4 4.88 4.44 4.44C4.88 4 5.59 4 7 4C8.41 4 9.12 4 9.56 4.44C10 4.88 10 5.59 10 7V17C10 18.41 10 19.12 9.56 19.56C9.12 20 8.41 20 7 20C5.59 20 4.88 20 4.44 19.56C4 19.12 4 18.41 4 17V7Z" />
    <path d="M14 7C14 5.59 14 4.88 14.44 4.44C14.88 4 15.59 4 17 4C18.41 4 19.12 4 19.56 4.44C20 4.88 20 5.59 20 7V17C20 18.41 20 19.12 19.56 19.56C19.12 20 18.41 20 17 20C15.59 20 14.88 20 14.44 19.56C14 19.12 14 18.41 14 17V7Z" />
  </Svg>
);
const PlayIcon = () => (
  <Svg>
    <path d="M18.89 12.85C18.54 14.19 16.87 15.14 13.53 17.04C10.3 18.87 8.68 19.79 7.38 19.42C6.84 19.27 6.35 18.98 5.96 18.58C5 17.61 5 15.74 5 12C5 8.26 5 6.39 5.96 5.42C6.35 5.02 6.84 4.73 7.38 4.58C8.68 4.21 10.3 5.13 13.53 6.96C16.87 8.86 18.54 9.81 18.89 11.15C19.04 11.71 19.04 12.29 18.89 12.85Z" />
  </Svg>
);
const CheckIcon = () => (
  <Svg>
    <path d="M5 14L8.5 17.5L19 6.5" />
  </Svg>
);
const TasksIcon = () => (
  <Svg>
    <path d="M13.5 2H8.5C7.67 2 7 2.67 7 3.5C7 4.33 7.67 5 8.5 5H13.5C14.33 5 15 4.33 15 3.5C15 2.67 14.33 2 13.5 2Z" />
    <path d="M7 15H10.43M7 11H15" />
    <path d="M19 13.5V9.48C19 6.65 19 5.24 18.12 4.36C17.48 3.72 16.55 3.55 15 3.5M12 22L9 22C6.17 22 4.76 22 3.88 21.12C3 20.24 3 18.83 3 16L3 9.48C3 6.65 3 5.24 3.88 4.36C4.52 3.72 5.44 3.55 7 3.5" />
    <path d="M14 20C14 20 15 20 16 22C16 22 18.17 17 21 16" />
  </Svg>
);
const ChevronDown = () => (
  <svg className="ui-rn__chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M18 9C18 9 13.58 15 12 15C10.42 15 6 9 6 9" />
  </svg>
);
const ChevronRight = () => (
  <svg className="ui-rn__chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M9 6C9 6 15 10.42 15 12C15 13.58 9 18 9 18" />
  </svg>
);

/* ---------- Styles ---------- */


const css = /* css */ `
/* Colors and motion as variables – override them on .ui-rn */
.ui-rn {
  --ui-rn-tray: var(--aui-subtle, #f0f0f0);
  --ui-rn-tray-hover: #e8e8e8;
  --ui-rn-card: var(--aui-overlay, #ffffff);
  --ui-rn-strong: var(--aui-ink, #171717);
  --ui-rn-ink: var(--aui-ink, #171717);
  --ui-rn-text: var(--aui-muted, #6b6b6b);
  --ui-rn-muted: var(--aui-muted, #8a8a8a);
  --ui-rn-faint: #b8b8b8;
  --ui-rn-icon: var(--aui-muted, #8a8a8a);
  --ui-rn-line: var(--aui-border, #ececec);
  --ui-rn-hover: var(--aui-subtle, #f5f5f5);
  --ui-rn-press: #ededed;
  --ui-rn-fill: var(--aui-subtle, #f2f2f2);
  --ui-rn-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-rn-teal: var(--aui-teal, #13b3a0);
  --ui-rn-amber: var(--aui-amber, #e8b000);
  --ui-rn-orange: var(--aui-orange, #f28a2e);
  --ui-rn-blue: var(--aui-blue, #0190fe);
  --ui-rn-badge: #8f6c00;
  --ui-rn-badge-wash: #f9f1d6;
  /* A 1px edge and a soft lift; the popover floats a little higher */
  --ui-rn-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-rn-line), 0 1px 2px rgba(0, 0, 0, 0.04));
  --ui-rn-pop: var(--aui-shadow-popover, 0 0 0 1px var(--ui-rn-line), 0 1px 2px rgba(0, 0, 0, 0.04), 0 14px 32px -12px rgba(0, 0, 0, 0.18));
  --ui-rn-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  /* How wide the popover is */
  --ui-rn-w: 348px;
  /* One task row */
  --ui-rn-row: 52px;
  position: relative;
  display: inline-block;
  flex: none;
  box-sizing: border-box;
  max-width: 100%;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  line-height: 20px;
  font-weight: 400;
  color: var(--ui-rn-text);
  text-align: start;
  -webkit-font-smoothing: antialiased;
}
.ui-rn *, .ui-rn *::before, .ui-rn *::after { box-sizing: border-box; }
:where(.ui-rn) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-rn button:focus-visible { outline: 2px solid var(--ui-rn-focus); outline-offset: 2px; }
.ui-rn :is(p, ul) { margin: 0; padding: 0; list-style: none; }
.ui-rn svg { display: block; flex: none; }
.ui-rn__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

/* ----- The trigger: a gray pill with the counts in it ----- */
.ui-rn__trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  height: 30px;
  padding: 0 9px 0 11px;
  border-radius: calc(var(--aui-radius, 10px) - 2px);
  background: var(--ui-rn-tray);
  font-size: 12px;
  line-height: 16px;
  color: var(--ui-rn-muted);
  white-space: nowrap;
  transition: background-color 140ms ease;
}
.ui-rn__trigger:hover, .ui-rn[data-open] .ui-rn__trigger { background: var(--ui-rn-tray-hover); }
.ui-rn__part { display: inline-flex; flex: none; align-items: center; gap: 4px; }
.ui-rn__n { flex: none; font-weight: 500; color: var(--ui-rn-ink); font-variant-numeric: tabular-nums; }
.ui-rn__sep { flex: none; color: var(--aui-placeholder, var(--ui-rn-faint)); }
.ui-rn__ring { flex: none; width: 8px; height: 8px; margin-right: 2px; border-radius: 50%; box-shadow: inset 0 0 0 1.5px var(--ui-rn-teal); }
.ui-rn__ring[data-idle] { box-shadow: inset 0 0 0 1.5px var(--ui-rn-faint); }
.ui-rn__dot { flex: none; width: 6px; height: 6px; margin: 0 3px 0 1px; border-radius: 50%; background: var(--ui-rn-amber); }
.ui-rn__trigger > .ui-rn__chev { width: 12px; height: 12px; margin-left: -2px; color: var(--ui-rn-icon); transition: rotate 200ms var(--ui-rn-ease); }
.ui-rn[data-open] .ui-rn__trigger > .ui-rn__chev { rotate: 180deg; }

/* ----- The popover: a gray tray, the tasks on a white card in it ----- */
.ui-rn__panel {
  position: absolute;
  top: calc(100% + 6px);
  inset-inline-end: 0;
  z-index: 50;
  width: min(var(--ui-rn-w), calc(100vw - 32px));
  padding: 4px;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-rn-tray);
  box-shadow: var(--ui-rn-pop);
  transform-origin: top right;
  animation: ui-rn-pop 200ms var(--ui-rn-ease) both;
}
.ui-rn[data-align="start"] .ui-rn__panel { inset-inline: 0 auto; transform-origin: top left; }
.ui-rn:dir(rtl) .ui-rn__panel { transform-origin: top left; }
.ui-rn[data-align="start"]:dir(rtl) .ui-rn__panel { transform-origin: top right; }
.ui-rn__panel[hidden] { display: none; }
.ui-rn__panel:focus { outline: none; }
.ui-rn__head { display: flex; align-items: center; gap: 6px; height: 32px; padding: 0 10px 2px; }
.ui-rn__label { font-size: 13px; font-weight: 500; line-height: 20px; color: var(--ui-rn-strong); }
.ui-rn__count { font-size: 12px; line-height: 16px; color: var(--ui-rn-muted); font-variant-numeric: tabular-nums; }
.ui-rn__body { padding: 4px; border-radius: calc(var(--aui-radius-lg, 16px) - 4px); background: var(--ui-rn-card); box-shadow: var(--ui-rn-shadow); }
.ui-rn__list { display: grid; grid-template-columns: minmax(0, 1fr); max-height: min(calc(var(--ui-rn-row) * 5.5), max(calc(var(--ui-rn-row) * 2.5), calc(100dvh - 200px))); overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; }
.ui-rn__empty { padding: 14px 8px 16px; font-size: 12px; line-height: 16px; color: var(--ui-rn-muted); }

/* One row – always 52px, whatever state it's in */
.ui-rn__row { position: relative; display: flex; align-items: center; flex: none; height: var(--ui-rn-row); border-radius: calc(var(--aui-radius-sm, 7px) + 1px); transition: background-color 140ms ease; }
.ui-rn__row:hover { background: var(--ui-rn-hover); }
.ui-rn__main { display: flex; flex: 1; align-items: center; gap: 10px; min-width: 0; height: 100%; padding: 0 6px 0 9px; border-radius: calc(var(--aui-radius-sm, 7px) + 1px); }
.ui-rn__main:focus-visible { background: var(--ui-rn-hover); outline: 2px solid var(--ui-rn-focus); outline-offset: -2px; }
.ui-rn__mark { flex: none; transition: color 400ms ease; }
.ui-rn__pie { transition: stroke-dasharray 700ms var(--ui-rn-ease); }
.ui-rn__text { display: grid; flex: 1; min-width: 0; }
.ui-rn__title { overflow: hidden; font-weight: 500; color: var(--ui-rn-ink); white-space: nowrap; text-overflow: ellipsis; }
.ui-rn__step { font-size: 12px; line-height: 16px; color: var(--ui-rn-muted); }
.ui-rn__row[data-state="done"] .ui-rn__title { color: var(--ui-rn-text); }
.ui-rn__steps { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-rn-muted); font-variant-numeric: tabular-nums; }
.ui-rn__badge { flex: none; height: 20px; padding: 0 7px; border-radius: calc(var(--aui-radius-sm, 7px) - 2px); background: var(--ui-rn-badge-wash); font-size: 11.5px; font-weight: 500; line-height: 20px; color: var(--ui-rn-badge); white-space: nowrap; animation: ui-rn-in 260ms var(--ui-rn-ease) both; }
.ui-rn__act { display: flex; flex: none; justify-content: flex-end; min-width: 40px; padding-right: 6px; }
.ui-rn__btn { display: grid; place-items: center; width: 28px; height: 28px; border-radius: var(--aui-radius-sm, 7px); color: var(--ui-rn-icon); transition: background-color 140ms ease, color 140ms ease; }
.ui-rn__btn svg { width: 14px; height: 14px; }
button.ui-rn__btn:hover { background: var(--ui-rn-press); color: var(--ui-rn-ink); }
span.ui-rn__btn { color: var(--ui-rn-blue); }
.ui-rn__btn--text { width: auto; padding: 0 9px; background: var(--ui-rn-fill); font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-rn-ink); animation: ui-rn-in 260ms var(--ui-rn-ease) both; }
button.ui-rn__btn--text:hover { background: var(--ui-rn-press); }

/* Text that swaps: stacked in one cell, the old line leaves upwards while the new one rises in */
.ui-rn__swap { display: inline-grid; min-width: 0; overflow: hidden; }
.ui-rn__swap > * { grid-area: 1 / 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-rn__swap > [data-fresh] { animation: ui-rn-swap-in 340ms var(--ui-rn-ease) both; }
.ui-rn__swap > [data-out] { animation: ui-rn-swap-out 340ms var(--ui-rn-ease) both; }

/* ----- Footer: on the tray, the way to the full list ----- */
.ui-rn__foot { padding: 4px 0 0; }
.ui-rn__all { display: flex; align-items: center; gap: 8px; width: 100%; height: 32px; padding: 0 9px 0 13px; border-radius: calc(var(--aui-radius-sm, 7px) + 3px); color: var(--ui-rn-text); transition: background-color 140ms ease, color 140ms ease; }
.ui-rn__all:hover { background: var(--ui-rn-tray-hover); color: var(--ui-rn-ink); }
.ui-rn__all > svg:first-child { width: 14px; height: 14px; color: var(--ui-rn-icon); }
.ui-rn__all > span { flex: 1; font-weight: 500; }
.ui-rn__all > .ui-rn__chev { width: 12px; height: 12px; color: var(--ui-rn-icon); transition: translate 200ms var(--ui-rn-ease); }
.ui-rn__all:hover > .ui-rn__chev { translate: 2px 0; }
.ui-rn:dir(rtl) .ui-rn__all > .ui-rn__chev { scale: -1 1; }
.ui-rn:dir(rtl) .ui-rn__all:hover > .ui-rn__chev { translate: -2px 0; }

@keyframes ui-rn-pop { from { opacity: 0; transform: translateY(-4px) scale(0.98); } }
@keyframes ui-rn-in { from { opacity: 0; transform: scale(0.92); } }
@keyframes ui-rn-swap-in { from { opacity: 0; transform: translateY(60%); } }
@keyframes ui-rn-swap-out { to { opacity: 0; transform: translateY(-60%); } }

/* Phones: with both counts (or long ones) the trigger keeps only the numbers – its label still reads the whole summary */
@media (max-width: 359px) {
  .ui-rn[data-both] .ui-rn__word { display: none; }
}
@media (max-width: 419px) {
  .ui-rn[data-both][data-long] .ui-rn__word { display: none; }
}
/* Touch screens: bigger targets */
@media (hover: none) and (pointer: coarse) {
  .ui-rn__trigger { height: 36px; }
  .ui-rn { --ui-rn-row: 56px; }
  .ui-rn__btn { width: 36px; height: 36px; }
  .ui-rn__btn--text { width: auto; }
  .ui-rn__all { height: 40px; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-rn *, .ui-rn *::before, .ui-rn *::after { animation: none !important; transition: none !important; }
  .ui-rn__swap > [data-out] { visibility: hidden; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-rn {
  --ui-rn-tray: var(--aui-subtle, #19191c);
  --ui-rn-tray-hover: #222226;
  --ui-rn-card: var(--aui-overlay, #232326);
  --ui-rn-strong: var(--aui-ink, #ededed);
  --ui-rn-ink: var(--aui-ink, #ededed);
  --ui-rn-text: var(--aui-muted, #a1a1a6);
  --ui-rn-muted: var(--aui-muted, #7c7c82);
  --ui-rn-faint: #4a4a50;
  --ui-rn-icon: var(--aui-muted, #8a8a90);
  --ui-rn-line: var(--aui-border, #2f2f34);
  --ui-rn-hover: var(--aui-subtle, #2a2a2e);
  --ui-rn-press: #323237;
  --ui-rn-fill: var(--aui-subtle, #2c2c30);
  --ui-rn-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-rn-teal: var(--aui-teal, #4fc3b4);
  --ui-rn-amber: var(--aui-amber, #e6c24d);
  --ui-rn-orange: var(--aui-orange, #f2a15c);
  --ui-rn-blue: var(--aui-blue, #4fb0fe);
  --ui-rn-badge: var(--aui-amber, #e6c24d);
  --ui-rn-badge-wash: #332a0f;
  --ui-rn-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-rn-line), 0 1px 2px rgba(0, 0, 0, 0.3));
  --ui-rn-pop: var(--aui-shadow-popover, 0 0 0 1px var(--ui-rn-line), 0 16px 32px -12px rgba(0, 0, 0, 0.7));
}
`;
```

### Filter Menu
- Tier: Free
- File path it installs to: components/ui/filter-menu.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";

/*
 * Filter Menu – grouped filters with chips, in a single self-contained file.
 * Active filters sit on top as removable chips; below, collapsible groups list their options as checkboxes
 * with a count of what's picked. Arrow keys move through groups and options, Enter or Space picks,
 * ← and → fold a group. Heights glide when groups open or chips come and go.
 * The styles are injected below, so no extra files are needed.
 */

export type FilterOption = { id: string; label: string };

export type FilterGroup = {
  id: string;
  label: string;
  options: FilterOption[];
  /** Put in front of the option on its chip, e.g. "Score: " → "Score: 80–90" */
  chipPrefix?: string;
};

/** Picked option ids per group id */
export type FilterValue = Record<string, string[]>;

export type FilterMenuProps = {
  groups: FilterGroup[];
  /** Controlled value */
  value?: FilterValue;
  /** Starting value when uncontrolled */
  defaultValue?: FilterValue;
  onChange?: (value: FilterValue) => void;
  /** Groups that start open – by default the first one */
  defaultOpen?: string[];
  title?: string;
  /** Show the keyboard hints at the bottom */
  hints?: boolean;
  className?: string;
};

type Row = { kind: "group"; group: FilterGroup; gi: number } | { kind: "option"; group: FilterGroup; option: FilterOption; gi: number; oi: number };

export function FilterMenu({
  groups: rawGroups,
  value,
  defaultValue = {},
  onChange,
  defaultOpen,
  title = "Filters",
  hints = true,
  className,
}: FilterMenuProps) {
  // Gaps, groups without an options list and options without a label are skipped; ids stay as given
  const groups = (Array.isArray(rawGroups) ? rawGroups : [])
    .filter((g): g is FilterGroup => !!g && typeof g === "object")
    .map((g) => ({
      ...g,
      label: String(g.label ?? ""),
      options: (Array.isArray(g.options) ? g.options : []).filter((o): o is FilterOption => !!o && typeof o === "object").map((o) => ({ ...o, label: String(o.label ?? "") })),
    }));
  const uid = useId();
  const [inner, setInner] = useState<FilterValue>(defaultValue);
  const picked = value ?? inner;
  const [open, setOpen] = useState<Set<string>>(() => new Set(defaultOpen ?? groups.slice(0, 1).map((g) => g.id)));
  const [focus, setFocus] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const chipsInner = useRef<HTMLDivElement>(null);
  const chipsOuter = useSmoothHeight(chipsInner);

  const commit = (next: FilterValue) => {
    if (value === undefined) setInner(next);
    onChange?.(next);
  };
  // Only lists count – a string or a stray value in `value` picks nothing
  const pickedIn = (g: string) => (Array.isArray(picked[g]) ? picked[g] : []);
  const isOn = (g: string, o: string) => pickedIn(g).includes(o);
  const toggle = (g: string, o: string) => {
    const cur = pickedIn(g);
    commit({ ...picked, [g]: cur.includes(o) ? cur.filter((x) => x !== o) : [...cur, o] });
  };
  const toggleGroup = (g: string) =>
    setOpen((s) => {
      const next = new Set(s);
      if (next.has(g)) next.delete(g);
      else next.add(g);
      return next;
    });

  // Chips in the order of the groups and their options – one per picked id, even if an id repeats
  const seen = new Set<string>();
  const chips = groups.flatMap((g) =>
    g.options
      .filter((o) => isOn(g.id, o.id) && !seen.has(`${g.id}\u0000${o.id}`) && !!seen.add(`${g.id}\u0000${o.id}`))
      .map((o) => ({ group: g, option: o, label: `${g.chipPrefix ?? ""}${o.label}` })),
  );

  // Everything the arrow keys can reach, top to bottom
  // Keys come from positions, so groups or options that share an id stay reachable
  const rows: Row[] = groups.flatMap((g, gi) => [
    { kind: "group", group: g, gi } as Row,
    ...(open.has(g.id) ? g.options.map((o, oi) => ({ kind: "option", group: g, option: o, gi, oi }) as Row) : []),
  ]);
  const keyOf = (r: Row) => (r.kind === "group" ? `g:${r.gi}` : `o:${r.gi}:${r.oi}`);

  const moveTo = (key: string) => {
    setFocus(key);
    listRef.current?.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`)?.focus();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const i = rows.findIndex((r) => keyOf(r) === focus);
    const row = rows[i];
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))] ?? rows[0];
      moveTo(keyOf(next));
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      moveTo(keyOf(rows[e.key === "Home" ? 0 : rows.length - 1]));
    } else if (row && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
      e.preventDefault();
      const g = row.group.id;
      if (e.key === "ArrowRight" && !open.has(g)) toggleGroup(g);
      if (e.key === "ArrowLeft") {
        if (open.has(g)) toggleGroup(g);
        moveTo(`g:${row.gi}`);
      }
    } else if (row && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      if (row.kind === "group") toggleGroup(row.group.id);
      else toggle(row.group.id, row.option.id);
    }
  };

  return (
    <div className={["ui-fm", className].filter(Boolean).join(" ")}>
      <style href="ui-filter-menu" precedence="default">
        {css}
      </style>

      <div className="ui-fm__card">
        <div className="ui-fm__head">
          <span className="ui-fm__title" dir="auto" title={title}>
          {title}
        </span>
          <button type="button" className="ui-fm__clear" disabled={chips.length === 0} onClick={() => commit({})}>
            Clear all
          </button>
        </div>

        {/* Active filters – the box glides to its new height as chips come and go */}
        <div className="ui-fm__chips-outer" ref={chipsOuter}>
          <div className="ui-fm__chips" ref={chipsInner} aria-live="polite">
            {chips.map((c, i) => (
              <span key={i} className="ui-fm__chip">
                <span className="ui-fm__chip-label" dir="auto" title={c.label}>
                  {c.label}
                </span>
                <button type="button" aria-label={`Remove ${c.label}`} onClick={() => toggle(c.group.id, c.option.id)}>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />
                  </svg>
                </button>
              </span>
            ))}
          </div>
        </div>

        <div className="ui-fm__groups" ref={listRef} onKeyDown={onKeyDown}>
          {groups.map((g, gi) => {
            const isOpen = open.has(g.id);
            const count = new Set(pickedIn(g.id).filter((id) => g.options.some((o) => o.id === id))).size;
            const gKey = `g:${gi}`;
            return (
              <section key={`${g.id}#${gi}`} className="ui-fm__group" data-open={isOpen ? "" : undefined}>
                <button
                  type="button"
                  className="ui-fm__group-head"
                  data-key={gKey}
                  tabIndex={focus === gKey || (focus === null && gi === 0) ? 0 : -1}
                  aria-expanded={isOpen}
                  aria-controls={`${uid}-${gi}`}
                  onFocus={() => setFocus(gKey)}
                  onClick={() => toggleGroup(g.id)}
                >
                  <svg className="ui-fm__chevron" viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M6.5 9.5 12 15l5.5-5.5" />
                  </svg>
                  <span className="ui-fm__group-label" dir="auto" title={g.label}>
                  {g.label}
                </span>
                  <span className="ui-fm__group-count">{g.options.length.toLocaleString("en-US")}</span>
                  <span className="ui-fm__group-picked" aria-live="polite">
                    {count > 0 ? `${count} filter${count === 1 ? "" : "s"}` : ""}
                  </span>
                </button>
                {/* Opens and closes by animating its grid row from 0 to the content height */}
                <div className="ui-fm__panel" id={`${uid}-${gi}`} role="group" aria-label={g.label}>
                  <div className="ui-fm__panel-inner">
                    {g.options.map((o, oi) => {
                      const key = `o:${gi}:${oi}`;
                      const on = isOn(g.id, o.id);
                      return (
                        <button
                          key={`${o.id}#${oi}`}
                          type="button"
                          role="checkbox"
                          aria-checked={on}
                          className="ui-fm__option"
                          data-key={key}
                          tabIndex={isOpen && focus === key ? 0 : -1}
                          onFocus={() => setFocus(key)}
                          onClick={() => toggle(g.id, o.id)}
                        >
                          <span className="ui-fm__box" aria-hidden="true">
                            <svg viewBox="0 0 24 24">
                              <path d="m6 12.5 4 4 8-9" />
                            </svg>
                          </span>
                          <span className="ui-fm__option-label" dir="auto" title={o.label}>
                            {o.label}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </section>
            );
          })}
        </div>
      </div>

      {hints && (
        <div className="ui-fm__hints" aria-hidden="true">
          <span className="ui-fm__hint">
            <kbd>
              <svg viewBox="0 0 24 24">
                <path d="M12 5v14m0 0-5-5m5 5 5-5" />
              </svg>
            </kbd>
            <kbd>
              <svg viewBox="0 0 24 24">
                <path d="M12 19V5m0 0-5 5m5-5 5 5" />
              </svg>
            </kbd>
            To navigate
          </span>
          <span className="ui-fm__hint">
            <kbd>
              <svg viewBox="0 0 24 24">
                <path d="M18 6v6.5a2 2 0 0 1-2 2H7m0 0 3.5-3.5M7 14.5 10.5 18" />
              </svg>
            </kbd>
            To select
          </span>
        </div>
      )}
    </div>
  );
}

/** The outer box follows the inner box's height, with a transition after the first frame */
function useSmoothHeight(inner: RefObject<HTMLElement | null>) {
  const outer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const o = outer.current;
    const i = inner.current;
    if (!o || !i) return;
    const sync = () => {
      o.style.height = `${i.offsetHeight}px`;
    };
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(i);
    const frame = requestAnimationFrame(() => o.setAttribute("data-smooth", ""));
    return () => {
      ro.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [inner]);
  return outer;
}

/* ---------- Styles ---------- */

const css = /* css */ `
.ui-fm {
  --ui-fm-tray: var(--aui-subtle, #f0f0f0);
  --ui-fm-card: var(--aui-surface, #ffffff);
  --ui-fm-card-line: var(--aui-border, #e5e5e5);
  --ui-fm-ink: var(--aui-ink, #171717);
  --ui-fm-text: var(--aui-ink, #404040);
  --ui-fm-muted: var(--aui-muted, #8f8f8f);
  --ui-fm-chip: var(--aui-subtle, #f3f3f3);
  --ui-fm-chip-hover: #ebebeb;
  --ui-fm-box: #f0f0f0;
  --ui-fm-box-line: var(--aui-border-strong, #e3e3e3);
  --ui-fm-check: var(--aui-on-primary, #ffffff);
  --ui-fm-row-hover: var(--aui-subtle, #f7f7f7);
  --ui-fm-kbd: #ffffff;
  --ui-fm-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-fm-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
  --ui-fm-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  width: 100%;
  max-width: 420px;
  padding: 6px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 8px);
  background: var(--ui-fm-tray);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  color: var(--ui-fm-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-fm *, .ui-fm *::before, .ui-fm *::after { box-sizing: border-box; }
.ui-fm button { font: inherit; color: inherit; margin: 0; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-fm button:focus-visible { outline: 2px solid var(--ui-fm-focus); outline-offset: 2px; }

.ui-fm__card {
  padding: 16px 16px 10px;
  border: 1px solid var(--ui-fm-card-line);
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-fm-card);
  box-shadow: var(--ui-fm-shadow);
}

/* ---------- Header ---------- */

.ui-fm__head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 2px; }
.ui-fm__title { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: start; font-size: 15px; font-weight: 600; letter-spacing: -0.01em; }
.ui-fm__clear {
  flex: none;
  padding: 4px 6px;
  margin-right: -6px !important;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: none;
  font-size: 13px;
  color: var(--ui-fm-muted) !important;
  transition: color 160ms ease, background-color 160ms ease, opacity 200ms ease;
}
.ui-fm__clear:hover:not(:disabled) { color: var(--ui-fm-ink) !important; background: var(--ui-fm-row-hover); }
.ui-fm__clear:disabled { opacity: 0.45; cursor: default; }

/* ---------- Chips ---------- */

.ui-fm__chips-outer { overflow: hidden; }
.ui-fm__chips-outer[data-smooth] { transition: height 320ms var(--ui-fm-ease); }
.ui-fm__chips { display: flex; flex-wrap: wrap; gap: 6px; padding-top: 12px; }
.ui-fm__chips:empty { padding-top: 0; }
.ui-fm__chip {
  display: inline-flex;
  min-width: 0;
  max-width: 100%;
  align-items: center;
  gap: 2px;
  height: 30px;
  padding: 0 4px 0 11px;
  border-radius: calc(var(--aui-radius-sm, 7px) + 3px);
  background: var(--ui-fm-chip);
  font-size: 13px;
  color: var(--ui-fm-text);
  white-space: nowrap;
  animation: ui-fm-chip-in 260ms var(--ui-fm-ease) both;
}
.ui-fm__chip-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-fm__chip button {
  display: grid;
  flex: none;
  place-items: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) - 1px);
  background: none;
  color: var(--ui-fm-muted);
  transition: background-color 160ms ease, color 160ms ease;
}
.ui-fm__chip button:hover { background: var(--ui-fm-chip-hover); color: var(--ui-fm-ink); }
.ui-fm__chip svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }

/* ---------- Groups ---------- */

.ui-fm__groups { display: grid; grid-template-columns: minmax(0, 1fr); padding-top: 6px; }
.ui-fm__group-head {
  display: flex;
  align-items: center;
  gap: 7px;
  width: calc(100% + 12px);
  height: 36px;
  margin: 2px -6px 0 !important;
  padding: 0 8px 0 6px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 3px);
  background: none;
  text-align: left;
  transition: background-color 160ms ease;
}
.ui-fm__group-head:hover { background: var(--ui-fm-row-hover); }
.ui-fm__chevron {
  width: 16px;
  height: 16px;
  flex: none;
  fill: none;
  stroke: var(--ui-fm-text);
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  transform: rotate(-90deg);
  transition: transform 260ms var(--ui-fm-ease);
}
.ui-fm__group[data-open] .ui-fm__chevron { transform: none; }
.ui-fm__group-label { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: start; font-size: 14px; font-weight: 500; }
.ui-fm__group-count { flex: none; font-size: 12.5px; color: var(--ui-fm-muted); font-variant-numeric: tabular-nums; }
.ui-fm__group-picked { flex: none; margin-left: auto; white-space: nowrap; font-size: 12.5px; color: var(--ui-fm-muted); }

.ui-fm__panel {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 320ms var(--ui-fm-ease);
}
.ui-fm__group[data-open] .ui-fm__panel { grid-template-rows: 1fr; }
.ui-fm__panel-inner {
  min-height: 0;
  overflow: hidden;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 1px;
  padding: 0 0 0;
  opacity: 0;
  transition: opacity 220ms ease, padding 320ms var(--ui-fm-ease);
}
.ui-fm__group[data-open] .ui-fm__panel-inner { opacity: 1; padding: 2px 0 6px; }
/* A long list scrolls inside the open group, so the card keeps a sane height */
.ui-fm__group[data-open] .ui-fm__panel-inner { max-height: 340px; overflow-x: hidden; overflow-y: auto; overscroll-behavior: contain; }

.ui-fm__option {
  display: flex;
  align-items: center;
  gap: 12px;
  width: calc(100% + 12px);
  height: 34px;
  margin: 0 -6px !important;
  padding: 0 6px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 3px);
  background: none;
  font-size: 14px;
  color: var(--ui-fm-text) !important;
  text-align: left;
  transition: background-color 160ms ease;
}
.ui-fm__option-label { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: start; }
.ui-fm__option:hover { background: var(--ui-fm-row-hover); }
.ui-fm__option:focus-visible { outline-offset: -2px; }
.ui-fm__box {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  flex: none;
  border-radius: 6px;
  background: var(--ui-fm-box);
  box-shadow: inset 0 0 0 1px var(--ui-fm-box-line);
  transition: background-color 180ms ease, box-shadow 180ms ease;
}
.ui-fm__box svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: var(--ui-fm-check);
  stroke-width: 2.2;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 20;
  stroke-dashoffset: 20;
  transition: stroke-dashoffset 260ms var(--ui-fm-ease);
}
.ui-fm__option[aria-checked="true"] .ui-fm__box { background: var(--aui-primary, var(--ui-fm-ink)); box-shadow: inset 0 0 0 1px var(--aui-primary, var(--ui-fm-ink)); }
.ui-fm__option[aria-checked="true"] .ui-fm__box svg { stroke-dashoffset: 0; }

/* ---------- Keyboard hints on the tray ---------- */

.ui-fm__hints { display: flex; justify-content: space-between; gap: 12px; padding: 10px 8px 4px; }
.ui-fm__hint { display: inline-flex; align-items: center; gap: 5px; font-size: 12.5px; color: var(--ui-fm-text); }
.ui-fm__hint kbd {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: calc(var(--aui-radius-sm, 7px) - 1px);
  background: var(--ui-fm-kbd);
  box-shadow: 0 0 0 1px var(--ui-fm-card-line), 0 1px 1px rgba(0, 0, 0, 0.04);
}
.ui-fm__hint kbd:last-of-type { margin-right: 4px; }
.ui-fm__hint svg { width: 13px; height: 13px; fill: none; stroke: var(--ui-fm-text); stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }

@keyframes ui-fm-chip-in { from { opacity: 0; transform: scale(0.9); } }

@media (prefers-reduced-motion: reduce) {
  .ui-fm__chips-outer[data-smooth], .ui-fm__panel, .ui-fm__panel-inner, .ui-fm__chevron, .ui-fm__box svg { transition: none; }
  .ui-fm__chip { animation: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-fm {
  --ui-fm-tray: var(--aui-subtle, #161618);
  --ui-fm-card: var(--aui-surface, #232326);
  --ui-fm-card-line: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-fm-ink: var(--aui-ink, #ededed);
  --ui-fm-text: var(--aui-ink, #c4c4c4);
  --ui-fm-muted: var(--aui-muted, #8f8f8f);
  --ui-fm-chip: var(--aui-subtle, #2a2a2d);
  --ui-fm-chip-hover: #313135;
  --ui-fm-box: #2a2a2d;
  --ui-fm-box-line: var(--aui-border-strong, rgba(255, 255, 255, 0.1));
  --ui-fm-check: var(--aui-on-primary, #121213);
  --ui-fm-row-hover: var(--aui-subtle, rgba(255, 255, 255, 0.05));
  --ui-fm-kbd: #232326;
  --ui-fm-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-fm-shadow: 0 1px 2px rgba(0, 0, 0, 0.4);
}
`;
```

### Empty State
- Tier: Free
- File path it installs to: components/ui/empty-state.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { createElement, type ComponentPropsWithRef, type ReactNode } from "react";

/*
 * Empty State – a single self-contained file.
 * What a list, table or panel shows while there is nothing in it: an icon on a soft tile, a title, one line on what
 * will show up here, and a button for the first step. Framed in a dashed drop area, or bare inside a panel.
 * The styles are injected below, so no extra files are needed.
 */

/** An icon from Hugeicons (e.g. `import { Plug01Icon } from "@hugeicons/core-free-icons"`) – drawn inline */
export type HugeIcon = readonly (readonly [string, { readonly [key: string]: string | number }])[];

export type EmptyStateProps = Omit<ComponentPropsWithRef<"div">, "title"> & {
  /** What's empty, e.g. "No schedules yet" */
  title: ReactNode;
  /** One line on what will show up here, or how to get there */
  text?: ReactNode;
  /** The first step – usually a small secondary Button; several buttons sit in a row */
  action?: ReactNode;
  /** The glyph on the tile: an inline SVG or a Hugeicons icon object. Defaults to a file; null shows no tile */
  icon?: ReactNode | HugeIcon;
  /** Without the frame – for a panel or page where it is the only content */
  bare?: boolean;
  /** Fills its parent's height and centres itself in it – for a list or table area that keeps its size */
  tall?: boolean;
};

export function EmptyState({ title, text, action, icon = FILE, bare, tall, className, ...rest }: EmptyStateProps) {
  return (
    <>
      {/* React 19 hoists this into <head> once, no matter how many render */}
      <style href="ui-empty-state" precedence="default">
        {css}
      </style>
      <div className={["ui-est", className].filter(Boolean).join(" ")} data-bare={bare || undefined} data-tall={tall || undefined} {...rest}>
        {/* icon={null}: no tile at all, the title moves up */}
        {icon != null && icon !== false && (
          <span className="ui-est__icon" aria-hidden="true">
            <Glyph icon={icon} />
          </span>
        )}
        <p className="ui-est__title">{title}</p>
        {text != null && text !== false && <p className="ui-est__text">{text}</p>}
        {action != null && action !== false && <div className="ui-est__action">{action}</div>}
      </div>
    </>
  );
}

const isHugeIcon = (icon: unknown): icon is HugeIcon =>
  Array.isArray(icon) && icon.length > 0 && icon.every((part) => Array.isArray(part) && typeof part[0] === "string");

/** Draws a Hugeicons icon object as an inline SVG; anything else is shown as it is */
function Glyph({ icon }: { icon: ReactNode | HugeIcon }) {
  if (!isHugeIcon(icon)) return <>{icon}</>;
  return (
    <svg viewBox="0 0 24 24" fill="none" focusable="false">
      {icon.map(([tag, { key, ...attrs }], i) =>
        createElement(tag, { ...attrs, key: String(key ?? i), ...("strokeWidth" in attrs ? { strokeWidth: STROKE } : null) }),
      )}
    </svg>
  );
}
const STROKE = 1.75;

/** The default glyph: a file – Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */
const line = { stroke: "currentColor", strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "1.5" };
const FILE: HugeIcon = [
  ["path", { d: "M8 17H16", ...line }],
  ["path", { d: "M8 13H12", ...line }],
  [
    "path",
    {
      d: "M13 2.5V3C13 5.82843 13 7.24264 13.8787 8.12132C14.7574 9 16.1716 9 19 9H19.5M20 10.6569V14C20 17.7712 20 19.6569 18.8284 20.8284C17.6569 22 15.7712 22 12 22C8.22876 22 6.34315 22 5.17157 20.8284C4 19.6569 4 17.7712 4 14V9.45584C4 6.21082 4 4.58831 4.88607 3.48933C5.06508 3.26731 5.26731 3.06508 5.48933 2.88607C6.58831 2 8.21082 2 11.4558 2C12.1614 2 12.5141 2 12.8372 2.11401C12.9044 2.13772 12.9702 2.165 13.0345 2.19575C13.3436 2.34355 13.593 2.593 14.0919 3.09188L18.8284 7.82843C19.4065 8.40649 19.6955 8.69552 19.8478 9.06306C20 9.4306 20 9.83935 20 10.6569Z",
      ...line,
    },
  ],
];

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors as variables – override them on .ui-est (see Theming in the docs) */
.ui-est {
  --ui-est-title: var(--aui-ink, #171717);
  --ui-est-text: var(--aui-muted, #737373);
  --ui-est-icon: var(--aui-muted, #737373);
  --ui-est-tile: var(--aui-surface, #ffffff);
  --ui-est-tile-line: var(--aui-border, #e5e5e5);
  --ui-est-tile-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
  --ui-est-frame: #fafafa;
  --ui-est-line: var(--aui-border, #e5e5e5);

  display: flex;
  flex-direction: column;
  align-items: center;
  box-sizing: border-box;
  min-width: 0;
  padding: 48px 24px 52px;
  border: 1px dashed var(--ui-est-line);
  border-radius: calc(var(--aui-radius, 12px) + 4px);
  background: var(--ui-est-frame);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  line-height: 21px;
  letter-spacing: -0.01em;
  text-align: center;
  -webkit-font-smoothing: antialiased;
}
/* bare: no frame – the panel or page around it is the frame */
.ui-est[data-bare] {
  padding: 0;
  border: 0;
  background: none;
}
/* tall: fills its parent's height, the content in the middle */
.ui-est[data-tall] {
  justify-content: center;
  min-height: 100%;
}

/* The icon on a small white card */
.ui-est__icon {
  display: grid;
  place-items: center;
  flex: none;
  box-sizing: border-box;
  width: 44px;
  height: 44px;
  border: 1px solid var(--ui-est-tile-line);
  border-radius: 12px;
  background: var(--ui-est-tile);
  box-shadow: var(--ui-est-tile-shadow);
  color: var(--ui-est-icon);
}
.ui-est__icon > svg,
.ui-est__icon > img {
  display: block;
  width: 20px;
  height: 20px;
}
.ui-est__title {
  max-width: 100%;
  margin: 0;
  font-weight: 500;
  color: var(--ui-est-title);
  overflow-wrap: anywhere;
}
.ui-est__icon + .ui-est__title { margin-top: 16px; }
.ui-est__text {
  max-width: 430px;
  margin: 4px 0 0;
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-est-text);
  text-wrap: balance;
  overflow-wrap: anywhere;
}
.ui-est__action {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 20px;
}

/* Small screens: a tighter frame */
@media (max-width: 560px) {
  .ui-est:not([data-bare]) {
    padding: 36px 18px 40px;
  }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-est {
  --ui-est-title: var(--aui-ink, #ededed);
  --ui-est-text: var(--aui-muted, #8f8f8f);
  --ui-est-icon: var(--aui-muted, #8f8f8f);
  --ui-est-tile: var(--aui-surface, #232326);
  --ui-est-tile-line: var(--aui-border, rgba(255, 255, 255, 0.1));
  --ui-est-tile-shadow: 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-est-frame: rgba(255, 255, 255, 0.02);
  --ui-est-line: var(--aui-border, rgba(255, 255, 255, 0.12));
}
`;
```

### Dialog
- Tier: Free
- File path it installs to: components/ui/dialog.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import {
  cloneElement,
  isValidElement,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentPropsWithoutRef,
  type CSSProperties,
  type MouseEvent as ReactMouseEvent,
  type ReactElement,
  type ReactNode,
  type RefObject,
} from "react";

/*
 * Dialog – a single self-contained file.
 * A modal window on a dimmed backdrop: a white card with a title, a quiet line, any content and a close ×, its actions
 * on the gray tray below.
 * It is a native <dialog> opened with showModal(), so it sits in the top layer, the page behind it is inert and the
 * browser keeps the focus inside. Escape and a press on the backdrop close it, the focus goes to the first control
 * (or one you pick) and back to what opened it, and the page under it stops scrolling. Long content scrolls inside
 * while the title and the actions stay put. On phones it becomes a sheet from the bottom.
 * AlertDialog, exported from the same file, asks to confirm one thing: no backdrop close, the focus on the safe
 * action, a red confirm button for things that can't be undone.
 * The styles are injected below, so no extra files are needed.
 */

type TriggerProps = {
  onClick?: (e: ReactMouseEvent<HTMLElement>) => void;
  "aria-haspopup"?: "dialog";
  "aria-expanded"?: boolean;
};

type Shared = Omit<ComponentPropsWithoutRef<"dialog">, "title" | "open" | "children" | "onCancel" | "onClose"> & {
  /** Shows it – pass it with onOpenChange to control it, or leave it out and use trigger */
  open?: boolean;
  /** Open from the start when it isn't controlled */
  defaultOpen?: boolean;
  /** Called with false on Escape, a backdrop press, the × or an action – and with true from the trigger */
  onOpenChange?: (open: boolean) => void;
  /** A button that opens it – it gets the click, aria-haspopup and aria-expanded, and the focus back on close */
  trigger?: ReactElement<TriggerProps>;
  /** The heading – it also names the dialog */
  title: ReactNode;
  /** A quiet line under the title – read out with it */
  description?: ReactNode;
  /** sm: 400px · md: 480px · lg: 720px – never wider than the window */
  size?: "sm" | "md" | "lg";
  /** Any width instead of a size, e.g. 560 or "40rem" */
  width?: number | string;
  /** The control that gets the focus on open – by default the first one in the content, then in the footer */
  initialFocus?: RefObject<HTMLElement | null>;
  /** Stays inside its nearest positioned parent (an app frame, a preview) instead of covering the window */
  contained?: boolean;
};

export type DialogProps = Shared & {
  /** The content – it scrolls when it is taller than the window */
  children?: ReactNode;
  /** The actions, aligned to the end – they stay in view while the content scrolls */
  footer?: ReactNode;
  /** A press on the backdrop closes it */
  closeOnBackdrop?: boolean;
  /** Shows the close × in the corner */
  closeButton?: boolean;
  /** The ×'s accessible name and tooltip */
  closeLabel?: string;
};

export function Dialog({
  open,
  defaultOpen,
  onOpenChange,
  trigger,
  title,
  description,
  size = "md",
  width,
  initialFocus,
  contained,
  children,
  footer,
  closeOnBackdrop = true,
  closeButton = true,
  closeLabel = "Close",
  ...rest
}: DialogProps) {
  const [isOpen, setOpen, opener] = useOpenState(open, defaultOpen, onOpenChange);
  return (
    <>
      {withTrigger(trigger, isOpen, setOpen, opener)}
      <Layer
        {...rest}
        open={isOpen}
        onDismiss={() => setOpen(false)}
        title={title}
        description={description}
        size={size}
        width={width}
        initialFocus={initialFocus}
        contained={contained}
        closeOnBackdrop={closeOnBackdrop}
        opener={opener}
        close={closeButton ? { label: closeLabel, onClick: () => setOpen(false) } : undefined}
        footer={footer}
      >
        {children}
      </Layer>
    </>
  );
}

export type AlertDialogProps = Shared & {
  /** More than the description – a list of what goes, a checkbox */
  children?: ReactNode;
  /** The confirm button's label – say what happens, e.g. "Delete agent" */
  confirmLabel?: ReactNode;
  /** The safe button's label – it gets the focus */
  cancelLabel?: ReactNode;
  /** Confirmed – return a promise to keep it open with a busy button until it settles (it stays open if it fails) */
  onConfirm?: () => void | Promise<unknown>;
  /** Cancelled – by the button, Escape or the trigger again */
  onCancel?: () => void;
  /** A red confirm button – for things that can't be undone */
  danger?: boolean;
};

export function AlertDialog({
  open,
  defaultOpen,
  onOpenChange,
  trigger,
  title,
  description,
  size = "sm",
  width,
  initialFocus,
  contained,
  children,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  onConfirm,
  onCancel,
  danger,
  ...rest
}: AlertDialogProps) {
  const [isOpen, setOpen, opener] = useOpenState(open, defaultOpen, onOpenChange);
  const [busy, setBusy] = useState(false);
  const safe = useRef<HTMLButtonElement>(null);
  const cancel = () => {
    if (busy) return;
    onCancel?.();
    setOpen(false);
  };
  const confirm = async () => {
    if (busy) return;
    const result = onConfirm?.();
    if (!result || typeof (result as Promise<unknown>).then !== "function") return setOpen(false);
    setBusy(true);
    try {
      await result;
      setOpen(false);
    } catch {
      // Stays open, so it can be tried again
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {withTrigger(trigger, isOpen, setOpen, opener)}
      <Layer
        {...rest}
        alert
        open={isOpen}
        onDismiss={cancel}
        title={title}
        description={description}
        size={size}
        width={width}
        initialFocus={initialFocus ?? safe}
        contained={contained}
        closeOnBackdrop={false}
        busy={busy}
        opener={opener}
        footer={
          <>
            <button ref={safe} type="button" className="ui-dlg__btn" disabled={busy} onClick={cancel}>
              {cancelLabel}
            </button>
            <button
              type="button"
              className="ui-dlg__btn"
              data-tone={danger ? "danger" : "primary"}
              data-busy={busy || undefined}
              aria-disabled={busy || undefined}
              onClick={confirm}
            >
              <span className="ui-dlg__btn-label">{confirmLabel}</span>
              {busy && <span className="ui-dlg__spin" aria-hidden="true" />}
            </button>
          </>
        }
      >
        {children}
      </Layer>
    </>
  );
}

/* ---------- The layer both build on ---------- */

type LayerProps = Omit<Shared, "defaultOpen" | "onOpenChange" | "trigger"> & {
  open: boolean;
  onDismiss: () => void;
  closeOnBackdrop: boolean;
  opener: RefObject<HTMLElement | null>;
  alert?: boolean;
  busy?: boolean;
  close?: { label: string; onClick: () => void };
  footer?: ReactNode;
  children?: ReactNode;
};

/** How long the way out takes – the backdrop and the card fade, a sheet slides down */
const EXIT_MS = 200;

function Layer({
  open,
  onDismiss,
  title,
  description,
  size = "md",
  width,
  initialFocus,
  contained,
  closeOnBackdrop,
  opener,
  alert,
  busy,
  close,
  footer,
  children,
  className,
  style,
  ...rest
}: LayerProps) {
  const uid = useId();
  const titleId = `${uid}-title`;
  const descId = `${uid}-desc`;
  const layer = useRef<HTMLDialogElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const dismiss = useRef(onDismiss);
  dismiss.current = onDismiss;
  const blocked = useRef(busy);
  blocked.current = busy;
  // Contained and open from the first render (a demo, a restored view) leaves the focus where it is
  const firstOpen = useRef(open);

  // Shown while open and through the way out; a new open during the way out picks it up again
  const [shown, setShown] = useState(open);
  const [leaving, setLeaving] = useState(false);
  const [was, setWas] = useState(open);
  if (open !== was) {
    setWas(open);
    if (open) {
      setShown(true);
      setLeaving(false);
    } else if (shown) setLeaving(true);
  }
  useEffect(() => {
    if (!leaving) return;
    const t = window.setTimeout(() => {
      setShown(false);
      setLeaving(false);
    }, reduced() ? 0 : EXIT_MS);
    return () => window.clearTimeout(t);
  }, [leaving]);

  // Open: into the top layer (or in place when contained), the page locked, the focus inside; closed: all undone
  useLayoutEffect(() => {
    const el = layer.current;
    if (!shown || !el) return;
    const back = opener.current ?? (document.activeElement as HTMLElement | null);
    opener.current = null;
    const modal = !contained;
    if (!el.open) {
      if (modal) el.showModal();
      else el.show();
    }
    if (modal) lockScroll();
    if (modal || !firstOpen.current) {
      const target =
        initialFocus?.current ??
        el.querySelector<HTMLElement>("[data-autofocus]") ??
        firstControl(el.querySelector(".ui-dlg__body")) ??
        firstControl(el.querySelector(".ui-dlg__foot")) ??
        firstControl(el) ??
        panel.current;
      target?.focus({ preventScroll: true });
    }
    firstOpen.current = false;

    // Escape: the native cancel when modal, a key listener when contained
    const cancel = (e: Event) => {
      e.preventDefault();
      if (!blocked.current) dismiss.current();
    };
    // Closed by the browser itself (a second Escape) – tell the owner; while busy it opens again
    const closed = () => {
      // A close from an earlier run of this effect (React re-runs it, e.g. in Strict Mode) lands while it's open again
      if (el.open) return;
      if (!blocked.current) return dismiss.current();
      if (modal) el.showModal();
      else el.show();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        // Keeps a page's own Escape (closing a detail view) from firing as well
        e.stopPropagation();
        if (!modal && !e.defaultPrevented) cancel(e);
      }
      if (e.key === "Tab" && !modal) trapTab(e, el);
    };
    el.addEventListener("cancel", cancel);
    el.addEventListener("close", closed);
    el.addEventListener("keydown", key);
    return () => {
      el.removeEventListener("cancel", cancel);
      el.removeEventListener("close", closed);
      el.removeEventListener("keydown", key);
      const inside = el.contains(document.activeElement);
      if (el.open) el.close();
      if (modal) unlockScroll();
      const at = document.activeElement;
      if (back?.isConnected && (inside || !at || at === document.body)) back.focus({ preventScroll: true });
    };
  }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps

  // A press that starts and ends on the backdrop closes it; when it can't, the card gives a small nudge instead
  const downOnBackdrop = useRef(false);
  const onBackdrop = (e: ReactMouseEvent<HTMLDialogElement>) => {
    const hit = downOnBackdrop.current && e.target === e.currentTarget;
    downOnBackdrop.current = false;
    if (!hit || leaving) return;
    if (closeOnBackdrop && !busy) return dismiss.current();
    if (!reduced()) panel.current?.animate([{ transform: "scale(1)" }, { transform: "scale(1.012)" }, { transform: "scale(1)" }], { duration: 240, easing: "ease-out" });
  };

  if (!shown) return null;
  const panelStyle = width != null ? ({ "--ui-dlg-w": typeof width === "number" ? `${width}px` : width } as CSSProperties) : undefined;

  return (
    <dialog
      {...rest}
      ref={layer}
      className={["ui-dlg", className].filter(Boolean).join(" ")}
      style={style}
      role={alert ? "alertdialog" : rest.role}
      aria-modal={contained ? true : undefined}
      aria-labelledby={titleId}
      aria-describedby={shows(description) ? descId : rest["aria-describedby"]}
      aria-busy={busy || undefined}
      data-contained={contained || undefined}
      data-leaving={leaving || undefined}
      onPointerDown={(e) => (downOnBackdrop.current = e.target === e.currentTarget)}
      onClick={onBackdrop}
    >
      {/* React 19 hoists this into <head> once, no matter how many dialogs render */}
      <style href="ui-dialog" precedence="default">
        {css}
      </style>
      <div ref={panel} className="ui-dlg__panel" data-size={size} data-alert={alert || undefined} tabIndex={-1} style={panelStyle}>
        <div className="ui-dlg__card">
          <div className="ui-dlg__head">
            <div className="ui-dlg__heading">
              <h2 className="ui-dlg__title" id={titleId}>
                {title}
              </h2>
              {shows(description) && (
                <p className="ui-dlg__desc" id={descId}>
                  {description}
                </p>
              )}
            </div>
            {close && (
              <button type="button" className="ui-dlg__close" aria-label={close.label} title={close.label} onClick={close.onClick}>
                {/* Cancel01 – Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */}
                <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false">
                  <path d="M18 6L6.00081 17.9992M17.9992 18L6 6.00085" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>
            )}
          </div>
          {shows(children) && <div className="ui-dlg__body">{children}</div>}
        </div>
        {shows(footer) && <div className="ui-dlg__foot">{footer}</div>}
      </div>
    </dialog>
  );
}

/* ---------- Helpers ---------- */

/** Controlled when open is passed, its own state otherwise; the third value remembers the trigger for the way back */
function useOpenState(open: boolean | undefined, defaultOpen: boolean | undefined, onOpenChange: ((open: boolean) => void) | undefined) {
  const [own, setOwn] = useState(defaultOpen ?? false);
  const opener = useRef<HTMLElement | null>(null);
  const controlled = open !== undefined;
  const value = controlled ? open : own;
  const set = (next: boolean) => {
    if (next === value) return;
    if (!controlled) setOwn(next);
    onOpenChange?.(next);
  };
  return [value, set, opener] as const;
}

/** The trigger with the click that opens it – it is remembered, so the focus comes back to it even in Safari */
function withTrigger(trigger: ReactElement<TriggerProps> | undefined, open: boolean, setOpen: (open: boolean) => void, opener: RefObject<HTMLElement | null>) {
  if (!isValidElement(trigger)) return null;
  return cloneElement(trigger, {
    "aria-haspopup": "dialog",
    "aria-expanded": open,
    onClick: (e: ReactMouseEvent<HTMLElement>) => {
      trigger.props.onClick?.(e);
      if (e.defaultPrevented) return;
      opener.current = e.currentTarget;
      setOpen(true);
    },
  });
}

/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

const reduced = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

const FOCUSABLE = "input, textarea, select, button, [href], [tabindex], [contenteditable='true']";

/** The controls inside that are shown and reachable by Tab */
const controls = (root: Element | null) =>
  root
    ? [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
        (el) => el.tabIndex >= 0 && !(el as HTMLButtonElement).disabled && el.getClientRects().length > 0,
      )
    : [];
const firstControl = (root: Element | null) => controls(root)[0] ?? null;

/** Contained: Tab and Shift+Tab go round inside, like the browser does for a modal */
function trapTab(e: KeyboardEvent, root: HTMLElement) {
  const list = controls(root);
  if (!list.length) return e.preventDefault();
  const first = list[0];
  const last = list[list.length - 1];
  const at = document.activeElement;
  const outside = !at || !list.includes(at as HTMLElement);
  if (e.shiftKey && (at === first || outside)) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && (at === last || outside)) {
    e.preventDefault();
    first.focus();
  }
}

/** The page stops scrolling while a dialog is open – counted, so stacked dialogs unlock only once the last closes */
let locks = 0;
let saved: { overflow: string; gutter: string } | null = null;
function lockScroll() {
  if (locks++ > 0) return;
  const html = document.documentElement;
  // The scrollbar's room is kept, so the page doesn't shift sideways
  const bar = window.innerWidth - html.clientWidth;
  saved = { overflow: html.style.overflow, gutter: html.style.scrollbarGutter };
  html.style.overflow = "hidden";
  if (bar > 0) html.style.scrollbarGutter = "stable";
}
function unlockScroll() {
  if (--locks > 0 || !saved) return;
  locks = 0;
  const html = document.documentElement;
  html.style.overflow = saved.overflow;
  html.style.scrollbarGutter = saved.gutter;
  saved = null;
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-dlg (see Theming in the docs) */
.ui-dlg {
  --ui-dlg-scrim: rgba(0, 0, 0, 0.18);
  --ui-dlg-tray: var(--aui-subtle, #f0f0f0);
  --ui-dlg-surface: var(--aui-surface, #ffffff);
  --ui-dlg-strong: var(--aui-ink, #171717);
  --ui-dlg-ink: var(--aui-ink, #171717);
  --ui-dlg-text: var(--aui-muted, #6b6b6b);
  --ui-dlg-icon: var(--aui-muted, #737373);
  --ui-dlg-line: var(--aui-border, #ececec);
  --ui-dlg-wash: #f0f0f0;
  --ui-dlg-shadow: var(--aui-shadow-popover, 0 0 0 1px rgba(0, 0, 0, 0.04), 0 24px 56px -12px rgba(0, 0, 0, 0.28), 0 6px 16px -6px rgba(0, 0, 0, 0.08));
  --ui-dlg-btn: var(--aui-surface, #ffffff);
  --ui-dlg-btn-hover: #fafafa;
  --ui-dlg-btn-line: var(--aui-border, #e5e5e5);
  --ui-dlg-on-dark: #fafafa;
  --ui-dlg-dark-top: #323137;
  --ui-dlg-dark-bottom: #201e25;
  --ui-dlg-dark-hover-top: #3c3b42;
  --ui-dlg-dark-hover-bottom: #29272f;
  --ui-dlg-edge-top: #4b4951;
  --ui-dlg-edge-bottom: #18171b;
  --ui-dlg-ring: #0d0d0d;
  --ui-dlg-danger: var(--aui-danger, #c4320a);
  --ui-dlg-danger-bg: #ffe9e6;
  --ui-dlg-danger-bg-hover: #ffdcd6;
  --ui-dlg-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-dlg-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));

  /* The layer: the whole window (or its frame when contained), dimmed, the card in the middle */
  position: fixed;
  inset: 0;
  z-index: 1000;
  display: flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  width: 100%;
  height: 100%;
  max-width: none;
  max-height: none;
  margin: 0;
  padding: 24px 16px;
  border: 0;
  background: var(--ui-dlg-scrim);
  color: var(--ui-dlg-ink);
  overflow: hidden;
  overscroll-behavior: contain;
  container: ui-dlg / size;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  font-weight: 400;
  letter-spacing: -0.006em;
  text-align: start;
  -webkit-font-smoothing: antialiased;
  animation: ui-dlg-scrim 180ms ease both;
}
.ui-dlg:not([open]) { display: none; }
.ui-dlg::backdrop { background: transparent; }
.ui-dlg[data-contained] { position: absolute; z-index: 70; }
.ui-dlg *, .ui-dlg *::before, .ui-dlg *::after { box-sizing: border-box; }

/* The gray tray: the white card on top, the actions on the tray below it */
.ui-dlg__panel {
  --ui-dlg-w: 480px;
  position: relative;
  display: flex;
  flex-direction: column;
  width: var(--ui-dlg-w);
  max-width: 100%;
  max-height: 100%;
  min-height: 0;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-dlg-tray);
  box-shadow: var(--ui-dlg-shadow);
  animation: ui-dlg-in 260ms var(--ui-dlg-ease) both;
}
.ui-dlg__panel[data-size="sm"] { --ui-dlg-w: 400px; }
.ui-dlg__panel[data-size="lg"] { --ui-dlg-w: 720px; }
.ui-dlg__panel:focus { outline: none; }

/* The white card: header and content; the content scrolls, the header stays */
.ui-dlg__card {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-height: 0;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-dlg-surface);
  box-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-dlg-line), 0 1px 2px rgba(0, 0, 0, 0.04));
  /* Normally only the content scrolls; when even the title doesn't fit (a short frame, a phone on its side) the card
     scrolls as a whole – the actions sit on the tray below it and stay in view */
  overflow: hidden auto;
}

/* Title and quiet line; the × sits on the title's first line */
.ui-dlg__head {
  display: flex;
  flex: none;
  align-items: flex-start;
  gap: 12px;
  padding-block: 18px 0;
  padding-inline: 20px 13px;
}
.ui-dlg__head:not(:has(.ui-dlg__close)) { padding-inline-end: 20px; }
.ui-dlg__head:last-child { padding-bottom: 20px; }
.ui-dlg__panel[data-alert] .ui-dlg__head { padding-top: 20px; }
.ui-dlg__heading { display: grid; flex: 1; gap: 4px; min-width: 0; }
.ui-dlg__title { margin: 0; font-size: 15px; line-height: 22px; font-weight: 500; letter-spacing: -0.01em; color: var(--ui-dlg-strong); overflow-wrap: anywhere; }
.ui-dlg__desc { margin: 0; color: var(--ui-dlg-text); overflow-wrap: anywhere; }

.ui-dlg__close {
  position: relative;
  display: grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  margin: -5px 0 0;
  padding: 0;
  border: 0;
  border-radius: calc(var(--aui-radius, 12px) - 2px);
  background: transparent;
  color: var(--ui-dlg-icon);
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 160ms ease, color 160ms ease, transform 160ms var(--ui-dlg-ease);
}
.ui-dlg__close svg { display: block; width: 16px; height: 16px; }
.ui-dlg__close:hover { background: var(--ui-dlg-wash); color: var(--ui-dlg-ink); }
.ui-dlg__close:active { transform: scale(0.94); }

/*
 * The content scrolls under the fixed header. A hairline shows at the top once it is scrolled and at the bottom
 * while there is more – drawn by covers that scroll along with the content, so no script is needed
 */
.ui-dlg__body {
  flex: 1 1 auto;
  min-height: 0;
  padding: 12px 20px 20px;
  overflow: auto;
  overscroll-behavior: contain;
  overflow-wrap: anywhere;
  background:
    linear-gradient(var(--ui-dlg-surface) 0 0) top / 100% 2px no-repeat local,
    linear-gradient(var(--ui-dlg-surface) 0 0) bottom / 100% 2px no-repeat local,
    linear-gradient(var(--ui-dlg-line) 0 0) top / 100% 1px no-repeat scroll,
    linear-gradient(var(--ui-dlg-line) 0 0) bottom / 100% 1px no-repeat scroll,
    var(--ui-dlg-surface);
}

/* The actions on the tray, aligned to the end – as far from the card as from the tray's edge */
.ui-dlg__foot {
  display: flex;
  flex: none;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  padding: 8px 4px 4px;
}

/* AlertDialog's own two buttons – the classic Button's secondary, dark gradient and red fill, at its small size */
.ui-dlg__btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 32px;
  min-width: 0;
  max-width: 100%;
  margin: 0;
  padding: 0 12px;
  border: 1px solid var(--ui-dlg-btn-line);
  border-radius: calc(var(--aui-radius, 12px) - 2px);
  background: var(--ui-dlg-btn);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
  color: var(--ui-dlg-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 160ms ease, box-shadow 160ms ease, color 160ms ease, transform 160ms var(--ui-dlg-ease), opacity 160ms ease;
}
.ui-dlg__btn:hover:not(:disabled) { background: var(--ui-dlg-btn-hover); }
.ui-dlg__btn[data-tone="primary"] {
  border-color: transparent;
  background:
    linear-gradient(var(--ui-dlg-dark-top), var(--ui-dlg-dark-bottom)) padding-box,
    linear-gradient(var(--ui-dlg-edge-top), var(--ui-dlg-edge-bottom)) border-box;
  box-shadow: 0 0 0 1px var(--ui-dlg-ring), 0 2px 4px rgba(0, 0, 0, 0.1);
  color: var(--ui-dlg-on-dark);
}
.ui-dlg__btn[data-tone="primary"]:hover {
  background:
    linear-gradient(var(--ui-dlg-dark-hover-top), var(--ui-dlg-dark-hover-bottom)) padding-box,
    linear-gradient(var(--ui-dlg-edge-top), var(--ui-dlg-edge-bottom)) border-box;
}
.ui-dlg__btn[data-tone="danger"] { border-color: transparent; background: var(--ui-dlg-danger-bg); box-shadow: none; color: var(--ui-dlg-danger); }
.ui-dlg__btn[data-tone="danger"]:hover { background: var(--ui-dlg-danger-bg-hover); }
.ui-dlg__btn:active:not(:disabled):not([data-busy]) { transform: scale(0.97); }
.ui-dlg__btn:disabled { opacity: 0.4; cursor: default; }
.ui-dlg__btn-label { overflow: hidden; text-overflow: ellipsis; line-height: 20px; }
/* Busy: the label keeps the width, a small arc turns in its place */
.ui-dlg__btn[data-busy] { cursor: progress; }
.ui-dlg__btn[data-busy] .ui-dlg__btn-label { visibility: hidden; }
.ui-dlg__spin {
  position: absolute;
  inset: 0;
  width: 14px;
  height: 14px;
  margin: auto;
  border: 1.5px solid currentColor;
  border-inline-end-color: transparent;
  border-radius: 50%;
  animation: ui-dlg-turn 700ms linear infinite;
}

.ui-dlg :is(.ui-dlg__close, .ui-dlg__btn):focus-visible {
  outline: 2px solid var(--ui-dlg-focus);
  outline-offset: 2px;
}

/* The way out: the backdrop fades, the card shrinks a little as it goes */
.ui-dlg[data-leaving] { pointer-events: none; animation: ui-dlg-scrim-out ${EXIT_MS}ms ease both; }
.ui-dlg[data-leaving] .ui-dlg__panel { animation: ui-dlg-out 150ms ease-in both; }

@keyframes ui-dlg-scrim { from { background-color: transparent; } }
@keyframes ui-dlg-scrim-out { to { background-color: transparent; } }
@keyframes ui-dlg-in { from { opacity: 0; transform: translateY(8px) scale(0.97); } }
@keyframes ui-dlg-out { to { opacity: 0; transform: scale(0.98); } }
@keyframes ui-dlg-sheet-in { from { transform: translateY(100%); } }
@keyframes ui-dlg-sheet-out { to { transform: translateY(100%); } }
@keyframes ui-dlg-turn { to { transform: rotate(1turn); } }

/*
 * Phones (or a narrow frame): a sheet from the bottom – full width, the actions within the thumb's reach and above
 * the home bar, the content scrolling under the title
 */
@container ui-dlg (max-width: 520px) {
  .ui-dlg__panel {
    /* Out over the layer's padding to the edges and the bottom; at least 40px of backdrop stay above it */
    width: calc(100% + 32px);
    max-width: none;
    max-height: calc(100% + 8px);
    margin: auto -16px -24px;
    padding-bottom: max(4px, env(safe-area-inset-bottom));
    border-end-start-radius: 0;
    border-end-end-radius: 0;
    animation: ui-dlg-sheet-in 320ms var(--ui-dlg-ease) both;
  }
  .ui-dlg__panel[data-alert] .ui-dlg__btn { flex: 1 1 0; }
  .ui-dlg[data-leaving] .ui-dlg__panel { animation: ui-dlg-sheet-out ${EXIT_MS}ms cubic-bezier(0.4, 0, 1, 1) both; }
}

/* Touch screens: bigger targets – the look stays */
@media (pointer: coarse) {
  .ui-dlg__btn { height: 40px; padding: 0 16px; }
  .ui-dlg__close { width: 36px; height: 36px; margin: -7px -2px 0 0; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-dlg, .ui-dlg__panel, .ui-dlg[data-leaving], .ui-dlg[data-leaving] .ui-dlg__panel { animation-duration: 1ms; }
  .ui-dlg__spin { animation-duration: 1.6s; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-dlg {
  --ui-dlg-scrim: rgba(0, 0, 0, 0.5);
  --ui-dlg-tray: var(--aui-subtle, #111113);
  --ui-dlg-surface: var(--aui-surface, #19191b);
  --ui-dlg-strong: var(--aui-ink, #ededed);
  --ui-dlg-ink: var(--aui-ink, #ededed);
  --ui-dlg-text: var(--aui-muted, #a1a1a1);
  --ui-dlg-icon: var(--aui-muted, #8b8b92);
  --ui-dlg-line: var(--aui-border, #2a2a2e);
  --ui-dlg-wash: rgba(255, 255, 255, 0.06);
  --ui-dlg-shadow: var(--aui-shadow-popover, 0 0 0 1px rgba(255, 255, 255, 0.06), 0 24px 56px -12px rgba(0, 0, 0, 0.7));
  --ui-dlg-btn: #232326;
  --ui-dlg-btn-hover: #2a2a2d;
  --ui-dlg-btn-line: var(--aui-border, rgba(255, 255, 255, 0.1));
  /* The dark gradient turns light, like the Button's primary */
  --ui-dlg-on-dark: #121213;
  --ui-dlg-dark-top: #f4f4f5;
  --ui-dlg-dark-bottom: #e4e4e7;
  --ui-dlg-dark-hover-top: #ffffff;
  --ui-dlg-dark-hover-bottom: #ececef;
  --ui-dlg-edge-top: #ffffff;
  --ui-dlg-edge-bottom: #d4d4d8;
  --ui-dlg-ring: rgba(0, 0, 0, 0.6);
  --ui-dlg-danger: var(--aui-danger, #ff8a7a);
  --ui-dlg-danger-bg: rgba(255, 107, 95, 0.16);
  --ui-dlg-danger-bg-hover: rgba(255, 107, 95, 0.22);
  --ui-dlg-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  color-scheme: dark;
}
`;
```

### Text Field
- Tier: Free
- File path it installs to: components/ui/text-field.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useRef, useState, type ComponentPropsWithRef, type ReactNode } from "react";

/*
 * Text Field – a single self-contained file.
 * One input for every form: a label, an optional hint, prefix and suffix text or icons, a clear, reveal or copy
 * button, a character count and an error that takes the hint's place. A white field with a soft gray edge; focus only
 * darkens the edge – no ring. The styles are injected below, so no extra files are needed.
 */

export type TextFieldProps = Omit<ComponentPropsWithRef<"input">, "size" | "prefix"> & {
  /** Shown above the field and tied to it */
  label?: ReactNode;
  /** A quiet line under the field – the error takes its place while there is one */
  hint?: ReactNode;
  /** Marks the field invalid and shows this under it, in place of the hint */
  error?: ReactNode;
  /** Text or an icon inside the field, before the value – e.g. "https://" or a search icon */
  prefix?: ReactNode;
  /** Text or an icon inside the field, after the value – e.g. ".acme.app" or "USD" */
  suffix?: ReactNode;
  /** sm 28 · md 32 · lg 36 high */
  size?: "sm" | "md" | "lg";
  /** "Optional" next to the label */
  optional?: boolean;
  /** A small × that empties the field while it has a value */
  clearable?: boolean;
  /** A copy button – for API keys, links and IDs, usually with readOnly */
  copyable?: boolean;
  /** Shows "12/40" under the field; needs maxLength */
  counter?: boolean;
  /** Called after the × emptied the field (onChange fires too) */
  onClear?: () => void;
  /** Extra class on the input itself; className goes on the wrapper */
  inputClassName?: string;
};

export function TextField({
  label,
  hint,
  error,
  prefix,
  suffix,
  size = "md",
  optional = false,
  clearable = false,
  copyable = false,
  counter = false,
  onClear,
  onKeyDown,
  className,
  inputClassName,
  id,
  type = "text",
  value,
  defaultValue,
  onChange,
  disabled,
  readOnly,
  maxLength,
  ref,
  "aria-describedby": describedBy,
  ...rest
}: TextFieldProps) {
  const autoId = useId();
  const inputId = id ?? `${autoId}-input`;
  const messageId = `${autoId}-message`;
  const counterId = `${autoId}-count`;
  const input = useRef<HTMLInputElement | null>(null);

  // The current text, for the count and the × – follows value when controlled, the input itself otherwise
  const [own, setOwn] = useState(String(defaultValue ?? ""));
  const text = value !== undefined && value !== null ? String(value) : own;

  const isPassword = type === "password";
  const [revealed, setRevealed] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(copyTimer.current), []);

  const invalid = Boolean(error) || rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  // Only text or elements count – error={true} marks the field invalid without leaving an empty line
  const message = shows(error) ? error : shows(hint) ? hint : null;
  const showCount = counter && typeof maxLength === "number";
  // Without a label, the placeholder names the field for screen readers
  const fallbackName =
    label == null && !rest["aria-label"] && !rest["aria-labelledby"] && typeof rest.placeholder === "string" ? rest.placeholder : undefined;

  // An uncontrolled field follows form.reset(), so the count and the × don't show the old text
  useEffect(() => {
    const form = input.current?.form;
    if (!form || value !== undefined) return;
    const onReset = () => window.setTimeout(() => setOwn(input.current?.value ?? ""));
    form.addEventListener("reset", onReset);
    return () => form.removeEventListener("reset", onReset);
  }, [value]);
  const showClear = clearable && !disabled && !readOnly && text.length > 0;
  const scale = SIZES.includes(size) ? size : "md";

  const clear = () => {
    const el = input.current;
    if (!el) return;
    // Sets the value the way typing would, so React's onChange runs for controlled fields too
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(el, "");
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.focus();
    onClear?.();
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // No clipboard (an insecure page or a denied permission): select the text, so ⌘C works
      input.current?.select();
      return;
    }
    setCopied(true);
    window.clearTimeout(copyTimer.current);
    copyTimer.current = window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div
      className={["ui-tf", className].filter(Boolean).join(" ")}
      data-size={scale}
      data-invalid={invalid || undefined}
      data-disabled={disabled || undefined}
      data-readonly={readOnly || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many fields render */}
      <style href="ui-text-field" precedence="default">
        {css}
      </style>
      {label != null && (
        <div className="ui-tf__head">
          <label className="ui-tf__label" htmlFor={inputId}>
            {label}
          </label>
          {optional && <span className="ui-tf__optional">Optional</span>}
        </div>
      )}
      {/* A click anywhere on the box – the prefix, the padding – puts the caret in the input */}
      <div
        className="ui-tf__box"
        onPointerDown={(e) => {
          if (e.target === input.current || (e.target as HTMLElement).closest("button")) return;
          e.preventDefault();
          input.current?.focus();
        }}
      >
        {prefix != null && (
          <span className="ui-tf__affix" data-side="start">
            {/* Long text is cut at its start – the part next to the value is the one that matters */}
            {typeof prefix === "string" ? <span className="ui-tf__affix-text">{prefix}</span> : prefix}
          </span>
        )}
        <input
          {...rest}
          ref={(el) => {
            input.current = el;
            if (typeof ref === "function") ref(el);
            else if (ref) ref.current = el;
          }}
          id={inputId}
          className={["ui-tf__input", inputClassName].filter(Boolean).join(" ")}
          type={isPassword && revealed ? "text" : type}
          value={value}
          defaultValue={defaultValue}
          disabled={disabled}
          readOnly={readOnly}
          maxLength={maxLength}
          aria-label={rest["aria-label"] ?? fallbackName}
          aria-invalid={invalid || undefined}
          aria-describedby={[describedBy, message ? messageId : null, showCount ? counterId : null].filter(Boolean).join(" ") || undefined}
          dir={rest.dir ?? "auto"}
          data-revealed={isPassword ? (revealed ? "true" : "false") : undefined}
          onKeyDown={(e) => {
            // Esc empties a clearable field, like a search field on macOS and iOS
            if (e.key === "Escape" && showClear) {
              e.preventDefault();
              clear();
            }
            onKeyDown?.(e);
          }}
          onChange={(e) => {
            if (value === undefined) setOwn(e.target.value);
            onChange?.(e);
          }}
        />
        {suffix != null && <span className="ui-tf__affix" data-side="end">{suffix}</span>}
        {showClear && (
          <button type="button" className="ui-tf__action" aria-label="Clear" tabIndex={-1} onClick={clear}>
            <ClearIcon />
          </button>
        )}
        {isPassword && !disabled && (
          <button
            type="button"
            className="ui-tf__action"
            aria-label={revealed ? "Hide password" : "Show password"}
            aria-pressed={revealed}
            onClick={() => setRevealed((r) => !r)}
          >
            <span className="ui-tf__swap" key={revealed ? "hide" : "show"}>
              {revealed ? <EyeOffIcon /> : <EyeIcon />}
            </span>
          </button>
        )}
        {copyable && (
          <button
            type="button"
            className="ui-tf__action"
            data-copied={copied || undefined}
            aria-label={copied ? "Copied" : "Copy"}
            onClick={copy}
            disabled={disabled || !text}
          >
            <span className="ui-tf__swap" key={copied ? "done" : "copy"}>
              {copied ? <CheckIcon /> : <CopyIcon />}
            </span>
          </button>
        )}
        {copyable && (
          <span className="ui-tf__sr" role="status">
            {copied ? "Copied" : ""}
          </span>
        )}
      </div>
      {(message || showCount) && (
        <div className="ui-tf__foot">
          {/* The error swaps in where the hint was, so the form below doesn't move */}
          <p className="ui-tf__message" id={messageId} key={shows(error) ? "error" : "hint"} dir="auto" aria-live={shows(error) ? "polite" : undefined}>
            {message}
          </p>
          {showCount && (
            <span
              className="ui-tf__count"
              id={counterId}
              data-full={text.length === maxLength || undefined}
              data-over={text.length > maxLength || undefined}
            >
              {text.length}/{maxLength}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

const SIZES = ["sm", "md", "lg"];
/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

/* Icons: Hugeicons Free (MIT), drawn at 16px */
function ClearIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
      <path d="M12 2.25c-5.385 0-9.75 4.365-9.75 9.75s4.365 9.75 9.75 9.75 9.75-4.365 9.75-9.75S17.385 2.25 12 2.25Zm3.53 12.22a.75.75 0 1 1-1.06 1.06L12 13.06l-2.47 2.47a.75.75 0 0 1-1.06-1.06L10.94 12 8.47 9.53a.75.75 0 0 1 1.06-1.06L12 10.94l2.47-2.47a.75.75 0 1 1 1.06 1.06L13.06 12l2.47 2.47Z" />
    </svg>
  );
}
function EyeIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21.544 11.045C21.848 11.471 22 11.685 22 12c0 .316-.152.529-.456.955C20.178 14.871 16.689 19 12 19c-4.69 0-8.178-4.13-9.544-6.045C2.152 12.529 2 12.315 2 12c0-.316.152-.529.456-.955C3.822 9.129 7.311 5 12 5c4.69 0 8.178 4.13 9.544 6.045Z" />
      <path d="M15 12a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z" />
    </svg>
  );
}
function EyeOffIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M19.439 15.439c.996-.91 1.719-1.82 2.105-2.36.304-.426.456-.64.456-.955 0-.316-.152-.529-.456-.955C20.178 9.253 16.689 5.124 12 5.124c-.908 0-1.77.155-2.582.418M6.74 6.869c-2.09 1.267-3.6 3.083-4.284 4.04-.304.426-.456.64-.456.955 0 .316.152.529.456.955C3.822 14.735 7.311 18.864 12 18.864c2.008 0 3.786-.757 5.26-1.746" />
      <path d="M9.858 10a2.98 2.98 0 0 0-.858 2.124 3 3 0 0 0 5.124 2.12M3 3l18 18" />
    </svg>
  );
}
function CopyIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 15c0-2.828 0-4.243.879-5.121C10.757 9 12.172 9 15 9h1c2.828 0 4.243 0 5.121.879C22 10.757 22 12.172 22 15v1c0 2.828 0 4.243-.879 5.121C20.243 22 18.828 22 16 22h-1c-2.828 0-4.243 0-5.121-.879C9 20.243 9 18.828 9 16v-1Z" />
      <path d="M17 9c-.003-2.957-.047-4.489-.908-5.538a4 4 0 0 0-.554-.554C14.43 2 12.788 2 9.5 2c-3.287 0-4.931 0-6.038.908a4 4 0 0 0-.554.554C2 4.57 2 6.212 2 9.5c0 3.287 0 4.931.908 6.038a4 4 0 0 0 .554.554c1.05.86 2.58.906 5.538.908" />
    </svg>
  );
}
function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path className="ui-tf__check" d="M5 12.5 9.5 17 19 7" pathLength={1} />
    </svg>
  );
}

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-tf (see Theming in the docs) */
.ui-tf {
  --ui-tf-ink: var(--aui-ink, #171717);
  --ui-tf-text: #404040;
  --ui-tf-muted: var(--aui-muted, #8f8f8f);
  --ui-tf-faint: var(--aui-placeholder, #b5b5b5);
  --ui-tf-surface: var(--aui-surface, #ffffff);
  --ui-tf-line: var(--aui-border, #e6e6e8);
  --ui-tf-edge: var(--aui-border-strong, #d4d4d8);
  --ui-tf-edge-focus: var(--aui-border-strong, #b4b4bb);
  --ui-tf-wash: #f4f4f5;
  --ui-tf-readonly: #fafafa;
  --ui-tf-danger: var(--aui-danger, #c4320a);
  --ui-tf-danger-edge: #ff8a7a;
  --ui-tf-danger-edge-focus: #f04438;
  --ui-tf-danger-wash: color-mix(in srgb, var(--aui-red, #f04438) 4%, transparent);
  --ui-tf-success: var(--aui-success, #1e8a4f);
  --ui-tf-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-tf-ease: cubic-bezier(0.22, 1, 0.36, 1);

  --h: 36px;
  --px: 12px;
  --fs: 13.5px;
  --radius: var(--aui-radius, 10px);

  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-tf-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-tf[data-size="sm"] { --h: 32px; --px: 10px; --fs: 13px; --radius: calc(var(--aui-radius, 10px) - 1px); }
.ui-tf[data-size="lg"] { --h: 40px; --px: 14px; --fs: 14px; --radius: calc(var(--aui-radius, 10px) + 2px); }
/* Touch screens: a comfortable tap height, and 16px text so iOS doesn't zoom in on focus */
@media (pointer: coarse) {
  .ui-tf { --fs: 16px; }
  .ui-tf[data-size="sm"] { --h: 36px; }
  .ui-tf[data-size="md"] { --h: 40px; }
  .ui-tf[data-size="lg"] { --h: 44px; }
}

.ui-tf__head { display: flex; align-items: baseline; gap: 6px; min-width: 0; padding: 0 2px; }
.ui-tf__label { min-width: 0; font-size: 13px; font-weight: 500; color: var(--ui-tf-ink); overflow-wrap: anywhere; cursor: default; }
.ui-tf__optional { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-tf-muted); }

/* The box: white with a 1px gray edge; hover and focus only darken that edge */
.ui-tf__box {
  display: flex;
  align-items: center;
  gap: 6px;
  box-sizing: border-box;
  height: var(--h);
  min-width: 0;
  padding-block: 0;
  padding-inline: var(--px) calc(var(--px) - 6px);
  border-radius: var(--radius);
  background: var(--ui-tf-surface);
  box-shadow: 0 0 0 1px var(--ui-tf-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  cursor: text;
  transition: box-shadow 160ms ease, background-color 160ms ease;
}
.ui-tf__box:not(:has(.ui-tf__action)) { padding-inline-end: var(--px); }
.ui-tf__box:hover { box-shadow: 0 0 0 1px var(--ui-tf-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-tf__box:focus-within { box-shadow: 0 0 0 1px var(--ui-tf-edge-focus), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-tf[data-invalid] .ui-tf__box { background: var(--ui-tf-danger-wash); box-shadow: 0 0 0 1px var(--ui-tf-danger-edge), 0 1px 2px rgba(0, 0, 0, 0.04); animation: ui-tf-nudge 320ms var(--ui-tf-ease); }
.ui-tf[data-invalid] .ui-tf__box:focus-within { box-shadow: 0 0 0 1px var(--ui-tf-danger-edge-focus), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-tf[data-readonly] .ui-tf__box { background: var(--ui-tf-readonly); box-shadow: 0 0 0 1px var(--ui-tf-line); cursor: default; }
.ui-tf[data-disabled] .ui-tf__box { background: var(--ui-tf-readonly); box-shadow: 0 0 0 1px var(--ui-tf-line); cursor: not-allowed; }
.ui-tf[data-disabled] { opacity: 0.55; }

.ui-tf__input {
  flex: 1;
  min-width: 0;
  height: 100%;
  margin: 0;
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  font: inherit;
  font-size: var(--fs);
  color: var(--ui-tf-ink);
  text-overflow: ellipsis;
  -webkit-appearance: none;
  appearance: none;
}
/* Next to a prefix or suffix the value keeps at least 6em – they shrink first */
.ui-tf__box:has(> .ui-tf__affix) .ui-tf__input { flex: 1 0 6em; min-width: 6em; }
.ui-tf__input::placeholder { color: var(--ui-tf-faint); opacity: 1; }
.ui-tf__input:disabled { cursor: not-allowed; }
.ui-tf__input[type="search"]::-webkit-search-cancel-button { display: none; }
.ui-tf__input[type="number"] { -moz-appearance: textfield; font-variant-numeric: tabular-nums; }
.ui-tf__input[type="number"]::-webkit-inner-spin-button,
.ui-tf__input[type="number"]::-webkit-outer-spin-button { -webkit-appearance: none; margin: 0; }
/* Revealing a password: the characters come out of a short blur */
.ui-tf__input[data-revealed] { animation: ui-tf-reveal 260ms var(--ui-tf-ease); }
.ui-tf__input[data-revealed="false"] { animation-name: ui-tf-reveal-hide; }

/* Prefix and suffix: quiet text or an icon inside the box */
.ui-tf__affix {
  display: inline-flex;
  flex: 0 1 auto;
  align-items: center;
  min-width: 0;
  max-width: 70%;
  font-size: var(--fs);
  color: var(--ui-tf-muted);
  white-space: nowrap;
  user-select: none;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ui-tf__affix[data-side="start"] { margin-inline-end: -6px; }
.ui-tf__affix[data-side="end"] { max-width: 40%; margin-inline-start: -6px; }
/* A long prefix loses its start: "…/workspaces/" stays next to the value */
.ui-tf__affix-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ui-tf__affix[data-side="start"]:dir(ltr) .ui-tf__affix-text { direction: rtl; text-align: left; }
.ui-tf__affix[data-side="start"]:dir(ltr) .ui-tf__affix-text::after { content: "\\200E"; }
.ui-tf__affix[data-side]:has(> svg) { margin: 0; color: var(--ui-tf-muted); }
.ui-tf__affix > svg { display: block; width: 16px; height: 16px; flex: none; }

/* Clear, reveal and copy: small buttons at the end */
.ui-tf__action {
  display: grid;
  place-items: center;
  flex: none;
  width: calc(var(--h) - 10px);
  height: calc(var(--h) - 10px);
  position: relative;
  max-width: 28px;
  max-height: 28px;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--ui-tf-muted);
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 140ms ease, color 140ms ease;
}
.ui-tf__action + .ui-tf__action { margin-left: -4px; }
/* Touch screens: bigger buttons and a hit area that reaches past them */
@media (pointer: coarse) {
  .ui-tf__action { width: 32px; height: 32px; max-width: none; max-height: none; }
  .ui-tf__action::before { content: ""; position: absolute; inset: -4px; }
}
.ui-tf__action:hover:not(:disabled) { background: var(--ui-tf-wash); color: var(--ui-tf-ink); }
.ui-tf__action:focus-visible { outline: 2px solid var(--ui-tf-focus); outline-offset: -2px; }
.ui-tf__action:disabled { opacity: 0.4; cursor: default; }
.ui-tf__action[data-copied] { color: var(--ui-tf-success); }
.ui-tf__action svg { display: block; }
.ui-tf__swap { display: grid; animation: ui-tf-swap 280ms var(--ui-tf-ease); }
.ui-tf__check { stroke-dasharray: 1; animation: ui-tf-draw 320ms 60ms var(--ui-tf-ease) both; }

/* Under the field: the hint, or the error in its place, and the count */
.ui-tf__foot { display: flex; align-items: flex-start; gap: 12px; min-width: 0; padding: 0 2px; }
.ui-tf__message {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 12.5px;
  line-height: 17px;
  color: var(--ui-tf-muted);
  overflow-wrap: anywhere;
  animation: ui-tf-message 260ms var(--ui-tf-ease);
}
.ui-tf[data-invalid] .ui-tf__message { color: var(--ui-tf-danger); }
.ui-tf__count { flex: none; margin-left: auto; font-size: 12px; line-height: 17px; font-variant-numeric: tabular-nums; color: var(--ui-tf-faint); transition: color 140ms ease; }
.ui-tf__count[data-over] { color: var(--ui-tf-danger); }
.ui-tf__sr { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
.ui-tf__count[data-full] { color: var(--ui-tf-text); }

@keyframes ui-tf-nudge {
  30% { transform: translateX(-3px); }
  65% { transform: translateX(2px); }
}
@keyframes ui-tf-message {
  from { opacity: 0; transform: translateY(-3px); filter: blur(2px); }
}
@keyframes ui-tf-reveal {
  from { filter: blur(4px); opacity: 0.4; }
}
@keyframes ui-tf-reveal-hide {
  from { filter: blur(3px); opacity: 0.5; }
}
@keyframes ui-tf-swap {
  from { opacity: 0; transform: scale(0.6); filter: blur(2px); }
}
@keyframes ui-tf-draw {
  from { stroke-dashoffset: 1; }
  to { stroke-dashoffset: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-tf *, .ui-tf[data-invalid] .ui-tf__box { animation-duration: 1ms !important; }
  .ui-tf__box { transition-duration: 1ms; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-tf {
  --ui-tf-ink: var(--aui-ink, #ededed);
  --ui-tf-text: #c8c8cc;
  --ui-tf-muted: var(--aui-muted, #8b8b92);
  --ui-tf-faint: var(--aui-placeholder, #5c5c63);
  --ui-tf-surface: var(--aui-surface, #19191b);
  --ui-tf-line: var(--aui-border, #2a2a2e);
  --ui-tf-edge: var(--aui-border-strong, #3a3a40);
  --ui-tf-edge-focus: var(--aui-border-strong, #4e4e55);
  --ui-tf-wash: #26262a;
  --ui-tf-readonly: #151517;
  --ui-tf-danger: var(--aui-danger, #ff8a7a);
  --ui-tf-danger-edge: color-mix(in srgb, var(--aui-red, #ff6b5f) 45%, transparent);
  --ui-tf-danger-edge-focus: rgba(255, 99, 105, 0.75);
  --ui-tf-danger-wash: color-mix(in srgb, var(--aui-red, #ff6b5f) 6%, transparent);
  --ui-tf-success: var(--aui-success, #7dcf9f);
  --ui-tf-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Text Area
- Tier: Free
- File path it installs to: components/ui/text-area.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type ComponentPropsWithRef, type ReactNode } from "react";

/*
 * Text Area – a single self-contained file.
 * The multi-line twin of the Text Field: a label, a hint the error takes the place of, a character count, a box that
 * grows with the text between minRows and maxRows (then scrolls), an optional button that gives it more room and
 * ⌘/Ctrl+Enter to send. A white field with a soft gray edge; focus only darkens the edge – no ring.
 * The styles are injected below, so no extra files are needed.
 */

export type TextAreaProps = Omit<ComponentPropsWithRef<"textarea">, "rows"> & {
  /** Shown above the field and tied to it */
  label?: ReactNode;
  /** A quiet line under the field – the error takes its place while there is one */
  hint?: ReactNode;
  /** Marks the field invalid and shows this under it, in place of the hint */
  error?: ReactNode;
  /** "Optional" next to the label */
  optional?: boolean;
  /** Shows "120/2000" under the field; needs maxLength */
  counter?: boolean;
  /** Height when empty, in lines */
  minRows?: number;
  /** It grows with the text up to this many lines, then scrolls */
  maxRows?: number;
  /** A small button in the corner that gives the field more room (expandedRows) and back */
  expandable?: boolean;
  /** Lines while expanded */
  expandedRows?: number;
  /** Controls the expanded state from outside */
  expanded?: boolean;
  onExpandedChange?: (expanded: boolean) => void;
  /** ⌘/Ctrl+Enter – e.g. save or send without leaving the keyboard */
  onSubmitShortcut?: (value: string) => void;
  /** Extra class on the textarea itself; className goes on the wrapper */
  inputClassName?: string;
};

export function TextArea({
  label,
  hint,
  error,
  optional = false,
  counter = false,
  minRows = 3,
  maxRows = 10,
  expandable = false,
  expandedRows = 16,
  expanded: expandedProp,
  onExpandedChange,
  onSubmitShortcut,
  className,
  inputClassName,
  id,
  value,
  defaultValue,
  onChange,
  onKeyDown,
  disabled,
  readOnly,
  maxLength,
  ref,
  "aria-describedby": describedBy,
  ...rest
}: TextAreaProps) {
  const autoId = useId();
  const inputId = id ?? `${autoId}-input`;
  const messageId = `${autoId}-message`;
  const counterId = `${autoId}-count`;
  const area = useRef<HTMLTextAreaElement | null>(null);

  // The current text, for the count and the height – follows value when controlled, the field itself otherwise
  const [own, setOwn] = useState(String(defaultValue ?? ""));
  const text = value !== undefined && value !== null ? String(value) : own;

  const [ownExpanded, setOwnExpanded] = useState(false);
  const expanded = expandable && (expandedProp ?? ownExpanded);
  // The height glides only when the room changes on purpose – never while typing
  const [gliding, setGliding] = useState(false);
  const glideTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(glideTimer.current), []);

  const invalid = Boolean(error) || rest["aria-invalid"] === true || rest["aria-invalid"] === "true";
  const message = shows(error) ? error : shows(hint) ? hint : null;
  const showCount = counter && typeof maxLength === "number";
  const fallbackName =
    label == null && !rest["aria-label"] && !rest["aria-labelledby"] && typeof rest.placeholder === "string" ? rest.placeholder : undefined;

  // Fits the height to the text: at least minRows (expandedRows while expanded), at most maxRows, then it scrolls
  const fit = () => {
    const el = area.current;
    if (!el) return;
    const cs = getComputedStyle(el);
    const line = parseFloat(cs.lineHeight) || 20;
    const pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
    const min = (expanded ? Math.max(expandedRows, minRows) : minRows) * line + pad;
    const max = (expanded ? Math.max(expandedRows, maxRows) : Math.max(maxRows, minRows)) * line + pad;
    const before = el.style.height;
    el.style.height = "auto";
    const needed = el.scrollHeight;
    const next = Math.min(Math.max(needed, min), max);
    // Back to the old height and a read, so a glide starts from there and not from "auto"
    el.style.height = before;
    void el.offsetHeight;
    el.style.height = `${next}px`;
    el.style.overflowY = needed > max + 1 ? "auto" : "hidden";
  };

  useLayoutEffect(fit, [text, expanded, minRows, maxRows, expandedRows]); // eslint-disable-line react-hooks/exhaustive-deps

  // A narrower or wider field wraps differently – measure again
  useEffect(() => {
    const el = area.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let width = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth === width) return;
      width = el.clientWidth;
      fit();
    });
    // A new text size (a touch screen, a zoom) changes the line height too
    const mq = window.matchMedia("(pointer: coarse)");
    mq.addEventListener("change", fit);
    ro.observe(el);
    return () => {
      ro.disconnect();
      mq.removeEventListener("change", fit);
    };
  }); // eslint-disable-line react-hooks/exhaustive-deps

  // An uncontrolled field follows form.reset(), so the count and the height don't keep the old text
  useEffect(() => {
    const form = area.current?.form;
    if (!form || value !== undefined) return;
    const onReset = () => window.setTimeout(() => setOwn(area.current?.value ?? ""));
    form.addEventListener("reset", onReset);
    return () => form.removeEventListener("reset", onReset);
  }, [value]);

  const toggle = () => {
    const next = !expanded;
    setGliding(true);
    window.clearTimeout(glideTimer.current);
    glideTimer.current = window.setTimeout(() => setGliding(false), 320);
    if (expandedProp === undefined) setOwnExpanded(next);
    onExpandedChange?.(next);
  };

  return (
    <div
      className={["ui-ta", className].filter(Boolean).join(" ")}
      data-invalid={invalid || undefined}
      data-disabled={disabled || undefined}
      data-readonly={readOnly || undefined}
      data-expandable={expandable || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many fields render */}
      <style href="ui-text-area" precedence="default">
        {css}
      </style>
      {label != null && (
        <div className="ui-ta__head">
          <label className="ui-ta__label" htmlFor={inputId}>
            {label}
          </label>
          {optional && <span className="ui-ta__optional">Optional</span>}
        </div>
      )}
      <div className="ui-ta__box">
        <textarea
          {...rest}
          ref={(el) => {
            area.current = el;
            if (typeof ref === "function") ref(el);
            else if (ref) ref.current = el;
          }}
          id={inputId}
          className={["ui-ta__input", inputClassName].filter(Boolean).join(" ")}
          rows={minRows}
          value={value}
          defaultValue={defaultValue}
          disabled={disabled}
          readOnly={readOnly}
          maxLength={maxLength}
          dir={rest.dir ?? "auto"}
          aria-label={rest["aria-label"] ?? fallbackName}
          aria-invalid={invalid || undefined}
          aria-describedby={[describedBy, message ? messageId : null, showCount ? counterId : null].filter(Boolean).join(" ") || undefined}
          aria-keyshortcuts={onSubmitShortcut ? "Meta+Enter Control+Enter" : rest["aria-keyshortcuts"]}
          data-gliding={gliding || undefined}
          onChange={(e) => {
            if (value === undefined) setOwn(e.target.value);
            onChange?.(e);
          }}
          onKeyDown={(e) => {
            if (onSubmitShortcut && e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onSubmitShortcut(e.currentTarget.value);
            }
            onKeyDown?.(e);
          }}
        />
        {expandable && !disabled && (
          <button
            type="button"
            className="ui-ta__expand"
            aria-label={expanded ? "Less room" : "More room"}
            aria-pressed={expanded}
            aria-controls={inputId}
            onClick={toggle}
          >
            <span className="ui-ta__swap" key={expanded ? "less" : "more"}>
              {expanded ? <CollapseIcon /> : <ExpandIcon />}
            </span>
          </button>
        )}
      </div>
      {(message || showCount) && (
        <div className="ui-ta__foot">
          {/* The error swaps in where the hint was, so the form below doesn't move */}
          <p className="ui-ta__message" id={messageId} key={shows(error) ? "error" : "hint"} dir="auto" aria-live={shows(error) ? "polite" : undefined}>
            {message}
          </p>
          {showCount && (
            <span
              className="ui-ta__count"
              id={counterId}
              data-full={text.length === maxLength || undefined}
              data-over={text.length > maxLength || undefined}
            >
              {text.length.toLocaleString()}/{maxLength.toLocaleString()}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

/* Icons: Hugeicons Free (MIT), drawn at 16px */
function ExpandIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M16.5 3h4.5v4.5M21 3l-6 6M7.5 21H3v-4.5M3 21l6-6" />
    </svg>
  );
}
function CollapseIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M14.5 5v4.5H19M14.5 9.5 20 4M9.5 19v-4.5H5M9.5 14.5 4 20" />
    </svg>
  );
}

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-ta (see Theming in the docs) */
.ui-ta {
  --ui-ta-title: var(--aui-ink, #171717);
  --ui-ta-ink: var(--aui-ink, #171717);
  --ui-ta-muted: var(--aui-muted, #8f8f8f);
  --ui-ta-subtle: var(--aui-muted, #8f8f8f);
  --ui-ta-faint: var(--aui-placeholder, #b5b5b5);
  --ui-ta-icon: var(--aui-muted, #8f8f8f);
  --ui-ta-text: #404040;
  --ui-ta-surface: var(--aui-surface, #ffffff);
  --ui-ta-line: var(--aui-border, #e6e6e8);
  --ui-ta-edge: var(--aui-border-strong, #d4d4d8);
  --ui-ta-edge-focus: var(--aui-border-strong, #b4b4bb);
  --ui-ta-wash: #f4f4f5;
  --ui-ta-readonly: #fafafa;
  --ui-ta-danger: var(--aui-danger, #c4320a);
  --ui-ta-danger-edge: #ff8a7a;
  --ui-ta-danger-edge-focus: #f04438;
  --ui-ta-danger-wash: color-mix(in srgb, var(--aui-red, #f04438) 4%, transparent);
  --ui-ta-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-ta-ease: cubic-bezier(0.22, 1, 0.36, 1);

  --fs: 13.5px;
  --lh: 21px;

  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-ta-ink);
  -webkit-font-smoothing: antialiased;
}
/* Touch screens: 16px text, so iOS doesn't zoom in on focus */
@media (pointer: coarse) {
  .ui-ta { --fs: 16px; --lh: 24px; }
}

.ui-ta__head { display: flex; align-items: baseline; gap: 6px; min-width: 0; padding: 0 2px; }
.ui-ta__label { min-width: 0; font-size: 13px; font-weight: 500; color: var(--ui-ta-title); overflow-wrap: anywhere; cursor: default; }
.ui-ta__optional { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-ta-subtle); }

/* The box: white with a 1px gray edge; hover and focus only darken that edge */
.ui-ta__box {
  position: relative;
  display: flex;
  min-width: 0;
  border-radius: var(--aui-radius, 10px);
  background: var(--ui-ta-surface);
  box-shadow: 0 0 0 1px var(--ui-ta-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  cursor: text;
  transition: box-shadow 140ms ease, background-color 140ms ease;
}
.ui-ta__box:hover { box-shadow: 0 0 0 1px var(--ui-ta-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-ta__box:focus-within { box-shadow: 0 0 0 1px var(--ui-ta-edge-focus), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-ta[data-invalid] .ui-ta__box { background: var(--ui-ta-danger-wash); box-shadow: 0 0 0 1px var(--ui-ta-danger-edge), 0 1px 2px rgba(0, 0, 0, 0.04); animation: ui-ta-nudge 320ms var(--ui-ta-ease); }
.ui-ta[data-invalid] .ui-ta__box:focus-within { box-shadow: 0 0 0 1px var(--ui-ta-danger-edge-focus), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-ta[data-readonly] .ui-ta__box { background: var(--ui-ta-readonly); box-shadow: 0 0 0 1px var(--ui-ta-line); cursor: default; }
.ui-ta[data-disabled] .ui-ta__box { background: var(--ui-ta-readonly); box-shadow: 0 0 0 1px var(--ui-ta-line); cursor: not-allowed; }
.ui-ta[data-disabled] { opacity: 0.55; }

.ui-ta__input {
  display: block;
  flex: 1;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  margin: 0;
  padding: 8px 12px;
  border: 0;
  border-radius: inherit;
  outline: 0;
  background: transparent;
  font: inherit;
  font-size: var(--fs);
  line-height: var(--lh);
  color: var(--ui-ta-ink);
  overflow-wrap: anywhere;
  resize: none;
  overflow-y: hidden;
  scrollbar-width: thin;
  -webkit-appearance: none;
  appearance: none;
}
/* The corner button keeps clear of the text */
.ui-ta[data-expandable] .ui-ta__input { padding-inline-end: 36px; }
.ui-ta__input::placeholder { color: var(--ui-ta-faint); opacity: 1; }
.ui-ta__input:disabled { cursor: not-allowed; }
.ui-ta__input[data-gliding] { transition: height 300ms var(--ui-ta-ease); }

/* More room: a small ghost button in the top corner */
.ui-ta__expand {
  position: absolute;
  top: 4px;
  inset-inline-end: 4px;
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--ui-ta-icon);
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 140ms ease, color 140ms ease;
}
.ui-ta__expand:hover { background: var(--ui-ta-wash); color: var(--ui-ta-ink); }
.ui-ta__expand:focus-visible { outline: 2px solid var(--ui-ta-focus); outline-offset: -2px; }
.ui-ta__expand svg { display: block; }
.ui-ta__swap { display: grid; animation: ui-ta-swap 280ms var(--ui-ta-ease); }
@media (pointer: coarse) {
  .ui-ta__expand { width: 32px; height: 32px; }
  .ui-ta__expand::before { content: ""; position: absolute; inset: -4px; }
  .ui-ta[data-expandable] .ui-ta__input { padding-inline-end: 42px; }
}

/* Under the field: the hint, or the error in its place, and the count */
.ui-ta__foot { display: flex; align-items: flex-start; gap: 12px; min-width: 0; padding: 0 2px; }
.ui-ta__message {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 12.5px;
  line-height: 17px;
  color: var(--ui-ta-subtle);
  overflow-wrap: anywhere;
  animation: ui-ta-message 260ms var(--ui-ta-ease);
}
.ui-ta[data-invalid] .ui-ta__message { color: var(--ui-ta-danger); }
.ui-ta__count { flex: none; margin-left: auto; font-size: 12px; line-height: 16px; font-variant-numeric: tabular-nums; color: var(--ui-ta-faint); transition: color 140ms ease; }
.ui-ta__count[data-full] { color: var(--ui-ta-text); }
.ui-ta__count[data-over] { color: var(--ui-ta-danger); }

@keyframes ui-ta-nudge {
  30% { transform: translateX(-3px); }
  65% { transform: translateX(2px); }
}
@keyframes ui-ta-message {
  from { opacity: 0; transform: translateY(-3px); filter: blur(2px); }
}
@keyframes ui-ta-swap {
  from { opacity: 0; transform: scale(0.6); filter: blur(2px); }
}

@media (prefers-reduced-motion: reduce) {
  .ui-ta *, .ui-ta[data-invalid] .ui-ta__box { animation-duration: 1ms !important; }
  .ui-ta__box, .ui-ta__input[data-gliding] { transition-duration: 1ms; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-ta {
  --ui-ta-title: var(--aui-ink, #ededed);
  --ui-ta-ink: var(--aui-ink, #ededed);
  --ui-ta-text: #c8c8cc;
  --ui-ta-muted: var(--aui-muted, #8b8b92);
  --ui-ta-subtle: var(--aui-muted, #8b8b92);
  --ui-ta-faint: var(--aui-placeholder, #5c5c63);
  --ui-ta-icon: var(--aui-muted, #8b8b92);
  --ui-ta-surface: var(--aui-surface, #19191b);
  --ui-ta-line: var(--aui-border, #2a2a2e);
  --ui-ta-edge: var(--aui-border-strong, #3a3a40);
  --ui-ta-edge-focus: var(--aui-border-strong, #4e4e55);
  --ui-ta-wash: #26262a;
  --ui-ta-readonly: #151517;
  --ui-ta-danger: var(--aui-danger, #ff8a7a);
  --ui-ta-danger-edge: color-mix(in srgb, var(--aui-red, #ff6b5f) 45%, transparent);
  --ui-ta-danger-edge-focus: rgba(255, 99, 105, 0.75);
  --ui-ta-danger-wash: color-mix(in srgb, var(--aui-red, #ff6b5f) 6%, transparent);
  --ui-ta-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Select
- Tier: Free
- File path it installs to: components/ui/select.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";

/*
 * Select – a single self-contained file.
 * Pick one option from a list: a field in the Text Field's look that opens a list under it (or above, when there is
 * no room), options with an icon and a quiet second line, a check on the chosen one and a soft highlight that glides
 * to where the pointer or the arrow keys are. Typing a letter jumps to the option. The list sits in the top layer,
 * so a card's overflow never cuts it. The styles are injected below, so no extra files are needed.
 */

export type SelectOption = {
  value: string;
  label: string;
  /** A quiet second line under the label */
  description?: string;
  /** A 16px icon before the label, e.g. an inline SVG */
  icon?: ReactNode;
  disabled?: boolean;
};

export type SelectProps = {
  options: SelectOption[];
  /** The chosen value – makes it controlled */
  value?: string | null;
  defaultValue?: string | null;
  onChange?: (value: string, option: SelectOption) => void;
  /** Shown while nothing is chosen */
  placeholder?: string;
  /** Shown above the field and tied to it */
  label?: ReactNode;
  /** A quiet line under the field – the error takes its place while there is one */
  hint?: ReactNode;
  /** Marks the field invalid and shows this under it, in place of the hint */
  error?: ReactNode;
  /** "Optional" next to the label */
  optional?: boolean;
  /** sm 28 · md 32 · lg 36 high */
  size?: "sm" | "md" | "lg";
  disabled?: boolean;
  /** Sends the value with a form, through a hidden input */
  name?: string;
  required?: boolean;
  id?: string;
  className?: string;
  "aria-label"?: string;
  ref?: Ref<HTMLButtonElement>;
};

export function Select({
  options,
  value: valueProp,
  defaultValue = null,
  onChange,
  placeholder = "Choose…",
  label,
  hint,
  error,
  optional = false,
  size = "md",
  disabled = false,
  name,
  required,
  id,
  className,
  "aria-label": ariaLabel,
  ref,
}: SelectProps) {
  const autoId = useId();
  const triggerId = id ?? `${autoId}-trigger`;
  const listId = `${autoId}-list`;
  const labelId = `${autoId}-label`;
  const messageId = `${autoId}-message`;
  const optionId = (i: number) => `${autoId}-option-${i}`;

  const [own, setOwn] = useState<string | null>(defaultValue);
  const value = valueProp !== undefined ? valueProp : own;
  const chosen = options.find((o) => o.value === value) ?? null;

  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [place, setPlace] = useState<{ top: number; left: number; width: number; maxHeight: number; up: boolean } | null>(null);
  const [glow, setGlow] = useState<{ top: number; height: number } | null>(null);

  const trigger = useRef<HTMLButtonElement | null>(null);
  const list = useRef<HTMLDivElement | null>(null);
  const typed = useRef({ text: "", at: 0 });

  const invalid = Boolean(error);
  const message = shows(error) ? error : shows(hint) ? hint : null;
  const scale = SIZES.includes(size) ? size : "md";
  const enabled = (i: number) => i >= 0 && i < options.length && !options[i].disabled;

  const first = () => options.findIndex((o) => !o.disabled);
  const last = () => {
    for (let i = options.length - 1; i >= 0; i--) if (!options[i].disabled) return i;
    return -1;
  };
  const step = (from: number, dir: 1 | -1) => {
    for (let i = from + dir; i >= 0 && i < options.length; i += dir) if (!options[i].disabled) return i;
    return from;
  };

  const show = (at?: number) => {
    if (disabled || !options.length) return;
    const chosenAt = options.findIndex((o) => o.value === value);
    setActive(at ?? (enabled(chosenAt) ? chosenAt : first()));
    setOpen(true);
  };
  const hide = (focusBack = true) => {
    setOpen(false);
    setGlow(null);
    setPlace(null);
    if (focusBack) trigger.current?.focus({ preventScroll: true });
  };
  const pick = (i: number) => {
    if (!enabled(i)) return;
    const o = options[i];
    if (valueProp === undefined) setOwn(o.value);
    if (o.value !== value) onChange?.(o.value, o);
    hide();
  };

  // Where the list goes: under the field, or above it when there is more room there; as wide as the field
  const measure = () => {
    const t = trigger.current;
    if (!t) return;
    const r = t.getBoundingClientRect();
    const gap = 4;
    const edge = 8;
    const below = window.innerHeight - r.bottom - gap - edge;
    const above = r.top - gap - edge;
    const want = Math.min(list.current?.scrollHeight ?? 280, 288);
    const up = below < Math.min(want, 160) && above > below;
    const width = Math.max(r.width, 180);
    const left = Math.min(Math.max(edge, r.left), window.innerWidth - width - edge);
    setPlace({ top: up ? r.top - gap : r.bottom + gap, left, width, maxHeight: Math.max(120, Math.min(288, up ? above : below)), up });
  };

  useLayoutEffect(() => {
    if (!open) return;
    const el = list.current;
    // The top layer, so no overflow cuts it and no z-index fights it
    if (el && "showPopover" in el && !el.matches(":popover-open")) el.showPopover();
    measure();
    const update = () => measure();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
      if (el && "hidePopover" in el && el.matches(":popover-open")) el.hidePopover();
    };
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // A press anywhere else closes it, without taking the focus back
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => {
      const target = e.target as Node;
      if (trigger.current?.contains(target) || list.current?.contains(target)) return;
      hide(false);
    };
    document.addEventListener("pointerdown", down, true);
    return () => document.removeEventListener("pointerdown", down, true);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  // The highlight glides to the active option, and the list scrolls it into view
  useLayoutEffect(() => {
    if (!open || active < 0) return;
    const row = list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    if (!row) return;
    setGlow({ top: row.offsetTop, height: row.offsetHeight });
    row.scrollIntoView({ block: "nearest" });
  }, [active, open, place]);

  // Typing letters jumps to the next option that starts with them, like a native select
  const typeahead = (key: string) => {
    const now = Date.now();
    typed.current.text = now - typed.current.at > 700 ? key : typed.current.text + key;
    typed.current.at = now;
    const q = typed.current.text.toLowerCase();
    const start = open ? active : options.findIndex((o) => o.value === value);
    const order = [...options.keys()].map((k) => (k + start + (q.length === 1 ? 1 : 0) + options.length) % options.length);
    const hit = order.find((i) => enabled(i) && options[i].label.toLowerCase().startsWith(q));
    if (hit === undefined) return;
    if (open) setActive(hit);
    else pick(hit);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    if (!open) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        show();
      } else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) typeahead(e.key);
      return;
    }
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setActive((a) => step(a, 1));
        break;
      case "ArrowUp":
        e.preventDefault();
        setActive((a) => step(a, -1));
        break;
      case "Home":
      case "PageUp":
        e.preventDefault();
        setActive(first());
        break;
      case "End":
      case "PageDown":
        e.preventDefault();
        setActive(last());
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        if (e.key === " " && Date.now() - typed.current.at < 700) typeahead(" ");
        else pick(active);
        break;
      case "Escape":
        e.preventDefault();
        hide();
        break;
      case "Tab":
        hide(false);
        break;
      default:
        if (e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey) typeahead(e.key);
    }
  };

  return (
    <div
      className={["ui-sel", className].filter(Boolean).join(" ")}
      data-size={scale}
      data-open={open || undefined}
      data-invalid={invalid || undefined}
      data-disabled={disabled || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many selects render */}
      <style href="ui-select" precedence="default">
        {css}
      </style>
      {label != null && (
        <div className="ui-sel__head">
          <label className="ui-sel__label" id={labelId} htmlFor={triggerId}>
            {label}
          </label>
          {optional && <span className="ui-sel__optional">Optional</span>}
        </div>
      )}
      <button
        ref={(el) => {
          trigger.current = el;
          if (typeof ref === "function") ref(el);
          else if (ref) ref.current = el;
        }}
        id={triggerId}
        type="button"
        className="ui-sel__trigger"
        role="combobox"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open && active >= 0 ? optionId(active) : undefined}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabel ? undefined : label != null ? `${labelId} ${triggerId}` : undefined}
        aria-describedby={message ? messageId : undefined}
        aria-invalid={invalid || undefined}
        aria-required={required || undefined}
        disabled={disabled}
        onClick={() => (open ? hide() : show())}
        onKeyDown={onKeyDown}
      >
        {chosen?.icon && (
          <span className="ui-sel__icon" aria-hidden="true">
            {chosen.icon}
          </span>
        )}
        <span className="ui-sel__value" data-empty={chosen ? undefined : ""} title={chosen?.label}>
          {chosen ? chosen.label : placeholder}
        </span>
        <span className="ui-sel__chevron" aria-hidden="true">
          <ChevronIcon />
        </span>
      </button>
      {name && <input type="hidden" name={name} value={value ?? ""} />}
      {open && (
        <div
          ref={list}
          id={listId}
          className="ui-sel__list"
          role="listbox"
          aria-labelledby={label != null ? labelId : undefined}
          aria-label={label == null ? ariaLabel ?? placeholder : undefined}
          popover="manual"
          data-up={place?.up || undefined}
          style={place ? { top: place.up ? undefined : place.top, bottom: place.up ? window.innerHeight - place.top : undefined, left: place.left, width: place.width, maxHeight: place.maxHeight } : undefined}
          onPointerLeave={() => setActive(-1)}
        >
          {glow && <span className="ui-sel__glow" aria-hidden="true" style={{ transform: `translateY(${glow.top}px)`, height: glow.height }} />}
          {options.map((o, i) => (
            <div
              key={o.value}
              id={optionId(i)}
              className="ui-sel__option"
              role="option"
              data-index={i}
              aria-selected={o.value === value}
              aria-disabled={o.disabled || undefined}
              data-active={i === active || undefined}
              onPointerMove={() => o.disabled || i === active || setActive(i)}
              onPointerDown={(e) => e.preventDefault()}
              onClick={() => pick(i)}
            >
              {o.icon && (
                <span className="ui-sel__icon" aria-hidden="true">
                  {o.icon}
                </span>
              )}
              <span className="ui-sel__text">
                <span className="ui-sel__option-label">{o.label}</span>
                {o.description && <span className="ui-sel__option-hint">{o.description}</span>}
              </span>
              <span className="ui-sel__check" aria-hidden="true">
                {o.value === value && <CheckIcon />}
              </span>
            </div>
          ))}
        </div>
      )}
      {message && (
        <p className="ui-sel__message" id={messageId} key={shows(error) ? "error" : "hint"} aria-live={shows(error) ? "polite" : undefined}>
          {message}
        </p>
      )}
    </div>
  );
}

const SIZES = ["sm", "md", "lg"];
/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

/* Icons: Hugeicons Free (MIT) */
function ChevronIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m7 10 5 5 5-5" />
    </svg>
  );
}
function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path className="ui-sel__tick" d="M5 12.5 9.5 17 19 7" pathLength={1} />
    </svg>
  );
}

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-sel (see Theming in the docs) */
.ui-sel {
  --ui-sel-title: var(--aui-ink, #171717);
  --ui-sel-ink: var(--aui-ink, #171717);
  --ui-sel-subtle: var(--aui-muted, #8f8f8f);
  --ui-sel-faint: var(--aui-placeholder, #b5b5b5);
  --ui-sel-icon: var(--aui-muted, #8f8f8f);
  --ui-sel-surface: var(--aui-surface, #ffffff);
  --ui-sel-menu: var(--aui-surface, #ffffff);
  --ui-sel-line: var(--aui-border, #e6e6e8);
  --ui-sel-edge: var(--aui-border-strong, #d4d4d8);
  --ui-sel-edge-open: var(--aui-border-strong, #b4b4bb);
  --ui-sel-glow: #f4f4f5;
  --ui-sel-readonly: #fafafa;
  --ui-sel-shadow-menu: 0 0 0 1px rgba(0, 0, 0, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.18), 0 4px 12px -4px rgba(0, 0, 0, 0.06);
  --ui-sel-danger: var(--aui-danger, #c4320a);
  --ui-sel-danger-edge: #ff8a7a;
  --ui-sel-danger-wash: color-mix(in srgb, var(--aui-red, #f04438) 4%, transparent);
  --ui-sel-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-sel-ease: cubic-bezier(0.22, 1, 0.36, 1);

  --h: 36px;
  --px: 12px;
  --fs: 13.5px;
  --radius: var(--aui-radius, 10px);

  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-sel-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-sel[data-size="sm"] { --h: 32px; --px: 10px; --fs: 13px; --radius: calc(var(--aui-radius, 10px) - 1px); }
.ui-sel[data-size="lg"] { --h: 40px; --px: 14px; --fs: 14px; --radius: calc(var(--aui-radius, 10px) + 2px); }
/* Touch screens: a comfortable tap height and 16px text */
@media (pointer: coarse) {
  .ui-sel { --fs: 16px; }
  .ui-sel[data-size="sm"] { --h: 36px; }
  .ui-sel[data-size="md"] { --h: 40px; }
  .ui-sel[data-size="lg"] { --h: 44px; }
}

.ui-sel__head { display: flex; align-items: baseline; gap: 6px; min-width: 0; padding: 0 2px; }
.ui-sel__label { min-width: 0; font-size: 13px; font-weight: 500; color: var(--ui-sel-title); overflow-wrap: anywhere; cursor: default; }
.ui-sel__optional { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-sel-subtle); }

/* The field: the Text Field's look – white with a 1px gray edge that darkens on hover and while open */
.ui-sel__trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  box-sizing: border-box;
  width: 100%;
  height: var(--h);
  min-width: 0;
  margin: 0;
  padding: 0 calc(var(--px) - 2px) 0 var(--px);
  border: 0;
  border-radius: var(--radius);
  background: var(--ui-sel-surface);
  box-shadow: 0 0 0 1px var(--ui-sel-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  font: inherit;
  font-size: var(--fs);
  color: var(--ui-sel-ink);
  text-align: start;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: box-shadow 140ms ease, background-color 140ms ease;
}
.ui-sel__trigger:hover { box-shadow: 0 0 0 1px var(--ui-sel-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-sel[data-open] .ui-sel__trigger { box-shadow: 0 0 0 1px var(--ui-sel-edge-open), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-sel__trigger:focus-visible { outline: 2px solid var(--ui-sel-focus); outline-offset: 2px; }
.ui-sel[data-invalid] .ui-sel__trigger { background: var(--ui-sel-danger-wash); box-shadow: 0 0 0 1px var(--ui-sel-danger-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-sel__trigger:disabled { background: var(--ui-sel-readonly); box-shadow: 0 0 0 1px var(--ui-sel-line); cursor: not-allowed; }
.ui-sel[data-disabled] { opacity: 0.55; }

.ui-sel__value { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-sel__value[data-empty] { color: var(--ui-sel-faint); }
.ui-sel__icon { display: grid; flex: none; place-items: center; width: 16px; height: 16px; color: var(--ui-sel-icon); }
.ui-sel__icon > svg, .ui-sel__icon > img { display: block; width: 16px; height: 16px; }
.ui-sel__chevron { display: grid; flex: none; place-items: center; width: 16px; height: 16px; color: var(--ui-sel-icon); transition: transform 240ms var(--ui-sel-ease); }
.ui-sel[data-open] .ui-sel__chevron { transform: rotate(180deg); }

/* The list: a white card in the top layer, at the field's edge */
.ui-sel__list {
  position: fixed;
  inset: auto;
  z-index: 1000;
  box-sizing: border-box;
  margin: 0;
  padding: 5px;
  border: 0;
  border-radius: 14px;
  background: var(--ui-sel-menu);
  box-shadow: var(--ui-sel-shadow-menu);
  color: var(--ui-sel-ink);
  font: inherit;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  transform-origin: top center;
  animation: ui-sel-in 200ms var(--ui-sel-ease) both;
}
.ui-sel__list[data-up] { transform-origin: bottom center; }
.ui-sel__list::backdrop { display: none; }

/* One soft highlight that glides between the rows */
.ui-sel__glow {
  position: absolute;
  top: 0;
  left: 5px;
  right: 5px;
  border-radius: 9px;
  background: var(--ui-sel-glow);
  pointer-events: none;
  transition: transform 180ms var(--ui-sel-ease), height 180ms var(--ui-sel-ease);
}

.ui-sel__option {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  padding: 7px 10px;
  box-sizing: border-box;
  border-radius: 9px;
  font-size: 13.5px;
  line-height: 20px;
  cursor: pointer;
  user-select: none;
}
.ui-sel__option[aria-disabled] { color: var(--ui-sel-faint); cursor: default; }
.ui-sel__option[aria-disabled] .ui-sel__icon { opacity: 0.5; }
.ui-sel__text { display: grid; flex: 1; min-width: 0; }
.ui-sel__option-label { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-sel__option[aria-selected="true"] .ui-sel__option-label { font-weight: 500; }
.ui-sel__option-hint { overflow: hidden; font-size: 12px; line-height: 16px; white-space: nowrap; text-overflow: ellipsis; color: var(--ui-sel-subtle); }
.ui-sel__check { display: grid; flex: none; place-items: center; width: 16px; height: 16px; color: var(--ui-sel-ink); }
.ui-sel__tick { stroke-dasharray: 1; animation: ui-sel-draw 280ms 40ms var(--ui-sel-ease) both; }
@media (pointer: coarse) {
  .ui-sel__option { min-height: 40px; font-size: 15px; }
}

.ui-sel__message { margin: 0; padding: 0 2px; font-size: 12.5px; line-height: 17px; color: var(--ui-sel-subtle); overflow-wrap: anywhere; animation: ui-sel-message 260ms var(--ui-sel-ease); }
.ui-sel[data-invalid] .ui-sel__message { color: var(--ui-sel-danger); }

@keyframes ui-sel-in {
  from { opacity: 0; transform: translateY(-4px) scale(0.98); }
}
.ui-sel__list[data-up] { animation-name: ui-sel-in-up; }
@keyframes ui-sel-in-up {
  from { opacity: 0; transform: translateY(4px) scale(0.98); }
}
@keyframes ui-sel-draw {
  from { stroke-dashoffset: 1; }
  to { stroke-dashoffset: 0; }
}
@keyframes ui-sel-message {
  from { opacity: 0; transform: translateY(-3px); filter: blur(2px); }
}

@media (prefers-reduced-motion: reduce) {
  .ui-sel *, .ui-sel__list { animation-duration: 1ms !important; }
  .ui-sel__glow, .ui-sel__chevron, .ui-sel__trigger { transition-duration: 1ms; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-sel {
  --ui-sel-title: var(--aui-ink, #ededed);
  --ui-sel-ink: var(--aui-ink, #ededed);
  --ui-sel-subtle: var(--aui-muted, #8b8b92);
  --ui-sel-faint: var(--aui-placeholder, #5c5c63);
  --ui-sel-icon: var(--aui-muted, #8b8b92);
  --ui-sel-surface: var(--aui-surface, #19191b);
  --ui-sel-menu: var(--aui-surface, #19191b);
  --ui-sel-line: var(--aui-border, #2a2a2e);
  --ui-sel-edge: var(--aui-border-strong, #3a3a40);
  --ui-sel-edge-open: var(--aui-border-strong, #4e4e55);
  --ui-sel-glow: #26262a;
  --ui-sel-readonly: #151517;
  --ui-sel-shadow-menu: 0 0 0 1px rgba(255, 255, 255, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.6);
  --ui-sel-danger: var(--aui-danger, #ff8a7a);
  --ui-sel-danger-edge: color-mix(in srgb, var(--aui-red, #ff6b5f) 45%, transparent);
  --ui-sel-danger-wash: color-mix(in srgb, var(--aui-red, #ff6b5f) 6%, transparent);
  --ui-sel-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Date Picker
- Tier: Free
- File path it installs to: components/ui/date-picker.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";

/*
 * Date Picker – a single self-contained file.
 * One day: a field in the Text Field's look that opens a month in a small white card – under the field, or above it
 * when there is no room. Today is marked with a small dot, the chosen day is a blue chip; days outside min / max or ones
 * you rule out stay visible but can't be picked. Arrow keys move day by day, PageUp / PageDown month by month (with
 * Shift a year), Home / End to the start or end of the week, Enter picks, Esc closes. Month names, weekdays and the
 * first day of the week follow the locale. Always six weeks high, so the card never jumps between months.
 * The card sits in the top layer, so a card's overflow never cuts it. The styles are injected below, so no extra
 * files are needed.
 */

export type DatePickerProps = {
  /** The chosen day – makes it controlled; null shows the placeholder */
  value?: Date | null;
  /** Starting day when uncontrolled */
  defaultValue?: Date | null;
  /** Called with the picked day (local midnight) */
  onChange?: (date: Date) => void;
  /** Days before this can't be picked */
  min?: Date;
  /** Days after this can't be picked */
  max?: Date;
  /** Rules out single days, e.g. weekends – they stay visible but can't be picked */
  isDateDisabled?: (date: Date) => boolean;
  /** BCP 47 locale for month names, weekdays and the shown value – defaults to the browser's */
  locale?: string;
  /** 0 = Sunday … 6 = Saturday – defaults to the locale's first day of the week */
  weekStartsOn?: 0 | 1 | 2 | 3 | 4 | 5 | 6;
  /** Shown while nothing is chosen */
  placeholder?: string;
  /** Shown above the field and tied to it */
  label?: ReactNode;
  /** A quiet line under the field – the error takes its place while there is one */
  hint?: ReactNode;
  /** Marks the field invalid and shows this under it, in place of the hint */
  error?: ReactNode;
  /** "Optional" next to the label */
  optional?: boolean;
  /** sm 28 · md 32 · lg 36 high */
  size?: "sm" | "md" | "lg";
  disabled?: boolean;
  /** Sends the day as YYYY-MM-DD with a form, through a hidden input */
  name?: string;
  required?: boolean;
  /** "Today" for the marker – defaults to the real today */
  today?: Date;
  /** Open the calendar right away (it doesn't take the focus) – nice for previews */
  defaultOpen?: boolean;
  id?: string;
  className?: string;
  "aria-label"?: string;
  ref?: Ref<HTMLButtonElement>;
};

/* ---------- Days (local, no library) ---------- */

const valid = (d?: Date | null): d is Date => d instanceof Date && !Number.isNaN(d.getTime());
const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const startOfMonth = (d: Date) => new Date(d.getFullYear(), d.getMonth(), 1);
const daysIn = (y: number, m: number) => new Date(y, m + 1, 0).getDate();
/** The same day n months on – Jan 31 + 1 month is Feb 28, not Mar 3 */
const addMonths = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth() + n, Math.min(d.getDate(), daysIn(d.getFullYear(), d.getMonth() + n)));
const same = (a?: Date | null, b?: Date | null) => !!a && !!b && a.getTime() === b.getTime();
const sameMonth = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
const clamp = (d: Date, min?: Date, max?: Date) => (min && d < min ? min : max && d > max ? max : d);
const pad = (n: number) => String(n).padStart(2, "0");
/** YYYY-MM-DD in local time, what a form sends */
const iso = (d: Date) => `${String(d.getFullYear()).padStart(4, "0")}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** Six weeks from the start of the week the month begins in – always 42 days, so the card never changes height */
function weeks(month: Date, weekStart: number) {
  const first = startOfMonth(month);
  const start = addDays(first, -((first.getDay() - weekStart + 7) % 7));
  return Array.from({ length: 6 }, (_, w) => Array.from({ length: 7 }, (_, i) => addDays(start, w * 7 + i)));
}

/** A locale the browser knows, or undefined (the browser's own) */
function safeLocale(locale?: string) {
  if (!locale) return undefined;
  try {
    return Intl.getCanonicalLocales(locale)[0];
  } catch {
    return undefined;
  }
}

/** Regions whose week starts on Sunday – only used where the browser can't tell (no Intl week info) */
const SUNDAY_FIRST = new Set(["US", "CA", "MX", "BR", "JP", "KR", "TW", "HK", "IL", "PH", "IN", "ZA", "SA", "PE", "CO", "VE", "GT", "PR"]);

/** 0 = Sunday … 6 = Saturday, from the locale's own week */
function localeWeekStart(locale?: string): number {
  try {
    type WeekLocale = Intl.Locale & { getWeekInfo?: () => { firstDay: number }; weekInfo?: { firstDay: number } };
    const loc = new Intl.Locale(locale ?? new Intl.DateTimeFormat().resolvedOptions().locale) as WeekLocale;
    const info = loc.getWeekInfo?.() ?? loc.weekInfo;
    if (info && info.firstDay >= 1 && info.firstDay <= 7) return info.firstDay % 7;
    const region = loc.maximize().region;
    return region && SUNDAY_FIRST.has(region) ? 0 : 1;
  } catch {
    return 1;
  }
}

/* ---------- Picker ---------- */

export function DatePicker({
  value: valueProp,
  defaultValue = null,
  onChange,
  min,
  max,
  isDateDisabled,
  locale,
  weekStartsOn,
  placeholder = "Pick a date",
  label,
  hint,
  error,
  optional = false,
  size = "md",
  disabled = false,
  name,
  required,
  today: todayProp,
  defaultOpen = false,
  id,
  className,
  "aria-label": ariaLabel,
  ref,
}: DatePickerProps) {
  const autoId = useId();
  const triggerId = id ?? `${autoId}-trigger`;
  const panelId = `${autoId}-panel`;
  const labelId = `${autoId}-label`;
  const titleId = `${autoId}-title`;
  const messageId = `${autoId}-message`;

  const loc = safeLocale(locale);
  const fmt = useMemo(() => {
    // Always the Gregorian calendar the grid is built on – fa-IR or th-TH would otherwise name other months
    const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(loc, { ...o, calendar: "gregory" });
    return {
      value: f({ weekday: "short", month: "short", day: "numeric", year: "numeric" }),
      month: f({ month: "long", year: "numeric" }),
      long: f({ weekday: "long", month: "long", day: "numeric", year: "numeric" }),
      /** Only the number – "9", not "9日" – in the locale's digits */
      day: (d: Date) => f({ day: "numeric" }).formatToParts(d).find((p) => p.type === "day")?.value ?? String(d.getDate()),
      wdShort: f({ weekday: "short" }),
      wdNarrow: f({ weekday: "narrow" }),
      wdLong: f({ weekday: "long" }),
    };
  }, [loc]);
  const wso = weekStartsOn != null && weekStartsOn >= 0 && weekStartsOn <= 6 ? Math.floor(weekStartsOn) : localeWeekStart(loc);

  const todayTime = valid(todayProp) ? day(todayProp).getTime() : undefined;
  const today = useMemo(() => (todayTime != null ? new Date(todayTime) : day(new Date())), [todayTime]);
  const minDay = valid(min) ? day(min) : undefined;
  const maxDay = valid(max) && (!minDay || day(max) >= minDay) ? day(max) : undefined;
  const blocked = (d: Date) => (!!minDay && d < minDay) || (!!maxDay && d > maxDay) || !!isDateDisabled?.(d);

  const [own, setOwn] = useState<Date | null>(() => (valid(defaultValue) ? day(defaultValue) : null));
  const value = valueProp !== undefined ? (valid(valueProp) ? day(valueProp) : null) : own;

  const startDay = () => clamp(value ?? today, minDay, maxDay);
  const [open, setOpen] = useState(defaultOpen && !disabled);
  const [focus, setFocus] = useState<Date>(startDay);
  const [month, setMonth] = useState<Date>(() => startOfMonth(startDay()));
  const [dir, setDir] = useState<1 | -1>(1);

  const trigger = useRef<HTMLButtonElement | null>(null);
  const panel = useRef<HTMLDivElement | null>(null);
  // Only an opening or the keys move the focus onto a day – not a press on the month arrows, not a preview
  const moveFocus = useRef(false);

  const invalid = Boolean(error);
  const message = shows(error) ? error : shows(hint) ? hint : null;
  const scale = SIZES.includes(size) ? size : "md";

  const show = () => {
    if (disabled) return;
    const d = startDay();
    setFocus(d);
    setMonth(startOfMonth(d));
    moveFocus.current = true;
    setOpen(true);
  };
  const hide = (focusBack = true) => {
    setOpen(false);
    moveFocus.current = false;
    if (focusBack) trigger.current?.focus({ preventScroll: true });
  };
  const pick = (d: Date) => {
    if (blocked(d)) return;
    if (valueProp === undefined) setOwn(d);
    if (!same(d, value)) onChange?.(d);
    hide();
  };
  const goMonth = (next: Date) => {
    const m = startOfMonth(next);
    if (m.getTime() !== month.getTime()) {
      setDir(m > month ? 1 : -1);
      setMonth(m);
    }
  };
  // The month arrows: the focus stays on the arrow, the roving day follows into the new month
  const shift = (n: number) => {
    moveFocus.current = false;
    const m = new Date(month.getFullYear(), month.getMonth() + n, 1);
    setFocus(clamp(addMonths(focus, n), minDay, maxDay));
    setDir(n > 0 ? 1 : -1);
    setMonth(m);
  };
  const canPrev = !minDay || startOfMonth(minDay) < month;
  const canNext = !maxDay || startOfMonth(maxDay) > month;

  // Into the top layer, next to the field – under it, or above when there is more room there; it follows on scroll
  useLayoutEffect(() => {
    const el = panel.current;
    if (!open || !el) return;
    if ("showPopover" in el && !el.matches(":popover-open")) el.showPopover();
    const update = () => {
      const t = trigger.current;
      if (t) place(el, t);
    };
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
      if ("hidePopover" in el && el.isConnected && el.matches(":popover-open")) el.hidePopover();
    };
  }, [open]);

  // The focus follows the focused day – after an opening or a key, before paint
  useLayoutEffect(() => {
    if (!open || !moveFocus.current) return;
    panel.current?.querySelector<HTMLButtonElement>(`[data-day="${focus.getTime()}"]`)?.focus({ preventScroll: true });
  }, [open, focus, month]);

  // A press anywhere else closes it, without taking the focus back
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => {
      const target = e.target as Node;
      if (trigger.current?.contains(target) || panel.current?.contains(target)) return;
      hide(false);
    };
    document.addEventListener("pointerdown", down, true);
    return () => document.removeEventListener("pointerdown", down, true);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const onGridKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const rtl = getComputedStyle(e.currentTarget).direction === "rtl";
    const side = rtl ? -1 : 1;
    let next: Date | null = null;
    switch (e.key) {
      case "ArrowLeft": next = addDays(focus, -side); break;
      case "ArrowRight": next = addDays(focus, side); break;
      case "ArrowUp": next = addDays(focus, -7); break;
      case "ArrowDown": next = addDays(focus, 7); break;
      case "PageUp": next = addMonths(focus, e.shiftKey ? -12 : -1); break;
      case "PageDown": next = addMonths(focus, e.shiftKey ? 12 : 1); break;
      case "Home": next = addDays(focus, -((focus.getDay() - wso + 7) % 7)); break;
      case "End": next = addDays(focus, 6 - ((focus.getDay() - wso + 7) % 7)); break;
      case "Enter":
      case " ":
        e.preventDefault();
        pick(focus);
        return;
      default:
        return;
    }
    e.preventDefault();
    next = clamp(next, minDay, maxDay);
    moveFocus.current = true;
    setFocus(next);
    goMonth(next);
  };

  const rows = weeks(month, wso);
  const visible = rows.flat();
  // The day that Tab lands on: the focused one, or the first in the month when it scrolled out of view
  const tabDay = visible.some((d) => same(d, focus)) ? focus : (visible.find((d) => sameMonth(d, month) && !blocked(d)) ?? visible.find((d) => sameMonth(d, month))!);
  const heads = rows[0].map((d) => {
    const short = fmt.wdShort.format(d).replace(/\.$/, "");
    // Latin scripts: two letters (Mo, Tu); others their short name, or the narrow one when that is long
    const text = /^\p{Script=Latin}/u.test(short) ? short.slice(0, 2) : short.length > 3 ? fmt.wdNarrow.format(d) : short;
    return { key: d.getDay(), text, long: fmt.wdLong.format(d) };
  });

  return (
    <div
      className={["ui-dpk", className].filter(Boolean).join(" ")}
      data-size={scale}
      data-open={open || undefined}
      data-invalid={invalid || undefined}
      data-disabled={disabled || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many pickers render */}
      <style href="ui-date-picker" precedence="default">
        {css}
      </style>
      {label != null && (
        <div className="ui-dpk__head">
          <label className="ui-dpk__label" id={labelId} htmlFor={triggerId}>
            {label}
          </label>
          {optional && <span className="ui-dpk__optional">Optional</span>}
        </div>
      )}
      <button
        ref={(el) => {
          trigger.current = el;
          if (typeof ref === "function") ref(el);
          else if (ref) ref.current = el;
        }}
        id={triggerId}
        type="button"
        className="ui-dpk__trigger"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={ariaLabel ? `${ariaLabel}, ${value ? fmt.long.format(value) : placeholder}` : undefined}
        aria-labelledby={ariaLabel ? undefined : label != null ? `${labelId} ${triggerId}` : undefined}
        aria-describedby={message ? messageId : undefined}
        aria-invalid={invalid || undefined}
        aria-required={required || undefined}
        disabled={disabled}
        onClick={() => (open ? hide() : show())}
        onKeyDown={(e) => {
          if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            show();
          } else if (open && e.key === "Escape") {
            e.preventDefault();
            hide();
          }
        }}
      >
        <span className="ui-dpk__icon" aria-hidden="true">
          <CalendarIcon />
        </span>
        <span className="ui-dpk__value" data-empty={value ? undefined : ""} key={value ? value.getTime() : "empty"}>
          {value ? fmt.value.format(value) : placeholder}
        </span>
        <span className="ui-dpk__chevron" aria-hidden="true">
          <ChevronIcon />
        </span>
      </button>
      {name && <input type="hidden" name={name} value={value ? iso(value) : ""} />}

      {open && (
        <div
          ref={panel}
          id={panelId}
          className="ui-dpk__panel"
          role="dialog"
          aria-modal="false"
          aria-labelledby={titleId}
          popover="manual"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              hide();
            }
          }}
          onBlur={(e) => {
            // Tabbing out of the card closes it (not into the field)
            const to = e.relatedTarget as Node | null;
            if (to && !panel.current?.contains(to) && !trigger.current?.contains(to)) hide(false);
          }}
        >
          <div className="ui-dpk__nav">
            <button type="button" className="ui-dpk__arrow" aria-label="Previous month" disabled={!canPrev} onClick={() => shift(-1)}>
              <ArrowIcon d="M15 6C15 6 9 10.42 9 12C9 13.58 15 18 15 18" />
            </button>
            <div className="ui-dpk__title" id={titleId} aria-live="polite">
              <span key={month.getTime()} data-dir={dir}>
                {fmt.month.format(month)}
              </span>
            </div>
            <button type="button" className="ui-dpk__arrow" aria-label="Next month" disabled={!canNext} onClick={() => shift(1)}>
              <ArrowIcon d="M9 6C9 6 15 10.42 15 12C15 13.58 9 18 9 18" />
            </button>
          </div>

          <div role="grid" aria-labelledby={titleId} className="ui-dpk__grid" onKeyDown={onGridKey} onPointerDown={() => (moveFocus.current = false)}>
            <div role="row" className="ui-dpk__weekdays">
              {heads.map((h) => (
                <span key={h.key} role="columnheader" aria-label={h.long} className="ui-dpk__weekday">
                  <abbr title={h.long}>{h.text}</abbr>
                </span>
              ))}
            </div>
            <div className="ui-dpk__weeks" key={month.getTime()} data-dir={dir}>
              {rows.map((week, wi) => (
                <div role="row" key={wi} className="ui-dpk__week">
                  {week.map((d) => {
                    const chosen = same(d, value);
                    const off = blocked(d);
                    return (
                      <span key={d.getTime()} role="gridcell" aria-selected={chosen} className="ui-dpk__cell">
                        <button
                          type="button"
                          className="ui-dpk__day"
                          data-day={d.getTime()}
                          data-outside={!sameMonth(d, month) || undefined}
                          data-chosen={chosen || undefined}
                          tabIndex={same(d, tabDay) ? 0 : -1}
                          aria-label={fmt.long.format(d)}
                          aria-current={same(d, today) ? "date" : undefined}
                          aria-disabled={off || undefined}
                          onClick={() => pick(d)}
                          onFocus={() => same(d, focus) || setFocus(d)}
                        >
                          {fmt.day(d)}
                        </button>
                      </span>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {message && (
        <p className="ui-dpk__message" id={messageId} key={shows(error) ? "error" : "hint"} aria-live={shows(error) ? "polite" : undefined}>
          {message}
        </p>
      )}
    </div>
  );
}

const SIZES = ["sm", "md", "lg"];
/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

/** Under the field (or above it when there is more room there), at its start edge, always inside the window */
function place(el: HTMLElement, trigger: HTMLElement) {
  const r = trigger.getBoundingClientRect();
  const gap = 6;
  const edge = 8;
  const vw = document.documentElement.clientWidth || window.innerWidth;
  const vh = window.innerHeight;
  const w = el.offsetWidth;
  const h = el.offsetHeight;
  const below = vh - r.bottom - gap - edge;
  const above = r.top - gap - edge;
  const up = below < h && above > below;
  const rtl = getComputedStyle(trigger).direction === "rtl";
  const left = Math.min(Math.max(edge, rtl ? r.right - w : r.left), Math.max(edge, vw - edge - w));
  const top = up ? Math.max(edge, r.top - gap - h) : r.bottom + gap;
  el.style.left = `${Math.round(left)}px`;
  el.style.top = `${Math.round(top)}px`;
  el.toggleAttribute("data-up", up);
}

/* Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) – Calendar 03, Arrow Left / Right / Down 01 */
function CalendarIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M16 2V6M8 2V6" />
      <path d="M13 4H11C7.23 4 5.34 4 4.17 5.17C3 6.34 3 8.23 3 12V14C3 17.77 3 19.66 4.17 20.83C5.34 22 7.23 22 11 22H13C16.77 22 18.66 22 19.83 20.83C21 19.66 21 17.77 21 14V12C21 8.23 21 6.34 19.83 5.17C18.66 4 16.77 4 13 4Z" />
      <path d="M3 10H21" />
      <path d="M12 14H12.01M12 18H12.01M7.5 14H7.51M7.5 18H7.51M16.5 14H16.51" strokeWidth="2" />
    </svg>
  );
}
function ArrowIcon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}
function ChevronIcon() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M18 9C18 9 13.58 15 12 15C10.42 15 6 9 6 9" />
    </svg>
  );
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-dpk (see Theming in the docs) */
.ui-dpk {
  --ui-dpk-title: var(--aui-ink, #171717);
  --ui-dpk-strong: var(--aui-ink, #171717);
  --ui-dpk-ink: var(--aui-ink, #171717);
  --ui-dpk-subtle: var(--aui-muted, #8f8f8f);
  --ui-dpk-faint: var(--aui-placeholder, #c4c4c7);
  --ui-dpk-icon: var(--aui-muted, #8f8f8f);
  --ui-dpk-surface: var(--aui-surface, #ffffff);
  --ui-dpk-card: var(--aui-overlay, var(--aui-surface, #ffffff));
  --ui-dpk-line: var(--aui-border, #e6e6e8);
  --ui-dpk-edge: var(--aui-border-strong, #d4d4d8);
  --ui-dpk-edge-open: var(--aui-border-strong, #b4b4bb);
  --ui-dpk-hover: var(--aui-subtle, #f2f2f3);
  --ui-dpk-readonly: #fafafa;
  /* The chosen day: a blue chip */
  --ui-dpk-accent: var(--aui-blue, #4fb0fe);
  --ui-dpk-on-accent: #ffffff;
  --ui-dpk-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(0, 0, 0, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.18), 0 4px 12px -4px rgba(0, 0, 0, 0.06));
  --ui-dpk-danger: var(--aui-danger, #c4320a);
  --ui-dpk-danger-edge: #ff8a7a;
  --ui-dpk-danger-wash: color-mix(in srgb, var(--aui-red, #f04438) 4%, transparent);
  --ui-dpk-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-dpk-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  --ui-dpk-spring: cubic-bezier(0.34, 1.56, 0.64, 1);

  --h: 36px;
  --px: 12px;
  --fs: 13.5px;
  --radius: var(--aui-radius, 10px);
  --cell: 34px;

  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-dpk-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-dpk[data-size="sm"] { --h: 32px; --px: 10px; --fs: 13px; --radius: calc(var(--aui-radius, 10px) - 1px); }
.ui-dpk[data-size="lg"] { --h: 40px; --px: 14px; --fs: 14px; --radius: calc(var(--aui-radius, 10px) + 2px); }
/* Touch screens: a comfortable tap height, 16px text and bigger days */
@media (pointer: coarse) {
  .ui-dpk { --fs: 16px; --cell: 40px; }
  .ui-dpk[data-size="sm"] { --h: 36px; }
  .ui-dpk[data-size="md"] { --h: 40px; }
  .ui-dpk[data-size="lg"] { --h: 44px; }
}
.ui-dpk *, .ui-dpk *::before, .ui-dpk *::after { box-sizing: border-box; }
:where(.ui-dpk) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
:where(.ui-dpk) svg { display: block; flex: none; }
.ui-dpk button:focus-visible { outline: 2px solid var(--ui-dpk-focus); outline-offset: 2px; }

.ui-dpk__head { display: flex; align-items: baseline; gap: 6px; min-width: 0; padding: 0 2px; }
.ui-dpk__label { min-width: 0; font-size: 13px; font-weight: 500; color: var(--ui-dpk-title); overflow-wrap: anywhere; cursor: default; }
.ui-dpk__optional { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-dpk-subtle); }

/* The field: the Text Field's look – white with a 1px gray edge that darkens on hover and while open */
.ui-dpk__trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: var(--h);
  min-width: 0;
  padding: 0 calc(var(--px) - 2px) 0 var(--px);
  border-radius: var(--radius);
  background: var(--ui-dpk-surface);
  box-shadow: 0 0 0 1px var(--ui-dpk-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  font-size: var(--fs);
  color: var(--ui-dpk-ink);
  text-align: start;
  transition: box-shadow 140ms ease, background-color 140ms ease;
}
.ui-dpk__trigger:hover { box-shadow: 0 0 0 1px var(--ui-dpk-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-dpk[data-open] .ui-dpk__trigger { box-shadow: 0 0 0 1px var(--ui-dpk-edge-open), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-dpk[data-invalid] .ui-dpk__trigger { background: var(--ui-dpk-danger-wash); box-shadow: 0 0 0 1px var(--ui-dpk-danger-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-dpk__trigger:disabled { background: var(--ui-dpk-readonly); box-shadow: 0 0 0 1px var(--ui-dpk-line); cursor: not-allowed; }
.ui-dpk[data-disabled] { opacity: 0.55; }
.ui-dpk__icon, .ui-dpk__chevron { display: grid; flex: none; place-items: center; width: 16px; height: 16px; color: var(--ui-dpk-icon); }
.ui-dpk__chevron { transition: transform 240ms var(--ui-dpk-ease); }
.ui-dpk[data-open] .ui-dpk__chevron { transform: rotate(180deg); }
.ui-dpk__value { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; animation: ui-dpk-value 260ms var(--ui-dpk-ease) both; }
.ui-dpk__value[data-empty] { color: var(--ui-dpk-faint); animation: none; }

/* The card: white in the top layer, a 1px edge and a deeper drop */
.ui-dpk__panel {
  position: fixed;
  inset: auto;
  z-index: 1000;
  width: calc(var(--cell) * 7 + 20px);
  max-width: calc(100vw - 16px);
  margin: 0;
  padding: 10px;
  border: 0;
  border-radius: 16px;
  background: var(--ui-dpk-card);
  box-shadow: var(--ui-dpk-shadow-pop);
  color: var(--ui-dpk-ink);
  font: inherit;
  font-size: 13px;
  overflow: hidden;
  transform-origin: top left;
  animation: ui-dpk-open 220ms var(--ui-dpk-ease) both;
}
.ui-dpk__panel:dir(rtl) { transform-origin: top right; }
.ui-dpk__panel[data-up] { transform-origin: bottom left; animation-name: ui-dpk-open-up; }
.ui-dpk__panel::backdrop { display: none; }

/* Month name between the two arrows */
.ui-dpk__nav { display: flex; align-items: center; gap: 4px; height: 30px; margin-bottom: 4px; }
.ui-dpk__title { flex: 1; min-width: 0; overflow: hidden; text-align: center; font-size: 13.5px; font-weight: 600; white-space: nowrap; color: var(--ui-dpk-strong); }
.ui-dpk__title > span { display: block; overflow: hidden; text-overflow: ellipsis; animation: ui-dpk-fade 240ms var(--ui-dpk-ease) both; }
.ui-dpk__arrow { display: grid; flex: none; place-items: center; width: 30px; height: 30px; border-radius: 9px; color: var(--ui-dpk-icon); transition: background-color 140ms ease, color 140ms ease; }
.ui-dpk__arrow:hover:not(:disabled) { background: var(--ui-dpk-hover); color: var(--ui-dpk-ink); }
.ui-dpk__arrow:disabled { opacity: 0.35; cursor: default; }
.ui-dpk__arrow:dir(rtl) svg { transform: scaleX(-1); }

/* The month: weekday heads and six weeks of days that touch */
.ui-dpk__grid { display: grid; }
.ui-dpk__weekdays, .ui-dpk__week { display: grid; grid-template-columns: repeat(7, minmax(0, var(--cell))); justify-content: center; }
.ui-dpk__weekday { height: 26px; overflow: hidden; font-size: 11px; font-weight: 500; line-height: 26px; text-align: center; white-space: nowrap; color: var(--ui-dpk-subtle); }
.ui-dpk__weekday abbr { text-decoration: none; cursor: default; }
.ui-dpk__weeks { animation: ui-dpk-slide 300ms var(--ui-dpk-ease) both; }
.ui-dpk__weeks[data-dir="-1"] { animation-name: ui-dpk-slide-back; }
.ui-dpk__cell { display: grid; height: var(--cell); }
.ui-dpk__day {
  position: relative;
  margin: 2px;
  border-radius: 9px;
  font-size: 12.5px;
  line-height: 20px;
  font-variant-numeric: tabular-nums;
  color: var(--ui-dpk-ink);
  transition: background-color 200ms ease, color 200ms ease, transform 160ms var(--ui-dpk-ease);
}
.ui-dpk__day:hover:not([aria-disabled]):not([data-chosen]) { background: var(--ui-dpk-hover); }
.ui-dpk__day:active:not([aria-disabled]) { transform: scale(0.94); }
/* Days of the months around: quieter, still a press away */
.ui-dpk__day[data-outside] { color: var(--ui-dpk-subtle); }
.ui-dpk__day[aria-disabled] { color: var(--ui-dpk-faint); cursor: default; }
/* The days touch each other: their ring sits inside */
.ui-dpk .ui-dpk__day:focus-visible { outline-offset: -2px; }
/* Today: a small dot under the number */
.ui-dpk__day[aria-current="date"] { font-weight: 600; }
.ui-dpk__day[aria-current="date"]::after { content: ""; position: absolute; left: 50%; bottom: 4px; width: 3px; height: 3px; margin-left: -1.5px; border-radius: 50%; background: currentColor; opacity: 0.55; }
/* The chosen day: a blue chip that pops in */
.ui-dpk__day[data-chosen] { background: var(--ui-dpk-accent); color: var(--ui-dpk-on-accent); font-weight: 600; animation: ui-dpk-pick 380ms var(--ui-dpk-spring); }
.ui-dpk__day[data-chosen][aria-current="date"]::after { opacity: 0.85; }

.ui-dpk__message { margin: 0; padding: 0 2px; font-size: 12.5px; line-height: 17px; color: var(--ui-dpk-subtle); overflow-wrap: anywhere; animation: ui-dpk-message 260ms var(--ui-dpk-ease); }
.ui-dpk[data-invalid] .ui-dpk__message { color: var(--ui-dpk-danger); }

@keyframes ui-dpk-open { from { opacity: 0; transform: translateY(-4px) scale(0.98); } }
@keyframes ui-dpk-open-up { from { opacity: 0; transform: translateY(4px) scale(0.98); } }
@keyframes ui-dpk-slide { from { opacity: 0; transform: translateX(14px); } }
@keyframes ui-dpk-slide-back { from { opacity: 0; transform: translateX(-14px); } }
@keyframes ui-dpk-fade { from { opacity: 0; } }
@keyframes ui-dpk-value { from { opacity: 0; transform: translateY(4px); filter: blur(2px); } }
@keyframes ui-dpk-pick { 0% { transform: scale(0.82); } 60% { transform: scale(1.06); } 100% { transform: scale(1); } }
@keyframes ui-dpk-message { from { opacity: 0; transform: translateY(-3px); filter: blur(2px); } }

@media (prefers-reduced-motion: reduce) {
  .ui-dpk *, .ui-dpk *::before, .ui-dpk *::after { animation-duration: 1ms !important; transition-duration: 1ms !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-dpk {
  --ui-dpk-title: var(--aui-ink, #ededed);
  --ui-dpk-strong: var(--aui-ink, #ededed);
  --ui-dpk-ink: var(--aui-ink, #ededed);
  --ui-dpk-subtle: var(--aui-muted, #8b8b92);
  --ui-dpk-faint: var(--aui-placeholder, #4a4a50);
  --ui-dpk-icon: var(--aui-muted, #8b8b92);
  --ui-dpk-surface: var(--aui-surface, #19191b);
  --ui-dpk-card: var(--aui-overlay, var(--aui-surface, #19191b));
  --ui-dpk-line: var(--aui-border, #2a2a2e);
  --ui-dpk-edge: var(--aui-border-strong, #3a3a40);
  --ui-dpk-edge-open: var(--aui-border-strong, #4e4e55);
  --ui-dpk-hover: var(--aui-subtle, #232326);
  --ui-dpk-readonly: #151517;
  --ui-dpk-accent: var(--aui-blue, #4fb0fe);
  --ui-dpk-on-accent: #0d0d10;
  --ui-dpk-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(255, 255, 255, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.6));
  --ui-dpk-danger: var(--aui-danger, #ff8a7a);
  --ui-dpk-danger-edge: color-mix(in srgb, var(--aui-red, #ff6b5f) 45%, transparent);
  --ui-dpk-danger-wash: color-mix(in srgb, var(--aui-red, #ff6b5f) 6%, transparent);
  --ui-dpk-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  color-scheme: dark;
}
`;
```

### Form Field
- Tier: Free
- File path it installs to: components/ui/form-field.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { cloneElement, isValidElement, useId, type ComponentPropsWithRef, type ReactElement, type ReactNode } from "react";

/*
 * Form Field – a single self-contained file.
 * The frame around any control: a label, a required mark or "Optional", a quiet hint, an error that takes the hint's
 * place and a slot for a count. It hands the control its id, aria-describedby, aria-invalid and aria-required, so a
 * plain <input>, a <select>, a textarea or your own control is wired up without extra code.
 * The styles are injected below, so no extra files are needed.
 */

/** What the field hands its control – spread it onto the element that takes focus */
export type FormFieldControlProps = {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
  "aria-required"?: true;
  /** The label's id – for controls a <label> can't name, like a radio group: pass it as aria-labelledby */
  labelId: string;
  disabled?: boolean;
};

export type FormFieldProps = Omit<ComponentPropsWithRef<"div">, "children"> & {
  /** Shown above the control and tied to it */
  label?: ReactNode;
  /** A quiet line under the control – the error takes its place while there is one */
  hint?: ReactNode;
  /** Marks the control invalid and shows this under it, in place of the hint; true marks it without a message */
  error?: ReactNode;
  /** A small mark after the label, and aria-required on the control */
  required?: boolean;
  /** "Optional" next to the label – for forms where most fields are required */
  optional?: boolean;
  /** Under the control at the end, e.g. "12/40" – read out with the hint */
  counter?: ReactNode;
  /** Dims the field and disables the control */
  disabled?: boolean;
  /** The control's id – it keeps its own id if it has one, otherwise one is made up */
  htmlFor?: string;
  /** One control element – it gets the ids and aria attributes – or a function that spreads them where they belong */
  children: ReactElement | ((control: FormFieldControlProps) => ReactNode);
};

export function FormField({
  label,
  hint,
  error,
  required = false,
  optional = false,
  counter,
  disabled = false,
  htmlFor,
  className,
  children,
  ...rest
}: FormFieldProps) {
  const autoId = useId();
  const child = typeof children === "function" ? null : isValidElement<Record<string, unknown>>(children) ? children : null;
  const childProps = (child?.props ?? {}) as Record<string, unknown>;

  const controlId = (typeof childProps.id === "string" && childProps.id) || htmlFor || `${autoId}-control`;
  const labelId = `${autoId}-label`;
  const messageId = `${autoId}-message`;
  const counterId = `${autoId}-count`;

  const invalid = Boolean(error);
  // Only text or elements count – error={true} marks the control invalid without leaving an empty line
  const message = shows(error) ? error : shows(hint) ? hint : null;
  const hasCounter = shows(counter);
  const describedBy =
    [typeof childProps["aria-describedby"] === "string" ? childProps["aria-describedby"] : null, message ? messageId : null, hasCounter ? counterId : null]
      .filter(Boolean)
      .join(" ") || undefined;

  const control: FormFieldControlProps = {
    id: controlId,
    "aria-describedby": describedBy,
    "aria-invalid": invalid || undefined,
    "aria-required": required || undefined,
    labelId,
    disabled: disabled || undefined,
  };

  let body: ReactNode = null;
  if (typeof children === "function") body = children(control);
  else if (child) {
    const tag = typeof child.type === "string" ? child.type : null;
    const native = tag !== null && NATIVE.includes(tag);
    const named = childProps["aria-label"] != null || childProps["aria-labelledby"] != null;
    body = cloneElement(child, {
      id: controlId,
      "aria-describedby": describedBy,
      "aria-invalid": invalid || childProps["aria-invalid"] || undefined,
      "aria-required": required || childProps["aria-required"] || undefined,
      // A native control also gets required, so the browser checks it on submit
      ...(native && required ? { required: true } : null),
      // A <div role="radiogroup"> and the like can't be named by a <label> – point at it instead
      ...(tag !== null && !native && !named && label != null ? { "aria-labelledby": labelId } : null),
      ...(disabled ? { disabled: true } : null),
    });
  }

  return (
    <div
      {...rest}
      className={["ui-fld", className].filter(Boolean).join(" ")}
      data-invalid={invalid || undefined}
      data-disabled={disabled || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many fields render */}
      <style href="ui-form-field" precedence="default">
        {css}
      </style>
      {label != null && (
        <div className="ui-fld__head">
          <label className="ui-fld__label" id={labelId} htmlFor={controlId}>
            {label}
            {required && (
              <span className="ui-fld__required" aria-hidden="true">
                *
              </span>
            )}
          </label>
          {optional && !required && <span className="ui-fld__optional">Optional</span>}
        </div>
      )}
      {body}
      {(message || hasCounter) && (
        <div className="ui-fld__foot">
          {/* The error swaps in where the hint was, so the form below doesn't move */}
          <p className="ui-fld__message" id={messageId} key={shows(error) ? "error" : "hint"} dir="auto" aria-live={shows(error) ? "polite" : undefined}>
            {message}
          </p>
          {hasCounter && (
            <span className="ui-fld__count" id={counterId}>
              {counter}
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/** Elements a <label for> names and that take required */
const NATIVE = ["input", "select", "textarea"];
/** Text or an element – not true, false, null or an empty string */
const shows = (v: ReactNode) => v != null && typeof v !== "boolean" && v !== "";

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-fld (see Theming in the docs) */
.ui-fld {
  --ui-fld-ink: var(--aui-ink, #171717);
  --ui-fld-muted: var(--aui-muted, #8f8f8f);
  --ui-fld-faint: var(--aui-placeholder, #b5b5b5);
  --ui-fld-danger: var(--aui-danger, #c4320a);
  --ui-fld-ease: cubic-bezier(0.22, 1, 0.36, 1);

  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  color: var(--ui-fld-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-fld[data-disabled] { opacity: 0.55; }

.ui-fld__head { display: flex; align-items: baseline; gap: 6px; min-width: 0; padding: 0 2px; }
.ui-fld__label { min-width: 0; font-size: 13px; font-weight: 500; color: var(--ui-fld-ink); overflow-wrap: anywhere; cursor: default; }
/* The required mark: quiet, right after the last word */
.ui-fld__required { margin-inline-start: 2px; color: var(--ui-fld-muted); font-weight: 400; white-space: nowrap; }
.ui-fld__optional { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-fld-muted); }

/* Under the control: the hint, or the error in its place, and the count */
.ui-fld__foot { display: flex; align-items: flex-start; gap: 12px; min-width: 0; padding: 0 2px; }
.ui-fld__message {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 12.5px;
  line-height: 17px;
  color: var(--ui-fld-muted);
  overflow-wrap: anywhere;
  animation: ui-fld-message 260ms var(--ui-fld-ease);
}
.ui-fld[data-invalid] .ui-fld__message { color: var(--ui-fld-danger); }
.ui-fld__count { flex: none; margin-inline-start: auto; font-size: 12px; line-height: 17px; font-variant-numeric: tabular-nums; color: var(--ui-fld-faint); white-space: nowrap; }

@keyframes ui-fld-message {
  from { opacity: 0; transform: translateY(-3px); filter: blur(2px); }
}
@media (prefers-reduced-motion: reduce) {
  .ui-fld__message { animation-duration: 1ms; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-fld {
  --ui-fld-ink: var(--aui-ink, #ededed);
  --ui-fld-muted: var(--aui-muted, #8b8b92);
  --ui-fld-faint: var(--aui-placeholder, #5c5c63);
  --ui-fld-danger: var(--aui-danger, #ff8a7a);
}
`;
```

### Button
- Tier: Free
- File path it installs to: components/ui/button.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import {
  isValidElement,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentPropsWithRef,
  type SyntheticEvent,
  type ReactNode,
} from "react";

/*
 * Button – a single self-contained file.
 * The styles are injected below, so no extra files are needed.
 */

export type ButtonProps = ComponentPropsWithRef<"button"> & {
  /** primary: dark and filled · secondary: white with an outline · ghost: text only · destructive: red, for deleting */
  variant?: "primary" | "secondary" | "ghost" | "destructive";
  size?: "sm" | "md" | "lg";
  /** Shows a shimmer over the label and blocks clicks */
  loading?: boolean;
  /** Icon before the label, e.g. an inline SVG */
  icon?: ReactNode;
  /** Icon after the label */
  iconRight?: ReactNode;
};

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  icon,
  iconRight,
  children,
  className,
  disabled,
  onClick,
  onPointerEnter,
  type = "button",
  ref,
  ...rest
}: ButtonProps) {
  // The shimmer copies the label, so it only works on plain text
  const text = typeof children === "string" ? children : undefined;
  // An empty string or false is no label – the icon stays centered
  const hasLabel = children != null && children !== false && children !== "";
  const iconOnly = !hasLabel && Boolean(icon || iconRight);
  // Unknown values fall back to the defaults instead of an unstyled button
  const tone = VARIANTS.includes(variant) ? variant : "primary";
  const scale = SIZES.includes(size) ? size : "md";

  // Morph: when label or icon change, the width glides to its new size and the new content blurs in.
  // Nothing animates on the first render.
  const inner = useRef<HTMLButtonElement | null>(null);
  const lastWidth = useRef(0);
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  const labelKey = text ?? "label";
  const iconKey = loading && icon ? "spinner" : contentKey(icon);
  const iconRightKey = contentKey(iconRight);

  const content = `${labelKey}|${iconKey}|${iconRightKey}`;
  const lastContent = useRef(content);

  // Runs after every render, so the remembered width is always current
  useLayoutEffect(() => {
    const el = inner.current;
    if (!el) return;
    const width = el.getBoundingClientRect().width;
    const from = lastWidth.current;
    const changed = lastContent.current !== content;
    lastWidth.current = width;
    lastContent.current = content;
    if (!changed || !from || Math.abs(from - width) < 0.5) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    el.animate([{ width: `${from}px` }, { width: `${width}px` }], {
      duration: 480,
      easing: "cubic-bezier(0.25, 1, 0.5, 1)",
    });
  });

  return (
    <>
      {/* React 19 hoists this into <head> once, no matter how many buttons render */}
      <style href="ui-button" precedence="default">
        {css}
      </style>
      <button
        type={type}
        className={["ui-button", className].filter(Boolean).join(" ")}
        data-variant={tone}
        data-size={scale}
        data-loading={loading || undefined}
        data-icon-only={iconOnly || undefined}
        data-ready={ready || undefined}
        ref={(el) => {
          inner.current = el;
          if (typeof ref === "function") ref(el);
          else if (ref) ref.current = el;
        }}
        disabled={disabled}
        aria-busy={loading || undefined}
        aria-disabled={loading || undefined}
        onClick={(event) => {
          if (loading) {
            event.preventDefault();
            return;
          }
          onClick?.(event);
        }}
        onPointerEnter={(event) => {
          // A label cut short shows its full text on hover
          const label = event.currentTarget.querySelector<HTMLElement>(".ui-button__label");
          if (label && text && !rest.title) label.title = label.scrollWidth > label.clientWidth + 1 ? text : "";
          onPointerEnter?.(event);
        }}
        {...rest}
      >
        {/* New keys remount the parts that changed, which replays their enter animation */}
        {icon && (
          <span className="ui-button__icon" aria-hidden="true" key={`icon-${iconKey}`} onErrorCapture={hideBroken}>
            {loading ? <Spinner /> : icon}
          </span>
        )}
        {hasLabel && (
          <span className="ui-button__label" data-text={text} dir="auto" key={`label-${labelKey}`}>
            {children}
          </span>
        )}
        {iconRight && (
          <span className="ui-button__icon" aria-hidden="true" key={`icon-right-${iconRightKey}`} onErrorCapture={hideBroken}>
            {iconRight}
          </span>
        )}
      </button>
    </>
  );
}

const VARIANTS = ["primary", "secondary", "ghost", "destructive"];
const SIZES = ["sm", "md", "lg"];

/** An icon image that fails to load leaves an empty slot instead of a broken-image glyph */
const hideBroken = (event: SyntheticEvent<HTMLElement>) => {
  if (event.target instanceof HTMLImageElement) event.target.style.visibility = "hidden";
};

/** Shown in place of the left icon while loading */
const Spinner = () => (
  <svg
    className="ui-button__spinner"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={2}
    strokeLinecap="round"
  >
    <circle cx="12" cy="12" r="8.5" opacity={0.2} />
    <path d="M12 3.5a8.5 8.5 0 0 1 8.5 8.5" />
  </svg>
);

/** A stable id per icon component, so swapping e.g. <CopyIcon /> for <CheckIcon /> counts as a change */
const ids = new WeakMap<object, number>();
let nextId = 1;
function contentKey(node: ReactNode) {
  if (!isValidElement(node) || typeof node.type === "string") return 0;
  const type = node.type as object;
  if (!ids.has(type)) ids.set(type, nextId++);
  return ids.get(type)!;
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-button (see Theming in the docs) */
.ui-button {
  --ui-btn-ink: var(--aui-ink, #171717);
  --ui-btn-on-ink: #fafafa;
  --ui-btn-dark-top: #323137;
  --ui-btn-dark-bottom: #201e25;
  --ui-btn-dark-hover-top: #3c3b42;
  --ui-btn-dark-hover-bottom: #29272f;
  --ui-btn-edge-top: #4b4951;
  --ui-btn-edge-mid: #31303a;
  --ui-btn-edge-bottom: #18171b;
  --ui-btn-ring: #0d0d0d;
  --ui-btn-dark-shadow: rgba(0, 0, 0, 0.1);
  --ui-btn-surface: var(--aui-surface, #ffffff);
  --ui-btn-surface-hover: #fafafa;
  --ui-btn-surface-shadow: rgba(0, 0, 0, 0.06);
  --ui-btn-line: var(--aui-border, #e5e5e5);
  --ui-btn-muted: var(--aui-muted, #737373);
  --ui-btn-hover: #404040;
  --ui-btn-fill: #f0f0f0;
  --ui-btn-shine: rgba(255, 255, 255, 0.82);
  --ui-btn-shine-on-ink: rgba(255, 255, 255, 0.95);
  --ui-btn-danger: var(--aui-danger, #c4320a);
  --ui-btn-danger-bg: #ffe9e6;
  --ui-btn-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-btn-ease: cubic-bezier(0.22, 1, 0.36, 1);
  --ui-btn-load: 650ms;

  --h: 40px;
  --px: 16px;
  --gap: 8px;
  --fs: 14px;
  --icon: 18px;
  --radius: var(--aui-radius, 12px);

  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--gap);
  height: var(--h);
  padding: 0 var(--px);
  margin: 0;
  border: 1px solid transparent;
  border-radius: var(--radius);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: var(--fs);
  font-weight: 500;
  line-height: 1;
  letter-spacing: -0.01em;
  max-width: 100%;
  min-width: 0;
  white-space: nowrap;
  text-decoration: none;
  cursor: pointer;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
  -webkit-font-smoothing: antialiased;
  transition:
    background-color 160ms ease,
    border-color 160ms ease,
    color 160ms ease,
    box-shadow 160ms ease,
    transform 160ms var(--ui-btn-ease),
    opacity 160ms ease;
}

.ui-button[data-size="sm"] {
  --h: 32px;
  --px: 12px;
  --gap: 6px;
  --fs: 13px;
  --icon: 16px;
  --radius: calc(var(--aui-radius, 12px) - 2px);
}
.ui-button[data-size="lg"] {
  --h: 48px;
  --px: 20px;
  --gap: 10px;
  --fs: 15px;
  --icon: 20px;
  --radius: calc(var(--aui-radius, 12px) + 2px);
}
.ui-button[data-icon-only] {
  width: var(--h);
  padding: 0;
}

/* primary: like the send button */
/* primary: a dark gradient with a light edge running down the border and a 1px ring */
.ui-button[data-variant="primary"] {
  background:
    linear-gradient(var(--ui-btn-dark-top), var(--ui-btn-dark-bottom)) padding-box,
    linear-gradient(var(--ui-btn-edge-top), var(--ui-btn-edge-mid), var(--ui-btn-edge-bottom)) border-box;
  color: var(--ui-btn-on-ink);
  box-shadow:
    0 0 0 1px var(--ui-btn-ring),
    0 2px 4px var(--ui-btn-dark-shadow);
}
.ui-button[data-variant="primary"]:hover:not(:disabled) {
  background:
    linear-gradient(var(--ui-btn-dark-hover-top), var(--ui-btn-dark-hover-bottom)) padding-box,
    linear-gradient(var(--ui-btn-edge-top), var(--ui-btn-edge-mid), var(--ui-btn-edge-bottom)) border-box;
}

/* secondary: white with the card outline */
.ui-button[data-variant="secondary"] {
  background: var(--ui-btn-surface);
  border-color: var(--ui-btn-line);
  color: var(--ui-btn-ink);
  box-shadow: 0 1px 2px var(--ui-btn-surface-shadow);
}
.ui-button[data-variant="secondary"]:hover:not(:disabled) {
  background: var(--ui-btn-surface-hover);
}

/* ghost: a muted label, the gray layer appears on hover */
.ui-button[data-variant="ghost"] {
  background: transparent;
  color: var(--ui-btn-muted);
}
.ui-button[data-variant="ghost"]:hover:not(:disabled) {
  background: var(--ui-btn-fill);
  color: var(--ui-btn-hover);
}

/* destructive: red label on a light red fill */
.ui-button[data-variant="destructive"] {
  background: var(--ui-btn-danger-bg);
  color: var(--ui-btn-danger);
}
.ui-button[data-variant="destructive"]:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ui-btn-danger-bg) 88%, var(--ui-btn-danger));
}
.ui-button[data-variant="destructive"] .ui-button__label::after {
  --ui-btn-shine: rgba(255, 255, 255, 0.82);
}

.ui-button:active:not(:disabled):not([data-loading]) {
  transform: scale(0.97);
}
.ui-button:focus-visible {
  outline: 2px solid var(--ui-btn-focus);
  outline-offset: 2px;
}
.ui-button:disabled {
  opacity: 0.4;
  cursor: default;
}
.ui-button[data-loading] {
  cursor: default;
}

.ui-button__icon {
  display: grid;
  place-items: center;
  flex: none;
  width: var(--icon);
  height: var(--icon);
}
.ui-button__icon {
  overflow: hidden;
}
.ui-button__icon > svg,
.ui-button__icon > img {
  display: block;
  width: 100%;
  height: 100%;
}
.ui-button__icon > img {
  object-fit: contain;
}

/* Morph: the button clips while its width glides; changed parts blur in */
.ui-button {
  overflow: clip;
}
.ui-button[data-ready] .ui-button__label {
  animation: ui-button-label-in 480ms cubic-bezier(0.25, 1, 0.5, 1) both;
}
.ui-button[data-ready] .ui-button__icon {
  animation: ui-button-icon-in 520ms cubic-bezier(0.25, 1, 0.5, 1) both;
}

/* Loading: a band sweeps across a copy of the label, like "Request approval" in the Chat Composer */
/* A label too long for its parent ends in "…" – the full text shows on hover */
.ui-button__label {
  position: relative;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  /* Room for descenders now that the label clips */
  line-height: normal;
}
.ui-button__label::after {
  content: attr(data-text);
  content: attr(data-text) / "";
  position: absolute;
  inset: 0;
  white-space: nowrap;
  color: transparent;
  background: linear-gradient(90deg, transparent 38%, var(--ui-btn-shine) 50%, transparent 62%) 100% 0 / 300% 100%
    no-repeat;
  -webkit-background-clip: text;
  background-clip: text;
  opacity: 0;
  pointer-events: none;
}
.ui-button[data-variant="primary"] .ui-button__label::after {
  --ui-btn-shine: var(--ui-btn-shine-on-ink);
}
.ui-button[data-loading] .ui-button__label {
  color: color-mix(in srgb, currentColor 55%, transparent);
}
.ui-button[data-loading] .ui-button__label::after {
  opacity: 1;
  animation: ui-button-sweep calc(var(--ui-btn-load) * 1.6) linear infinite;
}
.ui-button__spinner {
  animation: ui-button-spin 900ms linear infinite;
}

@keyframes ui-button-label-in {
  from {
    opacity: 0;
    filter: blur(3px);
    transform: translateY(25%);
  }
}
@keyframes ui-button-icon-in {
  from {
    opacity: 0;
    filter: blur(2px);
    transform: scale(0.7);
  }
}

@keyframes ui-button-spin {
  to {
    transform: rotate(1turn);
  }
}

@keyframes ui-button-sweep {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: 0% 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .ui-button[data-ready] .ui-button__label,
  .ui-button[data-ready] .ui-button__icon {
    animation: none;
  }
  .ui-button {
    transition-duration: 1ms;
  }
  .ui-button[data-loading] .ui-button__label::after {
    animation: none;
    opacity: 0;
  }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-button {
  /* primary inverts: a light gradient with dark text */
  --ui-btn-on-ink: #121213;
  --ui-btn-dark-top: #f4f4f5;
  --ui-btn-dark-bottom: #e4e4e7;
  --ui-btn-dark-hover-top: #ffffff;
  --ui-btn-dark-hover-bottom: #ececef;
  --ui-btn-edge-top: #ffffff;
  --ui-btn-edge-mid: #ececef;
  --ui-btn-edge-bottom: #d4d4d8;
  --ui-btn-ring: rgba(0, 0, 0, 0.6);
  --ui-btn-dark-shadow: rgba(0, 0, 0, 0.4);
  --ui-btn-shine-on-ink: rgba(255, 255, 255, 0.9);

  --ui-btn-ink: var(--aui-ink, #ededed);
  --ui-btn-surface: var(--aui-surface, #232326);
  --ui-btn-surface-hover: #2a2a2d;
  --ui-btn-surface-shadow: rgba(0, 0, 0, 0.4);
  --ui-btn-line: var(--aui-border, rgba(255, 255, 255, 0.1));
  --ui-btn-muted: var(--aui-muted, #8f8f8f);
  --ui-btn-hover: #ededed;
  --ui-btn-fill: rgba(255, 255, 255, 0.06);
  --ui-btn-shine: rgba(237, 237, 237, 0.95);
  --ui-btn-danger: var(--aui-danger, #ff8a7a);
  --ui-btn-danger-bg: color-mix(in srgb, var(--aui-red, #ff6b5f) 16%, transparent);
  --ui-btn-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Notification Stack
- Tier: Free
- File path it installs to: components/ui/notification-stack.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useLayoutEffect, useRef, useState } from "react";

/*
 * Notification Stack – notices stacked behind each other, in a single self-contained file.
 * Only the front card can be read; the others peek out below it. Dismissing the front card slides it away and
 * the next one moves up – one notice at a time.
 * The styles are injected below, so no extra files are needed.
 */

export type NoticePattern = "orbit" | "grid" | "rays";

export type Notice = {
  id: string;
  /** Small label in the pill, e.g. "Notice" */
  badge?: string;
  title: string;
  text: string;
  action?: { label: string; href?: string; onClick?: () => void; external?: boolean };
  /** Line art in the top-right corner */
  pattern?: NoticePattern;
};

export type NotificationStackProps = {
  notices: Notice[];
  /** Called after a notice was dismissed */
  onDismiss?: (notice: Notice) => void;
  className?: string;
};

const PEEK = 12; // how far each card behind peeks out below the one in front, in px

export function NotificationStack({ notices, onDismiss, className }: NotificationStackProps) {
  const [items, setItems] = useState(notices);
  const [leaving, setLeaving] = useState<Set<string>>(new Set());
  // New notices from the parent join the stack; dismissed ones stay gone
  const removed = useRef(new Set<string>());
  const [given, setGiven] = useState(notices);
  if (notices !== given) {
    setGiven(notices);
    setItems(notices.filter((n) => !removed.current.has(n.id)));
  }
  const [heights, setHeights] = useState<Record<string, number>>({});
  const refs = useRef(new Map<string, HTMLElement>());

  const visible = items.filter((n) => !leaving.has(n.id));
  const behind = Math.min(visible.length - 1, 2);

  // The front card's height sets the height of the stack
  useLayoutEffect(() => {
    const measure = () => {
      const next: Record<string, number> = {};
      // The full height, also for a card behind that is cut to the front card's height
      refs.current.forEach((el, id) => (next[id] = el.scrollHeight + el.offsetHeight - el.clientHeight));
      setHeights(next);
    };
    measure();
    const ro = new ResizeObserver(measure);
    refs.current.forEach((el) => ro.observe(el));
    return () => ro.disconnect();
  }, [items]);

  const dismiss = (notice: Notice) => {
    setLeaving((s) => new Set(s).add(notice.id));
    onDismiss?.(notice);
    window.setTimeout(() => {
      removed.current.add(notice.id);
      setItems((list) => list.filter((n) => n.id !== notice.id));
      setLeaving((s) => {
        const next = new Set(s);
        next.delete(notice.id);
        return next;
      });
    }, 320);
  };

  const front = visible[0] ? heights[visible[0].id] ?? 0 : 0;

  return (
    <>
      <style href="ui-notification-stack" precedence="default">
        {css}
      </style>
      <section
        className={["ui-ns", className].filter(Boolean).join(" ")}
        aria-label="Notifications"
        style={{ height: visible.length ? front + behind * PEEK : 0 }}
      >
        {items.map((notice) => {
          const i = visible.findIndex((n) => n.id === notice.id);
          const gone = i === -1;
          const depth = Math.max(0, i);
          // Only the cards that can show are rendered – a long list stays light
          if (!gone && depth > 3) return null;
          const isBehind = !gone && depth > 0;
          // Cards behind are lined up on the front card's bottom edge, a little lower and smaller each
          // A card behind that is taller than the front one is cut to its height, so it never peeks out above
          const y = gone || depth === 0 ? 0 : front - Math.min(heights[notice.id] ?? front, front) + Math.min(depth, 2) * PEEK;
          const scale = gone ? 1 : 1 - Math.min(depth, 2) * 0.05;
          return (
            <article
              key={notice.id}
              ref={(el) => {
                if (el) refs.current.set(notice.id, el);
                else refs.current.delete(notice.id);
              }}
              className="ui-ns__card"
              data-depth={gone ? undefined : depth}
              data-leaving={gone || undefined}
              aria-labelledby={`${notice.id}-title`}
              aria-hidden={isBehind || undefined}
              inert={isBehind || gone}
              style={{
                zIndex: gone ? 10 : 10 - depth,
                transform: gone ? undefined : `translateY(${y}px) scale(${scale})`,
                opacity: depth > 2 ? 0 : undefined,
                maxHeight: isBehind && front ? front : undefined,
              }}
            >
              <Pattern kind={notice.pattern ?? "orbit"} />
              <div className="ui-ns__body">
                <div className="ui-ns__top">
                  {notice.badge ? (
                    <span className="ui-ns__badge" dir="auto" title={notice.badge}>
                      {notice.badge}
                    </span>
                  ) : (
                    <span />
                  )}
                  <button
                    type="button"
                    className="ui-ns__close"
                    aria-label={`Dismiss ${notice.title}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      dismiss(notice);
                    }}
                  >
                    <CloseIcon />
                  </button>
                </div>
                <h3 id={`${notice.id}-title`} className="ui-ns__title" dir="auto">
                  {notice.title}
                </h3>
                <p className="ui-ns__text" dir="auto">
                  {notice.text}
                </p>
                {notice.action &&
                  (notice.action.href ? (
                    <a
                      className="ui-ns__btn"
                      dir="auto"
                      href={notice.action.href}
                      onClick={notice.action.onClick}
                      {...(notice.action.external ? { target: "_blank", rel: "noreferrer" } : {})}
                    >
                      {notice.action.label}
                      {notice.action.external && <ArrowIcon />}
                    </a>
                  ) : (
                    <button type="button" className="ui-ns__btn" dir="auto" onClick={notice.action.onClick}>
                      {notice.action.label}
                    </button>
                  ))}
              </div>
            </article>
          );
        })}
      </section>
    </>
  );
}

/** Quiet line art for the top-right corner – fades out towards the text */
function Pattern({ kind }: { kind: NoticePattern }) {
  return (
    <svg className="ui-ns__pattern" viewBox="0 0 220 160" fill="none" aria-hidden="true">
      {kind === "orbit" && (
        <>
          <circle cx="190" cy="10" r="46" />
          <circle cx="190" cy="10" r="86" />
          <circle cx="190" cy="10" r="128" />
          <path d="M60 160 220 0M0 58h220M150 0v160" />
          <circle cx="150" cy="58" r="3.5" className="ui-ns__dot" />
        </>
      )}
      {kind === "grid" && (
        <>
          {[30, 60, 90, 120, 150, 180, 210].map((x) => (
            <path key={`x${x}`} d={`M${x} 0v160`} />
          ))}
          {[20, 50, 80, 110, 140].map((y) => (
            <path key={`y${y}`} d={`M0 ${y}h220`} />
          ))}
          <rect x="150" y="50" width="30" height="30" className="ui-ns__fill" />
          <circle cx="180" cy="50" r="3.5" className="ui-ns__dot" />
        </>
      )}
      {kind === "rays" && (
        <>
          {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
            <path key={i} d={`M210 6 L${210 - Math.cos((i * Math.PI) / 16) * 230} ${6 + Math.sin((i * Math.PI) / 16) * 230}`} />
          ))}
          <path d="M120 6a90 90 0 0 0 90 90" />
          <circle cx="146" cy="70" r="3.5" className="ui-ns__dot" />
        </>
      )}
    </svg>
  );
}

const CloseIcon = () => (
  <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden="true">
    <path d="m4 4 8 8M12 4l-8 8" />
  </svg>
);

const ArrowIcon = () => (
  <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 11 11 5M6 5h5v5" />
  </svg>
);

/* ---------- Styles ---------- */

const css = /* css */ `
.ui-ns {
  --ui-ns-card: var(--aui-surface, #ffffff);
  --ui-ns-line: var(--aui-border, #e5e5e5);
  --ui-ns-ink: var(--aui-ink, #171717);
  --ui-ns-muted: var(--aui-muted, #737373);
  --ui-ns-art: #e3e3e3;
  --ui-ns-accent: var(--aui-blue, #4fb0fe);
  --ui-ns-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-ns-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  position: relative;
  box-sizing: border-box;
  width: 100%;
  max-width: 380px;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  color: var(--ui-ns-ink);
  -webkit-font-smoothing: antialiased;
  transition: height 460ms var(--ui-ns-ease);
}
.ui-ns *, .ui-ns *::before, .ui-ns *::after { box-sizing: border-box; }

.ui-ns__card {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  overflow: hidden;
  background: var(--ui-ns-card);
  border: 1px solid var(--ui-ns-line);
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  box-shadow:
    0 1px 2px rgba(0, 0, 0, 0.03),
    0 8px 24px rgba(0, 0, 0, 0.035);
  transform-origin: 50% 100%;
  transition:
    transform 460ms var(--ui-ns-ease),
    opacity 300ms ease,
    box-shadow 300ms ease;
}
/* Cards behind show only their edge */
.ui-ns__card > * { transition: opacity 260ms ease; }
.ui-ns__card:not([data-depth="0"]) > * { opacity: 0; }
.ui-ns__card[data-leaving] {
  opacity: 0;
  transform: translateX(40px) scale(0.98) !important;
  transition: transform 320ms var(--ui-ns-ease), opacity 240ms ease;
}

.ui-ns__pattern {
  position: absolute;
  top: 0;
  right: 0;
  width: 220px;
  height: 160px;
  stroke: var(--ui-ns-art);
  stroke-width: 1;
  pointer-events: none;
  /* Only the top-right corner, fading out towards the text */
  -webkit-mask-image: radial-gradient(120% 110% at 100% 0%, #000 20%, transparent 70%);
  mask-image: radial-gradient(120% 110% at 100% 0%, #000 20%, transparent 70%);
}
.ui-ns__dot { fill: #d4d4d4; stroke: none; }
.ui-ns__fill { fill: #f5f5f5; }

.ui-ns__body {
  position: relative;
  padding: 18px 20px 20px;
}
.ui-ns__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 26px;
  margin-bottom: 14px;
}
.ui-ns__badge {
  padding: 2px 9px;
  border-radius: 999px;
  background: #fff;
  box-shadow: inset 0 0 0 1px var(--ui-ns-line);
  font-size: 11px;
  font-weight: 500;
  line-height: 18px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--aui-muted, #525252);
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ui-ns__close {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  margin: -2px -6px 0 0;
  padding: 0;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: transparent;
  color: var(--ui-ns-muted);
  cursor: pointer;
  transition: background-color 140ms ease, color 140ms ease;
}
.ui-ns__close:hover { background: var(--aui-subtle, rgba(0, 0, 0, 0.05)); color: var(--ui-ns-ink); }
.ui-ns__title {
  margin: 0;
  font-size: 16px;
  font-weight: 500;
  line-height: 22px;
  letter-spacing: -0.01em;
  text-align: start;
  overflow-wrap: anywhere;
}
.ui-ns__text {
  margin: 6px 0 0;
  max-width: 34ch;
  font-size: 14px;
  line-height: 21px;
  color: var(--ui-ns-muted);
  text-align: start;
  overflow-wrap: anywhere;
  white-space: pre-line;
}
.ui-ns__btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  /* Grows with a long label instead of leaving the card */
  min-height: 32px;
  max-width: 100%;
  margin-top: 16px;
  padding: 6px 12px;
  border: 0;
  border-radius: calc(var(--aui-radius, 10px) - 1px);
  background: var(--aui-surface, #fff);
  box-shadow: 0 0 0 1px var(--ui-ns-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  color: var(--ui-ns-ink);
  text-align: start;
  overflow-wrap: anywhere;
  text-decoration: none;
  cursor: pointer;
  transition: background-color 160ms ease, transform 160ms ease;
}
.ui-ns__btn:hover { background: #f7f7f7; }
.ui-ns__btn:active { transform: scale(0.98); }
.ui-ns__btn svg { flex: none; color: var(--ui-ns-muted); }
.ui-ns button:focus-visible,
.ui-ns a:focus-visible { outline: 2px solid var(--ui-ns-focus); outline-offset: 2px; }

@media (prefers-reduced-motion: reduce) {
  .ui-ns, .ui-ns__card, .ui-ns__card > * { transition: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-ns {
  --ui-ns-card: var(--aui-surface, #232326);
  --ui-ns-line: var(--aui-border, rgba(255, 255, 255, 0.1));
  --ui-ns-ink: var(--aui-ink, #ededed);
  --ui-ns-muted: var(--aui-muted, #8f8f8f);
  --ui-ns-art: rgba(255, 255, 255, 0.08);
  --ui-ns-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
:where(.dark, [data-theme="dark"]) .ui-ns__card {
  box-shadow:
    var(--aui-shadow-card, 0 1px 2px rgba(0, 0, 0, 0.4),
    0 8px 24px rgba(0, 0, 0, 0.35));
}
:where(.dark, [data-theme="dark"]) .ui-ns__dot { fill: rgba(255, 255, 255, 0.22); }
:where(.dark, [data-theme="dark"]) .ui-ns__fill { fill: rgba(255, 255, 255, 0.04); }
:where(.dark, [data-theme="dark"]) .ui-ns__badge { background: #2a2a2d; color: var(--aui-muted, #c4c4c4); }
:where(.dark, [data-theme="dark"]) .ui-ns__close:hover { background: var(--aui-subtle, rgba(255, 255, 255, 0.06)); }
:where(.dark, [data-theme="dark"]) .ui-ns__btn {
  background: var(--aui-surface, #2a2a2d);
  box-shadow: 0 0 0 1px var(--ui-ns-line), 0 1px 2px rgba(0, 0, 0, 0.4);
}
:where(.dark, [data-theme="dark"]) .ui-ns__btn:hover { background: #313135; }
`;
```

### Toaster
- Tier: Pro
- File path it installs to: components/ui/toaster.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import {
  isValidElement,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type FocusEvent as ReactFocusEvent,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";

/*
 * Toaster – calm toasts with an imperative API, in a single self-contained file.
 * Put <Toaster /> once near the root, then call toast("Saved"), toast.success(…), toast.error(…),
 * toast.promise(promise, { loading, success, error }) or toast.dismiss(id) from anywhere – no context needed.
 * Toasts stack in a corner: the newest in front, two more peeking behind it. Hovering or focusing the stack
 * fans it out into a list; every toast is measured, so heights and positions glide instead of jumping.
 * A promise toast morphs its spinner into a check or a cross while the text crossfades and the card resizes.
 * The timer pauses on hover, focus and while the tab is hidden; swipe a toast away or press Esc.
 * The styles are injected below, so no extra files are needed.
 */

export type ToastId = string | number;
export type ToastType = "default" | "success" | "error" | "info" | "loading";
export type ToastPosition = "top-left" | "top-center" | "top-right" | "bottom-left" | "bottom-center" | "bottom-right";

export type ToastAction = {
  label: string;
  /** Runs on click; the toast closes afterwards unless you call event.preventDefault() */
  onClick: (event: ReactMouseEvent<HTMLButtonElement>) => void;
};

export type ToastOptions = {
  /** Pass the id of an existing toast to update it in place */
  id?: ToastId;
  description?: ReactNode;
  action?: ToastAction;
  /** In ms – Infinity keeps the toast until it's dismissed. Defaults to the Toaster's duration */
  duration?: number;
  /** Replaces the status icon */
  icon?: ReactNode;
  /** Sends the toast to the <Toaster id="…"> with this id instead of the default one */
  toaster?: string;
  /** Called when the toast closes – by its timer, a swipe, Esc, the close button or toast.dismiss() */
  onDismiss?: (id: ToastId) => void;
};

/** A title, or a title with a description */
export type ToastContent = ReactNode | { title: ReactNode; description?: ReactNode };

export type ToastPromiseMessages<T> = {
  loading: ToastContent;
  success: ToastContent | ((value: T) => ToastContent);
  error: ToastContent | ((error: unknown) => ToastContent);
};

export type ToasterProps = {
  /** Corner (or edge center) the stack sits in */
  position?: ToastPosition;
  /** Positions the stack inside the nearest positioned ancestor instead of the viewport – for previews and panels */
  inline?: boolean;
  /** Only shows toasts sent with { toaster: id } – for a second, separate stack */
  id?: string;
  /** Default time on screen in ms */
  duration?: number;
  /** How many toasts are visible at once; older ones wait behind */
  visibleToasts?: number;
  /** Always show the stack fanned out */
  expand?: boolean;
  /** Distance from the edges in px */
  offset?: number;
  /** Space between toasts when fanned out, in px */
  gap?: number;
  /** Key that moves focus to the newest toast (KeyboardEvent.key or .code) – null turns it off */
  hotkey?: string | null;
  /** A 1px line along the bottom of a toast that runs down with its timer */
  hairline?: boolean;
  /** Show a close button on hover and focus (always on touch screens) */
  closeButton?: boolean;
  /** Name of the region for screen readers */
  label?: string;
  className?: string;
};

type ToastData = {
  id: ToastId;
  type: ToastType;
  title: ReactNode;
  description?: ReactNode;
  action?: ToastAction;
  duration?: number;
  icon?: ReactNode;
  toaster?: string;
  onDismiss?: (id: ToastId) => void;
  /** Goes up with every update – restarts the timer and crossfades the text */
  version: number;
  removing?: boolean;
};

/* ---------- The store: a module-level list, so toast() works from anywhere ---------- */

let toasts: ToastData[] = [];
const listeners = new Set<() => void>();
const EMPTY: ToastData[] = [];
let counter = 0;

const commit = (next: ToastData[]) => {
  toasts = next;
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};
const getSnapshot = () => toasts;
const getServerSnapshot = () => EMPTY;

/** Adds a toast, or updates it when the id is already on screen */
function show(type: ToastType, title: ReactNode, options: ToastOptions = {}, onlyIfAlive = false): ToastId {
  // { title, description } passed as the title is read as both, instead of crashing the render
  if (isContentObject(title)) {
    options = { description: title.description, ...options };
    title = title.title;
  }
  const { id: given, ...rest } = options;
  // 1 and "1" are the same toast – they share a key
  const existing = given !== undefined ? toasts.find((t) => same(t.id, given) && !t.removing) : undefined;
  if (existing) {
    commit(toasts.map((t) => (t === existing ? { ...t, ...rest, type, title, version: t.version + 1 } : t)));
    return existing.id;
  }
  const id = given ?? `toast-${++counter}`;
  // A promise that settles after its toast was dismissed doesn't bring it back
  if (onlyIfAlive) return id;
  commit([...toasts.filter((t) => !same(t.id, id)), { ...rest, id, type, title, version: 0 }]);
  return id;
}

const EXIT_MS = 420;
const same = (a: ToastId, b: ToastId) => String(a) === String(b);

/** Closes one toast, or all of them without an id */
function dismiss(id?: ToastId) {
  const targets = toasts.filter((t) => !t.removing && (id === undefined || same(t.id, id)));
  if (!targets.length) return;
  commit(toasts.map((t) => (targets.includes(t) ? { ...t, removing: true } : t)));
  targets.forEach((t) => t.onDismiss?.(t.id));
  // Kept a moment for the exit animation, then dropped
  window.setTimeout(() => commit(toasts.filter((t) => !(t.removing && targets.some((x) => x.id === t.id)))), EXIT_MS);
}

const isContentObject = (c: unknown): c is { title: ReactNode; description?: ReactNode } =>
  typeof c === "object" && c !== null && !isValidElement(c) && !Array.isArray(c) && "title" in c;
const split = (c: ToastContent) => (isContentObject(c) ? c : { title: c, description: undefined });

function promise<T>(
  input: Promise<T> | (() => Promise<T>),
  messages: ToastPromiseMessages<T>,
  options: Omit<ToastOptions, "id"> & { id?: ToastId } = {},
): Promise<T> {
  const run = typeof input === "function" ? input() : input;
  const first = split(messages.loading);
  const id = show("loading", first.title, { ...options, description: first.description });
  const settle = (type: "success" | "error", content: ToastContent) => {
    const c = split(content);
    // `description` is always passed, so a loading description doesn't linger
    show(type, c.title, { ...options, id, description: c.description }, true);
  };
  run.then(
    (value) => settle("success", typeof messages.success === "function" ? messages.success(value) : messages.success),
    (error: unknown) => settle("error", typeof messages.error === "function" ? messages.error(error) : messages.error),
  );
  return run;
}

/** toast("Saved"), toast.success(…), toast.error(…), toast.info(…), toast.loading(…), toast.promise(…), toast.dismiss(id?) */
export const toast = Object.assign((title: ReactNode, options?: ToastOptions) => show("default", title, options), {
  success: (title: ReactNode, options?: ToastOptions) => show("success", title, options),
  error: (title: ReactNode, options?: ToastOptions) => show("error", title, options),
  info: (title: ReactNode, options?: ToastOptions) => show("info", title, options),
  /** Stays until you update it (same id) or dismiss it */
  loading: (title: ReactNode, options?: ToastOptions) => show("loading", title, options),
  promise,
  dismiss,
});

/* ---------- Icons ---------- */

/** One drawing for every state: the ring spins as an arc while loading, then closes while a check or cross draws in */
function StatusIcon() {
  return (
    <svg viewBox="0 0 24 24" className="ui-ts__status" aria-hidden="true">
      <g className="ui-ts__spin">
        <circle className="ui-ts__ring" cx="12" cy="12" r="9.25" pathLength={1} />
      </g>
      <path className="ui-ts__mark ui-ts__check" d="M8.3 12.4l2.5 2.5 4.9-5.3" pathLength={1} />
      <path className="ui-ts__mark ui-ts__x1" d="M9.5 9.5l5 5" pathLength={1} />
      <path className="ui-ts__mark ui-ts__x2" d="M14.5 9.5l-5 5" pathLength={1} />
      <path className="ui-ts__info" d="M12 11.2v4.6M12 8.2h.01" />
    </svg>
  );
}

const CloseGlyph = () => (
  <svg viewBox="0 0 24 24" className="ui-ts__glyph" aria-hidden="true">
    <path d="M7.5 7.5l9 9M16.5 7.5l-9 9" />
  </svg>
);

/* ---------- One toast ---------- */

type Layout = { y: number; scale: number; height: number; z: number; behind: boolean; hidden: boolean };

const keyOf = (t: ToastData) => String(t.id);
/** A usable duration in ms – Infinity keeps the toast; NaN and negative values don't count */
const msOf = (n?: number) => (typeof n === "number" && (n === Infinity || (Number.isFinite(n) && n >= 0)) ? n : undefined);
const hasText = (n: ReactNode) => n != null && n !== "" && n !== false;

function ToastItem({
  t,
  layout,
  edge,
  paused,
  defaultDuration,
  hairline,
  closeButton,
  onHeight,
}: {
  t: ToastData;
  layout: Layout;
  /** 1 when the stack sits at the bottom (down = out), -1 at the top */
  edge: 1 | -1;
  paused: boolean;
  defaultDuration: number;
  hairline: boolean;
  closeButton: boolean;
  onHeight: (key: string, height: number) => void;
}) {
  const [mounted, setMounted] = useState(false);
  const [swiping, setSwiping] = useState(false);
  const [ghost, setGhost] = useState<{ title: ReactNode; description?: ReactNode; version: number } | null>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const swipeRef = useRef<HTMLDivElement>(null);
  const prev = useRef({ title: t.title, description: t.description, version: t.version });
  const ghostTimer = useRef(0);
  const timer = useRef({ version: -1, left: 0 });
  const drag = useRef<{ pointer: number; x: number; y: number; axis: "x" | "y" | null; samples: { v: number; at: number }[] } | null>(null);
  const dragged = useRef(false);
  const removing = !!t.removing;
  // A custom icon that fails to load falls back to the status icon
  const [iconFailed, setIconFailed] = useState(false);
  useEffect(() => setIconFailed(false), [t.icon]);

  // Painted once off-screen, then lifted in
  useEffect(() => {
    const raf = requestAnimationFrame(() => requestAnimationFrame(() => setMounted(true)));
    return () => cancelAnimationFrame(raf);
  }, []);

  // Every toast measures its content – the stack positions and heights are built from these
  useLayoutEffect(() => {
    const el = contentRef.current;
    if (!el) return;
    const key = keyOf(t);
    const report = () => onHeight(key, el.offsetHeight);
    report();
    const ro = new ResizeObserver(report);
    ro.observe(el);
    return () => ro.disconnect();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // New text: the old one stays on top for a moment and fades out while the new one fades in
  useLayoutEffect(() => {
    const old = prev.current;
    if (old.version === t.version) return;
    prev.current = { title: t.title, description: t.description, version: t.version };
    if (old.title === t.title && old.description === t.description) return;
    setGhost(old);
    window.clearTimeout(ghostTimer.current);
    ghostTimer.current = window.setTimeout(() => setGhost(null), 320);
  }, [t.version]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => window.clearTimeout(ghostTimer.current), []);

  // The timer: restarts on every update, keeps what's left while paused
  const duration = msOf(t.duration) ?? msOf(defaultDuration) ?? 4000;
  const timed = t.type !== "loading" && Number.isFinite(duration);
  const running = timed && !paused && !swiping && !removing;
  useEffect(() => {
    if (timer.current.version !== t.version) timer.current = { version: t.version, left: duration };
    if (!running) return;
    const version = t.version;
    const started = Date.now();
    const id = window.setTimeout(() => dismiss(t.id), Math.max(0, timer.current.left));
    return () => {
      window.clearTimeout(id);
      if (timer.current.version === version) timer.current.left -= Date.now() - started;
    };
  }, [running, t.version, duration, t.id]);

  /* Swipe: sideways in both directions, or out over the near edge; anything else rubber-bands back */
  const onPointerDown = (e: ReactPointerEvent<HTMLLIElement>) => {
    if (e.button !== 0 || removing) return;
    if ((e.target as HTMLElement).closest("button, a, input, textarea, select")) return;
    drag.current = { pointer: e.pointerId, x: e.clientX, y: e.clientY, axis: null, samples: [] };
    dragged.current = false;
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLLIElement>) => {
    const d = drag.current;
    const el = swipeRef.current;
    if (!d || d.pointer !== e.pointerId || !el) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.axis) {
      if (Math.hypot(dx, dy) < 6) return;
      d.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
      e.currentTarget.setPointerCapture(e.pointerId);
      dragged.current = true;
      setSwiping(true);
      el.style.transition = "none";
    }
    let v = d.axis === "x" ? dx : dy;
    const outward = d.axis === "x" || v * edge > 0;
    // Pulling inwards only gives a little – like a rubber band
    if (!outward) v = Math.sign(v) * Math.pow(Math.abs(v), 0.7) * 0.6;
    const size = d.axis === "x" ? el.offsetWidth : el.offsetHeight * 2;
    el.style.transform = d.axis === "x" ? `translateX(${v}px)` : `translateY(${v}px)`;
    el.style.opacity = outward ? String(Math.max(0.25, 1 - Math.abs(v) / (size * 1.1))) : "";
    d.samples.push({ v, at: e.timeStamp });
    if (d.samples.length > 6) d.samples.shift();
  };
  const endDrag = (e: ReactPointerEvent<HTMLLIElement>) => {
    const d = drag.current;
    const el = swipeRef.current;
    if (!d || d.pointer !== e.pointerId) return;
    drag.current = null;
    if (!d.axis || !el) return;
    setSwiping(false);
    const last = d.samples[d.samples.length - 1] ?? { v: 0, at: 0 };
    const first = d.samples[0] ?? last;
    const velocity = last.at > first.at ? (last.v - first.v) / (last.at - first.at) : 0; // px per ms
    const outward = d.axis === "x" || last.v * edge > 0;
    const fast = Math.abs(velocity) > 0.45 && Math.sign(velocity) === Math.sign(last.v);
    if (e.type === "pointerup" && outward && (Math.abs(last.v) > 64 || fast)) {
      const distance = (d.axis === "x" ? el.offsetWidth : el.offsetHeight) + 48;
      el.style.transition = "transform 300ms cubic-bezier(0.22, 1, 0.36, 1), opacity 240ms ease";
      el.style.transform = `${d.axis === "x" ? "translateX" : "translateY"}(${Math.sign(last.v) * distance}px)`;
      el.style.opacity = "0";
      dismiss(t.id);
    } else {
      el.style.transition = "";
      el.style.transform = "";
      el.style.opacity = "";
    }
  };

  const inward = -edge;
  let transform = `translateY(${inward * layout.y}px) scale(${layout.scale})`;
  if (!mounted) transform = `translateY(${edge * 100}%) scale(${layout.scale})`;
  if (removing) transform = `translateY(${inward * layout.y + edge * 10}px) scale(${layout.scale * 0.96})`;

  const custom = !iconFailed && t.icon != null && t.type !== "loading";
  const icon = custom ? t.icon : t.type === "default" ? null : <StatusIcon />;

  return (
    <li
      className="ui-ts__toast"
      data-toast-id={keyOf(t)}
      data-type={t.type}
      data-behind={layout.behind || undefined}
      data-removing={removing || undefined}
      data-swiping={swiping || undefined}
      tabIndex={0}
      inert={layout.hidden || removing}
      style={{
        transform,
        opacity: !mounted || removing || layout.hidden ? 0 : 1,
        height: layout.height ? `${layout.height}px` : undefined,
        zIndex: layout.z,
      }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onClickCapture={(e) => {
        // A swipe is not a click
        if (!dragged.current) return;
        dragged.current = false;
        e.stopPropagation();
        e.preventDefault();
      }}
    >
      <div ref={swipeRef} className="ui-ts__swipe">
        <div className="ui-ts__card">
          <div ref={contentRef} className="ui-ts__content" data-action={t.action ? "" : undefined}>
            {icon && (
              <span className="ui-ts__icon" data-type={custom ? "custom" : t.type} onErrorCapture={() => setIconFailed(true)}>
                {icon}
              </span>
            )}
            <div className="ui-ts__text">
              <div className="ui-ts__copy" key={t.version} data-changed={t.version > 0 || undefined}>
                {hasText(t.title) && (
                  <div className="ui-ts__title" dir="auto">
                    {t.title}
                  </div>
                )}
                {hasText(t.description) && (
                  <div className="ui-ts__desc" dir="auto">
                    {t.description}
                  </div>
                )}
              </div>
              {ghost && (
                <div className="ui-ts__copy ui-ts__ghost" key={`ghost-${ghost.version}`} aria-hidden="true">
                  {hasText(ghost.title) && (
                    <div className="ui-ts__title" dir="auto">
                      {ghost.title}
                    </div>
                  )}
                  {hasText(ghost.description) && (
                    <div className="ui-ts__desc" dir="auto">
                      {ghost.description}
                    </div>
                  )}
                </div>
              )}
            </div>
            {t.action && (
              <button
                type="button"
                className="ui-ts__action"
                title={typeof t.action.label === "string" ? t.action.label : undefined}
                onClick={(e) => {
                  t.action!.onClick(e);
                  if (!e.defaultPrevented) dismiss(t.id);
                }}
              >
                <span className="ui-ts__action-label" dir="auto">
                  {t.action.label}
                </span>
              </button>
            )}
          </div>
          {hairline && timed && (
            <span
              key={t.version}
              className="ui-ts__timer"
              aria-hidden="true"
              style={{ animationDuration: `${duration}ms`, animationPlayState: running ? "running" : "paused" }}
            />
          )}
        </div>
        {closeButton && (
          <button type="button" className="ui-ts__close" aria-label="Dismiss notification" onClick={() => dismiss(t.id)}>
            <CloseGlyph />
          </button>
        )}
      </div>
    </li>
  );
}

/* ---------- The stack ---------- */

const POSITIONS: ToastPosition[] = ["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"];
const PEEK = 10; // px each toast behind peeks out
const SHRINK = 0.05; // scale step per toast behind
const HIDDEN: Layout = { y: 0, scale: 1, height: 0, z: 0, behind: false, hidden: true };

export function Toaster({
  position = "bottom-right",
  inline = false,
  id,
  duration = 4000,
  visibleToasts = 3,
  expand = false,
  offset,
  gap = 10,
  hotkey = "F8",
  hairline = true,
  closeButton = true,
  label = "Notifications",
  className,
}: ToasterProps) {
  const all = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const [heights, setHeights] = useState<Record<string, number>>({});
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [touched, setTouched] = useState(false);
  const [tabHidden, setTabHidden] = useState(false);
  const [polite, setPolite] = useState("");
  const [assertive, setAssertive] = useState("");
  const sectionRef = useRef<HTMLElement>(null);
  const frozen = useRef(new Map<string, Layout>());
  const lastFront = useRef(0);
  const returnFocus = useRef<HTMLElement | null>(null);
  const pointerType = useRef("mouse");
  const announced = useRef(new Map<string, number>());

  const where = POSITIONS.includes(position) ? position : "bottom-right";
  const [yEdge, xEdge] = where.split("-") as ["top" | "bottom", "left" | "center" | "right"];
  const edge: 1 | -1 = yEdge === "bottom" ? 1 : -1;

  // Newest first – that's the order for the stack, the DOM and Tab
  const list = all.filter((t) => (t.toaster ?? null) === (id ?? null)).reverse();
  const live = list.filter((t) => !t.removing);
  const expanded = expand || hovered || focused || touched;
  const paused = hovered || focused || touched || tabHidden;
  const limit = Number.isFinite(visibleToasts) ? Math.max(1, Math.floor(visibleToasts)) : 3;
  const space = Number.isFinite(gap) ? gap : 10;

  const onHeight = useCallback((key: string, h: number) => {
    setHeights((map) => (map[key] === h ? map : { ...map, [key]: h }));
  }, []);

  /* Layout: collapsed, every toast takes the front toast's height and peeks out a little;
     expanded, each one keeps its own height and they line up with a gap */
  const frontHeight = (live[0] && heights[keyOf(live[0])]) || lastFront.current;
  if (frontHeight) lastFront.current = frontHeight;
  const layouts = new Map<string, Layout>();
  let stacked = 0;
  live.forEach((t, i) => {
    const own = heights[keyOf(t)] ?? 0;
    const depth = Math.min(i, limit - 1);
    const layout: Layout = expanded
      ? { y: stacked, scale: 1, height: own, z: live.length - i, behind: false, hidden: i >= limit }
      : { y: depth * PEEK, scale: 1 - depth * SHRINK, height: i === 0 ? own : frontHeight, z: live.length - i, behind: i > 0, hidden: i >= limit };
    if (i < limit) stacked += own + space;
    layouts.set(keyOf(t), layout);
    // Leaving toasts stay exactly where they were while they fade
    frozen.current.set(keyOf(t), layout);
  });
  const shown = Math.min(live.length, limit);
  const stackHeight = !live.length ? 0 : expanded ? Math.max(0, stacked - space) : frontHeight + PEEK * (shown - 1);

  // Forget the sizes of toasts that are gone
  useEffect(() => {
    const keys = new Set(list.map(keyOf));
    setHeights((map) => {
      const stale = Object.keys(map).filter((k) => !keys.has(k));
      if (!stale.length) return map;
      const next = { ...map };
      stale.forEach((k) => delete next[k]);
      return next;
    });
    frozen.current.forEach((_, k) => !keys.has(k) && frozen.current.delete(k));
    if (!live.length) setTouched(false);
  }, [all]); // eslint-disable-line react-hooks/exhaustive-deps

  // Read new and changed toasts out – errors right away, everything else politely
  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;
    live.forEach((t) => {
      const key = keyOf(t);
      if (announced.current.get(key) === t.version) return;
      announced.current.set(key, t.version);
      const node = Array.from(section.querySelectorAll<HTMLElement>("[data-toast-id]")).find((el) => el.dataset.toastId === key);
      const text = node?.querySelector(".ui-ts__copy:not(.ui-ts__ghost)")?.textContent?.trim();
      if (!text) return;
      // A trailing no-break space that alternates makes the same message count as new
      const set = t.type === "error" ? setAssertive : setPolite;
      set((old) => (old === text ? `${text} ` : text));
    });
    announced.current.forEach((_, k) => !list.some((t) => keyOf(t) === k) && announced.current.delete(k));
  }, [all]); // eslint-disable-line react-hooks/exhaustive-deps

  // The timer also waits while the tab is in the background
  useEffect(() => {
    const sync = () => setTabHidden(document.visibilityState === "hidden");
    sync();
    document.addEventListener("visibilitychange", sync);
    return () => document.removeEventListener("visibilitychange", sync);
  }, []);

  // Touch: a tap fans the stack out, a tap anywhere else folds it again
  useEffect(() => {
    if (!touched) return;
    const onDown = (e: PointerEvent) => {
      if (!sectionRef.current?.contains(e.target as Node)) setTouched(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [touched]);

  const toastNodes = () => Array.from(sectionRef.current?.querySelectorAll<HTMLElement>("[data-toast-id]:not([data-removing])") ?? []);

  // The hotkey jumps to the newest toast; Esc or Tab out gives focus back
  useEffect(() => {
    if (!hotkey) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== hotkey && e.code !== hotkey) return;
      const first = toastNodes().find((el) => !el.inert);
      if (!first) return;
      e.preventDefault();
      if (!sectionRef.current?.contains(document.activeElement)) returnFocus.current = document.activeElement as HTMLElement | null;
      first.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [hotkey]);

  const onKeyDown = (e: ReactKeyboardEvent<HTMLElement>) => {
    if (e.key !== "Escape" || !live.length) return;
    e.preventDefault();
    e.stopPropagation();
    // The focused toast if there is one, otherwise the newest
    const host = (e.target as HTMLElement).closest<HTMLElement>("[data-toast-id]");
    const target = live.find((t) => keyOf(t) === host?.dataset.toastId) ?? live[0];
    const index = live.indexOf(target);
    dismiss(target.id);
    const next = live.filter((t) => t !== target)[Math.min(index, live.length - 2)];
    const nextNode = next && toastNodes().find((el) => el.dataset.toastId === keyOf(next));
    if (nextNode) nextNode.focus();
    else if (returnFocus.current?.isConnected) returnFocus.current.focus();
    else (document.activeElement as HTMLElement | null)?.blur();
  };

  const onFocus = (e: ReactFocusEvent<HTMLElement>) => {
    // Only keyboard focus fans the stack out – a mouse click shouldn't keep it open after leaving
    if ((e.target as HTMLElement).matches(":focus-visible")) setFocused(true);
  };
  const onBlur = (e: ReactFocusEvent<HTMLElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocused(false);
  };

  const style = { "--ui-ts-offset": offset !== undefined && Number.isFinite(offset) ? `${offset}px` : undefined } as CSSProperties;

  return (
    <section
      ref={sectionRef}
      className={["ui-ts", className].filter(Boolean).join(" ")}
      data-y={yEdge}
      data-x={xEdge}
      data-inline={inline || undefined}
      data-expanded={expanded || undefined}
      data-empty={!live.length || undefined}
      aria-label={hotkey ? `${label} (${hotkey})` : label}
      tabIndex={-1}
      style={style}
      onKeyDown={onKeyDown}
      onFocus={onFocus}
      onBlur={onBlur}
      onPointerDownCapture={(e) => (pointerType.current = e.pointerType)}
      onPointerEnter={(e) => e.pointerType === "mouse" && setHovered(true)}
      onPointerLeave={(e) => e.pointerType === "mouse" && setHovered(false)}
      onClick={() => pointerType.current !== "mouse" && live.length > 1 && setTouched(true)}
    >
      {/* React 19 hoists this into <head> once, no matter how many toasters render */}
      <style href="ui-toaster" precedence="default">
        {css}
      </style>

      <ol className="ui-ts__list" style={{ height: `${stackHeight}px` }}>
        {list.map((t) => (
          <ToastItem
            key={keyOf(t)}
            t={t}
            layout={layouts.get(keyOf(t)) ?? frozen.current.get(keyOf(t)) ?? HIDDEN}
            edge={edge}
            paused={paused || (layouts.get(keyOf(t))?.hidden ?? false)}
            defaultDuration={duration}
            hairline={hairline}
            closeButton={closeButton}
            onHeight={onHeight}
          />
        ))}
      </ol>

      <div className="ui-ts__sr" role="status" aria-live="polite">
        {polite}
      </div>
      <div className="ui-ts__sr" role="alert">
        {assertive}
      </div>
    </section>
  );
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-ts */
.ui-ts {
  --ui-ts-card: var(--aui-overlay, #ffffff);
  --ui-ts-line: var(--aui-border, #ececec);
  --ui-ts-ink: var(--aui-ink, #171717);
  --ui-ts-text: var(--aui-ink, #404040);
  --ui-ts-muted: var(--aui-muted, #8f8f8f);
  --ui-ts-faint: var(--aui-placeholder, #b5b5b5);
  --ui-ts-button: var(--aui-subtle, #f0f0f0);
  --ui-ts-button-hover: #e6e6e7;
  --ui-ts-hairline: rgba(23, 23, 23, 0.14);
  --ui-ts-success: var(--aui-success, #1e8a4f);
  --ui-ts-danger: var(--aui-red, #f04438);
  --ui-ts-shadow: var(--aui-shadow-popover, 0 0 0 1px var(--ui-ts-line), 0 1px 2px rgba(0, 0, 0, 0.04), 0 8px 24px -6px rgba(0, 0, 0, 0.1));
  --ui-ts-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-ts-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  --ui-ts-width: 356px;
  --ui-ts-offset: 24px;
  position: fixed;
  z-index: 9999;
  box-sizing: border-box;
  width: var(--ui-ts-width);
  max-width: calc(100% - 2 * var(--ui-ts-offset));
  margin: 0;
  padding: 0;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 1.45;
  color: var(--ui-ts-text);
  -webkit-font-smoothing: antialiased;
  outline: none;
}
.ui-ts[data-inline] { position: absolute; z-index: 20; --ui-ts-offset: 20px; }
.ui-ts[data-empty] { pointer-events: none; }
.ui-ts *, .ui-ts *::before, .ui-ts *::after { box-sizing: border-box; }
:where(.ui-ts) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; cursor: pointer; }
:where(.ui-ts) svg { display: block; flex: none; }
.ui-ts button:focus-visible { outline: 2px solid var(--ui-ts-focus); outline-offset: 2px; }

/* Corners and edge centers */
.ui-ts[data-y="bottom"] { bottom: var(--ui-ts-offset); }
.ui-ts[data-y="top"] { top: var(--ui-ts-offset); }
.ui-ts[data-x="right"] { right: var(--ui-ts-offset); }
.ui-ts[data-x="left"] { left: var(--ui-ts-offset); }
.ui-ts[data-x="center"] { left: 50%; transform: translateX(-50%); }
.ui-ts:not([data-inline])[data-y="bottom"] { bottom: max(var(--ui-ts-offset), env(safe-area-inset-bottom)); }

.ui-ts__list { position: relative; margin: 0; padding: 0; list-style: none; }

/* A toast: positioned by transform, sized by height – both glide */
.ui-ts__toast {
  position: absolute;
  left: 0;
  right: 0;
  outline: none;
  touch-action: none;
  -webkit-user-select: none;
  user-select: none;
  transition: transform 440ms var(--ui-ts-ease), opacity 320ms ease, height 380ms var(--ui-ts-ease);
}
.ui-ts[data-y="bottom"] .ui-ts__toast { bottom: 0; transform-origin: 50% 0; }
.ui-ts[data-y="top"] .ui-ts__toast { top: 0; transform-origin: 50% 100%; }
.ui-ts__toast[data-removing] { pointer-events: none; transition: transform 380ms var(--ui-ts-ease), opacity 260ms ease, height 380ms var(--ui-ts-ease); }

/* The swipe layer moves on its own, so the stack's transform never fights the finger */
.ui-ts__swipe { position: relative; height: 100%; transition: transform 460ms cubic-bezier(0.34, 1.3, 0.64, 1), opacity 260ms ease; }
.ui-ts__toast[data-swiping] { cursor: grabbing; }

.ui-ts__card { position: relative; height: 100%; overflow: hidden; border-radius: calc(var(--aui-radius-lg, 16px) - 2px); background: var(--ui-ts-card); box-shadow: var(--ui-ts-shadow); }
.ui-ts__toast:focus-visible .ui-ts__card { outline: 2px solid var(--ui-ts-focus); outline-offset: 2px; }

/* Content is measured; the card clips it while it grows or shrinks */
.ui-ts__content { display: flex; align-items: flex-start; gap: 10px; padding: 14px; transition: opacity 260ms ease; }
.ui-ts__content[data-action] { padding-right: 10px; }
/* Toasts behind the front one only show their edge */
.ui-ts__toast[data-behind] .ui-ts__content,
.ui-ts__toast[data-behind] .ui-ts__timer { opacity: 0; }

.ui-ts__text { position: relative; flex: 1; min-width: 0; }
.ui-ts__title { color: var(--ui-ts-ink); font-weight: 500; line-height: 20px; overflow-wrap: anywhere; }
.ui-ts__desc { margin-top: 1px; font-size: 13px; line-height: 18px; color: var(--ui-ts-muted); overflow-wrap: anywhere; }
/* Changed text slides in with a soft blur; the old text fades out on top */
.ui-ts__copy[data-changed] { animation: ui-ts-text-in 300ms var(--ui-ts-ease) both; }
.ui-ts__ghost { position: absolute; top: 0; left: 0; right: 0; pointer-events: none; animation: ui-ts-text-out 220ms ease both; }

/* Status icon: one drawing that morphs from spinner to check or cross */
.ui-ts__icon { display: grid; place-items: center; flex: none; width: 20px; height: 20px; color: var(--ui-ts-muted); transition: color 300ms ease; }
.ui-ts__icon[data-type="success"] { color: var(--ui-ts-success); }
.ui-ts__icon[data-type="error"] { color: var(--ui-ts-danger); }
.ui-ts__icon[data-type="info"] { color: var(--ui-ts-ink); }
.ui-ts__icon[data-type="custom"] { overflow: hidden; }
.ui-ts__icon[data-type="custom"] > * { width: 18px; height: 18px; object-fit: contain; }
.ui-ts__status { width: 18px; height: 18px; overflow: visible; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.ui-ts__icon[data-type="success"] .ui-ts__status,
.ui-ts__icon[data-type="error"] .ui-ts__status { animation: ui-ts-pop 460ms cubic-bezier(0.34, 1.56, 0.64, 1) both; }
.ui-ts__spin { transform-box: fill-box; transform-origin: center; animation: ui-ts-spin 760ms linear infinite; animation-play-state: paused; }
.ui-ts__icon[data-type="loading"] .ui-ts__spin { animation-play-state: running; }
/* The arc closes into a quiet ring; the spin freezes where it is, so nothing jumps */
.ui-ts__ring { stroke-dasharray: 1 0; stroke-opacity: 0.28; transition: stroke-dasharray 560ms var(--ui-ts-ease), stroke-opacity 360ms ease; }
.ui-ts__icon[data-type="loading"] .ui-ts__ring { stroke-dasharray: 0.28 0.72; stroke-opacity: 1; }
.ui-ts__mark { stroke-dasharray: 1; stroke-dashoffset: 1; opacity: 0; }
.ui-ts__info { opacity: 0; transition: opacity 240ms ease; }
.ui-ts__icon[data-type="success"] .ui-ts__check,
.ui-ts__icon[data-type="error"] .ui-ts__x1,
.ui-ts__icon[data-type="error"] .ui-ts__x2 { opacity: 1; stroke-dashoffset: 0; animation: ui-ts-draw 340ms var(--ui-ts-ease) 160ms both; }
.ui-ts__icon[data-type="error"] .ui-ts__x2 { animation-delay: 260ms; }
.ui-ts__icon[data-type="info"] .ui-ts__info { opacity: 1; }

.ui-ts__action {
  flex: none;
  align-self: center;
  height: 28px;
  margin: -4px 0;
  padding: 0 10px;
  border-radius: calc(var(--aui-radius-sm, 7px) + 1px);
  background: var(--ui-ts-button);
  font-size: 12.5px;
  font-weight: 500;
  color: var(--ui-ts-ink);
  white-space: nowrap;
  transition: background-color 160ms ease;
}
/* A long label shortens instead of squeezing the text or leaving the card */
.ui-ts__action { flex: 0 1 auto; min-width: 0; max-width: 50%; }
.ui-ts__action-label { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ui-ts__action:hover { background: var(--ui-ts-button-hover); }

/* Close: a small round button on the corner, shown on hover and focus */
.ui-ts__close {
  position: absolute;
  top: -7px;
  left: -7px;
  z-index: 1;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--ui-ts-card);
  box-shadow: 0 0 0 1px var(--ui-ts-line), 0 1px 3px rgba(0, 0, 0, 0.08);
  color: var(--ui-ts-muted);
  opacity: 0;
  transform: scale(0.8);
  transition: opacity 160ms ease, transform 200ms var(--ui-ts-ease), color 160ms ease;
}
.ui-ts__close::before { content: ""; position: absolute; inset: -6px; }
.ui-ts__close:hover { color: var(--ui-ts-ink); }
.ui-ts__toast:not([data-behind]):hover .ui-ts__close,
.ui-ts__toast:not([data-behind]):focus-within .ui-ts__close { opacity: 1; transform: none; }
.ui-ts__glyph { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; }

/* The timer as a hairline – it stops whenever the timer does */
.ui-ts__timer {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 0;
  height: 1px;
  background: var(--ui-ts-hairline);
  transform-origin: left;
  animation-name: ui-ts-timer;
  animation-timing-function: linear;
  animation-fill-mode: both;
  transition: opacity 260ms ease;
}

.ui-ts__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

@keyframes ui-ts-spin { to { transform: rotate(360deg); } }
@keyframes ui-ts-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes ui-ts-pop { 0% { transform: scale(0.82); } 55% { transform: scale(1.08); } 100% { transform: scale(1); } }
@keyframes ui-ts-timer { from { transform: scaleX(1); } to { transform: scaleX(0); } }
@keyframes ui-ts-text-in { from { opacity: 0; transform: translateY(4px); filter: blur(3px); } to { opacity: 1; transform: none; filter: none; } }
@keyframes ui-ts-text-out { from { opacity: 1; } to { opacity: 0; transform: translateY(-4px); filter: blur(3px); } }

/* Phones: full width along the edge with 12px gutters */
@media (max-width: 600px) {
  .ui-ts, .ui-ts[data-x] { left: 12px; right: 12px; width: auto; max-width: none; transform: none; }
  .ui-ts[data-y="bottom"] { bottom: 12px; }
  .ui-ts:not([data-inline])[data-y="bottom"] { bottom: max(12px, env(safe-area-inset-bottom)); }
  .ui-ts[data-y="top"] { top: 12px; }
}
/* Touch screens: a visible close button with a big hit area, a taller action button */
@media (hover: none) and (pointer: coarse) {
  .ui-ts__toast:not([data-behind]) .ui-ts__close { opacity: 1; transform: none; }
  .ui-ts__close { width: 24px; height: 24px; top: -8px; left: -8px; }
  .ui-ts__close::before { inset: -8px; }
  .ui-ts__action { height: 36px; margin: -8px -2px -8px 0; padding: 0 14px; border-radius: calc(var(--aui-radius-sm, 7px) + 3px); font-size: 13px; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-ts *:not(.ui-ts__spin):not(.ui-ts__timer), .ui-ts *::before, .ui-ts *::after { animation: none !important; transition: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-ts {
  --ui-ts-card: var(--aui-overlay, #19191b);
  --ui-ts-line: var(--aui-border, #2a2a2e);
  --ui-ts-ink: var(--aui-ink, #ededed);
  --ui-ts-text: var(--aui-ink, #c8c8cc);
  --ui-ts-muted: var(--aui-muted, #8b8b92);
  --ui-ts-faint: var(--aui-placeholder, #5c5c63);
  --ui-ts-button: var(--aui-subtle, #26262a);
  --ui-ts-button-hover: #2e2e33;
  --ui-ts-hairline: rgba(255, 255, 255, 0.16);
  --ui-ts-success: var(--aui-green, #5fc88a);
  --ui-ts-danger: var(--aui-red, #ff6b5f);
  --ui-ts-shadow: var(--aui-shadow-popover, 0 0 0 1px var(--ui-ts-line), 0 1px 2px rgba(0, 0, 0, 0.3), 0 10px 28px -6px rgba(0, 0, 0, 0.5));
  --ui-ts-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Decision Inbox
- Tier: Free
- File path it installs to: components/ui/decision-inbox.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useState } from "react";

/*
 * Decision Inbox – open decisions with two quick actions each, in a gray tray with a white card, in a single self-contained file.
 * Answering a decision confirms it briefly, then folds it away and the count goes down.
 * The styles are injected below, so no extra files are needed.
 */

export type Decision = {
  id: string;
  title: string;
  /** Short context under the title */
  detail?: string;
  /** Main answer, shown as the dark button */
  primary: string;
  /** Other answer, shown as the light button */
  secondary: string;
  /** Starts folded to one muted line – click to open */
  collapsed?: boolean;
};

export type DecisionInboxProps = {
  decisions: Decision[];
  /** Called with the decision and the chosen answer */
  onDecide?: (decision: Decision, answer: "primary" | "secondary") => void;
  className?: string;
};

type State = { open: boolean; answered?: string; gone?: boolean };

export function DecisionInbox({ decisions, onDecide, className }: DecisionInboxProps) {
  const [state, setState] = useState<Record<string, State>>(() =>
    Object.fromEntries(decisions.map((d) => [d.id, { open: !d.collapsed }])),
  );
  const patch = (id: string, next: Partial<State>) => setState((s) => ({ ...s, [id]: { ...s[id], ...next } }));

  const open = decisions.filter((d) => !state[d.id]?.answered).length;
  // 1284 → "1,284"
  const count = new Intl.NumberFormat("en").format(open);

  const decide = (d: Decision, answer: "primary" | "secondary") => {
    patch(d.id, { answered: answer === "primary" ? d.primary : d.secondary });
    onDecide?.(d, answer);
    // Show the confirmation for a moment, then fold the row away and open the next folded one
    window.setTimeout(() => {
      setState((s) => {
        const next = { ...s, [d.id]: { ...s[d.id], gone: true } };
        const folded = decisions.find((x) => x.id !== d.id && !next[x.id]?.open && !next[x.id]?.answered);
        if (folded) next[folded.id] = { ...next[folded.id], open: true };
        return next;
      });
    }, 1100);
  };

  return (
    <>
      <style href="ui-decision-inbox" precedence="default">
        {css}
      </style>
      <section className={["ui-di", className].filter(Boolean).join(" ")} data-clear={open === 0 || undefined}>
        <header className="ui-di__head" aria-live="polite">
          {open > 0 ? (
            <>
              <AlertIcon />
              <span>
                {count} {open === 1 ? "needs" : "need"} your input
              </span>
            </>
          ) : (
            <>
              <DoneIcon />
              <span>All caught up</span>
            </>
          )}
        </header>

        <div className="ui-di__card">
          {decisions.map((d) => {
            const s = state[d.id] ?? { open: true };
            return (
              <div key={d.id} className="ui-di__row" data-gone={s.gone || undefined} inert={s.gone}>
                <div className="ui-di__row-inner">
                  <div className="ui-di__item" data-open={s.open || undefined} data-answered={s.answered ? true : undefined}>
                    {s.open ? (
                      <p className="ui-di__title" dir="auto">
                        {d.title}
                      </p>
                    ) : (
                      <button type="button" className="ui-di__title ui-di__title--folded" dir="auto" title={d.title} onClick={() => patch(d.id, { open: true })}>
                        {d.title}
                      </button>
                    )}
                    <div className="ui-di__body" data-open={s.open || undefined}>
                      <div className="ui-di__body-inner">
                        {d.detail && (
                          <p className="ui-di__detail" dir="auto">
                            {d.detail}
                          </p>
                        )}
                        <div className="ui-di__actions">
                          {s.answered ? (
                            <span className="ui-di__done" role="status">
                              <DoneIcon />
                              <span dir="auto">{s.answered}</span>
                            </span>
                          ) : (
                            <>
                              <button type="button" className="ui-di__btn ui-di__btn--primary" dir="auto" onClick={() => decide(d, "primary")}>
                                {d.primary}
                              </button>
                              <button type="button" className="ui-di__btn" dir="auto" onClick={() => decide(d, "secondary")}>
                                {d.secondary}
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
          <p className="ui-di__empty">Nothing waiting on you – new decisions show up here.</p>
        </div>
      </section>
    </>
  );
}

/* ---------- Icons ---------- */

const AlertIcon = () => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <path d="M6.7 2.3a1.5 1.5 0 0 1 2.6 0l5.4 9.4A1.5 1.5 0 0 1 13.4 14H2.6a1.5 1.5 0 0 1-1.3-2.3Z" fill="currentColor" />
    <path d="M8 5.6v3.6" stroke="#fff" strokeWidth="1.5" strokeLinecap="round" />
    <circle cx="8" cy="11.4" r="0.85" fill="#fff" />
  </svg>
);

const DoneIcon = () => (
  <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
    <circle cx="8" cy="8" r="7" fill="currentColor" />
    <path d="m5 8.2 2 2 4-4.2" fill="none" stroke="#fff" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/* ---------- Styles ---------- */

const css = /* css */ `
.ui-di {
  --ui-di-tray: var(--aui-subtle, #f0f0f0);
  --ui-di-card: var(--aui-surface, #ffffff);
  --ui-di-line: var(--aui-border, #f0f0f0);
  --ui-di-ink: var(--aui-ink, #171717);
  --ui-di-text: var(--aui-ink, #404040);
  --ui-di-muted: var(--aui-muted, #8f8f8f);
  --ui-di-faint: var(--aui-placeholder, #b5b5b5);
  --ui-di-alert: #e6730e;
  --ui-di-ok: var(--aui-success, #1e8a4f);
  --ui-di-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-di-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  box-sizing: border-box;
  width: 100%;
  max-width: 440px;
  /* Like the Chat Composer: a gray tray with the heading, the white card sits on top of it */
  background: var(--ui-di-tray);
  /* The gray tray frames the white card on every side */
  padding: 6px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 6px);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  color: var(--ui-di-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-di *, .ui-di *::before, .ui-di *::after { box-sizing: border-box; }
.ui-di button { margin: 0; font: inherit; cursor: pointer; }
.ui-di button:focus-visible { outline: 2px solid var(--ui-di-focus); outline-offset: 2px; }

.ui-di__head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 11px 18px 10px;
  font-size: 14px;
  font-weight: 500;
  line-height: 20px;
  color: var(--ui-di-alert);
  transition: color 300ms ease;
}
.ui-di[data-clear] .ui-di__head { color: var(--ui-di-ok); }

.ui-di__card {
  overflow: hidden;
  background: var(--ui-di-card);
  border: 1px solid var(--aui-border, #e5e5e5);
  border-radius: var(--aui-radius-lg, 16px);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

/* Rows fold away with a height transition once answered */
.ui-di__row {
  display: grid;
  grid-template-rows: 1fr;
  transition: grid-template-rows 460ms var(--ui-di-ease), opacity 300ms ease;
}
.ui-di__row[data-gone] { grid-template-rows: 0fr; opacity: 0; }
.ui-di__row-inner { min-height: 0; overflow: hidden; }
.ui-di__row + .ui-di__row .ui-di__item { border-top: 1px solid var(--ui-di-line); }
.ui-di__row[data-gone] + .ui-di__row .ui-di__item { border-top-color: transparent; }

.ui-di__item { padding: 16px 20px 14px; }
.ui-di__item:not([data-open]) { padding-bottom: 16px; }
.ui-di__title {
  display: block;
  width: 100%;
  margin: 0;
  padding: 0;
  border: 0;
  background: none;
  font-size: 14px;
  font-weight: 500;
  line-height: 20px;
  text-align: start;
  color: var(--ui-di-ink);
  overflow-wrap: anywhere;
}
.ui-di__title--folded {
  /* Still one line however long the title – it opens in full on click */
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--ui-di-faint);
  transition: color 160ms ease;
}
.ui-di__title--folded:hover { color: var(--ui-di-muted); }

.ui-di__body {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 420ms var(--ui-di-ease);
}
.ui-di__body[data-open] { grid-template-rows: 1fr; }
/* Room around the buttons so the clipping for the fold never cuts their ring and shadow */
.ui-di__body-inner {
  min-height: 0;
  overflow: hidden;
  margin: 0 -4px -4px;
  padding: 0 4px 4px;
}
.ui-di__detail {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 20px;
  color: var(--ui-di-muted);
  white-space: pre-line;
  overflow-wrap: anywhere;
}
.ui-di__actions {
  display: flex;
  align-items: center;
  /* Long or translated answers go on a second line instead of out of the card */
  flex-wrap: wrap;
  gap: 8px;
  min-height: 30px;
  margin-top: 12px;
}

.ui-di__btn {
  max-width: 100%;
  min-height: 30px;
  padding: 5px 12px;
  border: 0;
  border-radius: calc(var(--aui-radius, 10px) - 1px);
  background: var(--aui-surface, #fff);
  box-shadow: 0 0 0 1px var(--aui-border, #e5e5e5), 0 1px 2px rgba(0, 0, 0, 0.04);
  font-size: 13px !important;
  font-weight: 500;
  line-height: 20px;
  color: var(--ui-di-ink);
  overflow-wrap: anywhere;
  transition: background-color 160ms ease, transform 160ms ease;
}
.ui-di__btn:hover { background: #f7f7f7; }
.ui-di__btn:active { transform: scale(0.98); }
.ui-di__btn--primary {
  background: linear-gradient(#323137, #201e25);
  box-shadow: 0 0 0 1px #0d0d0d, 0 2px 4px rgba(0, 0, 0, 0.1), inset 0 1px 0 rgba(255, 255, 255, 0.12);
  color: #fff;
}
.ui-di__btn--primary:hover { background: linear-gradient(#3b3a41, #26242b); }

.ui-di__done {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 500;
  line-height: 20px;
  max-width: 100%;
  color: var(--ui-di-ok);
  overflow-wrap: anywhere;
  animation: ui-di-in 360ms var(--ui-di-ease);
}
.ui-di__done > span { min-width: 0; }

.ui-di__empty {
  display: none;
  margin: 0;
  padding: 18px 20px;
  font-size: 13px;
  line-height: 20px;
  color: var(--ui-di-muted);
}
.ui-di[data-clear] .ui-di__empty { display: block; animation: ui-di-in 420ms var(--ui-di-ease) 300ms both; }

@keyframes ui-di-in {
  from { opacity: 0; transform: translateY(3px); }
}

@media (prefers-reduced-motion: reduce) {
  .ui-di__row, .ui-di__body { transition: none; }
  .ui-di__done, .ui-di__empty { animation: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-di {
  --ui-di-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-di-tray: var(--aui-subtle, #161618);
  --ui-di-card: var(--aui-surface, #232326);
  --ui-di-line: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-di-ink: var(--aui-ink, #ededed);
  --ui-di-text: var(--aui-ink, #c4c4c4);
  --ui-di-muted: var(--aui-muted, #8f8f8f);
  --ui-di-faint: var(--aui-placeholder, #6b6b70);
  --ui-di-alert: var(--aui-orange, #f28a2e);
  --ui-di-ok: #41bd74;
}
:where(.dark, [data-theme="dark"]) .ui-di__card {
  border-color: var(--aui-border, rgba(255, 255, 255, 0.08));
  box-shadow: var(--aui-shadow-card, 0 1px 2px rgba(0, 0, 0, 0.4));
}
:where(.dark, [data-theme="dark"]) .ui-di__btn {
  background: var(--aui-surface, #2a2a2d);
  box-shadow: 0 0 0 1px var(--aui-border, rgba(255, 255, 255, 0.1)), 0 1px 2px rgba(0, 0, 0, 0.4);
}
:where(.dark, [data-theme="dark"]) .ui-di__btn:hover { background: #313135; }
/* The dark primary button inverts, like on the site */
:where(.dark, [data-theme="dark"]) .ui-di__btn--primary {
  background: linear-gradient(#f4f4f5, #e4e4e7);
  box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.6), 0 2px 4px rgba(0, 0, 0, 0.3), inset 0 1px 0 #ffffff;
  color: #121213;
}
:where(.dark, [data-theme="dark"]) .ui-di__btn--primary:hover { background: linear-gradient(#ffffff, #ececef); }
`;
```

### Progress Tracker
- Tier: Free
- File path it installs to: components/ui/progress-tracker.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/*
 * Progress Tracker – a checklist with a progress bar, in a single self-contained file.
 * The styles are injected below, so no extra files are needed.
 */

export type ProgressStep = {
  id: string;
  label: string;
  done?: boolean;
  /** Small icon on the right, e.g. the app the step belongs to */
  icon?: ReactNode;
};

export type ProgressTrackerProps = {
  title?: string;
  steps: ProgressStep[];
  /** Ticks the open steps one after another, then starts over – stops as soon as someone interacts */
  autoPlay?: boolean;
  /** Pause between two automatic steps, in ms */
  interval?: number;
  onChange?: (steps: ProgressStep[]) => void;
  className?: string;
};

export function ProgressTracker({
  title = "Getting started",
  steps: initial,
  autoPlay = false,
  interval = 2200,
  onChange,
  className,
}: ProgressTrackerProps) {
  const [done, setDone] = useState(() => new Set(initial.filter((s) => s.done).map((s) => s.id)));
  const [playing, setPlaying] = useState(autoPlay);

  // Steps added later bring their own done state; steps that go away no longer count
  const seen = useRef(new Set(initial.map((s) => s.id)));
  const ids = initial.map((s) => s.id).join("|");
  useEffect(() => {
    const fresh = initial.filter((s) => !seen.current.has(s.id));
    fresh.forEach((s) => seen.current.add(s.id));
    if (fresh.some((s) => s.done)) setDone((prev) => new Set([...prev, ...fresh.filter((s) => s.done).map((s) => s.id)]));
  }, [ids]); // eslint-disable-line react-hooks/exhaustive-deps

  const total = initial.length;
  const count = initial.filter((s) => done.has(s.id)).length;
  const progress = total ? count / total : 0;

  const toggle = (id: string) => {
    const next = new Set(done);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setDone(next);
    onChange?.(initial.map((s) => ({ ...s, done: next.has(s.id) })));
  };

  // Auto play: tick the next open step; when all are done, start over
  useEffect(() => {
    if (!playing) return;
    const open = initial.find((s) => !done.has(s.id));
    const t = window.setTimeout(
      () => {
        if (open) toggle(open.id);
        else setDone(new Set(initial.filter((s) => s.done).map((s) => s.id)));
      },
      open ? interval : interval * 2,
    );
    return () => clearTimeout(t);
  }, [playing, done]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div
      className={["ui-progress", className].filter(Boolean).join(" ")}
      data-complete={count === total || undefined}
      onPointerDown={() => setPlaying(false)}
      onKeyDown={() => setPlaying(false)}
    >
      {/* React 19 hoists this into <head> once, no matter how many trackers render */}
      <style href="ui-progress-tracker" precedence="default">
        {css}
      </style>

      <div className="ui-progress__head">
        <h3 className="ui-progress__title" dir="auto" title={title}>
          {title}
        </h3>
        <span className="ui-progress__count" aria-hidden="true">
          <span className="ui-progress__digit" key={count}>
            {num.format(count)}
          </span>
          /{num.format(total)}
        </span>
      </div>

      <div
        className="ui-progress__bar"
        role="progressbar"
        aria-label={title}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={count}
        aria-valuetext={`${num.format(count)} of ${num.format(total)} done`}
      >
        <span className="ui-progress__fill" style={{ transform: `scaleX(${progress})` }}>
          {/* A new key replays the shine each time progress grows */}
          <span className="ui-progress__shine" key={count} />
        </span>
      </div>

      <ul className="ui-progress__list">
        {initial.map((step, index) => {
          const checked = done.has(step.id);
          return (
            <li key={step.id} style={{ animationDelay: `${180 + Math.min(index, 12) * 90}ms` }}>
              <button
                type="button"
                role="checkbox"
                aria-checked={checked}
                className="ui-progress__step"
                onClick={() => toggle(step.id)}
              >
                <span className="ui-progress__check" aria-hidden="true">
                  <svg viewBox="0 0 24 24">
                    <path d="M6.5 12.5l3.5 3.5 7.5-8" pathLength={1} />
                  </svg>
                </span>
                <span className="ui-progress__label" title={step.label || undefined}>
                  {/* An empty label keeps the row's height */}
                  <span dir="auto">{step.label || "\u00a0"}</span>
                </span>
                {step.icon && (
                  <span className="ui-progress__icon" aria-hidden="true">
                    {step.icon}
                  </span>
                )}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// 1284 → "1,284"
const num = new Intl.NumberFormat("en");

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-progress (see Theming in the docs) */
.ui-progress {
  --ui-pg-card: var(--aui-surface, #ffffff);
  --ui-pg-line: var(--aui-border, #e5e5e5);
  --ui-pg-ink: var(--aui-ink, #171717);
  --ui-pg-muted: var(--aui-muted, #a3a3a3);
  --ui-pg-ring: var(--aui-border-strong, #8f8f8f);
  --ui-pg-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-pg-track: #f0f0f0;
  --ui-pg-hover: var(--aui-subtle, #f7f7f7);
  --ui-pg-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  --ui-pg-pop: cubic-bezier(0.34, 1.56, 0.64, 1);

  box-sizing: border-box;
  width: 100%;
  max-width: 360px;
  padding: 22px 16px 14px;
  background: var(--ui-pg-card);
  border: 1px solid var(--ui-pg-line);
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  box-shadow:
    0 1px 2px rgba(0, 0, 0, 0.03),
    0 8px 24px rgba(0, 0, 0, 0.035);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  color: var(--ui-pg-ink);
  -webkit-font-smoothing: antialiased;
}
.ui-progress *,
.ui-progress *::before,
.ui-progress *::after {
  box-sizing: border-box;
}

.ui-progress__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 0 6px;
}
.ui-progress__title {
  margin: 0;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 16px;
  font-weight: 500;
  letter-spacing: -0.01em;
}
.ui-progress__count {
  font-size: 14px;
  color: var(--ui-pg-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
/* The number rolls in from below whenever it changes */
.ui-progress__digit {
  display: inline-block;
  animation: ui-progress-roll 560ms var(--ui-pg-ease);
}

.ui-progress__bar {
  position: relative;
  height: 8px;
  margin: 16px 6px 12px;
  border-radius: 999px;
  background: var(--ui-pg-track);
  overflow: hidden;
}
.ui-progress__fill {
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: var(--ui-pg-ink);
  transform-origin: 0 50%;
  overflow: hidden;
  transition: transform 1100ms var(--ui-pg-ease);
}
.ui-progress__shine {
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent 30%, rgba(255, 255, 255, 0.28) 50%, transparent 70%) 0 0 / 220% 100%
    no-repeat;
  animation: ui-progress-shine 1400ms ease-out both;
}

.ui-progress__list {
  display: grid;
  /* One column that never grows past the card, so long labels shorten instead of pushing rows out */
  grid-template-columns: minmax(0, 1fr);
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}
/* On mount the card settles in, then the rows fade up one after another */
.ui-progress {
  animation: ui-progress-in 520ms var(--ui-pg-ease) both;
}
.ui-progress__list > li {
  position: relative;
  animation: ui-progress-row-in 640ms var(--ui-pg-ease) both;
}

.ui-progress__step {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  margin: 0;
  padding: 9px 6px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) + 5px);
  background: transparent;
  font: inherit;
  font-size: 15px;
  line-height: 1.45;
  color: inherit;
  text-align: left;
  cursor: pointer;
  transition: background-color 160ms ease;
}
.ui-progress__step:hover {
  background: var(--ui-pg-hover);
}
.ui-progress__step:focus-visible {
  outline: 2px solid var(--ui-pg-focus);
  outline-offset: -2px;
}

/* Checkbox: the ring fills and pops, then the tick draws itself */
.ui-progress__check {
  position: relative;
  flex: none;
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border: 1.5px solid var(--ui-pg-ring);
  border-radius: 50%;
  background: transparent;
  transition:
    background-color 220ms var(--ui-pg-ease),
    border-color 220ms var(--ui-pg-ease);
}
.ui-progress__check svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: var(--aui-on-primary, #ffffff);
  stroke-width: 2.4;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-dasharray: 1;
  stroke-dashoffset: 1;
  transition: stroke-dashoffset 120ms ease-in;
}
.ui-progress__step[aria-checked="true"] .ui-progress__check {
  background: var(--aui-primary, var(--ui-pg-ink));
  border-color: var(--aui-primary, var(--ui-pg-ink));
  animation: ui-progress-pop 560ms var(--ui-pg-ease);
}
.ui-progress__step[aria-checked="true"] .ui-progress__check svg {
  stroke-dashoffset: 0;
  transition: stroke-dashoffset 420ms var(--ui-pg-ease) 160ms;
}

/* Label: grays out while a line strikes through it, line by line */
.ui-progress__label {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: color 300ms ease;
}
.ui-progress__label > span {
  background: linear-gradient(currentColor, currentColor) 0 58% / 0% 1.5px no-repeat;
  transition: background-size 380ms var(--ui-pg-ease);
}
.ui-progress__step[aria-checked="true"] .ui-progress__label {
  color: var(--ui-pg-muted);
}
.ui-progress__step[aria-checked="true"] .ui-progress__label > span {
  background-size: 100% 1.5px;
  transition: background-size 620ms var(--ui-pg-ease) 220ms;
}

.ui-progress__icon {
  flex: none;
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  transition: opacity 300ms ease;
}
/* Any icon – an svg or an image of any shape – fits its 16px tile */
.ui-progress__icon {
  overflow: hidden;
}
.ui-progress__icon > :is(svg, img) {
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.ui-progress__step[aria-checked="true"] .ui-progress__icon {
  opacity: 0.45;
}

@keyframes ui-progress-pop {
  0% { transform: scale(0.9); }
  60% { transform: scale(1.06); }
  100% { transform: scale(1); }
}
@keyframes ui-progress-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
}
@keyframes ui-progress-row-in {
  from {
    opacity: 0;
    filter: blur(3px);
    transform: translateY(8px);
  }
}
@keyframes ui-progress-roll {
  from { opacity: 0; transform: translateY(60%); }
  to { opacity: 1; transform: none; }
}
@keyframes ui-progress-shine {
  from { background-position: 120% 0; opacity: 1; }
  to { background-position: -20% 0; opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-progress,
  .ui-progress *,
  .ui-progress *::before,
  .ui-progress *::after {
    animation: none !important;
    transition-duration: 1ms !important;
    transition-delay: 0ms !important;
  }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-progress {
  --ui-pg-card: var(--aui-surface, #232326);
  --ui-pg-line: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-pg-ink: var(--aui-ink, #ededed);
  --ui-pg-muted: var(--aui-muted, #8f8f8f);
  --ui-pg-ring: var(--aui-border-strong, #6b6b70);
  --ui-pg-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-pg-track: rgba(255, 255, 255, 0.1);
  --ui-pg-hover: var(--aui-subtle, #2a2a2d);
  box-shadow:
    var(--aui-shadow-card, 0 1px 2px rgba(0, 0, 0, 0.4),
    0 8px 24px rgba(0, 0, 0, 0.35));
}
/* The filled check is light in dark mode, so the tick turns dark */
:where(.dark, [data-theme="dark"]) .ui-progress__check svg { stroke: var(--aui-on-primary, #121213); }
:where(.dark, [data-theme="dark"]) .ui-progress__shine {
  background-image: linear-gradient(90deg, transparent 30%, rgba(255, 255, 255, 0.7) 50%, transparent 70%);
}
`;
```

### Token Budget
- Tier: Pro
- File path it installs to: components/ui/token-budget.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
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
```

### Run Controls
- Tier: Pro
- File path it installs to: components/ui/run-controls.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

/*
 * Run Controls – every control a running agent needs, in one composer, in a single self-contained file.
 *   · the answer streams in with a soft caret; Stop (or Esc) cuts it where it is, Resume carries on from exactly there,
 *     Retry starts the answer over, Dismiss drops it
 *   · type while the agent works: Enter steers it right away – the note drops into the answer where it lands – and
 *     ⌥ Enter queues it for when the run is done
 *   · Chat or Act, what the agent may do without asking, and how full the context is, all in the composer's last row
 * Classic style: a gray tray holds the run as a white panel, the queue sits right on the tray and the composer is a
 * white field below it.
 * The component draws; the run itself is yours – feed it the answer and the status, and react to the callbacks.
 * Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com).
 */

export type RunStatus = "idle" | "running" | "stopped" | "error" | "done";
export type RunMode = "chat" | "act";
export type RunPermission = "ask" | "edits" | "full";
/** A note sent while the agent worked – `at` is where in the answer it landed (characters) */
export type RunSteer = { at: number; text: string };
export type RunQueued = { id: string; text: string };

export type RunControlsProps = {
  /** The agent – its id gives it its own pixel mark */
  agent?: { id: string; name: string };
  /** What you asked */
  prompt?: string;
  /** The answer so far */
  answer?: string;
  status?: RunStatus;
  steers?: RunSteer[];
  /** Messages waiting for the run to finish */
  queue?: RunQueued[];
  /** Chat answers, Act works in your files and tools */
  mode?: RunMode;
  defaultMode?: RunMode;
  onModeChange?: (mode: RunMode) => void;
  /** What the agent may do without asking (Act only) */
  permission?: RunPermission;
  defaultPermission?: RunPermission;
  onPermissionChange?: (permission: RunPermission) => void;
  /** Share of the context window in use, 0–1 */
  context?: number;
  /** Seconds the run took – shown when it's done */
  took?: number;
  onSend?: (text: string) => void;
  onSteer?: (text: string) => void;
  onQueue?: (text: string) => void;
  onUnqueue?: (id: string) => void;
  onStop?: () => void;
  onResume?: () => void;
  onRetry?: () => void;
  onDismiss?: () => void;
  placeholder?: string;
  className?: string;
};

/* ---------- Icons: Hugeicons Free, 24 × 24 strokes drawn at 16px ---------- */
const svg = (children: ReactNode, size = 16) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);
const IconUp = () => svg(<><path d="M12 5.5V19" /><path d="M18 11C18 11 13.5811 5.00001 12 5C10.4188 4.99999 6 11 6 11" /></>);
const IconStop = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
    <rect x="6" y="6" width="12" height="12" rx="3" fill="currentColor" />
  </svg>
);
const IconPlay = () => svg(<path d="M18.8906 12.846C18.5371 14.189 16.8667 15.138 13.5257 17.0361C10.296 18.8709 8.6812 19.7884 7.37983 19.4196C6.8418 19.2671 6.35159 18.9776 5.95624 18.5787C5 17.6139 5 15.7426 5 12C5 8.2574 5 6.3861 5.95624 5.42132C6.35159 5.02245 6.8418 4.73288 7.37983 4.58042C8.6812 4.21165 10.296 5.12907 13.5257 6.96393C16.8667 8.86197 18.5371 9.811 18.8906 11.154C19.0365 11.7084 19.0365 12.2916 18.8906 12.846Z" />, 14);
const IconRetry = () => svg(<path d="M20.0092 2V5.13219C20.0092 5.42605 19.6418 5.55908 19.4537 5.33333C17.6226 3.2875 14.9617 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C17.5228 22 22 17.5228 22 12" />, 14);
const IconClose = () => svg(<path d="M18 6L6.00081 17.9992M17.9992 18L6 6.00085" />, 14);
const IconSteer = () => svg(<><path d="M4 3V5.07692C4 7.07786 4 8.07833 4.14533 8.91545C4.94529 13.5235 8.90656 17.1376 13.9574 17.8674C14.8749 18 16.8068 18 19 18" /><path d="M17 21C17.6068 20.4102 20 18.8403 20 18C20 17.1597 17.6068 15.5898 17 15" /></>, 14);
const IconQueue = () => svg(<><path d="M18 18H6C5.05719 18 4.58579 18 4.29289 17.7071C4 17.4142 4 16.9428 4 16C4 15.0572 4 14.5858 4.29289 14.2929C4.58579 14 5.05719 14 6 14H18C18.9428 14 19.4142 14 19.7071 14.2929C20 14.5858 20 15.0572 20 16C20 16.9428 20 17.4142 19.7071 17.7071C19.4142 18 18.9428 18 18 18Z" /><path d="M4 10H20" /><path d="M4 6H20" /></>, 14);
const IconChevron = () => svg(<path d="M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9" />, 12);
const IconCheck = () => svg(<path d="M5 14L8.5 17.5L19 6.5" />, 14);
const IconShield = () => svg(<path d="M18.7088 3.49534C16.8165 2.55382 14.5009 2 12 2C9.4991 2 7.1835 2.55382 5.29116 3.49534C4.36318 3.95706 3.89919 4.18792 3.4496 4.91378C3 5.63965 3 6.34248 3 7.74814V11.2371C3 16.9205 7.54236 20.0804 10.173 21.4338C10.9067 21.8113 11.2735 22 12 22C12.7265 22 13.0933 21.8113 13.8269 21.4338C16.4576 20.0804 21 16.9205 21 11.2371L21 7.74814C21 6.34249 21 5.63966 20.5504 4.91378C20.1008 4.18791 19.6368 3.95706 18.7088 3.49534Z" />);
const IconEdit = () => svg(<><path d="M16.4249 4.60509L17.4149 3.6151C18.2351 2.79497 19.5648 2.79497 20.3849 3.6151C21.205 4.43524 21.205 5.76493 20.3849 6.58507L19.3949 7.57506M16.4249 4.60509L9.76558 11.2644C9.25807 11.772 8.89804 12.4078 8.72397 13.1041L8 16L10.8959 15.276C11.5922 15.102 12.228 14.7419 12.7356 14.2344L19.3949 7.57506M16.4249 4.60509L19.3949 7.57506" /><path d="M18.9999 13.5C18.9999 16.7875 18.9999 18.4312 18.092 19.5376C17.9258 19.7401 17.7401 19.9258 17.5375 20.092C16.4312 21 14.7874 21 11.4999 21H11C7.22876 21 5.34316 21 4.17159 19.8284C3.00003 18.6569 3 16.7712 3 13V12.5C3 9.21252 3 7.56879 3.90794 6.46244C4.07417 6.2599 4.2599 6.07417 4.46244 5.90794C5.56879 5 7.21252 5 10.5 5" /></>);
const IconFlash = () => svg(<path d="M5.22576 11.3294L12.224 2.34651C12.7713 1.64397 13.7972 2.08124 13.7972 3.01707V9.96994C13.7972 10.5305 14.1995 10.985 14.6958 10.985H18.0996C18.8729 10.985 19.2851 12.0149 18.7742 12.6706L11.776 21.6535C11.2287 22.356 10.2028 21.9188 10.2028 20.9829V14.0301C10.2028 13.4695 9.80048 13.015 9.3042 13.015H5.90035C5.12711 13.015 4.71494 11.9851 5.22576 11.3294Z" />);

const PERMISSIONS: { id: RunPermission; label: string; hint: string; icon: () => ReactNode }[] = [
  { id: "ask", label: "Ask first", hint: "Asks before every change", icon: IconShield },
  { id: "edits", label: "Auto-edit", hint: "Edits files, asks for the rest", icon: IconEdit },
  { id: "full", label: "Full access", hint: "Runs commands without asking", icon: IconFlash },
];

/* ---------- Agent mark: affectUI's default agent icon, as in Collaboration Stream ---------- */
const WAVE = [0, 120, 240, 120, 240, 360, 240, 360, 480];
/** An agent's own 3×3 pattern, mirrored left to right, from its id – never fewer than five squares */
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
function AgentMark({ id, busy }: { id: string; busy?: boolean }) {
  return (
    <span className="ui-rcl__mark" data-busy={busy ? "" : undefined} aria-hidden="true">
      {pattern(id).map((on, i) => (
        <i key={i} data-on={on ? "" : undefined} style={{ animationDelay: `${WAVE[i]}ms` }} />
      ))}
    </span>
  );
}

// Words by the language's own rules, so Japanese or Thai, written without spaces, still count right
const segmenter = typeof Intl !== "undefined" && "Segmenter" in Intl ? new Intl.Segmenter(undefined, { granularity: "word" }) : null;
const words = (s: string) => {
  if (!s.trim()) return 0;
  if (!segmenter) return s.trim().split(/\s+/).length;
  let n = 0;
  for (const w of segmenter.segment(s)) if (w.isWordLike) n++;
  return n;
};
/** 0:14, 1:59, 1:02:05 – rounded once, so 119.6s reads 2:00 and never 1:60 */
const clock = (s: number) => {
  const t = Math.max(0, Math.round(s));
  const two = (v: number) => String(v).padStart(2, "0");
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  return h ? `${h}:${two(m)}:${two(t % 60)}` : `${m}:${two(t % 60)}`;
};

export function RunControls({
  agent = { id: "agent", name: "Agent" },
  prompt,
  answer = "",
  status = "idle",
  steers = [],
  queue = [],
  mode: modeProp,
  defaultMode = "act",
  onModeChange,
  permission: permProp,
  defaultPermission = "ask",
  onPermissionChange,
  context,
  took,
  onSend,
  onSteer,
  onQueue,
  onUnqueue,
  onStop,
  onResume,
  onRetry,
  onDismiss,
  placeholder,
  className,
}: RunControlsProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [innerMode, setInnerMode] = useState(defaultMode);
  const mode = modeProp ?? innerMode;
  const setMode = (m: RunMode) => {
    setInnerMode(m);
    onModeChange?.(m);
  };
  const [innerPerm, setInnerPerm] = useState(defaultPermission);
  const permission = permProp ?? innerPerm;
  const setPermission = (p: RunPermission) => {
    setInnerPerm(p);
    onPermissionChange?.(p);
  };

  const running = status === "running";
  const cut = status === "stopped" || status === "error";
  const [text, setText] = useState("");
  const has = text.trim().length > 0;

  /* ---------- Sending ---------- */
  const field = useRef<HTMLTextAreaElement>(null);
  const clear = () => {
    setText("");
    field.current?.focus();
  };
  const send = () => {
    if (!has) return;
    onSend?.(text.trim());
    clear();
  };
  const steer = () => {
    if (!has) return;
    onSteer?.(text.trim());
    clear();
  };
  const queueIt = () => {
    if (!has) return;
    onQueue?.(text.trim());
    clear();
  };
  const onFieldKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (running) (e.altKey ? queueIt : steer)();
      else send();
    }
  };
  // Esc stops the run from anywhere inside the component (an open menu closes first)
  const onRootKey = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key === "Escape" && running && !menu) {
      e.preventDefault();
      onStop?.();
    }
  };

  /* ---------- The log: it follows the answer while you're at its end ---------- */
  const log = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  useLayoutEffect(() => {
    const el = log.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [answer, steers.length, status, prompt]);
  const onLogScroll = () => {
    const el = log.current;
    if (el) pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  };
  useEffect(() => {
    pinned.current = true;
  }, [prompt]);

  /* ---------- Permission menu ---------- */
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!menu) return;
    const items = () => [...(menuRef.current?.querySelectorAll<HTMLElement>("[role=menuitemradio]") ?? [])];
    items().find((i) => i.getAttribute("aria-checked") === "true")?.focus();
    const away = (e: PointerEvent) => {
      if (!menuRef.current?.contains(e.target as Node) && !trigger.current?.contains(e.target as Node)) setMenu(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [menu]);
  const onMenuKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const items = [...(menuRef.current?.querySelectorAll<HTMLElement>("[role=menuitemradio]") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      items[e.key === "Home" ? 0 : items.length - 1]?.focus();
    } else if (e.key === "Escape" || e.key === "Tab") {
      if (e.key === "Escape") e.preventDefault();
      e.stopPropagation();
      setMenu(false);
      if (e.key === "Escape") trigger.current?.focus();
    }
  };
  const pick = (p: RunPermission) => {
    setPermission(p);
    setMenu(false);
    trigger.current?.focus();
  };
  const perm = PERMISSIONS.find((p) => p.id === permission) ?? PERMISSIONS[0];

  /* ---------- Mode: two radios, arrow keys move between them ---------- */
  const onModeKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    const next = mode === "chat" ? "act" : "chat";
    setMode(next);
    (e.currentTarget.querySelector(`[data-mode="${next}"]`) as HTMLElement | null)?.focus();
  };

  /* ---------- The answer, with the steering notes where they landed ---------- */
  const marks = [...steers].filter((s) => s.at <= answer.length).sort((a, b) => a.at - b.at);
  const parts: ReactNode[] = [];
  let from = 0;
  marks.forEach((s, i) => {
    parts.push(<span key={`t${i}`}>{answer.slice(from, s.at)}</span>);
    parts.push(
      <span key={`s${i}`} className="ui-rcl__steer" title={`You steered: ${s.text}`}>
        <IconSteer />
        <span>{s.text}</span>
      </span>,
    );
    from = s.at;
  });
  parts.push(<span key="end">{answer.slice(from)}</span>);

  const state =
    status === "running" ? (answer ? (marks.length ? "Writing · steered" : "Writing") : "Thinking") : status === "stopped" ? "Stopped" : status === "error" ? "Connection lost" : status === "done" ? "Done" : "";
  const n = words(answer);
  const ctx = context === undefined ? null : Math.min(1, Math.max(0, context));
  const R = 6;
  const C = 2 * Math.PI * R;

  return (
    <section className={["ui-rcl", className].filter(Boolean).join(" ")} data-status={status} onKeyDown={onRootKey} aria-label={`${agent.name} run`}>
      <style href="ui-run-controls" precedence="default">
        {css}
      </style>

      {/* ----- The run: what you asked, and the answer as it streams ----- */}
      <div ref={log} className="ui-rcl__log" onScroll={onLogScroll} tabIndex={0} role="region" aria-label="Conversation">
        {prompt ? (
          <div className="ui-rcl__turn" key={prompt}>
            <p className="ui-rcl__you">{prompt}</p>
            <div className="ui-rcl__agent">
              <AgentMark id={agent.id} busy={running} />
              <span className="ui-rcl__name" title={agent.name}>
                {agent.name}
              </span>
              <span className="ui-rcl__state" data-tone={status === "error" ? "alert" : undefined}>
                {state}
              </span>
            </div>
            <div className="ui-rcl__answer" data-empty={answer ? undefined : ""}>
              {answer ? parts : running ? <span className="ui-rcl__dots" aria-hidden="true"><i /><i /><i /></span> : null}
              {running && answer && <span className="ui-rcl__caret" aria-hidden="true" />}
              {cut && answer && <span className="ui-rcl__cut" data-tone={status === "error" ? "alert" : undefined} aria-hidden="true" />}
            </div>
            {/* One row, always there, so nothing below moves when the run changes state */}
            <div className="ui-rcl__after">
              {running ? (
                <span className="ui-rcl__note" data-keys="">
                  <kbd>Esc</kbd> to stop
                </span>
              ) : cut ? (
                <>
                  <span className="ui-rcl__note">{n === 0 ? "Stopped before it answered" : status === "error" ? "Stopped mid-answer" : `Stopped at ${n} ${n === 1 ? "word" : "words"}`}</span>
                  <span className="ui-rcl__acts">
                    <button type="button" className="ui-rcl__act" data-main="" onClick={onResume}>
                      <IconPlay />
                      Resume
                    </button>
                    <button type="button" className="ui-rcl__act" onClick={onRetry}>
                      <IconRetry />
                      Retry
                    </button>
                    <button type="button" className="ui-rcl__act" onClick={onDismiss}>
                      <IconClose />
                      Dismiss
                    </button>
                  </span>
                </>
              ) : status === "done" ? (
                <>
                  <span className="ui-rcl__note">{took !== undefined ? `Done in ${clock(took)}` : "Done"}</span>
                  <span className="ui-rcl__acts">
                    <button type="button" className="ui-rcl__act" onClick={onRetry}>
                      <IconRetry />
                      Retry
                    </button>
                  </span>
                </>
              ) : null}
            </div>
          </div>
        ) : (
          <div className="ui-rcl__empty">
            <AgentMark id={agent.id} />
            <p>Ask {agent.name} anything – steer it or stop it while it works.</p>
          </div>
        )}
      </div>

      {/* ----- The composer ----- */}
      <div className="ui-rcl__composer">
        {queue.length > 0 && (
          <ul className="ui-rcl__queue" data-more={queue.length > 4 ? "" : undefined} aria-label="Queued messages">
            {queue.map((q, i) => (
              <li key={q.id} className="ui-rcl__queued">
                <IconQueue />
                <span className="ui-rcl__queued-text" title={q.text}>
                  {q.text}
                </span>
                <span className="ui-rcl__queued-n">{i === 0 ? "Next" : `#${i + 1}`}</span>
                <button type="button" className="ui-rcl__icon" aria-label={`Remove “${q.text}” from the queue`} onClick={() => onUnqueue?.(q.id)}>
                  <IconClose />
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="ui-rcl__write" onClick={() => field.current?.focus()}>
          <textarea
            ref={field}
            className="ui-rcl__field"
            rows={2}
            value={text}
            placeholder={placeholder ?? (running ? "Steer the agent, or queue what's next…" : "Ask the agent…")}
            aria-label={running ? "Steer or queue a message" : "Message"}
            aria-describedby={`${uid}-keys`}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onFieldKey}
          />
          <span id={`${uid}-keys`} className="ui-rcl__sr">
            {running ? "Enter steers the agent now, Option Enter queues the message, Escape stops the run" : "Enter sends, Shift Enter adds a line"}
          </span>

          <div className="ui-rcl__tools">
            <div className="ui-rcl__left">
              <div className="ui-rcl__mode" role="radiogroup" aria-label="Mode" onKeyDown={onModeKey}>
                {(["chat", "act"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    role="radio"
                    data-mode={m}
                    aria-checked={mode === m}
                    tabIndex={mode === m ? 0 : -1}
                    onClick={(e) => {
                      e.stopPropagation();
                      setMode(m);
                    }}
                  >
                    {m === "chat" ? "Chat" : "Act"}
                  </button>
                ))}
              </div>

              <div className="ui-rcl__perm-wrap">
                <button
                  ref={trigger}
                  type="button"
                  className="ui-rcl__perm"
                  data-tone={permission === "full" ? "alert" : undefined}
                  aria-label={`Permissions: ${perm.label}`}
                  aria-haspopup="menu"
                  aria-expanded={menu}
                  aria-controls={`${uid}-menu`}
                  disabled={mode === "chat"}
                  title={mode === "chat" ? "Chat only answers – it never changes anything" : perm.hint}
                  onClick={(e) => {
                    e.stopPropagation();
                    setMenu((v) => !v);
                  }}
                >
                  <perm.icon />
                  <span className="ui-rcl__perm-label">{perm.label}</span>
                  <IconChevron />
                </button>
                {menu && (
                  <div ref={menuRef} id={`${uid}-menu`} className="ui-rcl__menu" role="menu" aria-label="What the agent may do" onKeyDown={onMenuKey} onClick={(e) => e.stopPropagation()}>
                    {PERMISSIONS.map((p) => (
                      <button key={p.id} type="button" role="menuitemradio" aria-checked={p.id === permission} tabIndex={-1} className="ui-rcl__item" data-tone={p.id === "full" ? "alert" : undefined} onClick={() => pick(p.id)}>
                        <span className="ui-rcl__item-icon">
                          <p.icon />
                        </span>
                        <span className="ui-rcl__item-text">
                          <span>{p.label}</span>
                          <span>{p.hint}</span>
                        </span>
                        <span className="ui-rcl__item-check">{p.id === permission && <IconCheck />}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="ui-rcl__right">
              {ctx !== null && (
                <span className="ui-rcl__ctx" data-high={ctx >= 0.8 ? "" : undefined} title={`${Math.round(ctx * 100)}% of the context window in use`}>
                  <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
                    <circle cx="8" cy="8" r={R} className="ui-rcl__ctx-track" />
                    <circle cx="8" cy="8" r={R} className="ui-rcl__ctx-fill" strokeDasharray={`${C * ctx} ${C}`} transform="rotate(-90 8 8)" />
                  </svg>
                  <span>{Math.round(ctx * 100)}%</span>
                  <span className="ui-rcl__sr"> of the context in use</span>
                </span>
              )}

              {/* The buttons swap in place: Send – Stop – Queue and Steer */}
              {running && has ? (
                <>
                  <button type="button" className="ui-rcl__btn" onClick={(e) => (e.stopPropagation(), queueIt())} title="Queue for when the run is done (⌥ Enter)">
                    <IconQueue />
                    Queue
                  </button>
                  <button type="button" className="ui-rcl__btn" data-solid="" onClick={(e) => (e.stopPropagation(), steer())} title="Steer the agent now (Enter)">
                    <IconSteer />
                    Steer
                  </button>
                </>
              ) : running ? (
                <button type="button" className="ui-rcl__round" data-stop="" aria-label="Stop the run (Esc)" title="Stop (Esc)" onClick={(e) => (e.stopPropagation(), onStop?.())}>
                  <IconStop />
                </button>
              ) : (
                <button type="button" className="ui-rcl__round" aria-label="Send (Enter)" title="Send (Enter)" disabled={!has} onClick={(e) => (e.stopPropagation(), send())}>
                  <IconUp />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      <p className="ui-rcl__sr" role="status" aria-live="polite">
        {state && `${agent.name}: ${state}`}
        {queue.length ? `, ${queue.length} queued` : ""}
      </p>
    </section>
  );
}

const css = /* css */ `
.ui-rcl {
  /* Every color is a design system token (--aui-*, see the Design System page); the fallbacks are the classic values */
  --ui-rcl-tray: var(--aui-subtle, #f0f0f0);
  --ui-rcl-card: var(--aui-surface, #ffffff);
  --ui-rcl-pop: var(--aui-overlay, #ffffff);
  --ui-rcl-ink: var(--aui-ink, #171717);
  --ui-rcl-muted: var(--aui-muted, #8f8f8f);
  --ui-rcl-faint: var(--aui-placeholder, #b5b5b5);
  --ui-rcl-line: var(--aui-border, #e6e6e8);
  --ui-rcl-hair: var(--aui-border-strong, #d4d4d8);
  --ui-rcl-subtle: var(--aui-subtle, #f0f0f0);
  --ui-rcl-solid: var(--aui-primary, #171717);
  --ui-rcl-on-solid: var(--aui-on-primary, #ffffff);
  --ui-rcl-blue: var(--aui-blue, #0190fe);
  --ui-rcl-info: var(--aui-info, #0070d6);
  --ui-rcl-warn: var(--aui-orange, #f28a2e);
  --ui-rcl-alert: var(--aui-danger, #c4320a);
  --ui-rcl-alert-soft: var(--aui-danger-soft, rgba(240, 68, 56, 0.1));
  /* The agent mark keeps the one agent blue the library uses for it everywhere */
  --ui-rcl-mark: rgba(0, 96, 226, 0.78);
  --ui-rcl-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-rcl-shadow: var(--aui-shadow-card, 0 0 0 1px #ececec, 0 1px 2px rgba(0, 0, 0, 0.04));
  --ui-rcl-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(0, 0, 0, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.18), 0 4px 12px -4px rgba(0, 0, 0, 0.06));
  --ui-rcl-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  /* Derived from the tokens */
  --ui-rcl-wash: color-mix(in srgb, var(--ui-rcl-ink) 6%, transparent);
  --ui-rcl-steer-bg: color-mix(in srgb, var(--ui-rcl-blue) 11%, transparent);
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  min-width: 0;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-rcl-tray);
  container: ui-rcl / inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  line-height: 20px;
  letter-spacing: -0.006em;
  color: var(--ui-rcl-ink);
  -webkit-font-smoothing: antialiased;
}
:where(.dark, [data-theme="dark"]) .ui-rcl {
  --ui-rcl-tray: var(--aui-subtle, #111113);
  --ui-rcl-card: var(--aui-surface, #19191b);
  --ui-rcl-pop: var(--aui-overlay, #19191b);
  --ui-rcl-ink: var(--aui-ink, #ededed);
  --ui-rcl-muted: var(--aui-muted, #8b8b92);
  --ui-rcl-faint: var(--aui-placeholder, #5c5c63);
  --ui-rcl-line: var(--aui-border, #2a2a2e);
  --ui-rcl-hair: var(--aui-border-strong, #3a3a40);
  --ui-rcl-subtle: var(--aui-subtle, #111113);
  --ui-rcl-solid: var(--aui-primary, #ededed);
  --ui-rcl-on-solid: var(--aui-on-primary, #161618);
  --ui-rcl-blue: var(--aui-blue, #4fb0fe);
  --ui-rcl-info: var(--aui-info, #4fb0fe);
  --ui-rcl-warn: var(--aui-orange, #f2a15c);
  --ui-rcl-alert: var(--aui-danger, #ff8a7a);
  --ui-rcl-alert-soft: var(--aui-danger-soft, rgba(255, 107, 95, 0.14));
  --ui-rcl-mark: rgba(77, 141, 255, 0.85);
  --ui-rcl-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-rcl-shadow: var(--aui-shadow-card, 0 0 0 1px #2a2a2e, 0 1px 2px rgba(0, 0, 0, 0.2));
  --ui-rcl-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(255, 255, 255, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.6));
  --ui-rcl-steer-bg: color-mix(in srgb, var(--ui-rcl-blue) 16%, transparent);
}
.ui-rcl *, .ui-rcl *::before, .ui-rcl *::after { box-sizing: border-box; }
:where(.ui-rcl) :where(p, ul) { margin: 0; padding: 0; list-style: none; }
:where(.ui-rcl) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; cursor: pointer; }
.ui-rcl svg { display: block; flex: none; }
.ui-rcl button:focus-visible { outline: 2px solid var(--ui-rcl-focus); outline-offset: 2px; }
.ui-rcl__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

/* ----- The run: a fixed height that scrolls and fades at its top, so the card never grows while it streams ----- */
.ui-rcl__log { position: relative; height: 252px; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: none; padding: 16px 16px 8px; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-rcl-card); box-shadow: var(--ui-rcl-shadow); outline: none; }
.ui-rcl__log::-webkit-scrollbar { display: none; }
.ui-rcl__log:focus-visible { outline: 2px solid var(--ui-rcl-focus); outline-offset: 2px; }
.ui-rcl__turn { display: flex; flex-direction: column; min-height: 100%; animation: ui-rcl-rise 420ms var(--ui-rcl-ease) both; }
.ui-rcl__you { align-self: flex-end; max-width: 82%; padding: 8px 13px; border-radius: 16px; border-end-end-radius: 5px; background: var(--ui-rcl-subtle); overflow-wrap: anywhere; white-space: pre-wrap; }
.ui-rcl__agent { display: flex; align-items: center; gap: 8px; height: 20px; margin-top: 14px; font-size: 12.5px; line-height: 16px; }
.ui-rcl__name { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 600; color: var(--ui-rcl-ink); }
.ui-rcl__state { flex: none; color: var(--ui-rcl-muted); }
.ui-rcl__state[data-tone="alert"] { color: var(--ui-rcl-alert); }
.ui-rcl__answer { flex: 1; margin-top: 6px; padding-inline-start: 24px; overflow-wrap: anywhere; white-space: pre-wrap; color: var(--ui-rcl-ink); }
/* The steering note drops into the answer where it landed – the one motion that catches the eye */
.ui-rcl__steer { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; margin: 0 4px; padding: 0 8px 0 6px; border-radius: 999px; background: var(--ui-rcl-steer-bg); font-size: 12.5px; line-height: 20px; color: var(--ui-rcl-info); vertical-align: 1px; white-space: nowrap; animation: ui-rcl-drop 560ms var(--ui-rcl-ease) both; }
.ui-rcl__steer > span { overflow: hidden; text-overflow: ellipsis; }
.ui-rcl__caret { display: inline-block; width: 7px; height: 14px; margin-left: 2px; border-radius: 2px; background: var(--ui-rcl-ink); vertical-align: -2px; animation: ui-rcl-caret 1s ease-in-out infinite; }
.ui-rcl__cut { display: inline-block; width: 2px; height: 14px; margin-left: 3px; border-radius: 1px; background: var(--ui-rcl-faint); vertical-align: -2px; }
.ui-rcl__cut[data-tone="alert"] { background: var(--ui-rcl-alert); }
.ui-rcl__dots { display: inline-flex; gap: 4px; padding-top: 6px; }
.ui-rcl__dots > i { width: 5px; height: 5px; border-radius: 50%; background: var(--ui-rcl-faint); animation: ui-rcl-dot 1.2s ease-in-out infinite; }
.ui-rcl__dots > i:nth-child(2) { animation-delay: 0.15s; }
.ui-rcl__dots > i:nth-child(3) { animation-delay: 0.3s; }
.ui-rcl__after { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 28px; margin-top: 10px; padding-inline-start: 24px; }
.ui-rcl__note { min-width: 0; overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-rcl-muted); white-space: nowrap; text-overflow: ellipsis; animation: ui-rcl-fade 240ms ease both; }
.ui-rcl__note kbd { display: inline-block; min-width: 20px; margin-inline-end: 2px; padding: 0 4px; border-radius: 4px; background: var(--ui-rcl-subtle); box-shadow: inset 0 0 0 0.5px var(--ui-rcl-hair); font: inherit; font-size: 11px; text-align: center; }
.ui-rcl__acts { display: flex; flex: none; gap: 2px; animation: ui-rcl-fade 240ms ease both; }
.ui-rcl__act { display: inline-flex; align-items: center; gap: 5px; height: 30px; padding: 0 11px 0 9px; border-radius: 999px; font-size: 13px; font-weight: 500; color: var(--ui-rcl-muted); transition: background-color 160ms ease, color 160ms ease; }
.ui-rcl__act:hover { background: var(--ui-rcl-wash); color: var(--ui-rcl-ink); }
.ui-rcl__act[data-main] { background: var(--ui-rcl-solid); color: var(--ui-rcl-on-solid); }
.ui-rcl__act[data-main]:hover { opacity: 0.88; }
.ui-rcl__empty { display: grid; place-items: center; align-content: center; gap: 10px; height: 100%; padding: 0 24px; text-align: center; color: var(--ui-rcl-muted); }

/* ----- The composer: a white writing area on a soft tray, the queue above it ----- */
/* On the tray: the queue right on the gray, the field as a white panel */
.ui-rcl__composer { padding: 0; }
.ui-rcl__queue { display: grid; grid-template-columns: minmax(0, 1fr); max-height: 128px; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: none; padding: 2px 6px 4px; }
/* Four rows show; more scroll inside, faded at the bottom, so the composer never grows past them */
.ui-rcl__queue::-webkit-scrollbar { display: none; }
.ui-rcl__queue[data-more] { -webkit-mask: linear-gradient(#000 calc(100% - 16px), transparent); mask: linear-gradient(#000 calc(100% - 16px), transparent); }
.ui-rcl .ui-rcl__queue .ui-rcl__icon:focus-visible { outline-offset: -2px; }
.ui-rcl__queued { display: flex; align-items: center; gap: 8px; height: 30px; padding: 0 2px 0 8px; font-size: 12.5px; color: var(--ui-rcl-muted); animation: ui-rcl-rise 360ms var(--ui-rcl-ease) both; }
.ui-rcl__queued-text { flex: 1; min-width: 0; overflow: hidden; color: var(--ui-rcl-ink); white-space: nowrap; text-overflow: ellipsis; }
.ui-rcl__queued-n { flex: none; font-size: 11.5px; color: var(--ui-rcl-faint); font-variant-numeric: tabular-nums; }
.ui-rcl__icon { display: grid; flex: none; place-items: center; width: 24px; height: 24px; border-radius: 6px; color: var(--ui-rcl-muted); transition: background-color 160ms ease, color 160ms ease; }
.ui-rcl__icon:hover { background: var(--ui-rcl-wash); color: var(--ui-rcl-ink); }
/* No ring on the text field – its edge firms up instead */
.ui-rcl__write { padding: 12px 10px 10px; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-rcl-card); box-shadow: var(--ui-rcl-shadow); cursor: text; transition: box-shadow 160ms ease; }
.ui-rcl__write:focus-within { box-shadow: 0 0 0 1px var(--ui-rcl-hair), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-rcl__field { display: block; width: 100%; height: 40px; margin: 0; padding: 0 4px; border: 0; outline: 0; background: transparent; font: inherit; color: var(--ui-rcl-ink); resize: none; scrollbar-width: none; caret-color: var(--ui-rcl-blue); }
.ui-rcl__field::placeholder { color: var(--ui-rcl-faint); opacity: 1; }
.ui-rcl__tools { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 8px; }
.ui-rcl__left, .ui-rcl__right { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ui-rcl__right { flex: none; }
/* Mode: a small track with the picked one raised */
.ui-rcl__mode { display: flex; flex: none; padding: 2px; border-radius: var(--aui-radius, 7px); background: var(--ui-rcl-subtle); box-shadow: inset 0 0 0 1px var(--ui-rcl-line); }
.ui-rcl__mode > button { height: 24px; padding: 0 10px; border-radius: calc(var(--aui-radius, 7px) - 2px); font-size: 13px; font-weight: 500; color: var(--ui-rcl-muted); transition: background-color 180ms ease, color 180ms ease, box-shadow 180ms ease; }
.ui-rcl__mode > button[aria-checked="true"] { background: var(--ui-rcl-card); color: var(--ui-rcl-ink); box-shadow: var(--ui-rcl-shadow); }
.ui-rcl__mode > button:focus-visible { outline-offset: -2px; }
.ui-rcl__perm-wrap { position: relative; min-width: 0; }
.ui-rcl__perm { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; height: 28px; padding: 0 8px; border-radius: var(--aui-radius, 7px); font-size: 12.5px; color: var(--ui-rcl-muted); white-space: nowrap; transition: background-color 160ms ease, color 160ms ease, opacity 160ms ease; }
.ui-rcl__perm-label { overflow: hidden; text-overflow: ellipsis; }
.ui-rcl__perm:hover:not(:disabled), .ui-rcl__perm[aria-expanded="true"] { background: var(--ui-rcl-wash); color: var(--ui-rcl-ink); }
.ui-rcl__perm[data-tone="alert"] { color: var(--ui-rcl-alert); }
.ui-rcl__perm[data-tone="alert"]:hover:not(:disabled) { background: var(--ui-rcl-alert-soft); }
.ui-rcl__perm:disabled { opacity: 0.45; cursor: default; }
.ui-rcl__menu { position: absolute; bottom: calc(100% + 6px); inset-inline-start: 0; z-index: 5; display: grid; width: 272px; padding: 5px; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-rcl-pop); box-shadow: var(--ui-rcl-shadow-pop); transform-origin: bottom left; animation: ui-rcl-menu 180ms var(--ui-rcl-ease) both; }
.ui-rcl__item { display: flex; align-items: center; gap: 10px; padding: 7px 9px; border-radius: calc(var(--aui-radius-lg, 16px) - 5px); text-align: start; transition: background-color 120ms ease; }
.ui-rcl__item:hover, .ui-rcl__item:focus-visible { background: var(--ui-rcl-wash); }
.ui-rcl .ui-rcl__item:focus-visible { outline-offset: -2px; }
.ui-rcl__item-icon { display: grid; place-items: center; width: 16px; color: var(--ui-rcl-muted); }
.ui-rcl__item[data-tone="alert"] .ui-rcl__item-icon { color: var(--ui-rcl-alert); }
.ui-rcl__item-text { display: grid; flex: 1; min-width: 0; }
.ui-rcl__item-text > span:first-child { font-size: 13px; color: var(--ui-rcl-ink); }
.ui-rcl__item-text > span:last-child { font-size: 12px; line-height: 16px; color: var(--ui-rcl-muted); }
.ui-rcl__item-check { display: grid; place-items: center; width: 16px; color: var(--ui-rcl-ink); }
/* Context: a small ring, orange once it's nearly full */
.ui-rcl__ctx { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 6px; font-size: 12px; color: var(--ui-rcl-muted); font-variant-numeric: tabular-nums; }
.ui-rcl__ctx-track { fill: none; stroke: var(--ui-rcl-line); stroke-width: 2; }
.ui-rcl__ctx-fill { fill: none; stroke: var(--ui-rcl-muted); stroke-width: 2; stroke-linecap: round; transition: stroke-dasharray 400ms var(--ui-rcl-ease), stroke 200ms ease; }
.ui-rcl__ctx[data-high] { color: var(--ui-rcl-warn); }
.ui-rcl__ctx[data-high] .ui-rcl__ctx-fill { stroke: var(--ui-rcl-warn); }
/* Send, Stop, Queue and Steer */
.ui-rcl__round { display: grid; flex: none; place-items: center; width: 30px; height: 30px; border-radius: 50%; background: var(--ui-rcl-solid); color: var(--ui-rcl-on-solid); transition: background-color 160ms ease, opacity 160ms ease, transform 160ms var(--ui-rcl-ease); animation: ui-rcl-pop 260ms var(--ui-rcl-ease) both; }
.ui-rcl__round:active:not(:disabled) { transform: scale(0.92); }
.ui-rcl__round:disabled { background: var(--ui-rcl-wash); color: var(--ui-rcl-faint); cursor: default; }
.ui-rcl__btn { display: inline-flex; flex: none; align-items: center; gap: 5px; height: 30px; padding: 0 12px 0 10px; border-radius: 999px; font-size: 13px; font-weight: 500; color: var(--ui-rcl-muted); transition: background-color 160ms ease, color 160ms ease, opacity 160ms ease; animation: ui-rcl-pop 260ms var(--ui-rcl-ease) both; }
.ui-rcl__btn:hover { background: var(--ui-rcl-wash); color: var(--ui-rcl-ink); }
.ui-rcl__btn[data-solid] { background: var(--ui-rcl-solid); color: var(--ui-rcl-on-solid); }
.ui-rcl__btn[data-solid]:hover { opacity: 0.88; }

/* ----- Agent mark: its own 3×3 pattern in blue; a wave twinkles across it while it works ----- */
.ui-rcl__mark { display: grid; flex: none; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; place-content: center; width: 16px; height: 16px; }
.ui-rcl__mark > i { border-radius: 0.75px; background: var(--ui-rcl-mark); opacity: 0; transition: opacity 240ms ease; }
.ui-rcl__mark > i[data-on] { opacity: 1; }
.ui-rcl__mark[data-busy] > i { animation: ui-rcl-pixel 1.2s ease-in-out infinite both; }
.ui-rcl__mark[data-busy] > i:not([data-on]) { opacity: 0.16; }

@keyframes ui-rcl-pixel { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
@keyframes ui-rcl-caret { 0%, 100% { opacity: 1; } 50% { opacity: 0.25; } }
@keyframes ui-rcl-dot { 0%, 100% { opacity: 0.3; transform: translateY(0); } 50% { opacity: 1; transform: translateY(-2px); } }
@keyframes ui-rcl-drop { from { opacity: 0; transform: translateY(-10px) scale(0.92); filter: blur(3px); } }
@keyframes ui-rcl-rise { from { opacity: 0; transform: translateY(6px); filter: blur(2px); } }
@keyframes ui-rcl-fade { from { opacity: 0; } }
@keyframes ui-rcl-pop { from { opacity: 0; transform: scale(0.9); } }
@keyframes ui-rcl-menu { from { opacity: 0; transform: translateY(4px) scale(0.97); } }

/* Narrow: the permission keeps its icon, the context its ring */
@container ui-rcl (max-width: 420px) {
  .ui-rcl__perm-label, .ui-rcl__ctx > span:not(.ui-rcl__sr) { display: none; }
  .ui-rcl__log { height: 280px; padding: 14px 12px 8px; }
  .ui-rcl__answer, .ui-rcl__after { padding-inline-start: 0; }
  .ui-rcl__after { flex-wrap: wrap; }
  /* The menu hangs from the toolbar's left edge, so it never runs past the card */
  .ui-rcl__tools { position: relative; }
  .ui-rcl__perm-wrap { position: static; }
  .ui-rcl__menu { width: min(272px, calc(100cqw - 24px)); }
}

/* Touch screens have no Esc key – the hint goes, the Stop button stays */
@media (hover: none) and (pointer: coarse) {
  .ui-rcl__note[data-keys] { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-rcl *, .ui-rcl *::before, .ui-rcl *::after { animation: none !important; transition: none !important; }
}
`;
```

### Card
- Tier: Free
- File path it installs to: components/ui/card.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { Children, isValidElement, type ComponentPropsWithRef, type ElementType, type ReactNode } from "react";

/*
 * Card – a single self-contained file.
 * A white card on a gray tray, like the classic items: a header with title, quiet line and an action, the content –
 * and a footer that sits on the tray below the card. It can be a whole click target (a link or button in its title
 * covers the card) and show that it is selected with a darker tray.
 * The styles are injected below, so no extra files are needed.
 */

type CardElement = "div" | "section" | "article" | "li";

export type CardProps = ComponentPropsWithRef<"div"> & {
  /** The element it renders as – section or article for a landmark-like card, li inside a list of cards */
  as?: CardElement;
  /**
   * The whole card is a click target: it lifts on hover, and a link or button in its title (CardHeader's title)
   * covers the card – other buttons inside stay clickable on their own
   */
  interactive?: boolean;
  /** Shown as picked: a darker tray and a firmer edge. Put aria-pressed or aria-current on the title's button or link */
  selected?: boolean;
};

export function Card({ as = "div", interactive, selected, className, children, ...rest }: CardProps) {
  const Tag = (["div", "section", "article", "li"].includes(as) ? as : "div") as ElementType;
  // The footer sits on the gray tray under the white card – everything else goes inside the card
  const items = Children.toArray(children);
  const isFoot = (c: unknown) => isValidElement(c) && c.type === CardFooter;
  const main = items.filter((c) => !isFoot(c));
  const foot = items.filter(isFoot);
  return (
    <>
      {/* React 19 hoists this into <head> once, no matter how many cards render */}
      <style href="ui-card" precedence="default">
        {css}
      </style>
      <Tag
        className={["ui-crd", className].filter(Boolean).join(" ")}
        data-interactive={interactive ? "" : undefined}
        data-selected={selected ? "" : undefined}
        {...rest}
      >
        {main.length > 0 && <div className="ui-crd__card">{main}</div>}
        {foot}
      </Tag>
    </>
  );
}

export type CardHeaderProps = Omit<ComponentPropsWithRef<"div">, "title"> & {
  /** The title – text, or a link / button that makes the whole card clickable when the Card is interactive */
  title?: ReactNode;
  /** A quiet line or two under the title */
  description?: ReactNode;
  /** Something small at the start: an icon, a logo, an agent's mark */
  icon?: ReactNode;
  /** Something at the end of the title line: an icon button, a menu, a badge */
  action?: ReactNode;
  /** The title's element – h3 by default; pick the level that fits the page's outline */
  titleAs?: "h2" | "h3" | "h4" | "p";
};

export function CardHeader({ title, description, icon, action, titleAs = "h3", className, children, ...rest }: CardHeaderProps) {
  const Title = (["h2", "h3", "h4", "p"].includes(titleAs) ? titleAs : "h3") as ElementType;
  const has = (n: ReactNode) => n != null && n !== false && n !== "";
  return (
    <div className={["ui-crd__head", className].filter(Boolean).join(" ")} {...rest}>
      {has(icon) && <span className="ui-crd__icon">{icon}</span>}
      <div className="ui-crd__titles">
        {has(title) && <Title className="ui-crd__title">{title}</Title>}
        {has(description) && <p className="ui-crd__desc">{description}</p>}
        {children}
      </div>
      {has(action) && <div className="ui-crd__action">{action}</div>}
    </div>
  );
}

export type CardContentProps = ComponentPropsWithRef<"div">;

export function CardContent({ className, ...rest }: CardContentProps) {
  return <div className={["ui-crd__body", className].filter(Boolean).join(" ")} {...rest} />;
}

export type CardFooterProps = ComponentPropsWithRef<"div">;

/** A row on the tray under the card: a status or meta on the start, buttons on the end (give the first button margin-inline-start: auto). Put it directly inside Card */
export function CardFooter({ className, ...rest }: CardFooterProps) {
  return <div className={["ui-crd__foot", className].filter(Boolean).join(" ")} {...rest} />;
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors as variables – override them on .ui-crd (see Theming in the docs) */
.ui-crd {
  --ui-crd-tray: var(--aui-subtle, #f0f0f0);
  --ui-crd-tray-selected: #e6e6e6;
  --ui-crd-surface: var(--aui-surface, #ffffff);
  --ui-crd-strong: var(--aui-ink, #171717);
  --ui-crd-ink: var(--aui-ink, #404040);
  --ui-crd-muted: var(--aui-muted, #6b6b6b);
  --ui-crd-faint: #8f8f8f;
  --ui-crd-line: var(--aui-border, #ececec);
  --ui-crd-line-strong: var(--aui-border-strong, #d9d9d9);
  --ui-crd-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-crd-line), 0 1px 2px rgba(0, 0, 0, 0.04));
  --ui-crd-shadow-hover: 0 0 0 1px var(--ui-crd-line-strong), 0 2px 6px -1px rgba(0, 0, 0, 0.08);
  --ui-crd-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-crd-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  --ui-crd-pad: 16px;

  position: relative;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  min-width: 0;
  margin: 0;
  padding: 4px;
  border-radius: var(--ui-crd-radius);
  background: var(--ui-crd-tray);
  color: var(--ui-crd-ink);
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  line-height: 20px;
  text-align: start;
  list-style: none;
  -webkit-font-smoothing: antialiased;
  transition: background-color 160ms ease;
}
.ui-crd *, .ui-crd *::before, .ui-crd *::after { box-sizing: border-box; }

/* The white card on the tray */
.ui-crd__card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
  padding: var(--ui-crd-pad);
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-crd-surface);
  box-shadow: var(--ui-crd-shadow);
  transition: box-shadow 160ms ease;
}

/* ----- Header: icon · title and quiet line · action ----- */
.ui-crd__head { display: flex; align-items: flex-start; gap: 12px; min-width: 0; }
.ui-crd__icon { display: flex; flex: none; align-items: center; justify-content: center; min-width: 20px; min-height: 20px; color: var(--ui-crd-muted); }
.ui-crd__icon > svg { display: block; width: 16px; height: 16px; }
.ui-crd__titles { display: grid; flex: 1; gap: 2px; min-width: 0; }
.ui-crd__title { margin: 0; font-size: 14px; line-height: 20px; font-weight: 500; letter-spacing: -0.01em; color: var(--ui-crd-strong); overflow-wrap: anywhere; }
.ui-crd__desc { margin: 0; font-size: 13px; line-height: 20px; color: var(--ui-crd-muted); overflow-wrap: anywhere; }
/* The action sits on the title's line, centred on it – a 32px button reaches 6px above and below */
.ui-crd__action { display: flex; flex: none; align-items: center; gap: 4px; height: 20px; }

/* ----- Content ----- */
.ui-crd__body { min-width: 0; overflow-wrap: anywhere; }

/* ----- Footer on the tray: text lines up with the card's text, a 32px button sits 6px from the tray's edges ----- */
.ui-crd__foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-width: 0;
  min-height: 40px;
  padding-block: 4px 0;
  padding-inline: var(--ui-crd-pad) 2px;
  font-size: 12.5px;
  line-height: 18px;
  color: var(--ui-crd-faint);
}
/* A footer alone, without a card above it */
.ui-crd__foot:first-child { padding-block: 0; }

/* ----- Interactive: the whole card is a click target ----- */
.ui-crd[data-interactive] { cursor: pointer; }
.ui-crd[data-interactive]:hover .ui-crd__card { box-shadow: var(--ui-crd-shadow-hover); }
/* The title's link or button reads like the title and stretches over the whole card */
.ui-crd[data-interactive] .ui-crd__title :is(a, button) {
  margin: 0;
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  color: inherit;
  text-align: inherit;
  text-decoration: none;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}
.ui-crd[data-interactive] .ui-crd__title :is(a, button)::after {
  content: "";
  position: absolute;
  inset: 0;
  z-index: 0;
  border-radius: var(--ui-crd-radius);
}
/* Other controls in the card stay clickable above the stretched title */
.ui-crd[data-interactive] :is(a, button, input, select, textarea, label, summary, [tabindex]):not(.ui-crd__title *) {
  position: relative;
  z-index: 1;
}
/* The ring goes around the whole tray, not the title text */
.ui-crd[data-interactive] .ui-crd__title :is(a, button):focus-visible { outline: none; }
.ui-crd[data-interactive] .ui-crd__title :is(a, button):focus-visible::after {
  outline: 2px solid var(--ui-crd-focus);
  outline-offset: 2px;
}

/* ----- Selected: a darker tray and a firmer edge, no colored ring ----- */
.ui-crd[data-selected] { background: var(--ui-crd-tray-selected); }
.ui-crd[data-selected] .ui-crd__card { box-shadow: 0 0 0 1px var(--ui-crd-line-strong), 0 1px 2px rgba(0, 0, 0, 0.04); }

/* Touch screens: no hover lift that sticks after a tap */
@media (hover: none) {
  .ui-crd[data-interactive]:hover:not([data-selected]) .ui-crd__card { box-shadow: var(--ui-crd-shadow); }
}
@media (prefers-reduced-motion: reduce) {
  .ui-crd, .ui-crd__card { transition: none; }
}
/* Windows high contrast: shadows are dropped – a border keeps the card's edge */
@media (forced-colors: active) {
  .ui-crd__card { border: 1px solid CanvasText; }
  .ui-crd[data-selected] { outline: 2px solid Highlight; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-crd {
  --ui-crd-tray: var(--aui-subtle, #111113);
  --ui-crd-tray-selected: #26262a;
  --ui-crd-surface: var(--aui-surface, #19191b);
  --ui-crd-strong: var(--aui-ink, #ededed);
  --ui-crd-ink: var(--aui-ink, #c8c8cc);
  --ui-crd-muted: var(--aui-muted, #a1a1a6);
  --ui-crd-faint: #8b8b92;
  --ui-crd-line: var(--aui-border, #2a2a2e);
  --ui-crd-line-strong: var(--aui-border-strong, #3a3a40);
  --ui-crd-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-crd-line));
  --ui-crd-shadow-hover: 0 0 0 1px var(--ui-crd-line-strong), 0 2px 6px rgba(0, 0, 0, 0.4);
  --ui-crd-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Code Block
- Tier: Free
- File path it installs to: components/ui/code-block.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";

/*
 * Code Block – a single self-contained file.
 * Code on a white card inside a light-gray tray: the tray carries the file name (or the language) and a copy button
 * that turns into a check for a moment. Optional line numbers that stay put while long lines scroll sideways, highlighted lines,
 * wrapping instead of scrolling, and a max height after which the code scrolls inside.
 * A tiny built-in colorizer for TypeScript / JavaScript, JSON, Bash and Python – no highlighter to install;
 * every other language is shown as plain text.
 * The styles are injected below, so no extra files are needed.
 */

export type CodeBlockProps = {
  /** The code – copied exactly as given */
  code: string;
  /** ts, tsx, js, jsx, json, bash, sh, python … – colors the code when known, otherwise plain text */
  language?: string;
  /** Shown in the header, e.g. "agent.config.ts" – without it the header names the language */
  filename?: string;
  /** Numbers in front of every line, they stay in place while the code scrolls sideways */
  showLineNumbers?: boolean;
  /** Lines to mark, counted from 1 – e.g. [3, 4, 5] */
  highlightLines?: number[];
  /** Long lines wrap instead of scrolling sideways */
  wrap?: boolean;
  /** After this height the code scrolls inside, e.g. 320 or "40vh" */
  maxHeight?: number | string;
  /** The copy button in the header */
  copyable?: boolean;
  /** Called after the code was copied – e.g. for a toast */
  onCopy?: (code: string) => void;
  className?: string;
  style?: CSSProperties;
};

type Kind = "com" | "str" | "kw" | "num" | "lit" | "fn" | "key" | "var";
type Token = [Kind | null, string];

export function CodeBlock({
  code,
  language,
  filename,
  showLineNumbers = false,
  highlightLines,
  wrap = false,
  maxHeight,
  copyable = true,
  onCopy,
  className,
  style,
}: CodeBlockProps) {
  // One trailing newline is how files end – it shouldn't show as an empty last line
  const source = typeof code === "string" ? code : code == null ? "" : String(code);
  const shown = source.replace(/\r\n?/g, "\n").replace(/\n$/, "");
  const lang = resolve(language);
  const lines = useMemo(() => toLines(tokenize(shown, lang)), [shown, lang]);
  const marked = useMemo(() => new Set(Array.isArray(highlightLines) ? highlightLines : []), [highlightLines]);
  const label = filename || languageName(language);

  const scroller = useRef<HTMLDivElement>(null);
  const [scrolls, setScrolls] = useState(false);
  const [copied, setCopied] = useState(false);

  // A scrolling block is reachable by Tab, so keyboard users can scroll it with the arrow keys
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const check = () => setScrolls(el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  }, [shown, wrap, maxHeight, showLineNumbers]);

  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 1400);
    return () => window.clearTimeout(t);
  }, [copied]);

  const copy = () =>
    copyText(source).then((ok) => {
      if (!ok) return;
      setCopied(true);
      onCopy?.(source);
    });

  const header = !!label || copyable;
  const digits = String(lines.length).length;

  return (
    <figure
      className={["ui-code", className].filter(Boolean).join(" ")}
      data-wrap={wrap || undefined}
      data-numbers={showLineNumbers || undefined}
      style={{ ...style, ["--ui-code-digits" as string]: digits }}
    >
      {/* React 19 hoists this into <head> once, no matter how many blocks render */}
      <style href="ui-code-block" precedence="default">
        {css}
      </style>
      {header && (
        <figcaption className="ui-code__head">
          <span className="ui-code__label" dir="auto" title={label || undefined}>
            {label}
          </span>
          {copyable && (
            <button
              type="button"
              className="ui-code__copy"
              data-copied={copied || undefined}
              aria-label={copied ? "Copied" : "Copy code"}
              title={copied ? "Copied" : "Copy code"}
              onClick={copy}
            >
              <svg className="ui-code__copy-icon" viewBox="0 0 16 16" aria-hidden="true">
                <rect x="5.5" y="5.5" width="8.5" height="8.5" rx="2" />
                <path d="M10.5 3.75v-.25A1.5 1.5 0 0 0 9 2H3.5A1.5 1.5 0 0 0 2 3.5V9a1.5 1.5 0 0 0 1.5 1.5h.25" />
              </svg>
              <svg className="ui-code__copy-done" viewBox="0 0 16 16" aria-hidden="true">
                <path d="M3.5 8.4 6.6 11.3 12.5 4.9" />
              </svg>
            </button>
          )}
        </figcaption>
      )}
      {/* Screen readers hear the copy – the button's new name alone isn't announced */}
      {copyable && (
        <span className="ui-code__sr" role="status">
          {copied ? "Copied" : ""}
        </span>
      )}
      <div
        ref={scroller}
        className="ui-code__scroll"
        style={maxHeight != null ? { maxHeight } : undefined}
        tabIndex={scrolls ? 0 : undefined}
        role={scrolls ? "region" : undefined}
        aria-label={scrolls ? `${label || "Code"}, code` : undefined}
      >
        <pre className="ui-code__pre" dir="ltr">
          <code className="ui-code__code">
            {lines.map((line, i) => (
              <span key={i} className="ui-code__line" data-marked={marked.has(i + 1) || undefined}>
                {showLineNumbers && (
                  <span className="ui-code__ln" aria-hidden="true">
                    {i + 1}
                  </span>
                )}
                <span className="ui-code__text">
                  {line.map(([kind, text], j) =>
                    kind ? (
                      <span key={j} className={`ui-code__t-${kind}`}>
                        {text}
                      </span>
                    ) : (
                      text
                    ),
                  )}
                </span>
              </span>
            ))}
          </code>
        </pre>
      </div>
    </figure>
  );
}

/* ---------- The colorizer ---------- */

type Lang = "js" | "json" | "bash" | "python";

const ALIASES: Record<string, Lang> = {
  ts: "js", tsx: "js", typescript: "js", js: "js", jsx: "js", javascript: "js", mjs: "js", cjs: "js",
  json: "json", jsonc: "json",
  bash: "bash", sh: "bash", shell: "bash", zsh: "bash", console: "bash",
  python: "python", py: "python",
};

const NAMES: Record<string, string> = {
  ts: "TypeScript", typescript: "TypeScript", tsx: "TSX", js: "JavaScript", javascript: "JavaScript", jsx: "JSX",
  mjs: "JavaScript", cjs: "JavaScript", json: "JSON", jsonc: "JSON", bash: "Bash", sh: "Shell", shell: "Shell",
  zsh: "Zsh", console: "Terminal", python: "Python", py: "Python",
};

const resolve = (language?: string): Lang | null => (language ? ALIASES[language.toLowerCase()] ?? null : null);
const languageName = (language?: string) => (language ? NAMES[language.toLowerCase()] ?? language : "");

const END = "(?![\\s\\S])";
const BLOCK_COMMENT = `\\/\\*[\\s\\S]*?(?:\\*\\/|${END})`;

/** Each language: [kind, pattern] in order – at one spot the first that matches wins */
const RULES: Record<Lang, [Kind, string][]> = {
  js: [
    ["com", `\\/\\/[^\\n]*|${BLOCK_COMMENT}`],
    ["str", `"(?:[^"\\\\\\n]|\\\\.)*"?|'(?:[^'\\\\\\n]|\\\\.)*'?|\`(?:[^\`\\\\]|\\\\[\\s\\S])*\`?`],
    ["num", `\\b0[xXbBoO][\\da-fA-F_]+n?\\b|\\b\\d[\\d_]*(?:\\.\\d+)?(?:[eE][+-]?\\d+)?n?\\b`],
    ["lit", `\\b(?:true|false|null|undefined|NaN|Infinity)\\b`],
    [
      "kw",
      `\\b(?:abstract|as|async|await|break|case|catch|class|const|continue|debugger|declare|default|delete|do|else|enum|export|extends|finally|for|from|function|if|implements|import|in|instanceof|interface|keyof|let|new|of|private|protected|public|readonly|return|satisfies|static|super|switch|this|throw|try|type|typeof|var|void|while|with|yield)\\b`,
    ],
    ["fn", `(?<![\\w$])[A-Za-z_$][\\w$]*(?=\\s*\\()`],
  ],
  json: [
    ["com", `\\/\\/[^\\n]*|${BLOCK_COMMENT}`],
    ["key", `"(?:[^"\\\\\\n]|\\\\.)*"(?=\\s*:)`],
    ["str", `"(?:[^"\\\\\\n]|\\\\.)*"?`],
    ["num", `-?\\b\\d+(?:\\.\\d+)?(?:[eE][+-]?\\d+)?\\b`],
    ["lit", `\\b(?:true|false|null)\\b`],
  ],
  bash: [
    ["com", `(?<![^\\s;|&(])#[^\\n]*`],
    ["str", `"(?:[^"\\\\]|\\\\[\\s\\S])*"?|'[^']*'?`],
    ["var", `\\$\\{[^}\\n]*\\}?|\\$[A-Za-z_]\\w*|\\$[0-9@#?*$!-]`],
    ["kw", `\\b(?:if|then|else|elif|fi|for|in|do|done|while|until|case|esac|function|return|export|local|readonly|unset|exit)\\b`],
    // The command: the first word of a line or after a pipe, ;, && or $( – but not NAME=value
    ["fn", `(?<=^[ \\t]*|[|;&(][ \\t]*)[A-Za-z_.\\/~][\\w.\\/~+-]*(?![\\w=])`],
  ],
  python: [
    ["com", `#[^\\n]*`],
    [
      "str",
      `(?:\\b[rRbBuUfF]{1,2})?(?:"""[\\s\\S]*?(?:"""|${END})|'''[\\s\\S]*?(?:'''|${END})|"(?:[^"\\\\\\n]|\\\\.)*"?|'(?:[^'\\\\\\n]|\\\\.)*'?)`,
    ],
    ["fn", `@[A-Za-z_][\\w.]*`],
    ["num", `\\b0[xXoObB][\\da-fA-F_]+\\b|\\b\\d[\\d_]*(?:\\.\\d+)?(?:[eE][+-]?\\d+)?j?\\b`],
    ["lit", `\\b(?:True|False|None|self|cls)\\b`],
    [
      "kw",
      `\\b(?:and|as|assert|async|await|break|case|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|match|nonlocal|not|or|pass|raise|return|try|while|with|yield)\\b`,
    ],
    ["fn", `\\b[A-Za-z_]\\w*(?=\\s*\\()`],
  ],
};

const compiled = new Map<Lang, { re: RegExp; kinds: Kind[] }>();
function grammar(lang: Lang) {
  let g = compiled.get(lang);
  if (!g) {
    const rules = RULES[lang];
    g = { re: new RegExp(rules.map(([, p]) => `(${p})`).join("|"), "gm"), kinds: rules.map(([k]) => k) };
    compiled.set(lang, g);
  }
  return g;
}

function tokenize(text: string, lang: Lang | null): Token[] {
  if (!lang || !text) return [[null, text]];
  const { re, kinds } = grammar(lang);
  re.lastIndex = 0;
  const out: Token[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (!m[0]) {
      re.lastIndex++;
      continue;
    }
    if (m.index > last) out.push([null, text.slice(last, m.index)]);
    const group = m.findIndex((g, i) => i > 0 && g !== undefined);
    out.push([kinds[group - 1] ?? null, m[0]]);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push([null, text.slice(last)]);
  return out;
}

/** Splits the tokens into lines – a comment or string that runs over several lines keeps its color on each */
function toLines(tokens: Token[]): Token[][] {
  const lines: Token[][] = [[]];
  for (const [kind, text] of tokens) {
    text.split("\n").forEach((part, i) => {
      if (i) lines.push([]);
      if (part) lines[lines.length - 1].push([kind, part]);
    });
  }
  return lines;
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Older browsers and non-secure contexts
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.cssText = "position:fixed;opacity:0;pointer-events:none";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    area.remove();
    return ok;
  }
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors as variables – override them on .ui-code (see Theming in the docs) */
.ui-code {
  --ui-code-tray: var(--aui-subtle, #f4f4f4);
  --ui-code-bg: var(--aui-surface, #ffffff);
  --ui-code-line: var(--aui-border, #e7e7e7);
  --ui-code-ink: var(--aui-ink, #171717);
  --ui-code-muted: var(--aui-muted, #737373);
  --ui-code-faint: #b4b4b4;
  --ui-code-icon: var(--aui-muted, #8a8a8a);
  --ui-code-wash: rgba(0, 0, 0, 0.05);
  --ui-code-mark: rgba(0, 96, 226, 0.06);
  --ui-code-mark-edge: rgba(0, 96, 226, 0.5);
  --ui-code-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-code-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  --ui-code-mono: var(--aui-font-mono, ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace);
  --ui-code-r: calc(var(--aui-radius, 10px) + 2px);
  --ui-code-pad: 3px;
  /* Tokens */
  --ui-code-com: #9a9a9a;
  --ui-code-str: #0b8576;
  --ui-code-kw: #8a35d6;
  --ui-code-num: #b25e00;
  --ui-code-lit: #b25e00;
  --ui-code-fn: #1f63c9;
  --ui-code-key: #171717;
  --ui-code-var: #1f63c9;

  box-sizing: border-box;
  position: relative;
  display: flex;
  flex-direction: column;
  min-width: 0;
  margin: 0;
  padding: var(--ui-code-pad);
  border-radius: var(--ui-code-r);
  background: var(--ui-code-tray);
  color: var(--ui-code-ink);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13.5px;
  line-height: 20px;
  -webkit-font-smoothing: antialiased;
}
.ui-code *, .ui-code *::before, .ui-code *::after { box-sizing: border-box; }

/* Header on the tray: the name on the left, copy on the right – the button as far from the right edge as from the top */
.ui-code__head {
  display: flex;
  flex: none;
  align-items: center;
  gap: 8px;
  height: 32px;
  padding: 0 3px 0 13px;
}
.ui-code__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  font-size: 12.5px;
  line-height: 16px;
  font-weight: 500;
  color: var(--ui-code-muted);
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ui-code__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

/* Copy: a ghost button on the tray; the copy glyph blurs into a check */
.ui-code__copy {
  all: unset;
  position: relative;
  display: grid;
  flex: none;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: calc(var(--ui-code-r) - 5px);
  color: var(--ui-code-icon);
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 160ms ease, color 160ms ease;
}
.ui-code__copy svg {
  position: absolute;
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.4;
  stroke-linecap: round;
  stroke-linejoin: round;
  transition: opacity 200ms ease, transform 320ms var(--ui-code-ease), filter 200ms ease;
}
.ui-code__copy-icon rect { fill: none; stroke: currentColor; }
.ui-code__copy .ui-code__copy-done { opacity: 0; transform: scale(0.6); filter: blur(2px); stroke-width: 1.7; }
.ui-code__copy[data-copied] { color: var(--ui-code-ink); }
.ui-code__copy[data-copied] .ui-code__copy-icon { opacity: 0; transform: scale(0.6); filter: blur(2px); }
.ui-code__copy[data-copied] .ui-code__copy-done { opacity: 1; transform: none; filter: none; }
.ui-code__copy:focus-visible { outline: 2px solid var(--ui-code-focus); outline-offset: 2px; }
@media (hover: hover) {
  .ui-code__copy:hover { background: var(--ui-code-wash); color: var(--ui-code-ink); }
}

/* The white card with the code: scrolls sideways (or wraps) and, past maxHeight, down – never wider than its container */
.ui-code__scroll {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  overscroll-behavior-x: contain;
  border-radius: calc(var(--ui-code-r) - var(--ui-code-pad));
  background: var(--ui-code-bg);
  box-shadow: 0 0 0 1px var(--ui-code-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  scrollbar-width: thin;
  scrollbar-color: rgba(0, 0, 0, 0.18) transparent;
}
.ui-code__scroll:focus-visible { outline: 2px solid var(--ui-code-focus); outline-offset: -2px; }
.ui-code__pre {
  margin: 0;
  padding: 12px 0;
  font-family: var(--ui-code-mono);
  font-size: 12.5px;
  line-height: 20px;
  color: var(--ui-code-ink);
  tab-size: 2;
  text-align: left;
}
.ui-code__code { display: block; width: max-content; min-width: 100%; font: inherit; }
.ui-code[data-wrap] .ui-code__code { width: auto; }

.ui-code__line { display: flex; min-height: 20px; padding: 0 16px; }
.ui-code__text { flex: 1 0 auto; white-space: pre; }
.ui-code[data-wrap] .ui-code__text { flex: 1 1 auto; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.ui-code__line[data-marked] { background: var(--ui-code-mark); box-shadow: inset 2px 0 0 var(--ui-code-mark-edge); }

/* Line numbers stay in place while long lines scroll sideways */
.ui-code[data-numbers] .ui-code__line { padding-left: 0; }
.ui-code__ln {
  position: sticky;
  left: 0;
  z-index: 1;
  flex: none;
  min-width: calc(var(--ui-code-digits, 2) * 1ch + 32px);
  padding: 0 14px 0 18px;
  background: var(--ui-code-bg);
  color: var(--ui-code-faint);
  text-align: right;
  font-variant-numeric: tabular-nums;
  -webkit-user-select: none;
  user-select: none;
}
.ui-code__line[data-marked] .ui-code__ln {
  background: linear-gradient(var(--ui-code-mark), var(--ui-code-mark)), var(--ui-code-bg);
  box-shadow: inset 2px 0 0 var(--ui-code-mark-edge);
  color: var(--ui-code-muted);
}

.ui-code__t-com { color: var(--ui-code-com); }
.ui-code__t-str { color: var(--ui-code-str); }
.ui-code__t-kw { color: var(--ui-code-kw); }
.ui-code__t-num { color: var(--ui-code-num); }
.ui-code__t-lit { color: var(--ui-code-lit); }
.ui-code__t-fn { color: var(--ui-code-fn); }
.ui-code__t-key { color: var(--ui-code-key); }
.ui-code__t-var { color: var(--ui-code-var); }

/* Touch screens: a bigger hit area around the copy button, the look stays */
@media (pointer: coarse) {
  .ui-code__copy::after { content: ""; position: absolute; inset: -5px; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-code__copy, .ui-code__copy svg { transition: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-code {
  --ui-code-tray: var(--aui-subtle, #1d1d20);
  --ui-code-bg: var(--aui-surface, #161618);
  --ui-code-line: var(--aui-border, rgba(255, 255, 255, 0.1));
  --ui-code-ink: var(--aui-ink, #ededed);
  --ui-code-muted: var(--aui-muted, #8b8b92);
  --ui-code-faint: #55555b;
  --ui-code-icon: var(--aui-muted, #8b8b92);
  --ui-code-wash: rgba(255, 255, 255, 0.07);
  --ui-code-mark: rgba(77, 141, 255, 0.1);
  --ui-code-mark-edge: rgba(77, 141, 255, 0.6);
  --ui-code-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-code-com: #6e6e75;
  --ui-code-str: var(--aui-teal, #4fc3b4);
  --ui-code-kw: #cfaef5;
  --ui-code-num: var(--aui-orange, #f2a15c);
  --ui-code-lit: var(--aui-orange, #f2a15c);
  --ui-code-fn: #7cb4ff;
  --ui-code-key: #ededed;
  --ui-code-var: #7cb4ff;
}
:where(.dark, [data-theme="dark"]) .ui-code__scroll { box-shadow: 0 0 0 1px var(--ui-code-line); scrollbar-color: rgba(255, 255, 255, 0.2) transparent; }
`;
```

### Commit Trail
- Tier: Pro
- File path it installs to: components/ui/commit-trail.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";

/*
 * Commit Trail – a branch's history as one quiet trail, in a single self-contained file.
 * Agent Trail's trail, for history: one line per commit with Agent Trail's marker – a tinted disc whose check draws
 * itself, joined by a line that is blue between commits that are in – the message, a colored tag for the kind of
 * change and how long ago. Who wrote it shows when you open a commit (an agent with its pixel mark), together with the
 * hash and Copy, what it changed and the rest of the message. A merge folds the branch it brought in – open it and
 * that branch's commits bend off the trail as small dots. While an agent commits, its marker turns and "Committing"
 * shimmers; when it lands, the check draws itself and the line fills.
 * Classic style: a gray tray with the trail on a white card inside, as in Agent Trail.
 * The styles are injected below, so no extra files are needed.
 */

export type TrailAuthor = {
  name: string;
  /** An AI agent – drawn with its pixel mark instead of initials */
  agent?: boolean;
  /** An agent's color (its mark) – one agent alone is blue */
  color?: string;
  /** A person's picture – an <img>, round; initials without it */
  avatar?: ReactNode;
};

export type TrailCommit = {
  /** The commit hash – the first 7 characters show */
  id: string;
  message: string;
  author: TrailAuthor;
  /** Written together with – an agent next to a person (or a person next to an agent) */
  coAuthor?: TrailAuthor;
  /** When – ms (Date.now()), a Date or ISO text; any other text is shown as it is */
  time?: number | Date | string;
  /** A tag or release – a small chip after the message */
  tag?: string;
  /** What kind of change – a colored tag on the right: feat, fix, refactor, perf, docs, test, chore, release, merge, or your own */
  kind?: string;
  files?: number;
  added?: number;
  removed?: number;
  /** More of the message – shown when the commit is open */
  body?: string;
  /** A merge: the commits of the branch it brought in, newest first – they fold under it */
  commits?: TrailCommit[];
  /** Still being written – an agent at work; it lands when you drop this */
  pending?: boolean;
};

export type CommitTrailLabels = {
  title: string;
  empty: string;
  committing: string;
  untitled: string;
  copy: string;
  copied: string;
  with: string;
  now: string;
  switchBranch: string;
  /** What a name in a message is, in its hover card */
  file: string;
  branch: string;
  /** "12 commits" in the header, "3 commits" on a merge */
  commits: (n: number) => string;
  /** "6 files" */
  files: (n: number) => string;
  /** The live region – "Claude committed: Fix …" */
  landed: (who: string, message: string) => string;
};

export type CommitTrailProps = {
  commits: TrailCommit[];
  /** Branches to switch between – the switcher shows with two or more */
  branches?: string[];
  branch?: string;
  defaultBranch?: string;
  onBranchChange?: (branch: string) => void;
  /** Which commit is open – one at a time */
  open?: string | null;
  defaultOpen?: string | null;
  onOpenChange?: (id: string | null) => void;
  /** Which merges show their branch's commits */
  expanded?: string[];
  defaultExpanded?: string[];
  onExpandedChange?: (ids: string[]) => void;
  /** Older commits exist – the trail runs on past the last one */
  hasMore?: boolean;
  /** The list scrolls past this height (px) */
  maxHeight?: number;
  /** Dates are written in this locale – set it with your labels */
  locale?: string;
  /** The kinds' names and colors – add your own or rename one: { feat: { label: "New" }, ui: { label: "UI", color: "#ee3e9e" } } */
  kinds?: Record<string, { label?: string; color?: string }>;
  /** More about a name in a message, for its hover card – { "queue.ts": "src/webhooks/queue.ts", "invoice-pdf": "3 commits by Tomás and Claude" } */
  refs?: Record<string, string>;
  labels?: Partial<CommitTrailLabels>;
  className?: string;
};

/** The kinds that come with it – each has its own color variable (--ui-cmt-kind-feat …), in light and dark */
const KINDS: Record<string, string> = {
  feat: "Feature",
  fix: "Fix",
  refactor: "Refactor",
  perf: "Perf",
  docs: "Docs",
  test: "Tests",
  chore: "Chore",
  release: "Release",
  merge: "Merge",
};

const defaults: CommitTrailLabels = {
  title: "Commits",
  empty: "No commits yet",
  committing: "Committing",
  untitled: "No message",
  copy: "Copy hash",
  copied: "Copied",
  with: "with",
  now: "now",
  switchBranch: "Switch branch",
  file: "File",
  branch: "Branch",
  commits: (n) => `${n} ${n === 1 ? "commit" : "commits"}`,
  files: (n) => `${n} ${n === 1 ? "file" : "files"}`,
  landed: (who, message) => `${who} committed: ${message}`,
};

/* ---------- Helpers ---------- */

const stamp = (t: TrailCommit["time"]) => {
  if (t instanceof Date) return t.getTime();
  if (typeof t === "number") return Number.isFinite(t) ? t : NaN;
  if (typeof t === "string" && /^\d{4}-\d{2}-\d{2}/.test(t)) return Date.parse(t);
  return NaN;
};

/** 4m, 2h, 3d, 1w, 5mo, 2y – text that isn't a date is shown as it is */
function ago(t: TrailCommit["time"], now: number, nowLabel: string) {
  const at = stamp(t);
  if (Number.isNaN(at)) return typeof t === "string" ? t : "";
  const s = Math.max(0, (now - at) / 1000);
  if (s < 45) return nowLabel;
  const m = Math.round(s / 60);
  if (m < 60) return `${Math.max(1, m)}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h`;
  const d = Math.floor(h / 24);
  if (d < 7) return `${d}d`;
  if (d < 30) return `${Math.floor(d / 7)}w`;
  if (d < 365) return `${Math.floor(d / 30)}mo`;
  return `${Math.floor(d / 365)}y`;
}

const when = (t: TrailCommit["time"], locale: string) => {
  const at = stamp(t);
  if (Number.isNaN(at)) return typeof t === "string" ? t : "";
  return new Date(at).toLocaleString(locale, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
};


const count = (n: unknown) => (typeof n === "number" && Number.isFinite(n) && n >= 0 ? Math.round(n) : null);
const fmt = (n: number) => n.toLocaleString("en-US");

const clean = (commits: unknown, depth = 0): TrailCommit[] =>
  (Array.isArray(commits) ? commits : [])
    .filter((c): c is TrailCommit => !!c && typeof c === "object" && typeof (c as TrailCommit).id === "string" && !!(c as TrailCommit).id)
    .map((c) => ({
      ...c,
      message: String(c.message ?? "").replace(/\s+/g, " ").trim(),
      author: c.author && typeof c.author === "object" ? { ...c.author, name: String(c.author.name ?? "").trim() } : { name: "" },
      // One level of branches – a branch inside a branch shows flat
      commits: depth === 0 ? clean(c.commits, 1) : undefined,
    }));

/** The time now, every 30 seconds – "now" turns into "1m" on its own */
/** Touch screens get taller rows – the same media query the styles use */
const TOUCH = "(hover: none) and (pointer: coarse)";
function useTouch() {
  const [touch, setTouch] = useState(false);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia(TOUCH);
    const on = () => setTouch(mq.matches);
    on();
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return touch;
}

function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(id);
  }, []);
  return now;
}

/* ---------- Pieces ---------- */

/** An agent's own 3×3 pattern, mirrored left to right, from its name – never fewer than five squares */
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

/** An agent's pixel mark in its color – the same one as in Collaboration Stream */
function Mark({ who }: { who: TrailAuthor }) {
  return (
    <span className="ui-cmt__mark" style={who.color ? ({ "--ui-cmt-mark": who.color } as CSSProperties) : undefined} aria-hidden="true">
      {pattern(who.name || "agent").map((on, i) => (
        <i key={i} data-on={on ? "" : undefined} />
      ))}
    </span>
  );
}

/** A name in an open commit – an agent's pixel mark before it, or your own icon or symbol for a person */
function Name({ who }: { who: TrailAuthor }) {
  return (
    <span className="ui-cmt__name">
      {who.agent ? <Mark who={who} /> : who.avatar ? <span className="ui-cmt__icon" aria-hidden="true">{who.avatar}</span> : null}
      {who.name || "—"}
    </span>
  );
}

/** The marker on the trail, as in Agent Trail: a tinted disc whose check draws itself – a turning arc while it's written */
function Marker({ pending }: { pending?: boolean }) {
  if (pending)
    return (
      <span className="ui-cmt__marker" data-kind="running" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <circle className="ui-cmt__track" cx="8" cy="8" r="6.25" />
          <circle className="ui-cmt__arc" cx="8" cy="8" r="6.25" pathLength={40} />
        </svg>
      </span>
    );
  return (
    <span className="ui-cmt__marker" data-kind="done" aria-hidden="true">
      <svg viewBox="0 0 16 16" width="16" height="16">
        <path d="M5 8.3L7 10.2L11 6" pathLength={1} />
      </svg>
    </span>
  );
}

/** A colored tag for the kind of change – the built-in ones have their own color, your own kinds bring theirs (gray without) */
function Kind({ kind, kinds }: { kind: string; kinds?: Record<string, { label?: string; color?: string }> }) {
  const key = kind.trim().toLowerCase();
  const own = kinds?.[key];
  const label = own?.label ?? KINDS[key] ?? kind;
  const color = own?.color ?? (KINDS[key] ? `var(--ui-cmt-kind-${key})` : "var(--ui-cmt-muted)");
  return (
    <span className="ui-cmt__kind" title={label} style={{ "--ui-cmt-k": color } as CSSProperties}>
      <bdi>{label}</bdi>
    </span>
  );
}

const Icon = ({ d, size = 14 }: { d: string[]; size?: number }) => (
  <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {d.map((p) => (
      <path key={p} d={p} />
    ))}
  </svg>
);
/* Hugeicons Free (MIT): copy-01, tick-02, arrow-down-01 */
const COPY = [
  "M7.5 14.5C7.5 11.2002 7.5 9.55025 8.52513 8.52513C9.55025 7.5 11.2002 7.5 14.5 7.5C17.7998 7.5 19.4497 7.5 20.4749 8.52513C21.5 9.55025 21.5 11.2002 21.5 14.5C21.5 17.7998 21.5 19.4497 20.4749 20.4749C19.4497 21.5 17.7998 21.5 14.5 21.5C11.2002 21.5 9.55025 21.5 8.52513 20.4749C7.5 19.4497 7.5 17.7998 7.5 14.5Z",
  "M7.5 16.5C6.10355 16.5 5.40533 16.5 4.84402 16.3036C3.83866 15.9518 3.0482 15.1613 2.69641 14.156C2.5 13.5947 2.5 12.8964 2.5 11.5V9.5C2.5 6.20017 2.5 4.55025 3.52513 3.52513C4.55025 2.5 6.20017 2.5 9.5 2.5H11.5C12.8964 2.5 13.5947 2.5 14.156 2.69641C15.1613 3.0482 15.9518 3.83866 16.3036 4.84402C16.5 5.40533 16.5 6.10355 16.5 7.5",
];
const TICK = ["M5 14L8.5 17.5L19 6.5"];
/* Hugeicons Free (MIT): git-branch, file-01 – for names in a message */
const BRANCH = ["M7 19H13C15.8284 19 17.2426 19 18.1213 18.1213C19 17.2426 19 15.8284 19 13V10M19 10C19.7002 10 21.0085 11.9943 21.5 12.5M19 10C18.2998 10 16.9915 11.9943 16.5 12.5", "M5 7L5 17", "M7 5a2 2 0 1 1-4 0a2 2 0 1 1 4 0", "M21 5a2 2 0 1 1-4 0a2 2 0 1 1 4 0", "M7 19a2 2 0 1 1-4 0a2 2 0 1 1 4 0"];
const FILE = [
  "M8 7L16 7",
  "M8 11L12 11",
  "M13 21.5V21C13 18.1716 13 16.7574 13.8787 15.8787C14.7574 15 16.1716 15 19 15H19.5M20 13.3431V10C20 6.22876 20 4.34315 18.8284 3.17157C17.6569 2 15.7712 2 12 2C8.22877 2 6.34315 2 5.17157 3.17157C4 4.34314 4 6.22876 4 10L4 14.5442C4 17.7892 4 19.4117 4.88607 20.5107C5.06508 20.7327 5.26731 20.9349 5.48933 21.1139C6.58831 22 8.21082 22 11.4558 22C12.1614 22 12.5141 22 12.8372 21.886C12.9044 21.8623 12.9702 21.835 13.0345 21.8043C13.3436 21.6564 13.593 21.407 14.0919 20.9081L18.8284 16.1716C19.4065 15.5935 19.6955 15.3045 19.8478 14.9369C20 14.5694 20 14.1606 20 13.3431Z",
];

/** A message as text – `names` lose their backticks (titles, screen readers) */
const plain = (message: string) => message.replace(/`([^`]+)`/g, "$1");

/**
 * A message, with each `name` in backticks as a light chip: a file (it has an extension) with the file icon, anything
 * else – a branch – with the branch icon
 */
const isFile = (name: string) => /\.[a-z0-9]{1,6}$/i.test(name);

function Message({ text, onHover }: { text: string; onHover?: (name: string, el: HTMLElement | null) => void }) {
  const parts = text.split(/`([^`]+)`/g);
  return (
    <>
      {parts.map((part, i) =>
        i % 2 ? (
          <span
            key={i}
            className="ui-cmt__ref"
            onPointerEnter={(e) => e.pointerType === "mouse" && onHover?.(part, e.currentTarget)}
            onPointerLeave={() => onHover?.(part, null)}
          >
            <Icon d={isFile(part) ? FILE : BRANCH} size={11} />
            <span className="ui-cmt__ref-name">{part}</span>
          </span>
        ) : (
          part
        ),
      )}
    </>
  );
}
const CHEVRON = ["M18 9.00005C18 9.00005 13.5811 15 12 15C10.4188 15 6 9 6 9"];

/* ---------- Component ---------- */

export function CommitTrail({
  commits,
  branches,
  branch: branchProp,
  defaultBranch,
  onBranchChange,
  open: openProp,
  defaultOpen = null,
  onOpenChange,
  expanded: expandedProp,
  defaultExpanded = [],
  onExpandedChange,
  hasMore = false,
  maxHeight,
  locale = "en-US",
  kinds,
  refs,
  labels: labelsProp,
  className,
}: CommitTrailProps) {
  const labels: CommitTrailLabels = { ...defaults, ...labelsProp };
  const list = clean(commits);
  const uid = useId();
  const now = useNow();
  const touch = useTouch();
  const rootRef = useRef<HTMLDivElement>(null);

  // A name in a message: after a short rest on it, a small card about it floats above – in the top layer, so no row,
  // card or scroller cuts it
  const [tip, setTip] = useState<{ name: string; el: HTMLElement } | null>(null);
  // The light runs up the trail into a commit being written – only over the last stretch, from the newest commit that
  // is in; every line between two checks stays blue
  const sparkRows = (i: number) => {
    let k = 0;
    for (let j = i + 1; j < list.length && k < 1; j++) {
      k++;
      const x = list[j];
      if (x.pending || (x.commits?.length && expanded.includes(x.id)) || openId === x.id) break;
    }
    return k;
  };
  const tipTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const hover = (name: string, el: HTMLElement | null) => {
    clearTimeout(tipTimer.current);
    if (!el) return setTip(null);
    tipTimer.current = setTimeout(() => setTip({ name, el }), 400);
  };
  useEffect(() => () => clearTimeout(tipTimer.current), []);

  const [openState, setOpenState] = useState<string | null>(defaultOpen);
  const openId = openProp !== undefined ? openProp : openState;
  const setOpen = (id: string | null) => {
    if (openProp === undefined) setOpenState(id);
    onOpenChange?.(id);
  };

  const [expandedState, setExpandedState] = useState<string[]>(defaultExpanded);
  const expanded = expandedProp ?? expandedState;
  const toggle = (id: string) => {
    const next = expanded.includes(id) ? expanded.filter((x) => x !== id) : [...expanded, id];
    if (expandedProp === undefined) setExpandedState(next);
    onExpandedChange?.(next);
  };

  const branchList = (branches ?? []).filter((b) => typeof b === "string" && b);
  const [branchState, setBranchState] = useState(defaultBranch ?? branchList[0] ?? "");
  const branch = branchProp ?? branchState;
  const pickBranch = (b: string) => {
    if (branchProp === undefined) setBranchState(b);
    onBranchChange?.(b);
  };

  // Which commits were there from the start – rows that come later slide in; a commit that lands is announced.
  // Another branch is a new list, not new commits.
  const seen = useRef<Set<string> | null>(null);
  const shown = useRef(branch);
  const known = shown.current === branch ? seen.current : null;
  const [announce, setAnnounce] = useState("");
  const settled = useRef(new Map<string, boolean>());
  useEffect(() => {
    const before = settled.current;
    const first = seen.current === null || shown.current !== branch;
    shown.current = branch;
    seen.current = new Set([...(first ? [] : (seen.current ?? [])), ...list.map((c) => c.id)]);
    const landed = list.find((c, i) => !c.pending && (before.get(c.id) === true || (!first && !before.has(c.id) && i === 0)));
    settled.current = new Map(list.map((c) => [c.id, !!c.pending]));
    if (first || !landed) return;
    setAnnounce(labels.landed(landed.author.name, plain(landed.message) || labels.untitled));
  });

  // The open commit went away: close it
  const all = list.flatMap((c) => [c, ...(c.commits ?? [])]);
  useEffect(() => {
    if (openId && !all.some((c) => c.id === openId && !c.pending)) setOpen(null);
  });

  // ↑ ↓ Home End between the rows you can see, Esc closes what's open
  const rows = () => [...(rootRef.current?.querySelectorAll<HTMLButtonElement>("[data-cmt-row]") ?? [])].filter((el) => !el.closest("[inert]"));
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, close?: () => void) => {
    const visible = rows();
    const i = visible.indexOf(e.currentTarget);
    let to = -1;
    if (e.key === "ArrowDown") to = Math.min(visible.length - 1, i + 1);
    else if (e.key === "ArrowUp") to = Math.max(0, i - 1);
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = visible.length - 1;
    else if (e.key === "Escape" && close) {
      e.preventDefault();
      close();
      return;
    }
    if (to < 0) return;
    e.preventDefault();
    visible[to]?.focus();
  };

  const total = all.filter((c) => !c.pending).length;
  const style = maxHeight ? ({ "--ui-cmt-max": `${maxHeight}px` } as CSSProperties) : undefined;

  return (
    <>
      <style href="ui-commit-trail" precedence="default">
        {css}
      </style>
      <div ref={rootRef} className={["ui-cmt", className].filter(Boolean).join(" ")} data-open={openId ? "" : undefined}>
        <div className="ui-cmt__card">
        <div className="ui-cmt__head">
          {branchList.length > 1 ? (
            <BranchMenu branches={branchList} branch={branch} onPick={pickBranch} label={labels.switchBranch} />
          ) : (
            <span className="ui-cmt__branch" data-static="">
              <span className="ui-cmt__branch-name" dir="auto">
                {branch || labels.title}
              </span>
            </span>
          )}
          <span className="ui-cmt__count" dir="auto">
            {labels.commits(total)}
          </span>
        </div>
        {list.length ? null : <p className="ui-cmt__empty">{labels.empty}</p>}
        <div className="ui-cmt__scroll" style={style} hidden={!list.length}>
          <ol className="ui-cmt__list" aria-label={branch ? `${labels.title} – ${branch}` : labels.title} data-more={hasMore || undefined}>
            {list.map((c, i, all) => {
              const subs = c.commits ?? [];
              const isMerge = subs.length > 0;
              const isOpen = openId === c.id && !c.pending && !isMerge;
              const isExpanded = isMerge && expanded.includes(c.id);
              const enter = !!known && !known.has(c.id);
              // The trail above and below the marker – blue between two commits that are in, gray next to one still written
              const prev = list[i - 1];
              const next = list[i + 1];
              // As in Agent Trail, the light runs on a gray line: the stretch it climbs stays gray while the commit is being
              // written, and fills blue when it lands
              const p = all.findIndex((x) => x.pending);
              const reach = p >= 0 ? sparkRows(p) : 0;
              const climbs = (j: number) => p >= 0 && j >= p && j < p + reach;
              const lineIn = !prev ? undefined : prev.pending || c.pending || climbs(i - 1) ? "off" : "on";
              const lineOut = !next && !hasMore ? undefined : c.pending || next?.pending || climbs(i) ? "off" : "on";
              const name = c.author.name || "—";
              const by = c.coAuthor ? `${name} ${labels.with} ${c.coAuthor.name}` : name;
              const sub = `${uid}-${i}`;

              const body = (
                <>
                  <Marker pending={c.pending} />
                  {/* Text in its own direction (<bdi>), the spacing in the list's – so a right-to-left list keeps its gaps */}
                  <span className="ui-cmt__msg" title={plain(c.message) || labels.untitled} data-untitled={c.message ? undefined : ""}>
                    <bdi>{c.message ? <Message text={c.message} onHover={hover} /> : c.pending ? labels.committing : labels.untitled}</bdi>
                  </span>
                  <span className="ui-cmt__sr">{` – ${by}`}</span>
                  {c.tag ? (
                    <span className="ui-cmt__tag" title={c.tag}>
                      <bdi>{c.tag}</bdi>
                    </span>
                  ) : null}
                  {isMerge ? (
                    <>
                      <span className="ui-cmt__fold">
                        <Icon d={CHEVRON} size={12} />
                      </span>
                      <span className="ui-cmt__sr">{`, ${labels.commits(subs.length)}`}</span>
                    </>
                  ) : null}
                  {c.kind && !c.pending ? <Kind kind={c.kind} kinds={kinds} /> : null}
                  <span className="ui-cmt__time">
                    <bdi>{c.pending ? <span className="ui-cmt__status">{labels.committing}</span> : ago(c.time, now, labels.now)}</bdi>
                  </span>
                </>
              );

              return (
                <li
                  key={c.id}
                  className="ui-cmt__item"
                  data-in={lineIn}
                  data-out={lineOut}
                  data-open={isOpen || undefined}
                  data-expanded={isExpanded || undefined}
                  data-pending={c.pending || undefined}
                  data-enter={enter || undefined}
                  style={{ "--ui-cmt-i": Math.min(i, 12) } as CSSProperties}
                >
                  {c.pending ? <Spark rows={sparkRows(i)} row={touch ? ROW_TOUCH : ROW} /> : null}
                  {c.pending ? (
                    <div className="ui-cmt__row" role="group" aria-label={`${name}: ${labels.committing} – ${plain(c.message)}`} title={by}>
                      {body}
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="ui-cmt__row"
                      data-cmt-row=""
                      title={by}
                      aria-expanded={isMerge ? isExpanded : isOpen}
                      aria-controls={sub}
                      onClick={() => (isMerge ? toggle(c.id) : setOpen(isOpen ? null : c.id))}
                      onKeyDown={(e) => onKey(e, isMerge ? (isExpanded ? () => toggle(c.id) : undefined) : isOpen ? () => setOpen(null) : undefined)}
                    >
                      {body}
                    </button>
                  )}
                  {isMerge ? (
                    <>
                      <span className="ui-cmt__wire" aria-hidden="true">
                        <svg className="ui-cmt__bend" viewBox="0 0 28 14" width="28" height="14">
                          <path d={`M${X} 0 C${X} 8 ${XS} 6 ${XS} 14`} />
                        </svg>
                        <span className="ui-cmt__spine" />
                        <svg className="ui-cmt__bend ui-cmt__bend--in" viewBox="0 0 28 14" width="28" height="14">
                          <path d={`M${XS} 0 C${XS} 8 ${X} 6 ${X} 14`} />
                        </svg>
                      </span>
                      <div className="ui-cmt__subs" id={sub} data-open={isExpanded || undefined} inert={!isExpanded || undefined}>
                        <ul className="ui-cmt__sublist" aria-label={plain(c.message) || labels.commits(subs.length)}>
                          {subs.map((s, k) => {
                            const sOpen = openId === s.id;
                            const sName = s.author.name || "—";
                            const sBy = s.coAuthor ? `${sName} ${labels.with} ${s.coAuthor.name}` : sName;
                            return (
                              <li key={s.id} className="ui-cmt__sub" data-open={sOpen || undefined}>
                                <button
                                  type="button"
                                  className="ui-cmt__subrow"
                                  data-cmt-row=""
                                  title={sBy}
                                  aria-expanded={sOpen}
                                  aria-controls={`${sub}-${k}`}
                                  onClick={() => setOpen(sOpen ? null : s.id)}
                                  onKeyDown={(e) => onKey(e, sOpen ? () => setOpen(null) : undefined)}
                                >
                                  <span className="ui-cmt__dot" aria-hidden="true" />
                                  <span className="ui-cmt__submsg" title={plain(s.message) || labels.untitled} data-untitled={s.message ? undefined : ""}>
                                    <bdi>{s.message ? <Message text={s.message} onHover={hover} /> : labels.untitled}</bdi>
                                  </span>
                                  <span className="ui-cmt__sr">{` – ${sBy}`}</span>
                                  {s.kind ? <Kind kind={s.kind} kinds={kinds} /> : null}
                                  <span className="ui-cmt__detail">
                                    <bdi>{ago(s.time, now, labels.now)}</bdi>
                                  </span>
                                </button>
                                <Details id={`${sub}-${k}`} commit={s} open={sOpen} labels={labels} locale={locale} nested />
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    </>
                  ) : c.pending ? null : (
                    <Details id={sub} commit={c} open={isOpen} labels={labels} locale={locale} />
                  )}
                </li>
              );
            })}
          </ol>
        </div>
        </div>
        {tip ? <RefCard name={tip.name} anchor={tip.el} detail={refs?.[tip.name]} labels={labels} onGone={() => setTip(null)} /> : null}
        <span className="ui-cmt__sr" role="status" aria-live="polite">
          {announce}
        </span>
      </div>
    </>
  );
}

/**
 * The light, as in Agent Trail: one line that fades from full at the front to nothing at the back – thin slices along
 * the trail, each a little fainter than the one ahead, all moving together. It runs up from the commits below into the
 * one being written, again and again, over the stretch of trail that stays gray until it lands – and that marker
 * rings as it arrives.
 */
const SLICES = 14;
const SLICE = 2;
function Spark({ rows, row }: { rows: number; row: number }) {
  if (rows < 1) return null;
  // From the k-th commit's marker below, straight up to the bottom edge of this one's
  const len = rows * row - 8;
  const d = `M${X} ${len} V0`;
  return (
    <svg className="ui-cmt__spark" viewBox={`0 0 28 ${len}`} width="28" height={len} aria-hidden="true" style={{ "--len": len, "--tail": SLICES * SLICE } as CSSProperties}>
      {Array.from({ length: SLICES }, (_, i) => (
        <path key={i} d={d} className="ui-cmt__slice" style={{ "--k": (SLICES - i) * SLICE, opacity: (i + 1) / SLICES, strokeDasharray: `${SLICE} 9999` } as CSSProperties} />
      ))}
    </svg>
  );
}

/** The tooltip over a name in a message: its icon and name, and more about it when you gave some – else what it is */
function RefCard({ name, anchor, detail, labels, onGone }: { name: string; anchor: HTMLElement; detail?: string; labels: CommitTrailLabels; onGone: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number; below: boolean } | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    try {
      el.showPopover?.();
    } catch {
      /* no popover support – it shows in place */
    }
    const r = anchor.getBoundingClientRect();
    const h = el.offsetHeight;
    const w = el.offsetWidth;
    const below = r.top - h - 8 < 4;
    const left = Math.min(Math.max(r.left + r.width / 2 - w / 2, 8), window.innerWidth - w - 8);
    setPlace({ left, top: below ? r.bottom + 6 : r.top - h - 6, below });
    // Scrolling moves the name away from it: close
    const gone = () => onGone();
    window.addEventListener("scroll", gone, true);
    return () => {
      window.removeEventListener("scroll", gone, true);
      try {
        el.hidePopover?.();
      } catch {
        /* already gone */
      }
    };
  }, [anchor]); // eslint-disable-line react-hooks/exhaustive-deps
  const file = isFile(name);
  return (
    <div
      ref={ref}
      popover="manual"
      className="ui-cmt__card-tip"
      data-below={place?.below || undefined}
      style={{ left: place?.left ?? -9999, top: place?.top ?? -9999, visibility: place ? undefined : "hidden" }}
      aria-hidden="true"
    >
      <span className="ui-cmt__tip-icon">
        <Icon d={file ? FILE : BRANCH} size={12} />
      </span>
      <span className="ui-cmt__tip-name">{name}</span>
      <span className="ui-cmt__tip-detail" dir="auto">
        {detail || (file ? labels.file : labels.branch)}
      </span>
    </div>
  );
}

/** A commit, opened under its row: who and when, the hash with Copy, what it changed, the rest of its message */
function Details({ id, commit: c, open, labels, locale, nested }: { id: string; commit: TrailCommit; open: boolean; labels: CommitTrailLabels; locale: string; nested?: boolean }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1600);
    return () => clearTimeout(t);
  }, [copied]);
  const copy = () => {
    navigator.clipboard?.writeText(c.id).then(
      () => setCopied(true),
      () => undefined,
    );
  };
  const files = count(c.files);
  const added = count(c.added);
  const removed = count(c.removed);
  const date = when(c.time, locale);
  const body = typeof c.body === "string" ? c.body.trim() : "";

  return (
    <div className="ui-cmt__details" id={id} data-open={open || undefined} data-nested={nested || undefined} inert={!open || undefined}>
      <div className="ui-cmt__details-in">
        <div className="ui-cmt__info">
          <p className="ui-cmt__line">
            <span className="ui-cmt__by" dir="auto">
              <Name who={c.author} />
              {c.coAuthor ? <span className="ui-cmt__with">{` ${labels.with} `}</span> : null}
              {c.coAuthor ? <Name who={c.coAuthor} /> : null}
            </span>
            {date ? (
              <>
                <span className="ui-cmt__sep" aria-hidden="true">
                  ·
                </span>
                <span className="ui-cmt__date" dir="auto">
                  {date}
                </span>
              </>
            ) : null}
          </p>
          <p className="ui-cmt__line">
            <code className="ui-cmt__hash" title={c.id}>
              {c.id.slice(0, 7)}
            </code>
            <button type="button" className="ui-cmt__copy" aria-label={copied ? labels.copied : labels.copy} title={copied ? labels.copied : labels.copy} onClick={copy} data-done={copied || undefined}>
              <Icon d={copied ? TICK : COPY} size={13} />
            </button>
            {files !== null ? (
              <>
                <span className="ui-cmt__sep" aria-hidden="true">
                  ·
                </span>
                <span>{labels.files(files)}</span>
              </>
            ) : null}
            {added !== null || removed !== null ? (
              <span className="ui-cmt__diff" dir="ltr">
                {added !== null ? <span className="ui-cmt__add">+{fmt(added)}</span> : null}
                {removed !== null ? <span className="ui-cmt__del">−{fmt(removed)}</span> : null}
              </span>
            ) : null}
          </p>
          {body ? (
            <p className="ui-cmt__body" dir="auto">
              {body}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
}

/** The header's branch switcher: the branch's name, and a menu of the others */
function BranchMenu({ branches, branch, onPick, label }: { branches: string[]; branch: string; onPick: (b: string) => void; label: string }) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();
  const items = () => [...(menu.current?.querySelectorAll<HTMLButtonElement>("[role=menuitemradio]") ?? [])];

  useLayoutEffect(() => {
    if (!open) return;
    const all = items();
    (all.find((b) => b.getAttribute("aria-checked") === "true") ?? all[0])?.focus({ preventScroll: true });
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!menu.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);

  const close = (focus = true) => {
    setOpen(false);
    if (focus) btn.current?.focus();
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const all = items();
    const i = all.indexOf(document.activeElement as HTMLButtonElement);
    const go = (n: number) => {
      e.preventDefault();
      all[(n + all.length) % all.length]?.focus();
    };
    if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(all.length - 1);
    else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === "Tab") close(false);
  };

  return (
    <span className="ui-cmt__switch">
      <button
        ref={btn}
        type="button"
        className="ui-cmt__branch"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={id}
        aria-label={`${label}: ${branch}`}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
      >
        <span className="ui-cmt__branch-name" dir="auto">
          {branch}
        </span>
        <span className="ui-cmt__chev">
          <Icon d={CHEVRON} size={12} />
        </span>
      </button>
      {open ? (
        <div ref={menu} id={id} className="ui-cmt__menu" role="menu" aria-label={label} onKeyDown={onKey}>
          {branches.map((b) => (
            <button
              key={b}
              type="button"
              role="menuitemradio"
              aria-checked={b === branch}
              className="ui-cmt__option"
              tabIndex={-1}
              onClick={() => {
                onPick(b);
                close();
              }}
            >
              <span className="ui-cmt__option-name" dir="auto" title={b}>
                {b}
              </span>
              {b === branch ? (
                <span className="ui-cmt__option-tick">
                  <Icon d={TICK} size={14} />
                </span>
              ) : null}
            </button>
          ))}
        </div>
      ) : null}
    </span>
  );
}

/* ---------- Styles ---------- */

/** Rows are fixed, so the trail is drawn from them: a commit, a branch's commit */
const ROW = 32;
const SUB = 24;
const ROW_TOUCH = 40;
const SUB_TOUCH = 28;
/** The trail's center and the branch's line, from the row's 8px edge – as in Agent Trail */
const X = 9;
const XS = 21;

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-cmt (e.g. --ui-cmt-accent: #ee3e9e and --ui-cmt-wash for a pink trail) */
.ui-cmt {
  --ui-cmt-card: var(--aui-surface, #ffffff);
  --ui-cmt-strong: var(--aui-ink, #000000);
  --ui-cmt-ink: var(--aui-ink, rgba(0, 0, 0, 0.88));
  --ui-cmt-text: var(--aui-muted, rgba(0, 0, 0, 0.61));
  --ui-cmt-muted: var(--aui-muted, rgba(0, 0, 0, 0.45));
  --ui-cmt-faint: var(--aui-placeholder, rgba(0, 0, 0, 0.27));
  --ui-cmt-line: var(--aui-border-strong, rgba(0, 0, 0, 0.1));
  --ui-cmt-divider: var(--aui-border, rgba(0, 0, 0, 0.06));
  --ui-cmt-hover: var(--aui-subtle, rgba(0, 0, 0, 0.035));
  --ui-cmt-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-cmt-accent: var(--aui-blue, #0190fe);
  --ui-cmt-wash: color-mix(in srgb, var(--aui-blue, #0190fe) 12%, transparent);
  /* The light, as in Agent Trail – the accent on the gray line – and one loop of it */
  --ui-cmt-spark: var(--ui-cmt-accent);
  --ui-cmt-loop: 2400ms;
  /* The tooltip over a name: dark, as tooltips are */
  --ui-cmt-tip: rgba(24, 24, 27, 0.94);
  --ui-cmt-tip-ink: #ffffff;
  --ui-cmt-logo-edge: var(--aui-border, rgba(0, 0, 0, 0.08));
  --ui-cmt-logo-shadow: rgba(0, 0, 0, 0.08);
  --ui-cmt-mark: rgba(0, 96, 226, 0.78);
  --ui-cmt-green: var(--aui-green, #12a150);
  --ui-cmt-red: var(--aui-red, #f04438);
  /* The kinds of change – one color each, for the tags on the right */
  --ui-cmt-kind-feat: var(--aui-green, #12a150);
  --ui-cmt-kind-fix: var(--aui-orange, #e8730c);
  --ui-cmt-kind-refactor: var(--aui-violet, #7c4dff);
  --ui-cmt-kind-perf: var(--aui-teal, #0e9f8e);
  --ui-cmt-kind-docs: var(--aui-blue, #0a84ff);
  --ui-cmt-kind-test: #b8860b;
  --ui-cmt-kind-chore: rgba(0, 0, 0, 0.5);
  --ui-cmt-kind-release: var(--aui-pink, #e0388f);
  --ui-cmt-kind-merge: var(--aui-indigo, #5b5bd6);
  --ui-cmt-shadow: 0 0 0 0.5px var(--aui-border, rgba(0, 0, 0, 0.06)), 0 1px 1px -1px rgba(0, 0, 0, 0.1), 0 1px 2px 0 rgba(0, 0, 0, 0.05);
  --ui-cmt-menu-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 4px 12px -2px rgba(0, 0, 0, 0.1), 0 12px 32px -8px rgba(0, 0, 0, 0.12);
  --ui-cmt-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  /* Row heights – the trail and the branch line are drawn from them */
  --ui-cmt-row: ${ROW}px;
  --ui-cmt-sub: ${SUB}px;
  position: relative;
  display: block;
  box-sizing: border-box;
  width: 100%;
  max-width: 440px;
  padding: 4px 8px 10px;
  border-radius: calc(var(--aui-radius-lg, 10px) + 2px);
  background: var(--ui-cmt-card);
  box-shadow: var(--aui-shadow-card, var(--ui-cmt-shadow));
  container-type: inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  line-height: 20px;
  font-weight: 400;
  color: var(--ui-cmt-ink);
  text-align: start;
  -webkit-font-smoothing: antialiased;
}
.ui-cmt *, .ui-cmt *::before, .ui-cmt *::after { box-sizing: border-box; }
.ui-cmt :is(ol, ul, p) { margin: 0; padding: 0; list-style: none; }
.ui-cmt svg { display: block; flex: none; }
.ui-cmt__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

/* ----- Header: the branch, and how many commits ----- */
.ui-cmt__head { display: flex; align-items: center; gap: 12px; height: 36px; margin: 0 -8px; padding: 0 16px; }
.ui-cmt__switch { position: relative; display: flex; flex: 1; min-width: 0; }
.ui-cmt__branch { display: inline-flex; align-items: center; gap: 4px; min-width: 0; max-width: 100%; margin: 0; padding: 0; border: 0; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: none; font: inherit; font-weight: 500; color: var(--ui-cmt-strong); cursor: pointer; -webkit-tap-highlight-color: transparent; }

.ui-cmt__branch[data-static] { flex: 1; cursor: default; }
button.ui-cmt__branch:hover .ui-cmt__chev, .ui-cmt__branch[aria-expanded="true"] .ui-cmt__chev { color: var(--ui-cmt-text); }
.ui-cmt__branch:focus-visible { outline: 2px solid var(--ui-cmt-focus); outline-offset: 2px; }
.ui-cmt__branch-name { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-cmt__chev { display: grid; color: var(--ui-cmt-faint); transition: rotate 200ms var(--ui-cmt-ease); }
.ui-cmt__branch[aria-expanded="true"] .ui-cmt__chev { rotate: 180deg; }
.ui-cmt__count { flex: none; font-size: 12px; line-height: 16px; color: var(--ui-cmt-muted); font-variant-numeric: tabular-nums; }

/* The branch menu: a small floating card under the switcher */
.ui-cmt__menu { position: absolute; z-index: 5; top: calc(100% + 4px); inset-inline-start: 0; display: grid; width: max-content; min-width: 180px; max-width: 280px; max-height: 260px; overflow: auto; padding: 4px; border-radius: calc(var(--aui-radius-lg, 10px) + 2px); background: var(--ui-cmt-card); box-shadow: var(--ui-cmt-menu-shadow); transform-origin: top left; animation: ui-cmt-menu 180ms var(--ui-cmt-ease) both; }
.ui-cmt:dir(rtl) .ui-cmt__menu { transform-origin: top right; }
.ui-cmt__option { display: flex; align-items: center; gap: 8px; min-width: 0; height: 30px; margin: 0; padding: 0 8px; border: 0; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: none; font: inherit; color: var(--ui-cmt-ink); text-align: start; cursor: pointer; }
.ui-cmt__option:hover { background: var(--ui-cmt-hover); }
.ui-cmt__option:focus-visible { outline: 2px solid var(--ui-cmt-focus); outline-offset: -2px; }
.ui-cmt__option-name { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-cmt__option-tick { display: grid; color: var(--ui-cmt-accent); }

.ui-cmt__empty { padding: 8px 10px 6px; font-size: 12px; line-height: 16px; color: var(--ui-cmt-muted); }
.ui-cmt__scroll[hidden] { display: none; }
.ui-cmt__list { padding-top: 2px; }
.ui-cmt__scroll { max-height: var(--ui-cmt-max, none); overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; }

/* ----- The trail, as in Agent Trail: half a line above the marker, half below – blue between commits that are in ----- */
.ui-cmt__item { position: relative; }
.ui-cmt__item::before, .ui-cmt__item::after { content: ""; position: absolute; inset-inline-start: calc(8px + ${X}px - 0.75px); width: 1.5px; background: var(--ui-cmt-line); transition: background-color 400ms ease, opacity 420ms var(--ui-cmt-ease); }
.ui-cmt__item::before { top: 0; height: calc(var(--ui-cmt-row) / 2 - 8px); }
.ui-cmt__item::after { top: calc(var(--ui-cmt-row) / 2 + 8px); bottom: 0; }
.ui-cmt__item:not([data-in])::before, .ui-cmt__item:not([data-out])::after { visibility: hidden; }
.ui-cmt__item[data-in="on"]::before, .ui-cmt__item[data-out="on"]::after { background: var(--ui-cmt-accent); }
/* A merge opened: the straight line steps aside for the branch, which bends back onto the trail */
.ui-cmt__item[data-expanded]::after { opacity: 0; }
/* Older commits below: the trail fades out */
.ui-cmt__list[data-more] { padding-bottom: 14px; }
.ui-cmt__list[data-more] > .ui-cmt__item:last-child::after { bottom: -14px; -webkit-mask: linear-gradient(#000 calc(100% - 24px), transparent); mask: linear-gradient(#000 calc(100% - 24px), transparent); }

/* ----- A commit: its author on the trail, the message, how long ago ----- */
.ui-cmt__row {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  width: 100%;
  height: var(--ui-cmt-row);
  margin: 0;
  padding: 0 8px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 5px) + 1px);
  background: none;
  font: inherit;
  color: inherit;
  text-align: inherit;
}
button.ui-cmt__row { cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 140ms ease; }
button.ui-cmt__row:hover, .ui-cmt__item[data-open] > .ui-cmt__row { background: var(--ui-cmt-hover); }
.ui-cmt__row:focus-visible { outline: 2px solid var(--ui-cmt-focus); outline-offset: -2px; }
/* Markers, 16px – as in Agent Trail */
.ui-cmt__marker { position: relative; display: grid; flex: none; place-items: center; width: 18px; height: 16px; margin-inline-end: 14px; }
.ui-cmt__marker::before { content: ""; position: absolute; inset-inline-start: ${X - 8}px; width: 16px; height: 16px; border-radius: 50%; transition: background-color 300ms ease; }
.ui-cmt__marker > svg { position: relative; }
.ui-cmt__marker :is(path, circle) { fill: none; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
/* In: a tinted disc, the check draws itself */
.ui-cmt__marker[data-kind="done"]::before { background: var(--ui-cmt-wash); animation: ui-cmt-pop 380ms var(--ui-cmt-ease) both; }
.ui-cmt__marker[data-kind="done"] path { stroke: var(--ui-cmt-accent); stroke-width: 1.7; stroke-dasharray: 1; animation: ui-cmt-draw 360ms 120ms var(--ui-cmt-ease) both; }
/* Being written: a faint ring with an arc going round */
.ui-cmt__marker[data-kind="running"]::before { background: var(--ui-cmt-card); }
.ui-cmt__track { stroke: var(--ui-cmt-wash); }
/* The light arrives: the marker being written rings once, each loop */
.ui-cmt__marker[data-kind="running"]::after { content: ""; position: absolute; inset-inline-start: ${X - 8}px; width: 16px; height: 16px; border-radius: 50%; box-shadow: 0 0 0 1.5px var(--ui-cmt-accent); opacity: 0; }
.ui-cmt__spark ~ .ui-cmt__row .ui-cmt__marker[data-kind="running"]::after { animation: ui-cmt-ring var(--ui-cmt-loop) ease-out infinite; }
/* The light: up the trail into the commit being written, behind the markers */
.ui-cmt__spark { position: absolute; z-index: 1; top: calc(var(--ui-cmt-row) / 2 + 8px); inset-inline-start: 8px; overflow: visible; pointer-events: none; }
.ui-cmt__slice { fill: none; stroke: var(--ui-cmt-spark); stroke-width: 1.5; stroke-linecap: butt; animation: ui-cmt-run var(--ui-cmt-loop) linear infinite; }
.ui-cmt:dir(rtl) .ui-cmt__spark { scale: -1 1; }
.ui-cmt__arc { stroke: var(--ui-cmt-accent); stroke-dasharray: 12 28; transform-origin: 8px 8px; animation: ui-cmt-spin 900ms linear infinite; }
.ui-cmt__msg { flex: 0 1 auto; min-width: 0; margin-inline-end: 16px; overflow: hidden; color: var(--ui-cmt-text); transition: color 300ms ease; white-space: nowrap; text-overflow: ellipsis; text-align: match-parent; }
/* Commits read quiet, as Agent Trail's done steps – the one being written and the one you opened read dark */
.ui-cmt__item:is([data-pending], [data-open]) > .ui-cmt__row .ui-cmt__msg { color: var(--ui-cmt-ink); }
.ui-cmt__msg[data-untitled], .ui-cmt__submsg[data-untitled] { color: var(--ui-cmt-faint) !important; }
.ui-cmt__tag { flex: none; max-width: 88px; height: 18px; margin-inline: 0 10px; padding: 0 6px; overflow: hidden; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: var(--ui-cmt-hover); font-size: 11px; font-weight: 500; line-height: 18px; color: var(--ui-cmt-text); white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
/* A merge: a chevron after the message, shown on hover – it folds the branch's commits open */
.ui-cmt__fold { display: grid; flex: none; margin-inline-start: 4px; color: var(--ui-cmt-faint); opacity: 0; transition: opacity 140ms ease; }
.ui-cmt__row:is(:hover, :focus-visible) .ui-cmt__fold { opacity: 1; }
.ui-cmt__fold > svg { rotate: -90deg; transition: rotate 200ms var(--ui-cmt-ease); }
.ui-cmt:dir(rtl) .ui-cmt__fold > svg { rotate: 90deg; }
.ui-cmt__item[data-expanded] .ui-cmt__fold > svg { rotate: 0deg; }
/* A branch or file named in a message: a very light chip with its icon */
/* Inline, so a long message is cut inside the chip ("proration.t…") instead of dropping it */
.ui-cmt__ref { display: inline; margin: 0 1px; padding: 2px 5px 2px 4px; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: var(--ui-cmt-hover); box-shadow: inset 0 0 0 0.5px var(--ui-cmt-divider); font-family: var(--aui-mono, ui-monospace, "SF Mono", Menlo, Consolas, monospace); font-size: 11px; line-height: 16px; color: var(--ui-cmt-text); -webkit-box-decoration-break: clone; box-decoration-break: clone; }
.ui-cmt__ref > svg { display: inline-block; margin-inline-end: 3px; vertical-align: -1.5px; color: var(--ui-cmt-faint); }
.ui-cmt__ref-name { white-space: nowrap; }
.ui-cmt__ref { cursor: default; transition: background-color 140ms ease, box-shadow 140ms ease; }
.ui-cmt__ref:hover { background: color-mix(in srgb, var(--ui-cmt-strong) 6%, transparent); box-shadow: inset 0 0 0 0.5px var(--ui-cmt-line); }
/* Its tooltip: one compact dark line, in the top layer */
.ui-cmt__card-tip { position: fixed; inset: auto; z-index: 50; display: flex; align-items: center; gap: 5px; width: max-content; max-width: 320px; height: 24px; margin: 0; padding: 0 8px 0 7px; border: 0; border-radius: calc(var(--aui-radius-sm, 5px) + 2px); background: var(--ui-cmt-tip); box-shadow: 0 2px 8px rgba(0, 0, 0, 0.16); color: var(--ui-cmt-tip-ink); font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); font-size: 11px; line-height: 16px; text-align: start; white-space: nowrap; -webkit-font-smoothing: antialiased; pointer-events: none; overflow: hidden; animation: ui-cmt-tip 140ms var(--ui-cmt-ease) both; }
.ui-cmt__card-tip[data-below] { animation-name: ui-cmt-tip-below; }
.ui-cmt__tip-icon { display: grid; flex: none; color: color-mix(in srgb, var(--ui-cmt-tip-ink) 60%, transparent); }
.ui-cmt__tip-name { flex: none; font-family: var(--aui-mono, ui-monospace, "SF Mono", Menlo, Consolas, monospace); font-weight: 500; }
.ui-cmt__tip-detail { min-width: 0; overflow: hidden; color: color-mix(in srgb, var(--ui-cmt-tip-ink) 62%, transparent); text-overflow: ellipsis; }
.ui-cmt__sub .ui-cmt__ref { padding-block: 1px; font-size: 10.5px; }
/* The kind of change: a colored tag on the right, before the time */
.ui-cmt__kind { flex: none; max-width: 96px; height: 20px; margin-inline-start: auto; padding: 0 7px; overflow: hidden; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: color-mix(in srgb, var(--ui-cmt-k) 12%, transparent); font-size: 11px; font-weight: 500; line-height: 20px; color: var(--ui-cmt-k); white-space: nowrap; text-overflow: ellipsis; }
.ui-cmt__kind + .ui-cmt__time { margin-inline-start: 0; padding-inline-start: 10px; }
/* One column for every time – "Committing" takes the room it needs */
.ui-cmt__time:has(.ui-cmt__status) { width: auto; }
.ui-cmt__time { flex: none; box-sizing: content-box; width: 30px; margin-inline-start: auto; padding-inline-start: 12px; overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-cmt-faint); text-align: end; white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
/* Being written: "Committing", shimmering – as Agent Trail's status */
.ui-cmt__status {
  font-weight: 500;
  background: linear-gradient(90deg, var(--ui-cmt-accent) 0 40%, color-mix(in srgb, var(--ui-cmt-accent) 35%, var(--ui-cmt-card)) 50%, var(--ui-cmt-accent) 60% 100%) 0 0 / 250% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: ui-cmt-shine 1300ms linear infinite;
}

/* One open: the others step back */
.ui-cmt__row > :not(.ui-cmt__marker), .ui-cmt__subrow > :not(.ui-cmt__dot) { transition: opacity 260ms ease; }
.ui-cmt[data-open] .ui-cmt__item:not([data-open]) > .ui-cmt__row > :not(.ui-cmt__marker),
.ui-cmt[data-open] .ui-cmt__sub:not([data-open]) > .ui-cmt__subrow > :not(.ui-cmt__dot) { opacity: 0.4; }

/* Avatars: initials for a person, the pixel mark for an agent – cut out of the trail by a ring */



/* Names in an open commit: an agent's pixel mark (or your icon for a person) right before the name */
.ui-cmt__name { display: inline-flex; align-items: center; gap: 5px; vertical-align: top; }
.ui-cmt__name > .ui-cmt__mark { grid-template-columns: repeat(3, 2.5px); grid-auto-rows: 2.5px; gap: 1px; width: 10px; height: 10px; }
.ui-cmt__icon { display: grid; flex: none; place-items: center; width: 12px; height: 12px; color: var(--ui-cmt-muted); }
.ui-cmt__icon > :is(svg, img) { display: block; width: 12px; height: 12px; border-radius: 50%; object-fit: cover; }
.ui-cmt__mark { display: grid; flex: none; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; place-content: center; width: 12px; height: 12px; }
.ui-cmt__mark > i { border-radius: 0.75px; background: var(--ui-cmt-mark); opacity: 0; transition: opacity 240ms ease; }
.ui-cmt__mark > i[data-on] { opacity: 1; }


/* Commits arriving: the list makes room; on first show the rows rise in */
.ui-cmt__item[data-enter] > .ui-cmt__row { animation: ui-cmt-enter 520ms var(--ui-cmt-ease) both; }
.ui-cmt__item:not([data-enter]) > .ui-cmt__row { animation: ui-cmt-rise 520ms var(--ui-cmt-ease) both; animation-delay: calc(var(--ui-cmt-i) * 35ms); }


/* ----- A merged branch: its commits bend off the trail on a line of their own ----- */
.ui-cmt__subs { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 420ms var(--ui-cmt-ease); }
.ui-cmt__subs[data-open] { grid-template-rows: 1fr; }
.ui-cmt__sublist { min-height: 0; overflow: hidden; }
.ui-cmt__sublist::before { content: ""; display: block; height: 2px; }
.ui-cmt__sublist::after { content: ""; display: block; height: 14px; }
.ui-cmt__sub { opacity: 0; translate: 0 -4px; transition: opacity 260ms ease, translate 360ms var(--ui-cmt-ease); }
.ui-cmt__subs[data-open] .ui-cmt__sub { opacity: 1; translate: 0 0; }
.ui-cmt__subrow { position: relative; z-index: 2; display: flex; align-items: center; width: 100%; gap: 12px; height: var(--ui-cmt-sub); margin: 0; padding: 0; padding-inline: calc(8px + ${XS}px - 2.5px) 8px; border: 0; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: none; font: inherit; font-size: 12px; line-height: 16px; color: var(--ui-cmt-muted); text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 140ms ease; }
.ui-cmt__subrow:hover, .ui-cmt__sub[data-open] > .ui-cmt__subrow { background: var(--ui-cmt-hover); }
.ui-cmt__subrow:focus-visible { outline: 2px solid var(--ui-cmt-focus); outline-offset: -2px; }
.ui-cmt__dot { position: relative; flex: none; width: 5px; height: 5px; margin-inline-end: 2.5px; border-radius: 50%; background: var(--ui-cmt-accent); transition: background-color 300ms ease; }
.ui-cmt__sub[data-open] .ui-cmt__submsg { color: var(--ui-cmt-ink); }
.ui-cmt__sub .ui-cmt__kind { height: 18px; padding: 0 6px; line-height: 18px; }
/* The branch rows' 12px gap stands in for the 10px before the time – so their tags line up with the ones above */
.ui-cmt__kind + .ui-cmt__detail { margin-inline-start: -2px; padding-inline-start: 0; }
.ui-cmt__detail { flex: none; box-sizing: content-box; width: 30px; margin-inline-start: auto; text-align: end; overflow: hidden; font-size: 11px; line-height: 16px; color: var(--ui-cmt-faint); white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
.ui-cmt__submsg { flex: 0 1 auto; min-width: 0; margin-inline-end: 16px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: match-parent; }

/* The branch line: a bend out of the merge's avatar, down past its commits, a bend back onto the trail */
.ui-cmt__wire { position: absolute; z-index: 1; top: calc(var(--ui-cmt-row) / 2 + 8px); bottom: 0; inset-inline-start: 8px; width: 28px; pointer-events: none; opacity: 0; transition: opacity 420ms var(--ui-cmt-ease); }
.ui-cmt__item[data-expanded] > .ui-cmt__wire { opacity: 1; }
.ui-cmt__bend { position: absolute; top: 0; left: 0; }
.ui-cmt__bend--in { top: auto; bottom: 0; }
.ui-cmt__bend path { fill: none; stroke: var(--ui-cmt-accent); stroke-width: 1.5; }
.ui-cmt__spine { position: absolute; top: 14px; bottom: 14px; left: calc(${XS}px - 0.75px); width: 1.5px; background: var(--ui-cmt-accent); }
.ui-cmt:dir(rtl) .ui-cmt__wire { scale: -1 1; }

/* ----- Details: a few quiet lines under the row, no box ----- */
.ui-cmt__details { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 360ms var(--ui-cmt-ease); }
.ui-cmt__details[data-open] { grid-template-rows: 1fr; }
.ui-cmt__details-in { min-height: 0; overflow: hidden; }
.ui-cmt__info { display: grid; gap: 2px; padding: 2px 10px 10px; padding-inline-start: 40px; font-size: 12px; line-height: 16px; color: var(--ui-cmt-muted); opacity: 0; translate: 0 -3px; transition: opacity 220ms ease, translate 320ms var(--ui-cmt-ease); }
.ui-cmt__details[data-nested] .ui-cmt__info { padding-inline-start: 46px; }
.ui-cmt__details[data-open] .ui-cmt__info { opacity: 1; translate: 0 0; }
.ui-cmt__line { display: flex; align-items: center; gap: 6px; min-width: 0; height: 24px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.ui-cmt__by { flex: 0 0 auto; min-width: 6ch; max-width: 75%; overflow: hidden; color: var(--ui-cmt-text); text-overflow: ellipsis; }
.ui-cmt__with { color: var(--ui-cmt-faint); }
.ui-cmt__date { flex: 0 3 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-cmt__sep { flex: none; color: var(--ui-cmt-faint); }
.ui-cmt__hash { font-family: var(--aui-mono, ui-monospace, "SF Mono", Menlo, Consolas, monospace); font-size: 12px; color: var(--ui-cmt-text); }
.ui-cmt__copy { display: grid; flex: none; place-items: center; width: 24px; height: 24px; margin: 0 -2px 0 -4px; padding: 0; border: 0; border-radius: calc(var(--aui-radius-sm, 5px) + 1px); background: none; color: var(--ui-cmt-faint); cursor: pointer; transition: background-color 140ms ease, color 140ms ease; }
.ui-cmt__copy:hover { background: var(--ui-cmt-hover); color: var(--ui-cmt-ink); }
.ui-cmt__copy[data-done] { color: var(--ui-cmt-green); }
.ui-cmt__copy[data-done] svg { animation: ui-cmt-pop 320ms var(--ui-cmt-ease) both; }
.ui-cmt__copy:focus-visible { outline: 2px solid var(--ui-cmt-focus); outline-offset: -2px; }
.ui-cmt__diff { display: inline-flex; flex: none; gap: 6px; margin-inline-start: 2px; }
.ui-cmt__add { color: var(--ui-cmt-green); }
.ui-cmt__del { color: var(--ui-cmt-red); }
.ui-cmt__body { margin-top: 4px; line-height: 18px; color: var(--ui-cmt-text); white-space: pre-line; overflow-wrap: anywhere; }

@keyframes ui-cmt-enter { from { height: 0; opacity: 0; } 40% { opacity: 0; } }
@keyframes ui-cmt-rise { from { opacity: 0; translate: 0 4px; } }
@keyframes ui-cmt-pop { 0% { scale: 0.4; opacity: 0; } 60% { scale: 1.12; opacity: 1; } 100% { scale: 1; } }
@keyframes ui-cmt-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
/* An even glide – most of the loop – then a short rest before the next one, as in Agent Trail */
@keyframes ui-cmt-run {
  0% { stroke-dashoffset: calc(var(--k) * 1px); animation-timing-function: cubic-bezier(0.45, 0, 0.3, 1); }
  62%, 100% { stroke-dashoffset: calc((var(--k) - var(--len) - var(--tail)) * 1px); }
}
@keyframes ui-cmt-ring {
  0%, 56% { opacity: 0; transform: scale(0.5); }
  62% { opacity: 0.6; }
  90%, 100% { opacity: 0; transform: scale(1.4); }
}
@keyframes ui-cmt-spin { to { rotate: 360deg; } }
@keyframes ui-cmt-shine { from { background-position: 100% 0; } to { background-position: 0 0; } }
@keyframes ui-cmt-tip { from { opacity: 0; translate: 0 3px; } }
@keyframes ui-cmt-tip-below { from { opacity: 0; translate: 0 -3px; } }
@keyframes ui-cmt-menu { from { opacity: 0; scale: 0.96; translate: 0 -2px; } }

/* Narrow: the message keeps its room – the version chip steps aside, the kind tag stays */
@container (max-width: 340px) {
  .ui-cmt__tag { display: none; }
}
/* Touch screens: taller rows, bigger targets */
@media (hover: none) and (pointer: coarse) {
  .ui-cmt { --ui-cmt-row: ${ROW_TOUCH}px; --ui-cmt-sub: ${SUB_TOUCH}px; }
  .ui-cmt__branch { height: 36px; }
  .ui-cmt__option { height: 44px; }
  .ui-cmt__fold { opacity: 1; }
  .ui-cmt__copy { width: 36px; height: 36px; margin-block: -6px; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-cmt *, .ui-cmt *::before, .ui-cmt *::after { animation: none !important; transition: none !important; }
  .ui-cmt__status { color: var(--ui-cmt-accent); background: none; }
  .ui-cmt__spark { display: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-cmt {
  --ui-cmt-card: var(--aui-surface, #1c1c1e);
  --ui-cmt-strong: var(--aui-ink, #ffffff);
  --ui-cmt-ink: var(--aui-ink, rgba(255, 255, 255, 0.9));
  --ui-cmt-text: var(--aui-muted, rgba(255, 255, 255, 0.62));
  --ui-cmt-muted: var(--aui-muted, rgba(255, 255, 255, 0.46));
  --ui-cmt-faint: var(--aui-placeholder, rgba(255, 255, 255, 0.3));
  --ui-cmt-line: var(--aui-border-strong, rgba(255, 255, 255, 0.12));
  --ui-cmt-divider: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-cmt-hover: var(--aui-subtle, rgba(255, 255, 255, 0.05));
  --ui-cmt-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-cmt-accent: var(--aui-blue, #4fb0fe);
  --ui-cmt-wash: color-mix(in srgb, var(--aui-blue, #4fb0fe) 18%, transparent);
  --ui-cmt-tip: #3a3a3e;
  --ui-cmt-logo-edge: var(--aui-border, rgba(255, 255, 255, 0.12));
  --ui-cmt-logo-shadow: rgba(0, 0, 0, 0.4);
  --ui-cmt-mark: rgba(77, 141, 255, 0.85);
  --ui-cmt-green: var(--aui-green, #3ccb7f);
  --ui-cmt-red: var(--aui-red, #ff6b5f);
  --ui-cmt-kind-feat: var(--aui-green, #3ccb7f);
  --ui-cmt-kind-fix: var(--aui-orange, #ffa04d);
  --ui-cmt-kind-refactor: var(--aui-violet, #a78bfa);
  --ui-cmt-kind-perf: var(--aui-teal, #2dd4bf);
  --ui-cmt-kind-docs: var(--aui-blue, #5aa9ff);
  --ui-cmt-kind-test: #e3b341;
  --ui-cmt-kind-chore: rgba(255, 255, 255, 0.55);
  --ui-cmt-kind-release: var(--aui-pink, #f472b6);
  --ui-cmt-kind-merge: var(--aui-indigo, #9b9bff);
  --ui-cmt-shadow: 0 0 0 0.5px var(--aui-border, rgba(255, 255, 255, 0.1)), 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-cmt-menu-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 8px 24px rgba(0, 0, 0, 0.5);
}

/* ----- Classic: a gray tray with the trail on a white card inside – as in Agent Trail ----- */
.ui-cmt {
  --ui-cmt-tray: var(--aui-subtle, #f0f0f0);
  --ui-cmt-strong: var(--aui-ink, #171717);
  --ui-cmt-ink: var(--aui-ink, #171717);
  --ui-cmt-text: var(--aui-muted, #6b6b6b);
  --ui-cmt-muted: var(--aui-muted, #8a8a8a);
  --ui-cmt-faint: var(--aui-placeholder, #b8b8b8);
  --ui-cmt-line: var(--aui-border-strong, #e4e4e4);
  --ui-cmt-divider: var(--aui-border, #ececec);
  --ui-cmt-hover: var(--aui-subtle, rgba(0, 0, 0, 0.03));
  --ui-cmt-edge: 0 0 0 1px var(--ui-cmt-divider), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-cmt-wash: #e3f3ff;
  --ui-cmt-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  max-width: 452px;
  padding: 4px;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-cmt-tray);
  box-shadow: none;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  letter-spacing: -0.006em;
}
.ui-cmt__card { padding: 6px 4px; border-radius: calc(var(--aui-radius-lg, 16px) - 4px); background: var(--ui-cmt-card); box-shadow: var(--aui-shadow-card, var(--ui-cmt-edge)); }
.ui-cmt__head { height: 36px; margin: 0; padding: 0 12px 2px; }
.ui-cmt__row, .ui-cmt__subrow, .ui-cmt__option, .ui-cmt__copy, .ui-cmt__tag { border-radius: calc(var(--aui-radius-sm, 7px) - 1px); }
.ui-cmt__count, .ui-cmt__subrow, .ui-cmt__info, .ui-cmt__hash, .ui-cmt__empty { font-size: 13px; }
.ui-cmt__empty { padding: 8px 10px; }
:where(.dark, [data-theme="dark"]) .ui-cmt {
  --ui-cmt-tray: var(--aui-subtle, #19191b);
  --ui-cmt-card: var(--aui-surface, #232326);
  --ui-cmt-strong: var(--aui-ink, #ededed);
  --ui-cmt-ink: var(--aui-ink, #ededed);
  --ui-cmt-text: var(--aui-muted, #a1a1a6);
  --ui-cmt-muted: var(--aui-muted, #7c7c82);
  --ui-cmt-faint: var(--aui-placeholder, #5a5a60);
  --ui-cmt-line: var(--aui-border-strong, #3a3a3f);
  --ui-cmt-divider: var(--aui-border, #2e2e33);
  --ui-cmt-hover: var(--aui-subtle, rgba(255, 255, 255, 0.04));
  --ui-cmt-edge: 0 0 0 1px var(--ui-cmt-divider);
  --ui-cmt-wash: #1d3850;
}
`;
```

### Root Cause Tree
- Tier: Pro
- File path it installs to: components/ui/root-cause-tree.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";

/*
 * Root Cause Tree – how an agent finds out why a run failed, as a fault tree, in a single self-contained file.
 *   · the failure sits on top; under it every hypothesis the agent has, joined like a fault tree – an "OR" chip where
 *     one cause is enough, an "AND" chip where they only fail together
 *   · the agent checks them one by one: the one it checks shimmers, ruled-out ones turn gray and dashed but stay,
 *     a confirmed one gets its badge – and the way from the root cause up to the failure draws itself in blue
 *   · a click on a hypothesis shows its evidence under the tree – the log line, tool call or diff – with Fix and
 *     Retry from here for a root cause
 * Wide containers lay it out top-down; narrow ones as an indented list. The styles are injected below.
 * Classic style: every card is a white card on its own gray layer – what it is on the white, how it stands on the gray under it.
 */

export type CauseStatus = "open" | "checking" | "ruled-out" | "confirmed";

export type Evidence = {
  /** What kind of proof it is – shown as its label, e.g. "Log", "Tool call", "Diff" */
  kind: string;
  /** Where it's from, e.g. a file or the tool's name */
  source?: string;
  /** The lines themselves, shown as code */
  content: string;
};

export type Cause = {
  id: string;
  /** The hypothesis in a few words – e.g. "Discount sent as percent" */
  title: string;
  /** For its children: "or" when one of them is enough, "and" when they only cause it together – defaults to "or" */
  gate?: "and" | "or";
  /** Defaults to "open" – not checked yet */
  status?: CauseStatus;
  /** Why it was ruled out or confirmed, in a sentence */
  verdict?: string;
  evidence?: Evidence;
  /** A small mark before the title – e.g. the logo of the tool or service it's about */
  icon?: ReactNode;
  /** The files it touches – the first shows as a chip on the card, the rest as "+2" */
  files?: string[];
  /** When it was checked, in ms from the start of the run */
  at?: number;
  children?: Cause[];
};

export type RootCauseTreeProps = {
  /** The failure on top – its children are the first hypotheses */
  failure: Cause & { detail?: string };
  /** Fix or retry from a confirmed root cause. Without it, the evidence is read only */
  onAction?: (cause: Cause, action: "fix" | "retry") => void;
  /** Formats when a hypothesis was checked – defaults to 0:42 */
  formatTime?: (ms: number) => string;
  title?: string;
  className?: string;
};

/* ---------- Helpers ---------- */

/** The tree's geometry: a hypothesis' card, the room between cards and between rows */
const NODE_H = 84;
const GAP = 12;
const LEVEL = 44;
const RADIUS = 8;
/** A card is as wide as the longest title needs – the failure on its own, every hypothesis alike – never narrower than these */
const CARD_MIN = 150;
/** With room to spare, the hypotheses' cards grow up to this */
const CARD_MAX = 184;
const ROOT_MIN = 204;
/** A title longer than this ends in "…" instead of widening the cards – the evidence below shows it whole */
const TITLE_MAX = 232;
const ROOT_MAX = 300;
/** Around the title: the padding, the tool's tile and the gap after it */
const CHROME = 10 + 18 + 7 + 10 + 2;

const pad2 = (n: number) => String(n).padStart(2, "0");
const clock = (ms: number) => {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s >= 3600) return `${Math.floor(s / 3600)}:${pad2(Math.floor((s % 3600) / 60))}:${pad2(s % 60)}`;
  return `${Math.floor(s / 60)}:${pad2(s % 60)}`;
};
const hypotheses = (n: number) => `${n} ${n === 1 ? "hypothesis" : "hypotheses"}`;
/** Next to the title: how many there are and how many are ruled out – short where there's little room */
const summary = (n: number, ruled: number, short: boolean) => (!n ? "No hypotheses yet" : short ? `${ruled}/${n} ruled out` : `${hypotheses(n)} · ${ruled} ruled out`);

type Placed = {
  c: Cause;
  depth: number;
  /** Center and top, in the tree's own coordinates; the width of its row */
  cx: number;
  y: number;
  w: number;
  parent?: Placed;
  kids: Placed[];
  /** On the way from a confirmed root cause up to the failure */
  path: boolean;
};

/** How wide a title is set in the card's font – measured once per text, estimated where there's no canvas */
const widths = new Map<string, number>();
let ctx: CanvasRenderingContext2D | null | undefined;
const textWidth = (text: string, root: boolean) => {
  const key = `${root ? 1 : 0}${text}`;
  const known = widths.get(key);
  if (known !== undefined) return known;
  if (ctx === undefined) ctx = typeof document !== "undefined" ? document.createElement("canvas").getContext("2d") : null;
  let w = text.length * 7.4;
  if (ctx) {
    ctx.font = `500 13px Inter, InterVariable, ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`;
    w = ctx.measureText(text).width;
  }
  widths.set(key, w);
  return w;
};

/**
 * A fault tree: the failure on top, every hypothesis under the one it belongs to, a parent over the middle of its
 * children. The failure's card fits its own title; every hypothesis' card is as wide as the longest of their titles needs,
 * so every title stays on one line
 */
function layout(root: Cause, fill = 0) {
  const rows: number[] = [];
  const measure = (c: Cause, depth: number) => {
    const need = Math.min(depth === 0 ? ROOT_MAX : TITLE_MAX, Math.ceil(textWidth(c.title, depth === 0) + (c.icon ? CHROME : CHROME - 25)));
    rows[depth] = Math.max(rows[depth] ?? 0, need, depth === 0 ? ROOT_MIN : CARD_MIN);
    for (const k of c.children ?? []) measure(k, depth + 1);
  };
  measure(root, 0);
  // Every hypothesis row alike, so the cards under the failure all match: with a width to fill, they share it – a title
  // that doesn't fit then ends in "…" instead of tipping the tree into a list; without one, as wide as the longest title needs
  const need = Math.max(...rows.slice(1));
  const card = fill ? Math.max(CARD_MIN, Math.min(fill, Math.max(CARD_MAX, need))) : need;
  for (let d = 1; d < rows.length; d++) rows[d] = card;
  // How wide a card and everything under it is
  const span = new Map<Cause, number>();
  const size = (c: Cause, depth: number): number => {
    const kids = c.children ?? [];
    const under = kids.reduce((n, k) => n + size(k, depth + 1), 0) + Math.max(0, kids.length - 1) * GAP;
    const w = Math.max(rows[depth], under);
    span.set(c, w);
    return w;
  };
  const width = size(root, 0);
  const all: Placed[] = [];
  const place = (c: Cause, depth: number, left: number, parent?: Placed): Placed => {
    const box = span.get(c)!;
    const p: Placed = { c, depth, cx: left + box / 2, y: depth * (NODE_H + LEVEL), w: rows[depth], parent, kids: [], path: false };
    all.push(p);
    const kids = c.children ?? [];
    const under = kids.reduce((n, k) => n + span.get(k)!, 0) + Math.max(0, kids.length - 1) * GAP;
    let x = left + (box - under) / 2;
    for (const k of kids) {
      p.kids.push(place(k, depth + 1, x, p));
      x += span.get(k)! + GAP;
    }
    return p;
  };
  const top = place(root, 0, 0);
  // A confirmed cause lights the way up to the failure
  for (const p of all) {
    if ((p.c.status ?? "open") !== "confirmed" || p.depth === 0) continue;
    for (let q: Placed | undefined = p; q; q = q.parent) q.path = true;
  }
  return { all, top, width, height: rows.length * (NODE_H + LEVEL) - LEVEL };
}

/** From a hypothesis' top up to its parent: up, along the shared bar under the parent, then up into it – rounded corners */
const edge = (p: Placed) => {
  const q = p.parent!;
  const x1 = p.cx;
  const y1 = p.y;
  const x2 = q.cx;
  const y2 = q.y + NODE_H;
  const bar = y2 + LEVEL * 0.62;
  if (Math.abs(x1 - x2) < 1) return `M${x1} ${y1}V${y2}`;
  const s = Math.sign(x2 - x1);
  const r = Math.min(RADIUS, Math.abs(x2 - x1) / 2, y1 - bar, bar - y2);
  return `M${x1} ${y1}V${bar + r}Q${x1} ${bar} ${x1 + s * r} ${bar}H${x2 - s * r}Q${x2} ${bar} ${x2} ${bar - r}V${y2}`;
};

/* ---------- Icons ---------- */

/* The mark, status glyphs and the warning: drawn for affectUI after Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */
const TreeMark = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M8 5.2v2.3M4 10.5V8.6h8v1.9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" opacity="0.45" />
    <rect x="5.4" y="1.6" width="5.2" height="3.6" rx="1.2" fill="currentColor" />
    <circle cx="4" cy="12.4" r="1.9" fill="currentColor" />
    <circle cx="12" cy="12.4" r="1.9" fill="currentColor" />
  </svg>
);
const Spinner = () => (
  <svg className="ui-rct__spin" width="10" height="10" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <circle cx="12" cy="12" r="8.5" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
    <path d="M12 3.5A8.5 8.5 0 0 1 20.5 12" stroke="currentColor" strokeLinecap="round" strokeWidth="3" />
  </svg>
);
const Glyph = ({ status }: { status: CauseStatus }) => {
  if (status === "checking") return <Spinner />;
  if (status === "ruled-out")
    return (
      <svg width="10" height="10" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path d="M18 6L6 18M6 6l12 12" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
      </svg>
    );
  if (status === "confirmed")
    return (
      <svg width="10" height="10" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="7" fill="currentColor" />
      </svg>
    );
  return (
    <svg width="10" height="10" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="7" stroke="currentColor" strokeWidth="2.4" />
    </svg>
  );
};
const Warning = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path
      d="M13.9248 21H10.0752C5.44476 21 3.12955 21 2.27636 19.4939C1.42317 17.9879 2.60736 15.9914 4.97574 11.9985L6.90057 8.75333C9.17559 4.91778 10.3131 3 12 3C13.6869 3 14.8244 4.91777 17.0994 8.75332L19.0243 11.9985C21.3926 15.9914 22.5768 17.9879 21.7236 19.4939C20.8704 21 18.5552 21 13.9248 21Z"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="2"
    />
    <path d="M12 9V13" stroke="currentColor" strokeLinecap="round" strokeWidth="2.2" />
    <path d="M12 16.8V17" stroke="currentColor" strokeLinecap="round" strokeWidth="2.6" />
  </svg>
);

/* The file chip: a page with its corner folded, in two grays – drawn for affectUI */
const FileIcon = () => (
  <svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true">
    <path d="M2.4 1.9c0-.55.45-1 1-1h3.4l2.8 2.8v6.4c0 .55-.45 1-1 1H3.4c-.55 0-1-.45-1-1Z" fill="currentColor" opacity="0.45" />
    <path d="M6.8.9v1.9c0 .5.4.9.9.9h1.9Z" fill="currentColor" />
  </svg>
);
/** The first file by its name, the others as a count */
const base = (path: string) => path.split("/").filter(Boolean).pop() ?? path;
function Files({ files }: { files: string[] }) {
  return (
    <>
      <span className="ui-rct__file" title={files.join("\n")}>
        <FileIcon />
        <span className="ui-rct__file-name">{base(files[0])}</span>
      </span>
      {files.length > 1 && <span className="ui-rct__file-more">+{files.length - 1}</span>}
    </>
  );
}

const WORD: Record<CauseStatus, string> = { open: "Not checked", checking: "Checking", "ruled-out": "Ruled out", confirmed: "Confirmed" };

/* ---------- Component ---------- */

export function RootCauseTree({ failure, onAction, formatTime = clock, title = "Root cause", className }: RootCauseTreeProps) {
  const treeRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = treeRef.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The width each column could have – one column per hypothesis that doesn't split; the cards grow into it up to CARD_MAX
  // (or what the longest title needs), and shrink with it down to CARD_MIN
  const leaves = (c: Cause): number => (c.children?.length ? c.children.reduce((n, k) => n + leaves(k), 0) : 1);
  const columns = Math.max(1, leaves(failure));
  const fill = width ? Math.floor((width - (columns - 1) * GAP) / columns) : 0;
  const { all, top, width: needed, height } = layout(failure, fill);
  const narrow = width > 0 && width < needed;
  const offset = Math.max(0, ((width || needed) - needed) / 2);
  const hyps = all.filter((p) => p.depth > 0);
  const status = (p: Placed) => p.c.status ?? "open";
  const ruled = hyps.filter((p) => status(p) === "ruled-out").length;
  const checking = hyps.some((p) => status(p) === "checking");
  const found = hyps.filter((p) => status(p) === "confirmed" && !p.kids.length);
  // The failure is explained once a hypothesis right under it is confirmed – under an AND only when all of it is
  const solved = top.kids.some((p) => status(p) === "confirmed");
  const isRoot = (p: Placed) => status(p) === "confirmed" && !p.kids.length;

  // What the panel shows: what you picked – else what's being checked, the root cause, or the failure itself
  const [picked, setPicked] = useState<string | null>(null);
  const shown = all.find((p) => p.c.id === picked) ?? hyps.find((p) => status(p) === "checking") ?? found[0] ?? top;
  // One tab stop for the tree: the card that had focus last
  const [stop, setStop] = useState<string | null>(null);
  const current = all.find((p) => p.c.id === stop) ?? top;

  const focusCard = (p: Placed) => {
    setStop(p.c.id);
    treeRef.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(p.c.id)}"]`)?.focus();
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const p = current;
    const order = all;
    const i = order.indexOf(p);
    // Left and right go along the whole row, from one branch into the next
    const row = all.filter((q) => q.depth === p.depth).sort((a, b) => a.cx - b.cx);
    const k = row.indexOf(p);
    let to: Placed | undefined;
    if (e.key === "ArrowDown") to = narrow ? order[i + 1] : p.kids[0];
    else if (e.key === "ArrowUp") to = narrow ? order[i - 1] : p.parent;
    else if (e.key === "ArrowRight") to = narrow ? p.kids[0] : row[k + 1];
    else if (e.key === "ArrowLeft") to = narrow ? p.parent : row[k - 1];
    else if (e.key === "Home") to = order[0];
    else if (e.key === "End") to = order[order.length - 1];
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setPicked(picked === p.c.id ? null : p.c.id);
      return;
    } else if (e.key === "Escape" && picked) {
      e.preventDefault();
      setPicked(null);
      return;
    }
    if (!to) return;
    e.preventDefault();
    focusCard(to);
  };

  const card = (p: Placed) => {
    const st = status(p);
    const root = p.depth === 0;
    const label = root
      ? `${p.c.title}, failed${solved ? ", root cause found" : checking ? ", investigating" : ""}`
      : `${p.c.title}, ${isRoot(p) ? "root cause" : WORD[st].toLowerCase()}${p.kids.length ? `, ${(p.c.gate ?? "or") === "and" ? "all" : "any"} of ${p.kids.length} below` : ""}`;
    return (
      <div
        key={p.c.id}
        role="treeitem"
        aria-level={p.depth + 1}
        aria-setsize={p.parent ? p.parent.kids.length : 1}
        aria-posinset={p.parent ? p.parent.kids.indexOf(p) + 1 : 1}
        aria-selected={shown === p}
        aria-label={label}
        tabIndex={current === p ? 0 : -1}
        data-id={p.c.id}
        data-status={root ? "failed" : st}
        data-root={root ? "" : undefined}
        data-path={p.path ? "" : undefined}
        data-dim={picked && picked !== p.c.id ? "" : undefined}
        className="ui-rct__card"
        style={narrow ? ({ "--ui-rct-depth": p.depth } as CSSProperties) : { left: offset + p.cx - p.w / 2, top: p.y, width: p.w }}
        onFocus={() => setStop(p.c.id)}
        onClick={() => setPicked(picked === p.c.id ? null : p.c.id)}
      >
        <span className="ui-rct__card-in">
          <span className="ui-rct__card-top">
            {p.c.icon && <span className="ui-rct__tile">{p.c.icon}</span>}
            <span className="ui-rct__name" dir="auto" title={p.c.title}>
              {p.c.title}
            </span>
            {narrow && p.kids.length > 0 && <span className="ui-rct__gate ui-rct__gate--inline">{(p.c.gate ?? "or").toUpperCase()}</span>}
          </span>
          {/* The files it's about – the row stays even without, so every card keeps its size */}
          <span className="ui-rct__files">{p.c.files?.length ? <Files files={p.c.files} /> : null}</span>
        </span>
        {/* How it stands: on the gray layer, under the white card */}
        <span className="ui-rct__meta">
          <span className="ui-rct__glyph">{root ? <Warning /> : <Glyph status={st} />}</span>
          {root ? (
            <>
              <span className="ui-rct__badge" data-kind="failed">
                Failed
              </span>
              <span className="ui-rct__detail" dir="auto">
                {failure.detail}
              </span>
              {solved ? (
                <span className="ui-rct__badge" data-kind="found" key="found">
                  Cause found
                </span>
              ) : checking ? (
                <span className="ui-rct__state ui-rct__state--live">Investigating</span>
              ) : null}
            </>
          ) : isRoot(p) ? (
            <span className="ui-rct__badge" data-kind="root" key="root">
              Root cause
            </span>
          ) : (
            <span className="ui-rct__state" data-status={st}>
              {WORD[st]}
              {st !== "open" && st !== "checking" && p.c.at !== undefined && ` · ${formatTime(p.c.at)}`}
            </span>
          )}
        </span>
      </div>
    );
  };

  const st = status(shown);
  // The panel's height follows its content, so it can ease between them
  const panelRef = useRef<HTMLDivElement>(null);
  const [panelH, setPanelH] = useState<number | undefined>(undefined);
  useLayoutEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    setPanelH(el.offsetHeight);
    const ro = new ResizeObserver(() => setPanelH(el.offsetHeight));
    ro.observe(el);
    return () => ro.disconnect();
  }, [shown.c.id]);
  const action = onAction && isRoot(shown);

  return (
    <div className={["ui-rct", className].filter(Boolean).join(" ")} data-narrow={narrow ? "" : undefined}>
      <style href="ui-root-cause-tree" precedence="default">
        {css}
      </style>

      <header className="ui-rct__head">
        <span className="ui-rct__mark">
          <TreeMark />
        </span>
        <span className="ui-rct__title" dir="auto">
          {title}
        </span>
        <span className="ui-rct__live" data-on={checking ? "" : undefined} aria-hidden={checking ? undefined : true}>
          <Spinner />
          Investigating
        </span>
        <span className="ui-rct__sum" aria-live="polite">
          {summary(hyps.length, ruled, narrow)}
        </span>
      </header>

      <div ref={treeRef} className="ui-rct__tree" role="tree" aria-label={`Why ${failure.title}`} style={narrow ? undefined : { height }} onKeyDown={onKey}>
        {!narrow && width > 0 && (
          <svg className="ui-rct__lines" width={width} height={height} aria-hidden="true">
            {hyps.map((p) => (
              <path key={p.c.id} className="ui-rct__line" data-status={status(p)} d={edge(p)} transform={`translate(${offset} 0)`} />
            ))}
            {/* The way from the root cause up to the failure, drawn over the rest – it draws itself once it's found, from the cause up */}
            {hyps
              .filter((p) => p.path)
              .map((p) => (
                <path
                  key={`${p.c.id}:path`}
                  className="ui-rct__line ui-rct__line--path"
                  d={edge(p)}
                  pathLength={1}
                  transform={`translate(${offset} 0)`}
                  style={{ "--ui-rct-step": Math.max(...all.map((q) => q.depth)) - p.depth } as CSSProperties}
                />
              ))}
          </svg>
        )}
        {!narrow &&
          width > 0 &&
          all
            .filter((p) => p.kids.length > 0)
            .map((p) => (
              <span
                key={`${p.c.id}:gate`}
                className="ui-rct__gate"
                data-path={p.kids.some((k) => k.path) ? "" : undefined}
                style={{ left: offset + p.cx, top: p.y + NODE_H + LEVEL * 0.31 }}
                title={(p.c.gate ?? "or") === "and" ? "All of these together" : "Any one of these"}
              >
                {(p.c.gate ?? "or").toUpperCase()}
              </span>
            ))}
        {(narrow || width > 0) && all.map(card)}
      </div>

      {/* The hypothesis you picked – or what's being checked, or the root cause – with its evidence */}
      {/* The card grows and shrinks with what's in it – short when there's nothing to show yet, smoothly */}
      <section className="ui-rct__panel" aria-label="Evidence" aria-live="polite" data-status={shown === top ? "failed" : st} style={{ height: panelH }}>
        <div className="ui-rct__panel-in" ref={panelRef} key={shown.c.id}>
          <div className="ui-rct__panel-head">
            {shown.c.icon ? <span className="ui-rct__tile">{shown.c.icon}</span> : <span className="ui-rct__glyph">{shown === top ? <Warning /> : <Glyph status={st} />}</span>}
            <span className="ui-rct__panel-name" dir="auto">
              {shown.c.title}
            </span>
            {shown !== top && (
              <span className="ui-rct__panel-meta">
                {isRoot(shown) ? "Root cause" : WORD[st]}
                {shown.c.at !== undefined && st !== "open" && st !== "checking" && ` · ${formatTime(shown.c.at)}`}
              </span>
            )}
          </div>
          <div className="ui-rct__panel-card">
            {shown.c.verdict ? (
              <p className="ui-rct__verdict" dir="auto">
                {shown.c.verdict}
              </p>
            ) : (
              <p className="ui-rct__verdict ui-rct__verdict--quiet">
                {shown === top
                  ? solved
                    ? ""
                    : hyps.length
                      ? `${hypotheses(hyps.length)} to check.`
                      : "No hypotheses yet."
                  : st === "checking"
                    ? "Checking this now…"
                    : "Not checked yet."}
              </p>
            )}
            {/* Every file it touches, with its full path – the card only has room for the first */}
            {shown.c.files?.length ? (
              <ul className="ui-rct__panel-files" aria-label="Files">
                {shown.c.files.map((f, i) => (
                  <li key={`${i}:${f}`} className="ui-rct__file" title={f}>
                    <FileIcon />
                    <span className="ui-rct__file-name" dir="auto">
                      {f}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {shown.c.evidence && (
              <div className="ui-rct__evidence">
                <span className="ui-rct__label">
                  {shown.c.evidence.kind}
                  {shown.c.evidence.source && <span className="ui-rct__source">{shown.c.evidence.source}</span>}
                </span>
                {/* It scrolls when it's long – so it takes focus, to scroll it with the keys */}
                <pre className="ui-rct__code" tabIndex={0} aria-label={shown.c.evidence.kind}>
                  {shown.c.evidence.content}
                </pre>
              </div>
            )}
          </div>
          {action && (
            <div className="ui-rct__actions">
              <button type="button" className="ui-rct__btn" onClick={() => onAction(shown.c, "retry")}>
                Retry from here
              </button>
              <button type="button" className="ui-rct__btn ui-rct__btn--primary" onClick={() => onAction(shown.c, "fix")}>
                Fix it
              </button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

const css = /* css */ `
/* Colors, sizes and motion as variables – override them on .ui-rct */
.ui-rct {
  --ui-rct-tray: var(--aui-subtle, #f0f0f0);
  --ui-rct-card: #ffffff;
  --ui-rct-strong: var(--aui-ink, #171717);
  --ui-rct-ink: var(--aui-ink, #171717);
  --ui-rct-text: var(--aui-muted, #6b6b6b);
  --ui-rct-muted: var(--aui-muted, #8a8a8a);
  --ui-rct-faint: var(--aui-placeholder, #b8b8b8);
  --ui-rct-line: var(--aui-border, #ececec);
  --ui-rct-fill: var(--aui-subtle, #f2f2f2);
  --ui-rct-well: var(--aui-subtle, #f7f7f7);
  /* The lines are solid colors, never see-through, so lines that meet keep their color */
  --ui-rct-rail: #d6d6d6;
  --ui-rct-path: #83c7fe;
  --ui-rct-brand-bg: #eaf1ff;
  --ui-rct-brand-fg: #2f6bff;
  --ui-rct-danger-bg: #fdecea;
  --ui-rct-danger-fg: var(--aui-danger, #c4320a);
  --ui-rct-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-rct-solid: var(--aui-primary, #171717);
  --ui-rct-on-solid: var(--aui-on-primary, #ffffff);
  --ui-rct-shine: rgba(0, 0, 0, 0.22);
  /* A 1px edge and a soft lift */
  --ui-rct-shadow: 0 0 0 1px var(--ui-rct-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-rct-shadow-hover: 0 0 0 1px #e2e2e2, 0 2px 6px -2px rgba(0, 0, 0, 0.12);
  /* A ruled-out hypothesis: flat, the hairline only – same shape as the shadow, so it fades between them */
  --ui-rct-shadow-off: 0 0 0 1px var(--ui-rct-line), 0 1px 2px rgba(0, 0, 0, 0);
  /* How far what you didn't pick fades */
  --ui-rct-dim: 0.5;
  --ui-rct-mono: var(--aui-font-mono, ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace);
  --ui-rct-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  position: relative;
  box-sizing: border-box;
  width: 100%;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  font-weight: 400;
  line-height: 20px;
  color: var(--ui-rct-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-rct *, .ui-rct *::before, .ui-rct *::after { box-sizing: border-box; }
:where(.ui-rct) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-rct :is(button, .ui-rct__code):focus-visible { outline: 2px solid var(--ui-rct-focus); outline-offset: 2px; }
.ui-rct p { margin: 0; }
.ui-rct svg { display: block; flex: none; }

/* ----- The bar on top ----- */
.ui-rct__head { display: flex; align-items: center; gap: 8px; min-width: 0; padding: 0 2px 14px; }
.ui-rct__mark { display: grid; flex: none; place-items: center; width: 16px; color: var(--ui-rct-muted); }
.ui-rct__title { flex: 0 1 auto; min-width: 0; overflow: hidden; font-weight: 500; color: var(--ui-rct-strong); white-space: nowrap; text-overflow: ellipsis; }
.ui-rct__live { display: inline-flex; flex: none; align-items: center; gap: 4px; height: 18px; margin-left: auto; padding: 0 6px 0 4px; border-radius: calc(var(--aui-radius-sm, 7px) - 3px); background: var(--ui-rct-brand-bg); font-size: 11px; font-weight: 500; line-height: 16px; color: var(--ui-rct-brand-fg); white-space: nowrap; opacity: 0; transition: opacity 200ms ease; }
.ui-rct__live[data-on] { opacity: 1; }
.ui-rct__sum { flex: none; min-width: 156px; font-size: 12px; line-height: 16px; color: var(--ui-rct-muted); text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }

/* ----- The tree ----- */
.ui-rct__tree { position: relative; outline: none; }
.ui-rct__lines { position: absolute; top: 0; left: 0; overflow: visible; pointer-events: none; }
.ui-rct__line { fill: none; stroke: var(--ui-rct-rail); stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; transition: stroke 300ms ease; }
.ui-rct__line[data-status="ruled-out"] { stroke-dasharray: 2 4; }
/* The way up from the root cause: blue, drawing itself from the cause up, one step after the other */
.ui-rct__line--path { stroke: var(--ui-rct-path); stroke-dasharray: 1; stroke-dashoffset: 0; animation: ui-rct-draw 520ms calc(var(--ui-rct-step) * 380ms) var(--ui-rct-ease) both; }

/* AND / OR: a quiet chip on the line under a hypothesis that splits */
.ui-rct__gate { position: absolute; z-index: 1; height: 16px; padding: 0 5px; border-radius: calc(var(--aui-radius-sm, 7px) - 3px); background: var(--ui-rct-card); box-shadow: var(--ui-rct-shadow); font-size: 9.5px; font-weight: 600; line-height: 16px; letter-spacing: 0.5px; color: var(--ui-rct-muted); transform: translate(-50%, -50%); transition: color 300ms ease, box-shadow 300ms ease; }
.ui-rct__gate[data-path] { color: var(--ui-rct-brand-fg); }

/* A hypothesis: always the same size, whatever it turns out to be */
/* The gray layer: the white card on top, its state under it – together always the same height */
.ui-rct__card { position: absolute; z-index: 1; display: grid; grid-template-rows: minmax(0, 1fr) auto; height: ${NODE_H}px; padding: 3px; border-radius: calc(var(--aui-radius-lg, 16px) - 4px); background: var(--ui-rct-tray); outline: none; cursor: pointer; transition: opacity 200ms ease; }
.ui-rct__card-in { display: grid; align-content: space-between; gap: 6px; min-width: 0; padding: 7px 8px; border-radius: calc(var(--aui-radius-lg, 16px) - 7px); background: var(--aui-surface, var(--ui-rct-card)); box-shadow: var(--aui-shadow-card, var(--ui-rct-shadow)); transition: box-shadow 300ms ease, background-color 300ms ease; }
@media (hover: hover) {
  .ui-rct__card:hover .ui-rct__card-in { box-shadow: var(--ui-rct-shadow-hover); }
}
.ui-rct__card[aria-selected="true"] .ui-rct__card-in { box-shadow: var(--ui-rct-shadow-hover); }
.ui-rct__card[data-dim] { opacity: var(--ui-rct-dim); }
/* Ruled out: it fades back flat, but stays where it was */
.ui-rct__card[data-status="ruled-out"] .ui-rct__card-in { background: transparent; box-shadow: var(--ui-rct-shadow-off); }
.ui-rct__card[data-status="ruled-out"] .ui-rct__name { color: var(--ui-rct-muted); }
/* The keyboard's ring – an outline, so it shows on every card, whatever its state, and stays sharp while what you didn't pick fades */
.ui-rct__card:focus-visible { outline: 2px solid var(--ui-rct-focus); outline-offset: 2px; opacity: 1; }
.ui-rct__card-top { display: flex; position: relative; align-items: center; gap: 7px; min-width: 0; height: 18px; }
/* The tool's mark on a small white tile */
.ui-rct__tile { display: grid; flex: none; place-items: center; width: 18px; height: 18px; border-radius: 5px; background: var(--ui-rct-card); box-shadow: var(--ui-rct-shadow); transition: filter 300ms ease, opacity 300ms ease; }
.ui-rct__tile > svg { width: 11px; height: 11px; }
.ui-rct__card[data-status="ruled-out"] .ui-rct__tile { filter: grayscale(1); opacity: 0.6; }
/* The files: a quiet chip, the folder icon of Agent Checkpoints' kind */
.ui-rct__files { display: flex; align-items: center; gap: 4px; min-width: 0; height: 18px; }
.ui-rct__file { display: inline-flex; align-items: center; gap: 4px; min-width: 0; height: 18px; padding: 0 6px 0 5px; border-radius: calc(var(--aui-radius-sm, 7px) - 2px); background: var(--ui-rct-fill); font-size: 11px; line-height: 16px; color: var(--ui-rct-text); }
.ui-rct__file svg { color: var(--ui-rct-muted); }
.ui-rct__file-name { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-rct__file-more { flex: none; font-size: 11px; line-height: 16px; color: var(--ui-rct-muted); font-variant-numeric: tabular-nums; }
.ui-rct__glyph { display: grid; flex: none; place-items: center; width: 10px; height: 16px; color: var(--ui-rct-muted); }
.ui-rct__card[data-status="confirmed"] .ui-rct__glyph { color: var(--ui-rct-danger-fg); }
.ui-rct__card[data-root] .ui-rct__glyph { color: var(--ui-rct-danger-fg); }
.ui-rct__name { display: -webkit-box; min-width: 0; overflow: hidden; font-size: 13px; font-weight: 500; line-height: 18px; color: var(--ui-rct-ink); overflow-wrap: anywhere; -webkit-line-clamp: 1; -webkit-box-orient: vertical; transition: color 300ms ease; }
.ui-rct__card[data-root] .ui-rct__name { color: var(--ui-rct-strong); }
/* While the agent checks it, a light shimmer runs over the title */
.ui-rct__card[data-status="checking"] .ui-rct__name {
  background: linear-gradient(90deg, var(--ui-rct-ink) 0 40%, var(--ui-rct-shine) 50%, var(--ui-rct-ink) 60% 100%) 0 0 / 250% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: ui-rct-shine 900ms linear infinite;
}
.ui-rct__meta { display: flex; align-items: center; gap: 5px; min-width: 0; height: 22px; padding: 3px 6px 0 7px; }
.ui-rct__state { overflow: hidden; font-size: 11px; line-height: 16px; color: var(--ui-rct-muted); white-space: nowrap; text-overflow: ellipsis; font-variant-numeric: tabular-nums; }
.ui-rct__state[data-status="open"] { color: var(--ui-rct-faint); }
.ui-rct__state--live { margin-left: auto; }
.ui-rct__detail { flex: 1; min-width: 0; overflow: hidden; font-size: 11px; line-height: 16px; color: var(--ui-rct-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-rct__badge { display: inline-flex; flex: none; align-items: center; height: 16px; padding: 0 5px; border-radius: calc(var(--aui-radius-sm, 7px) - 3px); font-size: 10.5px; font-weight: 500; line-height: 16px; white-space: nowrap; animation: ui-rct-pop 260ms var(--ui-rct-ease) both; }
.ui-rct__badge[data-kind="failed"] { background: var(--ui-rct-danger-bg); color: var(--ui-rct-danger-fg); animation: none; }
.ui-rct__badge[data-kind="root"] { background: var(--ui-rct-danger-bg); color: var(--ui-rct-danger-fg); }
.ui-rct__badge[data-kind="found"] { margin-left: auto; background: var(--ui-rct-brand-bg); color: var(--ui-rct-brand-fg); animation-delay: 700ms; }

/* Narrow: an indented list – a line runs down beside every level */
.ui-rct[data-narrow] .ui-rct__sum { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-rct[data-narrow] .ui-rct__live:not([data-on]) { display: none; }
.ui-rct[data-narrow] .ui-rct__live:not([data-on]) + .ui-rct__sum { margin-left: auto; }
.ui-rct[data-narrow] .ui-rct__tree { display: grid; gap: 6px; }
.ui-rct[data-narrow] .ui-rct__card { position: relative; height: auto; margin-left: calc(var(--ui-rct-depth) * 18px); }
.ui-rct[data-narrow] .ui-rct__card[data-path]:not([data-root])::before { border-color: var(--ui-rct-path); }
.ui-rct[data-narrow] .ui-rct__name { -webkit-line-clamp: 1; }
.ui-rct[data-narrow] .ui-rct__card-top { height: auto; }
.ui-rct[data-narrow] .ui-rct__card-in { gap: 4px; }
.ui-rct[data-narrow] .ui-rct__files:empty { display: none; }
.ui-rct__gate--inline { position: static; flex: none; margin-left: auto; transform: none; }

/* ----- The evidence under the tree ----- */
/* The same gray layer: the name on it, the evidence on a white card, the actions under it */
.ui-rct__panel { margin-top: 18px; overflow: hidden; border-radius: calc(var(--aui-radius-lg, 16px) - 2px); background: var(--ui-rct-tray); transition: height 280ms var(--ui-rct-ease); }
.ui-rct__panel-in { display: grid; gap: 4px; padding: 4px; animation: ui-rct-fade 220ms ease both; }
.ui-rct__panel:is([data-status="confirmed"], [data-status="failed"]) .ui-rct__glyph { color: var(--ui-rct-danger-fg); }
.ui-rct__panel-head { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 6px 8px 4px; }
.ui-rct__panel-card { display: grid; gap: 8px; min-width: 0; padding: 10px 12px; border-radius: calc(var(--aui-radius-lg, 16px) - 6px); background: var(--aui-surface, var(--ui-rct-card)); box-shadow: var(--aui-shadow-card, var(--ui-rct-shadow)); }
.ui-rct__panel-head { align-items: flex-start; }
.ui-rct__panel-head > :is(.ui-rct__tile, .ui-rct__glyph) { margin-top: 1px; }
.ui-rct__panel-name { flex: 0 1 auto; min-width: 0; font-weight: 500; line-height: 20px; color: var(--ui-rct-strong); overflow-wrap: anywhere; }
.ui-rct__panel-meta { flex: none; margin-left: auto; padding-top: 2px; font-size: 12px; line-height: 16px; color: var(--ui-rct-muted); font-variant-numeric: tabular-nums; }
.ui-rct__verdict { font-size: 12.5px; line-height: 18px; color: var(--ui-rct-text); overflow-wrap: anywhere; }
.ui-rct__verdict--quiet { color: var(--ui-rct-muted); }
.ui-rct__panel-files { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; margin: 0; padding: 0; list-style: none; }
.ui-rct__panel-files .ui-rct__file { max-width: 100%; }
.ui-rct__evidence { display: grid; gap: 4px; min-width: 0; }
.ui-rct__label { display: flex; gap: 6px; font-size: 10px; font-weight: 500; line-height: 16px; letter-spacing: 0.5px; text-transform: uppercase; color: var(--ui-rct-muted); }
.ui-rct__source { overflow: hidden; letter-spacing: 0; text-transform: none; color: var(--ui-rct-faint); white-space: nowrap; text-overflow: ellipsis; }
.ui-rct__code { max-height: 112px; margin: 0; padding: 8px 10px; overflow: auto; border-radius: calc(var(--aui-radius, 10px) - 3px); background: var(--ui-rct-well); box-shadow: inset 0 0 0 1px var(--ui-rct-line); font-family: var(--ui-rct-mono); font-size: 11.5px; line-height: 17px; color: var(--ui-rct-ink); white-space: pre-wrap; overflow-wrap: anywhere; scrollbar-width: thin; }
.ui-rct__actions { display: flex; justify-content: flex-end; gap: 6px; padding: 2px 0 0; }
.ui-rct__btn { display: inline-flex; align-items: center; height: 24px; padding: 0 8px; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); background: var(--aui-surface, var(--ui-rct-card)); box-shadow: var(--aui-shadow-card, var(--ui-rct-shadow)); font-size: 12px; font-weight: 500; color: var(--ui-rct-ink); transition: background-color 160ms ease, opacity 160ms ease; }
.ui-rct__btn:hover { background: var(--ui-rct-well); }
.ui-rct__btn--primary { background: var(--ui-rct-solid); box-shadow: none; color: var(--ui-rct-on-solid); }
.ui-rct__btn--primary:hover { background: var(--ui-rct-solid); opacity: 0.88; }
.ui-rct__btn:active { transform: scale(0.97); }

.ui-rct__spin { animation: ui-rct-spin 900ms linear infinite; }

@media (pointer: coarse) {
  .ui-rct__btn { height: 32px; padding: 0 10px; }
}

@keyframes ui-rct-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes ui-rct-pop { from { opacity: 0; scale: 0.9; } }
@keyframes ui-rct-fade { from { opacity: 0; } }
@keyframes ui-rct-spin { to { transform: rotate(360deg); } }
@keyframes ui-rct-shine { from { background-position: 100% 0; } to { background-position: 0 0; } }

@media (prefers-reduced-motion: reduce) {
  .ui-rct *, .ui-rct *::before, .ui-rct *::after { animation: none !important; transition: none !important; }
  .ui-rct__card[data-status="checking"] .ui-rct__name { background: none; color: var(--ui-rct-ink); }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-rct {
  --ui-rct-tray: var(--aui-subtle, #19191c);
  --ui-rct-card: #232326;
  --ui-rct-strong: var(--aui-ink, #ededed);
  --ui-rct-ink: var(--aui-ink, #ededed);
  --ui-rct-text: var(--aui-muted, #a1a1a6);
  --ui-rct-muted: var(--aui-muted, #7c7c82);
  --ui-rct-faint: var(--aui-placeholder, #4a4a50);
  --ui-rct-line: var(--aui-border, #2f2f34);
  --ui-rct-fill: var(--aui-subtle, #2c2c30);
  --ui-rct-well: var(--aui-subtle, #28282b);
  --ui-rct-rail: #3a3a40;
  --ui-rct-path: var(--aui-blue, #0190fe);
  --ui-rct-brand-bg: #1b2b4a;
  --ui-rct-brand-fg: #8ab4ff;
  --ui-rct-danger-bg: #3b1c14;
  --ui-rct-danger-fg: var(--aui-danger, #ff8a7a);
  --ui-rct-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-rct-solid: var(--aui-primary, #ededed);
  --ui-rct-on-solid: var(--aui-on-primary, #141416);
  --ui-rct-shine: rgba(255, 255, 255, 0.35);
  --ui-rct-shadow: 0 0 0 1px var(--ui-rct-line), 0 1px 2px rgba(0, 0, 0, 0.3);
  --ui-rct-shadow-hover: 0 0 0 1px #3a3a40, 0 2px 6px -2px rgba(0, 0, 0, 0.5);
  --ui-rct-shadow-off: 0 0 0 1px var(--ui-rct-line), 0 1px 2px rgba(0, 0, 0, 0);
}
`;
```

### Parallel Attempts
- Tier: Pro
- File path it installs to: components/ui/parallel-attempts.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useId, useState, type CSSProperties, type ReactNode } from "react";

/*
 * Parallel Attempts – an agent tries the same task several ways at once and the best one wins, in a single
 * self-contained file. A soft gray tray with the task, and on it, like a race, every attempt as a white card of its own – its model's logo, its approach and a bar that
 * grows while it works; when they're through, each one has a score, the best is marked and picked – and you can pick
 * another.
 *   · every row keeps its height: what it does right now turns into its outcome in place, nothing jumps
 *   · bars are tinted by state: running blue with a sweeping shine and a soft glow at its edge, done green,
 *     failed red – a failed one stops where it failed
 *   · the best finished attempt is marked "Best", picked on its own and gets a soft green wash, unless you pick
 *     another – point at a finished row and "Use this one" takes the place of its time and cost
 * The styles are injected below, so no extra files are needed.
 */

export type AttemptStatus = "running" | "done" | "failed";

export type Attempt = {
  id: string;
  /** A short name – e.g. "Attempt A" */
  name: string;
  /** How this one goes about it, in a few words – e.g. "Mock the payment API" */
  approach: string;
  /** The model behind it – shown after the name */
  model?: string;
  /** A small mark, e.g. the model maker's logo */
  icon?: ReactNode;
  status: AttemptStatus;
  /** How far it is, 0 to 1 – the bar's length while it runs */
  progress?: number;
  /** What it does right now, while it runs – e.g. "Running tests 12/20" */
  step?: string;
  /** 0–100 once done – the highest finished score is the best */
  score?: number;
  /** One line about the outcome – e.g. "20/20 runs green" or the error */
  note?: string;
  /** How long it took, in ms */
  took?: number;
  cost?: number;
};

export type ParallelAttemptsProps = {
  attempts: Attempt[];
  /** What all of them try to do – e.g. "Fix the flaky checkout test" */
  task?: string;
  /** Controlled pick – defaults to the best finished attempt */
  picked?: string | null;
  onPick?: (attempt: Attempt) => void;
  /** Formats every cost – defaults to dollars, e.g. "$0.31" */
  formatCost?: (amount: number) => string;
  title?: string;
  className?: string;
};

/* ---------- Helpers ---------- */

const SEC = 1000;
const dollars = (n: number): string => {
  if (n < 0) return `-${dollars(-n)}`;
  return n === 0 ? "$0" : n < 0.001 ? "<$0.001" : n < 0.01 ? `$${n.toFixed(3)}` : n < 100 ? `$${n.toFixed(2)}` : `$${Math.round(n).toLocaleString("en-US")}`;
};
const pad = (n: number) => String(n).padStart(2, "0");
const took = (ms: number) => {
  if (ms < SEC) return `${Math.max(0, Math.round(ms))}ms`;
  if (ms < 10 * SEC) return `${(ms / SEC).toFixed(1)}s`;
  const s = Math.round(ms / SEC);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${pad(s % 60)}s`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h}h ${pad(m % 60)}m` : `${Math.floor(h / 24)}d ${h % 24}h`;
};
/** A number the card can show – NaN and Infinity count as not given */
const num = (n?: number) => (n !== undefined && Number.isFinite(n) ? n : undefined);
const count = new Intl.NumberFormat("en");
/** The first whole letter or digit – never half an emoji */
const initial = (name: string) => (name.match(/[\p{L}\p{N}]/u)?.[0] ?? "").toUpperCase();
const STATUS: Record<AttemptStatus, string> = { running: "Running", done: "Done", failed: "Failed" };

/* ---------- Icons ---------- */

/* Three lanes and a finish mark for the title (drawn for affectUI) */
const RaceMark = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="1.5" y="2.5" width="9" height="2.4" rx="1.2" fill="currentColor" />
    <rect x="1.5" y="6.8" width="12" height="2.4" rx="1.2" fill="currentColor" opacity="0.55" />
    <rect x="1.5" y="11.1" width="6" height="2.4" rx="1.2" fill="currentColor" opacity="0.3" />
  </svg>
);
/* Tick: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) */
const Tick = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M5 14L8.5 17.5L19 6.5" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.4" />
  </svg>
);

export function ParallelAttempts({ attempts, task, picked: pickedProp, onPick, formatCost = dollars, title, className }: ParallelAttemptsProps) {
  const [own, setOwn] = useState<string | null>(null);
  const label = useId();

  const finished = attempts.filter((a) => a.status !== "running");
  const done = attempts.filter((a) => a.status === "done");
  const best = done.reduce<Attempt | undefined>((b, a) => (b === undefined || (num(a.score) ?? 0) > (num(b.score) ?? 0) ? a : b), undefined);
  const settled = finished.length === attempts.length && attempts.length > 0;
  // The best one is picked on its own once all are through – unless you picked one yourself
  const picked = pickedProp !== undefined ? pickedProp : (own ?? (settled ? (best?.id ?? null) : null));
  const cost = attempts.reduce((sum, a) => sum + (num(a.cost) ?? 0), 0);
  const pick = (a: Attempt) => {
    setOwn(a.id);
    onPick?.(a);
  };

  return (
    <div className={["ui-pa", className].filter(Boolean).join(" ")}>
      <style href="ui-parallel-attempts" precedence="default">
        {css}
      </style>

      <header className="ui-pa__bar">
        <span className="ui-pa__mark">
          <RaceMark />
        </span>
        <span className="ui-pa__title" id={label} dir="auto" title={title}>
          {title ?? `Best of ${count.format(attempts.length)}`}
        </span>
        {task && (
          <span className="ui-pa__task" dir="auto" title={task}>
            {task}
          </span>
        )}
        <span className="ui-pa__sum">
          <span>
            <b>{count.format(finished.length)}</b> of {count.format(attempts.length)} done
          </span>
          <span>
            <b>{formatCost(cost)}</b>
          </span>
        </span>
      </header>

      <div className="ui-pa__panel" role="radiogroup" aria-labelledby={label}>
        {attempts.map((a, i) => {
          const isBest = settled && a.id === best?.id;
          const isPicked = a.id === picked;
          const line = a.status === "running" ? a.step ?? "Working…" : a.note ?? STATUS[a.status];
          const progress = a.status === "done" ? 1 : Math.max(0.03, Math.min(1, num(a.progress) ?? 0));
          const score = num(a.score);
          const meta = [num(a.took) !== undefined ? took(a.took!) : undefined, num(a.cost) !== undefined ? formatCost(a.cost!) : undefined].filter(Boolean).join(" · ");
          return (
            <div
              key={a.id}
              className="ui-pa__row"
              data-status={a.status}
              data-best={isBest ? "" : undefined}
              data-picked={isPicked ? "" : undefined}
              data-quiet={settled && picked && !isPicked ? "" : undefined}
              style={{ "--i": i, "--p": progress } as CSSProperties}
            >
              {/* Two lines, always: what and how – then what it does right now, which turns into how it went */}
              <span className="ui-pa__icon" aria-hidden="true">
                {a.icon ?? initial(a.name)}
              </span>
              <div className="ui-pa__who">
                <span className="ui-pa__name" title={[a.name, a.model, a.approach].filter(Boolean).join(" · ")}>
                  <span className="ui-pa__name-text" dir="auto">
                    {a.name}
                  </span>
                  {a.model && <span className="ui-pa__model">{a.model}</span>}
                  {a.approach && (
                    <span className="ui-pa__approach" dir="auto">
                      {a.approach}
                    </span>
                  )}
                </span>
                <span className="ui-pa__line" key={a.status} dir="auto" title={line}>
                  {line}
                </span>
              </div>

              <div className="ui-pa__lane" aria-hidden="true">
                <span className="ui-pa__fill" />
              </div>

              <div className="ui-pa__end">
                <span className="ui-pa__score" key={a.status}>
                  {a.status === "running" ? (
                    <span className="ui-pa__pct">{Math.round(progress * 100)}%</span>
                  ) : a.status === "failed" ? (
                    <span className="ui-pa__failed">Failed</span>
                  ) : (
                    <>
                      {isBest && <span className="ui-pa__best">Best</span>}
                      {score !== undefined ? Math.round(score) : STATUS.done}
                    </>
                  )}
                </span>
                <span className="ui-pa__meta-slot">
                  <span className="ui-pa__meta" data-hide={a.status === "done" && (isPicked || settled) ? "" : undefined}>
                    {meta}
                  </span>
                  {a.status === "done" && settled && (
                    <button
                      type="button"
                      role="radio"
                      aria-checked={isPicked}
                      className="ui-pa__use"
                      data-on={isPicked ? "" : undefined}
                      onClick={() => pick(a)}
                      aria-label={`${isPicked ? "Using" : "Use"} ${a.name}${score !== undefined ? `, score ${Math.round(score)}` : ""}`}
                    >
                      {isPicked ? (
                        <>
                          <Tick />
                          In use
                        </>
                      ) : (
                        "Use this one"
                      )}
                    </button>
                  )}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const css = /* css */ `
/* Colors, sizes and motion as variables – override them on .ui-pa */
.ui-pa {
  --ui-pa-tray: var(--aui-subtle, #f0f0f0);
  --ui-pa-panel: var(--aui-surface, #ffffff);
  --ui-pa-card: #ffffff;
  --ui-pa-strong: var(--aui-ink, #171717);
  --ui-pa-ink: var(--aui-ink, #171717);
  --ui-pa-text: var(--aui-muted, #6b6b6b);
  --ui-pa-muted: var(--aui-muted, #8a8a8a);
  --ui-pa-faint: var(--aui-placeholder, #c2c2c2);
  --ui-pa-line: var(--aui-border, #ececec);
  --ui-pa-fill: var(--aui-subtle, rgba(0, 0, 0, 0.05));
  --ui-pa-track: #f2f2f2;
  --ui-pa-accent: var(--aui-blue, #4fb0fe);
  --ui-pa-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  /* Bars by state: a tint, its edge and the ink */
  --ui-pa-running-bg: #e3f3ff;
  --ui-pa-running-edge: #a9d9ff;
  --ui-pa-running-ink: var(--aui-blue, #0190fe);
  --ui-pa-done-bg: #ddf2e6;
  --ui-pa-done-edge: #9fd9b7;
  --ui-pa-done-ink: var(--aui-success, #1e8a4f);
  --ui-pa-failed-bg: #fde3df;
  --ui-pa-failed-edge: #ff8a7a;
  --ui-pa-failed-ink: var(--aui-danger, #c4320a);
  --ui-pa-best-bg: #c5ead4;
  --ui-pa-best-edge: var(--aui-green, #5fc88a);
  --ui-pa-shine: rgba(255, 255, 255, 0.9);
  --ui-pa-wash: #f3fbf6;
  --ui-pa-shadow: 0 0 0 1px var(--aui-border, #ececec), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-pa-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  position: relative;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-pa-tray);
  container: ui-pa / inline-size;
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  font-weight: 400;
  line-height: 20px;
  letter-spacing: -0.006em;
  color: var(--ui-pa-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-pa *, .ui-pa *::before, .ui-pa *::after { box-sizing: border-box; }
:where(.ui-pa) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; letter-spacing: inherit; text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-pa button:focus-visible { outline: 2px solid var(--ui-pa-focus); outline-offset: 2px; }
.ui-pa svg { display: block; flex: none; }

/* ----- On the tray: what they try, how many are through ----- */
.ui-pa__bar { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-width: 0; padding: 8px 12px 12px; }
.ui-pa__mark { display: grid; flex: none; place-items: center; width: 16px; color: var(--ui-pa-accent); }
.ui-pa__title { flex: 0 1 auto; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 600; color: var(--ui-pa-strong); }
.ui-pa__task { min-width: 0; overflow: hidden; font-size: 13px; color: var(--ui-pa-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-pa__sum { display: flex; align-items: center; gap: 14px; margin-left: auto; font-size: 13px; line-height: 18px; color: var(--ui-pa-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.ui-pa__sum b { font-weight: 600; color: var(--ui-pa-ink); }

/* ----- One white card per attempt, stacked on the tray ----- */
.ui-pa__panel { display: grid; gap: 4px; }
.ui-pa__row { position: relative; display: grid; grid-template-columns: 32px minmax(0, 1fr) minmax(120px, 36%) minmax(100px, auto); align-items: center; column-gap: 14px; padding: 14px 18px 14px 14px; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-pa-panel); box-shadow: var(--aui-shadow-card, var(--ui-pa-shadow)); transition: opacity 320ms ease, background-color 500ms ease, box-shadow 300ms ease; animation: ui-pa-in 420ms var(--ui-pa-ease) calc(min(var(--i, 0), 12) * 70ms) backwards; }
.ui-pa__row > .ui-pa__lane { margin-left: 6px; }
/* The model's logo on a small square tile */
.ui-pa__icon { display: grid; place-items: center; width: 32px; height: 32px; border-radius: 9px; background: var(--ui-pa-card); box-shadow: var(--ui-pa-shadow); font-size: 13px; font-weight: 600; color: var(--ui-pa-text); }
.ui-pa__icon > svg { width: 16px; height: 16px; }
/* The one in use gets a soft green wash and edge; once one is picked, the others step back a little */
.ui-pa__row[data-picked] { background: var(--ui-pa-wash); box-shadow: 0 0 0 1px var(--ui-pa-done-edge), 0 1px 2px rgba(0, 0, 0, 0.04); }
.ui-pa__row[data-quiet] { opacity: 0.55; }
.ui-pa__row[data-quiet]:hover, .ui-pa__row[data-quiet]:focus-within { opacity: 1; }

/* Two lines, always the same height */
.ui-pa__who { display: grid; min-width: 0; }
.ui-pa__name { display: flex; align-items: baseline; gap: 6px; min-width: 0; font-weight: 600; line-height: 20px; color: var(--ui-pa-ink); white-space: nowrap; }
.ui-pa__model { flex: 0 10 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; font-weight: 400; color: var(--ui-pa-muted); }
.ui-pa__name-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-pa__approach { flex: 0 100 auto; min-width: 0; overflow: hidden; font-weight: 400; color: var(--ui-pa-muted); text-overflow: ellipsis; }
.ui-pa__approach::before { content: "·"; margin-right: 6px; color: var(--ui-pa-faint); }
.ui-pa__line { overflow: hidden; font-size: 13px; line-height: 19px; color: var(--ui-pa-text); white-space: nowrap; text-overflow: ellipsis; animation: ui-pa-fade 320ms ease both; }
.ui-pa__row[data-status="running"] .ui-pa__line { color: var(--k-ink); }
.ui-pa__row[data-status="failed"] .ui-pa__line { color: var(--ui-pa-failed-ink); }

/* The bar: a tint with an edge; running, a shine sweeps over it and its leading edge glows */
.ui-pa__lane { position: relative; height: 10px; border-radius: 5px; background: var(--ui-pa-track); }
.ui-pa__fill { position: absolute; inset: 0 auto 0 0; width: calc(var(--p) * 100%); border-radius: 5px; background: var(--k-bg); box-shadow: inset 0 0 0 1px var(--k-edge); overflow: hidden; transition: width 600ms var(--ui-pa-ease), background-color 400ms ease, box-shadow 400ms ease; }
.ui-pa__row[data-status="running"] .ui-pa__fill::before { content: ""; position: absolute; inset: 0 auto 0 0; width: 60px; background: linear-gradient(90deg, transparent, var(--ui-pa-shine), transparent); opacity: 0.85; animation: ui-pa-sweep 1500ms linear infinite; }
.ui-pa__row[data-status="running"] .ui-pa__fill::after { content: ""; position: absolute; top: 0; right: 0; bottom: 0; width: 24px; background: linear-gradient(90deg, transparent, var(--k-edge)); animation: ui-pa-glow 1100ms ease-in-out infinite alternate; }
.ui-pa__row[data-best] .ui-pa__fill { background: var(--ui-pa-best-bg); box-shadow: inset 0 0 0 1px var(--ui-pa-best-edge); }

/* On the right: the share done, then the score (or Failed) – and under it time and cost, or the pick */
.ui-pa__end { display: grid; justify-items: end; min-width: 0; text-align: right; }
.ui-pa__score { display: inline-flex; align-items: center; gap: 6px; font-size: 14px; font-weight: 600; line-height: 20px; color: var(--ui-pa-ink); font-variant-numeric: tabular-nums; animation: ui-pa-fade 320ms ease both; }
.ui-pa__pct { font-weight: 400; color: var(--ui-pa-muted); }
.ui-pa__failed { font-weight: 500; color: var(--ui-pa-failed-ink); }
.ui-pa__best { height: 20px; padding: 0 8px; border-radius: 999px; background: var(--ui-pa-done-bg); font-size: 12px; font-weight: 500; line-height: 20px; color: var(--ui-pa-done-ink); animation: ui-pa-pop 420ms var(--ui-pa-ease) both; }
.ui-pa__meta-slot { position: relative; display: grid; justify-items: end; height: 19px; }
.ui-pa__meta { font-size: 13px; line-height: 19px; color: var(--ui-pa-muted); font-variant-numeric: tabular-nums; white-space: nowrap; transition: opacity 160ms ease; }
.ui-pa__use { position: absolute; top: -4px; right: -8px; display: inline-flex; align-items: center; gap: 4px; height: 26px; padding: 0 9px; border-radius: 999px; font-size: 13px; font-weight: 500; color: var(--ui-pa-text); white-space: nowrap; opacity: 0; transition: opacity 160ms ease, background-color 160ms ease, color 160ms ease; }
/* Pointing at a finished card: its time and cost make room for "Use this one" – the one in use says so */
.ui-pa__row:hover .ui-pa__meta[data-hide], .ui-pa__row:focus-within .ui-pa__meta[data-hide], .ui-pa__row[data-picked] .ui-pa__meta[data-hide] { opacity: 0; }
.ui-pa__row:hover .ui-pa__use, .ui-pa__use:focus-visible, .ui-pa__use[data-on] { opacity: 1; }
.ui-pa__use:hover { background: var(--ui-pa-fill); color: var(--ui-pa-ink); }
.ui-pa__use[data-on] { color: var(--ui-pa-done-ink); cursor: default; }
.ui-pa__use[data-on]:hover { background: none; }

/* Every state's colors in one place */
.ui-pa [data-status="running"] { --k-bg: var(--ui-pa-running-bg); --k-edge: var(--ui-pa-running-edge); --k-ink: var(--ui-pa-running-ink); }
.ui-pa [data-status="done"] { --k-bg: var(--ui-pa-done-bg); --k-edge: var(--ui-pa-done-edge); --k-ink: var(--ui-pa-done-ink); }
.ui-pa [data-status="failed"] { --k-bg: var(--ui-pa-failed-bg); --k-edge: var(--ui-pa-failed-edge); --k-ink: var(--ui-pa-failed-ink); }

/* ----- Narrow: the bar under the name, the score beside it ----- */
@container ui-pa (max-width: 560px) {
  .ui-pa__sum { flex-basis: 100%; justify-content: space-between; margin-left: 0; }
  .ui-pa__row { grid-template-columns: 32px minmax(0, 1fr) minmax(88px, auto); grid-template-areas: "icon who end" "lane lane lane"; row-gap: 12px; column-gap: 12px; padding: 14px 16px 16px 14px; }
  .ui-pa__icon { grid-area: icon; }
  .ui-pa__who { grid-area: who; }
  .ui-pa__end { grid-area: end; }
  .ui-pa__row > .ui-pa__lane { grid-area: lane; margin-left: 0; }
  .ui-pa__approach { display: none; }
  /* The step and the outcome get two lines here – always reserved, so nothing jumps when one turns into the other */
  .ui-pa__line { display: -webkit-box; min-height: 38px; white-space: normal; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
}

@keyframes ui-pa-in { from { opacity: 0; transform: translateY(4px); } }
@keyframes ui-pa-fade { from { opacity: 0; } }
@keyframes ui-pa-pop { 0% { opacity: 0; transform: scale(0.8); } 60% { opacity: 1; transform: scale(1.06); } 100% { transform: scale(1); } }
@keyframes ui-pa-sweep { from { transform: translateX(-60px); } to { transform: translateX(900px); } }
@keyframes ui-pa-glow { from { opacity: 0.45; } to { opacity: 1; } }

/* Touch screens can't point: "Use this one" shows on every finished card, in place of its time and cost */
@media (hover: none) {
  .ui-pa__use { opacity: 1; }
  .ui-pa__meta[data-hide] { opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-pa *, .ui-pa *::before, .ui-pa *::after { animation: none !important; transition: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-pa {
  --ui-pa-tray: var(--aui-subtle, #1a1a1c);
  --ui-pa-panel: var(--aui-surface, #232326);
  --ui-pa-card: #2a2a2e;
  --ui-pa-strong: var(--aui-ink, #f5f5f5);
  --ui-pa-ink: var(--aui-ink, #f0f0f0);
  --ui-pa-text: var(--aui-muted, #a1a1a1);
  --ui-pa-muted: var(--aui-muted, #8a8a8a);
  --ui-pa-faint: var(--aui-placeholder, #5c5c5c);
  --ui-pa-line: var(--aui-border, #2e2e31);
  --ui-pa-fill: var(--aui-subtle, rgba(255, 255, 255, 0.06));
  --ui-pa-track: #2b2b2f;
  --ui-pa-accent: var(--aui-blue, #4fb0fe);
  --ui-pa-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-pa-running-bg: #1d364d;
  --ui-pa-running-edge: var(--aui-blue, #0190fe);
  --ui-pa-running-ink: #8bcbfe;
  --ui-pa-done-bg: #153222;
  --ui-pa-done-edge: #1e8a4f;
  --ui-pa-done-ink: var(--aui-green, #5fc88a);
  --ui-pa-failed-bg: #3d1e16;
  --ui-pa-failed-edge: #c4320a;
  --ui-pa-failed-ink: var(--aui-danger, #ff8a7a);
  --ui-pa-best-bg: #1d4a31;
  --ui-pa-best-edge: #3f9a68;
  --ui-pa-shine: rgba(255, 255, 255, 0.28);
  --ui-pa-wash: #173022;
  --ui-pa-shadow: 0 0 0 1px var(--aui-border, #2e2e31), 0 1px 2px rgba(0, 0, 0, 0.4);
}
`;
```

### Agent Loop
- Tier: Pro
- File path it installs to: components/ui/agent-loop.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";

/*
 * Agent Loop – a run of agents working in steps, in a single self-contained file. The classic style:
 * rounder card with a hairline border, rounder steps, pill tags, firmer type.
 *   · every step is a card in one row – Plan, Build, QA, Review, Security – with the agent's pixel mark, its
 *     model's logo, its status, a line on what it did, the time and the tokens
 *   · the running step takes a soft wash of the agent's blue and fills a progress bar with a glowing leading edge
 *   · every time the run went back – QA back to Build – is an arc underneath with a count
 *   · short blue sparks run along the lines the run has taken, fading from the head to the tail; when the run goes
 *     back, one runs back along that arc at once and its count rolls up
 *   · under the row sit the run's artifacts – browser screenshots and logs – each tied to the step that made it
 * Point at a step and its loops and artifacts come forward; click a step, a count or an artifact and its card opens.
 * Short of room (a phone) the steps stack and the arcs run down the right side.
 * The styles are injected below, so no extra files are needed.
 */

export type LoopStatus = "queued" | "running" | "done" | "failed";

export type LoopStep = {
  id: string;
  label: string;
  status: LoopStatus;
  /** The agent doing it – its pixel mark comes from its id (by default the step's id) */
  agent?: { id?: string; name?: string; /** Its pixel mark's color – by default one per step from a quiet palette */ color?: string };
  /** The model it runs on, with the maker's logo before it */
  model?: string;
  logo?: ReactNode;
  /** One line on what it did, or is doing */
  summary?: string;
  /** Time spent on it so far, ms – all runs together */
  time?: number;
  tokens?: number;
  /** 0–1 while running; left out, the bar sweeps */
  progress?: number;
  /** The tools it works with – small overlapping tiles with their logos on the card, by name in its card */
  tools?: { name: string; logo?: ReactNode }[];
};

export type LoopBack = {
  /** By default from->to */
  id?: string;
  /** The step that sent the run back … */
  from: string;
  /** … and the earlier step it went back to – the same step is a retry */
  to: string;
  /** How often the run went back this way */
  count: number;
  /** What made it go back – "tests failed", "changes requested" */
  label?: string;
  /** Why, one per time, oldest first – listed in its card */
  reasons?: string[];
};

export type LoopArtifact = {
  id: string;
  title: string;
  /** A screenshot shows an image (src) or your own preview; a log shows its last lines */
  kind: "screenshot" | "log";
  /** The step that made it */
  step?: string;
  status?: "pass" | "fail" | "pending";
  src?: string;
  preview?: ReactNode;
  /** Log lines – ones starting with ✗, FAIL or error read red, ✓, PASS or ok green */
  lines?: string[];
  /** A line under the title in its card – the viewport, the duration */
  meta?: string;
  /** Where it comes from – the browser, the CI – a small logo before its title */
  logo?: ReactNode;
};

export type AgentLoopProps = {
  steps: LoopStep[];
  loops?: LoopBack[];
  artifacts?: LoopArtifact[];
  title?: string;
  /** Next to the title – the repo, the branch */
  subtitle?: string;
  /** Before the subtitle – e.g. the GitHub logo for a repo */
  logo?: ReactNode;
  /** By default 1 + every time the run went back */
  iteration?: number;
  /** A step, a loop or an artifact opened – null when its card closes */
  onSelect?: (item: { step: LoopStep } | { loop: LoopBack } | { artifact: LoopArtifact } | null) => void;
  /** Anything else under the artifacts – open issues, actions */
  children?: ReactNode;
  /** Formats a time – 12s, 2m 05s by default */
  formatTime?: (ms: number) => string;
  className?: string;
};

/* ---------- Helpers ---------- */

const took = (ms: number) => {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}m ${String(s % 60).padStart(2, "0")}s` : `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
};
const ok = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n);
const num = (n: number) => new Intl.NumberFormat("en").format(Math.max(0, Math.round(n)));
/** Tokens short – 840, 48K, 1.2M */
const tok = (n: number) => (n >= 1000 ? new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: n >= 10_000 ? 0 : 1 }).format(Math.max(0, n)) : num(n));
const lid = (l: LoopBack) => l.id ?? `${l.from}->${l.to}`;
const STATUS: Record<LoopStatus, string> = { queued: "Queued", running: "Running", done: "Done", failed: "Failed" };
const tone = (line: string) => (/^\s*(✗|×|fail|err)/i.test(line) ? "bad" : /^\s*(✓|pass|ok\b)/i.test(line) ? "ok" : undefined);

/** Twinkle order of a pixel mark – a diagonal wave */
const WAVE = [0, 120, 240, 120, 240, 360, 240, 360, 480];
/** The agent's own pixel mark: a 3×3 pattern, mirrored left to right, from its id – never fewer than five squares */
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

/** One color per agent, so you can tell them apart – purple, green, orange, blue, pink, teal, amber, cyan */
const COLORS = ["#a651f0", "#3fb873", "#f28a2e", "#0190fe", "#ee3e9e", "#13b3a0", "#e8b000", "#14b3f0"];
function Mark({ id, busy, color }: { id: string; busy?: boolean; color?: string }) {
  return (
    <span className="ui-alp__mark" data-busy={busy ? "" : undefined} aria-hidden="true" style={color ? ({ "--ui-alp-mark": color } as CSSProperties) : undefined}>
      {pattern(id).map((on, i) => (
        <i key={i} data-on={on ? "" : undefined} style={{ animationDelay: `${WAVE[i]}ms` }} />
      ))}
    </span>
  );
}

/* Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com), redrawn at 12px */
const CloseIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M18 6 6 18M6 6l12 12" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
  </svg>
);
const ArrowIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M5 12h14m-5-5 5 5-5 5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
/** A step's status, quiet and grey like Linear's: a dashed ring waiting, a check done, a cross failed – running has its bar */
const StatusIcon = ({ status }: { status: LoopStatus }) =>
  status === "running" ? null : (
    <svg className="ui-alp__icon" data-status={status} width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {status === "queued" ? (
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2" strokeDasharray="3.5 3.2" />
      ) : (
        <>
          <circle cx="12" cy="12" r="10" fill="currentColor" />
          <path d={status === "done" ? "M7.5 12.5l3 3 6-6.5" : "M9 9l6 6M15 9l-6 6"} stroke="var(--ui-alp-box)" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
        </>
      )}
    </svg>
  );

/* ---------- Sparks along the lines ---------- */

/**
 * Short blue streaks running along the lines the run has taken – a line on the line, full at its head and fading to
 * nothing at its tail. A few run now and then on their own, more often into the step at work; when the run goes
 * back, one runs back along that arc at once
 */
const POOL = 4;
const TAIL = 46;
type SparkLine = { id: string; w: number };
function Sparks({ svg, lines, burst }: { svg: { current: SVGSVGElement | null }; lines: SparkLine[]; burst: { id: string; n: number } | null }) {
  const uid = "ui-alp-sp" + useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const paths = useRef<(SVGPathElement | null)[]>([]);
  const grads = useRef<(SVGLinearGradientElement | null)[]>([]);
  const linesRef = useRef(lines);
  linesRef.current = lines;
  // The last slot is kept for the spark that answers the run going back
  const sparks = useRef(Array.from({ length: POOL + 1 }, () => ({ id: "", start: Infinity, dur: 1000 }))).current;
  useEffect(() => {
    if (!burst) return;
    sparks[POOL] = { id: burst.id, start: performance.now(), dur: 0 };
  }, [burst, sparks]);
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    const pick = () => {
      const list = linesRef.current;
      const total = list.reduce((n, l) => n + l.w, 0);
      let r = Math.random() * total;
      return list.find((l) => (r -= l.w) < 0)?.id ?? "";
    };
    const now0 = performance.now();
    sparks.forEach((sp, k) => k < POOL && Object.assign(sp, { id: "", start: now0 + 400 + Math.random() * 2400 }));
    let frame = 0;
    const tick = (now: number) => {
      sparks.forEach((sp, k) => {
        const path = paths.current[k];
        const grad = grads.current[k];
        if (!path || !grad) return;
        if (now < sp.start) return void (path.style.opacity = "0");
        if (!sp.id && k < POOL) sp.id = pick();
        const line = sp.id ? svg.current?.querySelector<SVGPathElement>(`[data-spark="${CSS.escape(sp.id)}"]`) : null;
        const len = line?.getTotalLength() ?? 0;
        if (!line || len < 4) {
          path.style.opacity = "0";
          if (k < POOL) Object.assign(sp, { id: "", start: now + 600 + Math.random() * 1200 });
          else sp.start = Infinity;
          return;
        }
        // Its speed follows the length of the line – 0.7 to 1.5 s
        if (!sp.dur) sp.dur = Math.max(700, Math.min(1500, len * 4));
        const p = (now - sp.start) / sp.dur;
        if (p >= 1) {
          path.style.opacity = "0";
          if (k < POOL) Object.assign(sp, { id: "", start: now + 500 + Math.random() * 2000, dur: 0 });
          else sp.start = Infinity;
          return;
        }
        const tail = Math.min(TAIL, len * 0.6);
        const run = p * (len + tail);
        const head = Math.min(len, run);
        const from = Math.max(0, Math.min(len, run - tail));
        if (head - from < 0.5) return void (path.style.opacity = "0");
        const pts = Array.from({ length: 10 }, (_, j) => line.getPointAtLength(from + ((head - from) * j) / 9));
        path.setAttribute("d", "M" + pts.map((q) => `${q.x.toFixed(1)} ${q.y.toFixed(1)}`).join(" L"));
        const a = pts[0];
        const z = pts[pts.length - 1];
        grad.setAttribute("x1", a.x.toFixed(1));
        grad.setAttribute("y1", a.y.toFixed(1));
        grad.setAttribute("x2", z.x.toFixed(1));
        grad.setAttribute("y2", z.y.toFixed(1));
        path.style.opacity = String(Math.max(0, Math.min(1, p / 0.08, (1 - p) / 0.1)));
      });
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [svg, sparks]);
  return (
    <g className="ui-alp__sparks">
      <defs>
        {sparks.map((_, k) => (
          <linearGradient key={k} id={`${uid}-${k}`} gradientUnits="userSpaceOnUse" ref={(el) => void (grads.current[k] = el)}>
            <stop offset="0" style={{ stopColor: "var(--ui-alp-spark)", stopOpacity: 0 }} />
            <stop offset="1" style={{ stopColor: "var(--ui-alp-spark)", stopOpacity: 1 }} />
          </linearGradient>
        ))}
      </defs>
      {sparks.map((_, k) => (
        <path key={k} className="ui-alp__spark" stroke={`url(#${uid}-${k})`} ref={(el) => void (paths.current[k] = el)} style={{ opacity: 0 }} />
      ))}
    </g>
  );
}

/* ---------- The card: in the top layer, so no edge cuts it ---------- */

function Card({
  anchor,
  bounds,
  label,
  focusIn,
  wide,
  onClose,
  children,
}: {
  anchor: HTMLElement;
  bounds: { current: HTMLElement | null };
  label: string;
  focusIn?: boolean;
  wide?: boolean;
  onClose: (back?: boolean) => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (focusIn) ref.current?.querySelector<HTMLElement>(".ui-alp__card-close")?.focus();
  }, [focusIn]);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    try {
      el.showPopover?.();
    } catch {
      /* already open */
    }
    const put = () => {
      const a = anchor.getBoundingClientRect();
      const box = (bounds.current ?? document.body).getBoundingClientRect();
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      const lo = Math.max(8, box.left);
      const hi = Math.min(window.innerWidth - 8, box.right);
      const left = Math.min(Math.max(a.left + a.width / 2 - w / 2, lo), Math.max(lo, hi - w));
      let top = a.bottom + 8;
      let side = "below";
      if (top + h > window.innerHeight - 8 && a.top - 8 - h > 8) {
        top = a.top - 8 - h;
        side = "above";
      }
      el.style.left = `${Math.round(left)}px`;
      el.style.top = `${Math.round(top)}px`;
      el.dataset.side = side;
    };
    put();
    const ro = new ResizeObserver(put);
    ro.observe(el);
    window.addEventListener("scroll", put, true);
    window.addEventListener("resize", put);
    return () => {
      ro.disconnect();
      window.removeEventListener("scroll", put, true);
      window.removeEventListener("resize", put);
      try {
        el.hidePopover?.();
      } catch {
        /* already closed */
      }
    };
  }, [anchor, bounds]);
  // A click anywhere else closes it – a step, a count or an artifact opens its own; Esc closes it from anywhere
  useEffect(() => {
    const down = (e: PointerEvent) => {
      const t = e.target as Element;
      if (ref.current?.contains(t) || anchor.contains(t) || t.closest?.(".ui-alp__step, .ui-alp__count, .ui-alp__art")) return;
      onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose(true);
    };
    document.addEventListener("pointerdown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", down);
      document.removeEventListener("keydown", key);
    };
  }, [anchor, onClose]);
  return (
    <div ref={ref} popover="manual" role="dialog" aria-label={label} className="ui-alp__card" data-wide={wide ? "" : undefined}>
      {children}
    </div>
  );
}

/* An artifact's picture – the screenshot, or the log's last lines */
function Thumb({ a, lines = 6 }: { a: LoopArtifact; lines?: number }) {
  if (a.status === "pending") return <span className="ui-alp__thumb" data-pending="" aria-hidden="true" />;
  if (a.kind === "log")
    return (
      <span className="ui-alp__thumb ui-alp__thumb--log" aria-hidden="true">
        <span className="ui-alp__log">
          {(a.lines ?? []).slice(-lines).map((l, i) => (
            <span key={i} data-tone={tone(l)} dir="auto">
              {l || " "}
            </span>
          ))}
        </span>
      </span>
    );
  return (
    <span className="ui-alp__thumb" aria-hidden="true">
      {a.src ? <img src={a.src} alt="" loading="lazy" /> : a.preview}
    </span>
  );
}

/* ---------- The loop ---------- */

/* Geometry, px */
const NODE_H = 92;
const GAP = 18;
const MIN_W = 124;
const MAX_W = 260;
const LEVEL = 26;
/** Room around the cards inside the track – for their edges, shadows and focus rings */
const PAD = 6;
/** Room between a card and the lines that leave or reach it */
const EDGE = 6;
/** Narrower than this, the steps stack */
const STACK = 560;

type Box = { s: LoopStep; i: number; x: number; y: number; w: number };
type Arc = { l: LoopBack; id: string; from: Box; to: Box; d: string; head: string; chip: [number, number]; room: number };
type Link = { i: number; head: string };

export function AgentLoop({ steps, loops = [], artifacts = [], title = "Agent loop", subtitle, logo, iteration, onSelect, children, formatTime = took, className }: AgentLoopProps) {
  const root = useRef<HTMLElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = track.current;
    if (!el) return;
    // The track pads the cards on every side so their edges, shadows and focus rings are never cut
    const ro = new ResizeObserver(() => setW(el.clientWidth - 2 * PAD));
    ro.observe(el);
    setW(el.clientWidth - 2 * PAD);
    return () => ro.disconnect();
  }, []);

  const layout = useMemo(() => {
    const seen = new Set<string>();
    const list = steps.filter((s) => !seen.has(s.id) && seen.add(s.id));
    const at = new Map(list.map((s, i) => [s.id, i]));
    // Only loops back to an earlier step (or the same one), once each – the shorter ones inside, so they don't cross
    const ids = new Set<string>();
    const shown = loops
      .filter((l) => at.has(l.from) && at.has(l.to) && at.get(l.to)! <= at.get(l.from)! && !ids.has(lid(l)) && ids.add(lid(l)))
      .sort((p, q) => at.get(p.from)! - at.get(p.to)! - (at.get(q.from)! - at.get(q.to)!) || at.get(p.to)! - at.get(q.to)!);
    const n = list.length;
    const L = shown.length;
    const room = w || 900;
    const stacked = room < STACK;
    const r = 5;
    let boxes: Box[];
    let width: number;
    let height: number;
    let arcs: Arc[];
    let links: Link[];
    if (!stacked) {
      // One row: the cards share the width; short of room it scales down to fit
      // Short of room the gaps narrow first, down to 14px
      const gap = n > 1 ? Math.max(14, Math.min(GAP, (room - n * MIN_W) / (n - 1))) : GAP;
      const nodeW = n ? Math.max(MIN_W, Math.min(MAX_W, (room - (n - 1) * gap) / n)) : 0;
      boxes = list.map((s, i) => ({ s, i, x: i * (nodeW + gap), y: 0, w: nodeW }));
      width = n ? n * nodeW + (n - 1) * gap : 0;
      // Between two cards just an arrowhead, in the middle of the gap
      links = boxes.slice(1).map((b, k) => {
        const x = (boxes[k].x + nodeW + b.x) / 2;
        const y = NODE_H / 2;
        return { i: k, head: `M${x - 2.5} ${y - 4}L${x + 3} ${y}L${x - 2.5} ${y + 4}Z` };
      });
      // Underneath: down from the step that sent it back, along, up into the step it went back to
      arcs = shown.map((l, k) => {
        const a = boxes[at.get(l.from)!];
        const b = boxes[at.get(l.to)!];
        const outs = shown.filter((o) => o.from === l.from);
        const ins = shown.filter((o) => o.to === l.to);
        const sx = a.x + nodeW / 2 + 14 + outs.indexOf(l) * 10;
        const ex = b.x + nodeW / 2 - 14 - ins.indexOf(l) * 10;
        const y = NODE_H + EDGE;
        const ly = NODE_H + 30 + k * LEVEL;
        return {
          l, id: lid(l), from: a, to: b,
          d: `M${sx} ${y}V${ly - r}Q${sx} ${ly} ${sx - r} ${ly}H${ex + r}Q${ex} ${ly} ${ex} ${ly - r}V${y + 6}`,
          head: `M${ex - 3.5} ${y + 6}L${ex} ${y}L${ex + 3.5} ${y + 6}Z`,
          chip: [(sx + ex) / 2, ly], room: Math.max(0, sx - ex - 16),
        };
      });
      height = NODE_H + (L ? 30 + (L - 1) * LEVEL + 14 : 2);
    } else {
      // Stacked: the cards one under the other, the arcs down the right side
      const side = L ? 32 + (L - 1) * 22 + 22 : 0;
      const nodeW = Math.max(160, room - side);
      const G = 22;
      boxes = list.map((s, i) => ({ s, i, x: 0, y: i * (NODE_H + G), w: nodeW }));
      width = nodeW + side;
      links = boxes.slice(1).map((b, k) => {
        const x = 28;
        const y = (boxes[k].y + NODE_H + b.y) / 2;
        return { i: k, head: `M${x - 4} ${y - 2.5}L${x} ${y + 3}L${x + 4} ${y - 2.5}Z` };
      });
      arcs = shown.map((l, k) => {
        const a = boxes[at.get(l.from)!];
        const b = boxes[at.get(l.to)!];
        const outs = shown.filter((o) => o.from === l.from);
        const ins = shown.filter((o) => o.to === l.to);
        const sy = a.y + NODE_H / 2 + 12 + outs.indexOf(l) * 9;
        const ey = b.y + NODE_H / 2 - 12 - ins.indexOf(l) * 9;
        const x = nodeW + EDGE;
        const lx = nodeW + 26 + k * 22;
        return {
          l, id: lid(l), from: a, to: b,
          d: `M${x} ${sy}H${lx - r}Q${lx} ${sy} ${lx} ${sy - r}V${ey + r}Q${lx} ${ey} ${lx - r} ${ey}H${x + 6}`,
          head: `M${x + 6} ${ey - 3.5}L${x} ${ey}L${x + 6} ${ey + 3.5}Z`,
          chip: [lx, (sy + ey) / 2], room: 0,
        };
      });
      height = n ? n * NODE_H + (n - 1) * G : 0;
    }
    const fit = !stacked && w && width > w ? w / width : 1;
    return { boxes, arcs, links, width, height, fit, stacked };
  }, [steps, loops, w]);

  // How often each step ran: once, plus every time the run went back over it
  const runs = useMemo(() => {
    const m = new Map<string, number>();
    layout.boxes.forEach((b) => {
      const back = layout.arcs.reduce((n, a) => n + (a.to.i <= b.i && b.i <= a.from.i ? Math.max(0, a.l.count) : 0), 0);
      // A step waiting to run again hasn't had that run yet
      m.set(b.s.id, b.s.status === "queued" ? back : 1 + back);
    });
    return m;
  }, [layout]);

  // Sparks run along the lines the run has taken – most often into the step at work; when the run goes back, or the
  // next step starts, one runs along that line at once
  const svg = useRef<SVGSVGElement>(null);
  const running = layout.boxes.find((b) => b.s.status === "running");
  const sparkLines = useMemo<SparkLine[]>(
    () => [
      ...layout.arcs.filter((a) => a.l.count > 0).map((a) => ({ id: a.id, w: 1 })),
    ],
    [layout],
  );
  const prevRun = useRef<number | undefined>(running?.i);
  const prevCounts = useRef(new Map(layout.arcs.map((a) => [a.id, a.l.count])));
  const [burst, setBurst] = useState<{ id: string; n: number } | null>(null);
  useEffect(() => {
    const before = prevCounts.current;
    const up = layout.arcs.find((a) => (before.get(a.id) ?? a.l.count) < a.l.count);
    if (up) setBurst((o) => ({ id: up.id, n: (o?.n ?? 0) + 1 }));
    prevRun.current = running?.i;
    prevCounts.current = new Map(layout.arcs.map((a) => [a.id, a.l.count]));
  }, [layout.arcs, running]);

  // Pointing at a step brings its loops and artifacts forward; pointing at a count, its two steps
  const [hover, setHover] = useState<{ step?: string; loop?: string } | null>(null);
  const [open, setOpen] = useState<{ kind: "step" | "loop" | "art"; id: string; el: HTMLElement; kb?: boolean } | null>(null);
  const close = useCallback(
    (back?: boolean) => {
      setOpen((o) => {
        if (back && o) requestAnimationFrame(() => o.el.focus());
        if (o) onSelect?.(null);
        return null;
      });
    },
    [onSelect],
  );
  const focusStep = open?.kind === "step" ? open.id : hover?.step;
  const focusLoop = open?.kind === "loop" ? layout.arcs.find((a) => a.id === open.id) : hover?.loop ? layout.arcs.find((a) => a.id === hover.loop) : undefined;
  const litArc = (a: Arc) => (focusStep ? a.l.from === focusStep || a.l.to === focusStep : focusLoop ? a === focusLoop : false);
  const dimStep = (b: Box) => (focusLoop ? b.s.id !== focusLoop.l.from && b.s.id !== focusLoop.l.to : false);
  const focused = !!(focusStep || focusLoop);

  // The run as a whole
  const failed = layout.boxes.find((b) => b.s.status === "failed");
  const all = layout.boxes.length;
  const doneAll = all > 0 && layout.boxes.every((b) => b.s.status === "done");
  const state = failed ? "failed" : running ? "active" : doneAll ? "done" : layout.boxes.some((b) => b.s.status === "done") ? "paused" : "idle";
  const badge = { failed: `Failed · ${failed?.s.label}`, active: `Running · ${running?.s.label}`, done: "Done", paused: "Paused", idle: "Not started" }[state];
  const backs = layout.arcs.reduce((n, a) => n + Math.max(0, a.l.count), 0);
  const iter = ok(iteration) ? Math.max(1, Math.round(iteration)) : 1 + backs;
  const time = layout.boxes.reduce((n, b) => n + (ok(b.s.time) ? Math.max(0, b.s.time) : 0), 0);
  const tokens = layout.boxes.reduce((n, b) => n + (ok(b.s.tokens) ? Math.max(0, b.s.tokens) : 0), 0);
  const stepLabel = (id?: string) => layout.boxes.find((b) => b.s.id === id)?.s.label;

  // Arrow keys move between the steps
  const stepRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const onStepKey = (e: ReactKeyboardEvent, i: number) => {
    const next = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: all - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    stepRefs.current[Math.max(0, Math.min(all - 1, next))]?.focus();
  };

  const openStep = open?.kind === "step" ? layout.boxes.find((b) => b.s.id === open.id) : undefined;
  const openArc = open?.kind === "loop" ? layout.arcs.find((a) => a.id === open.id) : undefined;
  const openArt = open?.kind === "art" ? artifacts.find((a) => a.id === open.id) : undefined;
  const toggle = (kind: "step" | "loop" | "art", id: string, el: HTMLElement, kb: boolean, item: Parameters<NonNullable<AgentLoopProps["onSelect"]>>[0]) => {
    const isOpen = open?.kind === kind && open.id === id;
    setOpen(isOpen ? null : { kind, id, el, kb });
    onSelect?.(isOpen ? null : item);
  };

  return (
    <section ref={root} className={["ui-alp", className].filter(Boolean).join(" ")} aria-label={title}>
      <style href="ui-agent-loop" precedence="default">
        {css}
      </style>

      <div className="ui-alp__head">
        <span className="ui-alp__title">
          <b dir="auto">{title}</b>
          {subtitle ? (
            <span className="ui-alp__sub" dir="auto">
              {logo ? (
                <span className="ui-alp__tile" aria-hidden="true">
                  {logo}
                </span>
              ) : null}
              <span>{subtitle}</span>
            </span>
          ) : null}
        </span>
        {all ? (
          <span className="ui-alp__sum">
            <span className="ui-alp__nums">
              <span>Iteration {num(iter)}</span>
              {time ? <span>{formatTime(time)}</span> : null}
              {tokens ? <span>{tok(tokens)} tokens</span> : null}
            </span>
            <span className="ui-alp__badge" data-state={state} role="status">
              {state === "active" ? <span className="ui-alp__pulse" aria-hidden="true" /> : null}
              {badge}
            </span>
          </span>
        ) : null}
      </div>

      <div ref={track} className="ui-alp__track">
        {all ? (
          <div
            className="ui-alp__canvas"
            data-stacked={layout.stacked ? "" : undefined}
            data-focus={focused ? "" : undefined}
            style={{ width: layout.width, height: layout.height, zoom: layout.fit < 1 ? layout.fit : undefined } as CSSProperties}
          >
            <svg ref={svg} className="ui-alp__lines" width={layout.width} height={layout.height} viewBox={`0 0 ${layout.width} ${layout.height}`} aria-hidden="true">
              {/* From one step to the next */}
              {layout.links.map((k) => {
                const reached = layout.boxes[k.i + 1].s.status !== "queued";
                return (
                  <g key={`l${k.i}`} className="ui-alp__link" data-state={reached ? "done" : "never"} style={{ "--ui-alp-i": k.i } as CSSProperties}>
                    <path className="ui-alp__head" d={k.head} />
                  </g>
                );
              })}
              {/* Back to an earlier step */}
              {layout.arcs.map((a, i) => (
                <g key={a.id} className="ui-alp__arc" data-state={a.l.count > 0 ? "done" : "never"} data-lit={litArc(a) ? "" : undefined} style={{ "--ui-alp-i": i + layout.links.length } as CSSProperties}>
                  <path d={a.d} pathLength={1} data-spark={a.id} />
                  <path className="ui-alp__head" d={a.head} />
                </g>
              ))}
              <Sparks svg={svg} lines={sparkLines} burst={burst} />
            </svg>

            {/* The steps */}
            {layout.boxes.map((b) => {
              const s = b.s;
              const n = runs.get(s.id) ?? 0;
              const isOpen = open?.kind === "step" && open.id === s.id;
              // On the card only the tokens – the time is in its card and the header
              const meta = ok(s.tokens) ? `${tok(s.tokens)} tokens` : "";
              const p = ok(s.progress) ? Math.max(0, Math.min(1, s.progress)) : undefined;
              return (
                <button
                  key={s.id}
                  ref={(el) => void (stepRefs.current[b.i] = el)}
                  type="button"
                  className="ui-alp__step"
                  data-status={s.status}
                  data-dim={dimStep(b) ? "" : undefined}
                  style={{ left: b.x, top: b.y, width: b.w, "--ui-alp-i": b.i } as CSSProperties}
                  aria-expanded={isOpen}
                  aria-label={`${s.label}, step ${b.i + 1} of ${all}: ${STATUS[s.status]}${s.model ? `, ${s.model}` : ""}${s.summary ? `. ${s.summary}` : ""}${ok(s.time) ? `. ${formatTime(s.time)}` : ""}${meta ? `, ${meta}` : ""}${n > 1 ? `, ran ${num(n)} times` : ""}${s.tools?.length ? `. Tools: ${s.tools.map((t) => t.name).join(", ")}` : ""}`}
                  onPointerEnter={() => setHover({ step: s.id })}
                  onPointerLeave={() => setHover(null)}
                  onFocus={() => setHover({ step: s.id })}
                  onBlur={() => setHover(null)}
                  onKeyDown={(e) => onStepKey(e, b.i)}
                  onClick={(e) => toggle("step", s.id, e.currentTarget, e.detail === 0, { step: s })}
                >
                  <span className="ui-alp__step-top">
                    <Mark id={s.agent?.id ?? s.id} busy={s.status === "running"} color={s.agent?.color ?? (all > 1 ? COLORS[b.i % COLORS.length] : undefined)} />
                    <span className="ui-alp__step-name" dir="auto">
                      {s.label}
                    </span>
                    {s.model || s.logo ? (
                      <span className="ui-alp__step-model" dir="auto" title={s.model}>
                        {s.logo ? (
                          <span className="ui-alp__tile" aria-hidden="true">
                            {s.logo}
                          </span>
                        ) : null}
                        {s.model ? <span>{s.model}</span> : null}
                      </span>
                    ) : null}
                    <StatusIcon status={s.status} />
                  </span>
                  <span className="ui-alp__step-sum" dir="auto">
                    {s.summary ?? (s.status === "queued" ? "Waiting for its turn" : " ")}
                  </span>
                  <span className="ui-alp__step-meta">
                    <span>{meta || "–"}</span>
                    {s.tools?.length ? (
                      <span className="ui-alp__tiles" aria-hidden="true">
                        {s.tools.slice(0, s.tools.length > 3 ? 2 : 3).map((t, k) => (
                          <span key={k} className="ui-alp__tile" title={t.name}>
                            {t.logo ?? <b>{Array.from(t.name)[0]?.toUpperCase()}</b>}
                          </span>
                        ))}
                        {s.tools.length > 3 ? <span className="ui-alp__tile ui-alp__tile--more">+{s.tools.length - 2}</span> : null}
                      </span>
                    ) : null}
                  </span>
                  {s.status === "running" ? (
                    <span className="ui-alp__bar" data-sweep={p === undefined ? "" : undefined} aria-hidden="true">
                      <i style={{ width: p === undefined ? undefined : `${Math.max(4, p * 100)}%` }} />
                    </span>
                  ) : null}
                </button>
              );
            })}

            {/* How often the run went back – a count on each arc */}
            {layout.arcs.map((a) => {
              const n = Math.max(0, a.l.count);
              const isOpen = open?.kind === "loop" && open.id === a.id;
              const words = a.l.label && !layout.stacked && a.room > 70;
              return (
                <button
                  key={a.id}
                  type="button"
                  className="ui-alp__count"
                  data-never={n ? undefined : ""}
                  data-lit={litArc(a) ? "" : undefined}
                  style={{ left: a.chip[0], top: a.chip[1], maxWidth: words ? a.room : undefined }}
                  aria-expanded={isOpen}
                  aria-label={`${a.l.label ? `${a.l.label}: ` : ""}${a.from.s.label} back to ${a.to.s.label}, ${n ? `${num(n)} ${n === 1 ? "time" : "times"}` : "never"}`}
                  onPointerEnter={() => setHover({ loop: a.id })}
                  onPointerLeave={() => setHover(null)}
                  onFocus={() => setHover({ loop: a.id })}
                  onBlur={() => setHover(null)}
                  onClick={(e) => toggle("loop", a.id, e.currentTarget, e.detail === 0, { loop: a.l })}
                >
                  {words ? (
                    <span className="ui-alp__count-label" dir="auto">
                      {a.l.label}
                    </span>
                  ) : null}
                  <span key={n} className="ui-alp__count-n">
                    {num(n)}×
                  </span>
                </button>
              );
            })}
          </div>
        ) : (
          <p className="ui-alp__empty">No steps yet</p>
        )}
      </div>

      {/* What the run made – screenshots and logs */}
      {artifacts.length ? (
        <div className="ui-alp__arts">
          <p className="ui-alp__arts-head">
            <span>Artifacts</span>
            <span>{num(artifacts.length)}</span>
          </p>
          <ul className="ui-alp__arts-grid">
            {artifacts.map((a, i) => {
              const from = stepLabel(a.step);
              const dim = focusStep ? a.step !== focusStep : focusLoop ? a.step !== focusLoop.l.from && a.step !== focusLoop.l.to : false;
              const isOpen = open?.kind === "art" && open.id === a.id;
              return (
                <li key={a.id} style={{ "--ui-alp-i": i } as CSSProperties}>
                  <button
                    type="button"
                    className="ui-alp__art"
                    data-dim={dim ? "" : undefined}
                    data-status={a.status}
                    aria-expanded={isOpen}
                    aria-label={`${a.title}${from ? `, from ${from}` : ""}${a.status === "pending" ? ", pending" : a.status ? `, ${a.status === "pass" ? "passed" : "failed"}` : ""}`}
                    onClick={(e) => toggle("art", a.id, e.currentTarget, e.detail === 0, { artifact: a })}
                  >
                    <span className="ui-alp__art-pic">
                      <Thumb a={a} lines={4} />
                      {a.status && a.status !== "pending" ? (
                        <span className="ui-alp__status ui-alp__art-badge" data-status={a.status === "pass" ? "done" : "failed"}>
                          {a.status === "pass" ? "Pass" : "Fail"}
                        </span>
                      ) : null}
                    </span>
                    <span className="ui-alp__art-foot">
                      {a.logo ? (
                        <span className="ui-alp__tile" aria-hidden="true">
                          {a.logo}
                        </span>
                      ) : null}
                      <span className="ui-alp__art-title" dir="auto">
                        {a.title}
                      </span>
                    </span>
                    <span className="ui-alp__art-step" dir="auto">
                      {a.status === "pending" ? "Pending" : a.kind === "log" ? "Log" : "Screenshot"}
                      {from ? ` · ${from}` : ""}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {children ? <div className="ui-alp__slot">{children}</div> : null}

      {/* A step's card */}
      {openStep && open ? (
        <Card anchor={open.el} bounds={root} label={openStep.s.label} focusIn={open.kb} onClose={close}>
          <div className="ui-alp__card-top">
            <span className="ui-alp__status" data-status={openStep.s.status}>
              {STATUS[openStep.s.status]}
            </span>
            <span className="ui-alp__card-muted">
              Step {openStep.i + 1} of {all}
            </span>
            <button type="button" className="ui-alp__card-close" aria-label="Close" onClick={() => close(true)}>
              <CloseIcon />
            </button>
          </div>
          <p className="ui-alp__card-title" dir="auto">
            {openStep.s.label}
          </p>
          {openStep.s.model || openStep.s.agent?.name ? (
            <p className="ui-alp__card-who" dir="auto">
              <Mark id={openStep.s.agent?.id ?? openStep.s.id} busy={openStep.s.status === "running"} color={openStep.s.agent?.color ?? (all > 1 ? COLORS[openStep.i % COLORS.length] : undefined)} />
              {openStep.s.agent?.name && openStep.s.agent.name !== openStep.s.label ? <span>{openStep.s.agent.name}</span> : null}
              {openStep.s.logo ? (
                <span className="ui-alp__tile" aria-hidden="true">
                  {openStep.s.logo}
                </span>
              ) : null}
              {openStep.s.model ? <span className="ui-alp__card-muted">{openStep.s.model}</span> : null}
            </p>
          ) : null}
          {openStep.s.summary ? (
            <p className="ui-alp__card-text" dir="auto">
              {openStep.s.summary}
            </p>
          ) : null}
          {openStep.s.tools?.length ? (
            <ul className="ui-alp__card-tools" aria-label="Tools">
              {openStep.s.tools.map((t, k) => (
                <li key={k}>
                  <span className="ui-alp__tile" aria-hidden="true">
                    {t.logo ?? <b>{Array.from(t.name)[0]?.toUpperCase()}</b>}
                  </span>
                  <span dir="auto">{t.name}</span>
                </li>
              ))}
            </ul>
          ) : null}
          <dl className="ui-alp__card-stats">
            <div>
              <dt>Time</dt>
              <dd>{ok(openStep.s.time) ? formatTime(openStep.s.time) : "–"}</dd>
            </div>
            <div>
              <dt>Tokens</dt>
              <dd>{ok(openStep.s.tokens) ? num(openStep.s.tokens) : "–"}</dd>
            </div>
            <div>
              <dt>Ran</dt>
              <dd>{(runs.get(openStep.s.id) ?? 0) ? `${num(runs.get(openStep.s.id)!)}×` : "Not yet"}</dd>
            </div>
          </dl>
          {layout.arcs.some((a) => a.l.from === openStep.s.id || a.l.to === openStep.s.id) ? (
            <ul className="ui-alp__card-list" aria-label="Loops">
              {layout.arcs
                .filter((a) => a.l.from === openStep.s.id || a.l.to === openStep.s.id)
                .map((a) => (
                  <li key={a.id}>
                    <span dir="auto">{a.from.s.label}</span>
                    <ArrowIcon />
                    <span dir="auto">{a.to.s.label}</span>
                    <span className="ui-alp__card-n">{num(a.l.count)}×</span>
                  </li>
                ))}
            </ul>
          ) : null}
        </Card>
      ) : null}

      {/* A loop's card */}
      {openArc && open ? (
        <Card anchor={open.el} bounds={root} label={openArc.l.label ?? `${openArc.from.s.label} back to ${openArc.to.s.label}`} focusIn={open.kb} onClose={close}>
          <div className="ui-alp__card-top">
            <span className="ui-alp__chip">{openArc.from === openArc.to ? "Retry" : "Went back"}</span>
            <span className="ui-alp__card-muted">{openArc.l.count > 0 ? `${num(openArc.l.count)}×` : "Never"}</span>
            <button type="button" className="ui-alp__card-close" aria-label="Close" onClick={() => close(true)}>
              <CloseIcon />
            </button>
          </div>
          {openArc.l.label ? (
            <p className="ui-alp__card-title" dir="auto">
              {openArc.l.label}
            </p>
          ) : null}
          <p className="ui-alp__card-route">
            <span dir="auto">{openArc.from.s.label}</span>
            <ArrowIcon />
            <span dir="auto">{openArc.to.s.label}</span>
          </p>
          {openArc.l.reasons?.length ? (
            <ol className="ui-alp__card-reasons">
              {openArc.l.reasons.map((r, i) => (
                <li key={i}>
                  <span className="ui-alp__card-n">#{i + 1}</span>
                  <span dir="auto">{r}</span>
                </li>
              ))}
            </ol>
          ) : null}
        </Card>
      ) : null}

      {/* An artifact's card */}
      {openArt && open ? (
        <Card anchor={open.el} bounds={root} label={openArt.title} focusIn={open.kb} onClose={close} wide>
          <div className="ui-alp__card-top">
            <span className="ui-alp__chip">{openArt.kind === "log" ? "Log" : "Screenshot"}</span>
            {openArt.status && openArt.status !== "pending" ? (
              <span className="ui-alp__status" data-status={openArt.status === "pass" ? "done" : "failed"}>
                {openArt.status === "pass" ? "Pass" : "Fail"}
              </span>
            ) : null}
            <button type="button" className="ui-alp__card-close" aria-label="Close" onClick={() => close(true)}>
              <CloseIcon />
            </button>
          </div>
          <p className="ui-alp__card-title" dir="auto">
            {openArt.title}
          </p>
          {openArt.meta || stepLabel(openArt.step) ? (
            <p className="ui-alp__card-muted" dir="auto">
              {[stepLabel(openArt.step), openArt.meta].filter(Boolean).join(" · ")}
            </p>
          ) : null}
          <Thumb a={openArt} lines={14} />
        </Card>
      ) : null}
    </section>
  );
}

export default AgentLoop;

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-alp */
.ui-alp, .ui-alp__card {
  --ui-alp-card: var(--aui-surface, #ffffff);
  --ui-alp-strong: var(--aui-ink, #000000);
  --ui-alp-ink: var(--aui-ink, rgba(0, 0, 0, 0.88));
  --ui-alp-text: var(--aui-muted, rgba(0, 0, 0, 0.61));
  --ui-alp-muted: var(--aui-muted, rgba(0, 0, 0, 0.45));
  --ui-alp-faint: rgba(0, 0, 0, 0.27);
  --ui-alp-line: var(--aui-border, rgba(0, 0, 0, 0.06));
  --ui-alp-tag: rgba(0, 0, 0, 0.04);
  --ui-alp-box: #ffffff;
  --ui-alp-well: #f8f8f8;
  /* The lines are solid colors, never see-through – so a line and its arrowhead read as one shape */
  --ui-alp-edge: color-mix(in srgb, var(--ui-alp-strong) 30%, var(--ui-alp-card));
  --ui-alp-edge-never: color-mix(in srgb, var(--ui-alp-strong) 16%, var(--ui-alp-card));
  --ui-alp-edge-strong: color-mix(in srgb, var(--ui-alp-strong) 50%, var(--ui-alp-card));
  --ui-alp-agent: rgba(0, 96, 226, 0.78);
  --ui-alp-run-fg: #006dcbf2;
  --ui-alp-run-bg: rgba(0, 96, 226, 0.08);
  --ui-alp-ok: #1fa855;
  --ui-alp-ok-fg: #007d2ee0;
  --ui-alp-ok-bg: #00a43319;
  --ui-alp-bad: #e5484d;
  --ui-alp-bad-fg: #d72400da;
  --ui-alp-bad-bg: #f52b0018;
  --ui-alp-focus: rgba(0, 96, 226, 0.7);
  --ui-alp-shadow: 0 0 0 0.5px var(--aui-border, rgba(0, 0, 0, 0.06)), 0 1px 1px -1px rgba(0, 0, 0, 0.1), 0 1px 2px 0 rgba(0, 0, 0, 0.05);
  --ui-alp-shadow-on: 0 0 0 0.5px rgba(0, 0, 0, 0.14), 0 1px 1px -1px rgba(0, 0, 0, 0.12), 0 2px 4px 0 rgba(0, 0, 0, 0.06);
  --ui-alp-pop: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 12px 28px -10px rgba(0, 0, 0, 0.18), 0 1px 2px rgba(0, 0, 0, 0.05);
  --ui-alp-spark: #0090fe;
  --ui-alp-mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, Consolas, monospace;
  --ui-alp-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
}
.ui-alp {
  position: relative;
  box-sizing: border-box;
  display: grid;
  gap: 24px;
  width: 100%;
  padding: 22px 24px 24px;
  border-radius: calc(var(--aui-radius-lg, 10px) + 4px);
  background: var(--aui-surface, var(--ui-alp-card));
  box-shadow: var(--aui-shadow-card, var(--ui-alp-shadow));
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  line-height: 20px;
  letter-spacing: -0.15px;
  color: var(--ui-alp-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-alp *, .ui-alp *::before, .ui-alp *::after { box-sizing: border-box; }
.ui-alp p { margin: 0; }
.ui-alp svg { display: block; flex: none; }
.ui-alp b { font-weight: 500; color: var(--ui-alp-strong); }
:where(.ui-alp, .ui-alp__card) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; letter-spacing: inherit; color: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }

/* ----- The header: the run, its iteration, time and tokens, and where it is now ----- */
.ui-alp__head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; min-width: 0; }
.ui-alp__title { display: flex; flex: 1 1 0; align-items: baseline; gap: 8px; min-width: min(160px, 100%); }
.ui-alp__title > b { flex: none; max-width: 100%; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__sub { display: inline-flex; align-items: center; gap: 6px; min-width: 0; color: var(--ui-alp-muted); font-size: 12px; white-space: nowrap; }
.ui-alp__sub > span:last-child { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-alp__title { align-items: center; }
.ui-alp__sum { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; min-width: 0; max-width: 100%; margin-left: auto; font-size: 12px; line-height: 16px; }
.ui-alp__nums { display: inline-flex; gap: 10px; min-width: 0; color: var(--ui-alp-muted); font-variant-numeric: tabular-nums; white-space: nowrap; }
.ui-alp__badge { display: inline-flex; align-items: center; gap: 5px; flex: 0 1 auto; min-width: 0; height: 20px; padding: 0 7px; overflow: hidden; border-radius: 5px; background: var(--ui-alp-tag); color: var(--ui-alp-text); font-weight: 500; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__badge[data-state="active"] { background: var(--ui-alp-run-bg); color: var(--ui-alp-run-fg); }
.ui-alp__badge[data-state="done"] { background: var(--ui-alp-ok-bg); color: var(--ui-alp-ok-fg); }
.ui-alp__badge[data-state="failed"] { background: var(--ui-alp-bad-bg); color: var(--ui-alp-bad-fg); }
.ui-alp__pulse { flex: none; width: 6px; height: 6px; border-radius: 50%; background: currentColor; animation: ui-alp-pulse 1.6s ease-in-out infinite; }

/* The agent's pixel mark */
.ui-alp__mark { display: grid; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; place-content: center; width: 16px; height: 16px; flex: none; }
.ui-alp__mark i { border-radius: 0.75px; background: var(--ui-alp-mark, var(--ui-alp-agent)); opacity: 0; }
.ui-alp__mark i[data-on] { opacity: 1; }
.ui-alp__mark[data-busy] i { animation: ui-alp-pixel 1.2s ease-in-out infinite both; }
.ui-alp__mark[data-busy] i:not([data-on]) { opacity: 0.16; }

/* ----- The loop: never scrolls – the cards narrow, then it scales down to fit ----- */
.ui-alp__track { min-width: 0; margin: -6px; padding: 6px; overflow: hidden; }
.ui-alp__canvas { position: relative; direction: ltr; }
.ui-alp__empty { padding: 24px 0; font-size: 13px; color: var(--ui-alp-muted); text-align: center; }

/* The lines: one step to the next, and the arcs back */
.ui-alp__lines { position: absolute; inset: 0; z-index: 1; overflow: visible; pointer-events: none; }
:is(.ui-alp__link, .ui-alp__arc) { color: var(--ui-alp-edge); transition: color 280ms ease, opacity 280ms ease; }
:is(.ui-alp__link, .ui-alp__arc) path { fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: butt; stroke-linejoin: round; }
:is(.ui-alp__link, .ui-alp__arc) > path:first-of-type { stroke-dasharray: 1; animation: ui-alp-draw 560ms var(--ui-alp-ease) calc(160ms + var(--ui-alp-i, 0) * 50ms) backwards; }
:is(.ui-alp__link, .ui-alp__arc) path.ui-alp__head { fill: currentColor; stroke: none; animation: ui-alp-fade 240ms ease calc(560ms + var(--ui-alp-i, 0) * 50ms) backwards; }
:is(.ui-alp__link, .ui-alp__arc)[data-state="never"] { color: var(--ui-alp-edge-never); }
:is(.ui-alp__link, .ui-alp__arc)[data-state="never"] > path:first-of-type { stroke-dasharray: 3 4; animation: none; }
.ui-alp__canvas[data-focus] .ui-alp__arc:not([data-lit]) { opacity: 0.3; }
.ui-alp__canvas[data-focus] .ui-alp__arc[data-lit] { color: var(--ui-alp-edge-strong); }
/* A spark – a line on the line, full at its head and fading to nothing at its tail */
.ui-alp__spark { fill: none; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }

/* ----- A step: four fixed lines, so nothing jumps as it changes ----- */
.ui-alp__step { position: absolute; z-index: 2; container-type: inline-size; display: grid; grid-template-rows: 20px 18px 18px; align-content: start; gap: 4px; height: 92px; padding: 11px 12px 0; overflow: hidden; border-radius: 10px; background: var(--ui-alp-box); box-shadow: var(--ui-alp-shadow); color: var(--ui-alp-ink); text-align: left; transition: box-shadow 200ms ease, opacity 280ms ease, background-color 300ms ease; animation: ui-alp-in 360ms var(--ui-alp-ease) calc(60ms + var(--ui-alp-i, 0) * 60ms) backwards; }
.ui-alp__step:hover, .ui-alp__step[aria-expanded="true"] { box-shadow: var(--ui-alp-shadow-on); }
.ui-alp__step:focus-visible { outline: 2px solid var(--ui-alp-focus); outline-offset: 2px; }
.ui-alp__step[data-dim] { opacity: 0.45; }
.ui-alp__step-top { display: flex; align-items: center; gap: 7px; min-width: 0; }
.ui-alp__step-top > .ui-alp__mark { width: 14px; height: 14px; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1px; }
.ui-alp__step-name { flex: 0 0 auto; max-width: calc(100% - 52px); min-width: 0; overflow: hidden; font-size: 13px; font-weight: 500; line-height: 18px; color: var(--ui-alp-strong); white-space: nowrap; text-overflow: ellipsis; }
/* The model: its maker's logo next to the name, its name too where there's room – it gives way before the step's name */
/* It clips a long name, so it keeps 3px of room around its tile – the tile's hairline and shadow are never cut */
.ui-alp__step-model { display: flex; flex: 1 1 0; align-items: center; gap: 5px; min-width: 22px; margin: -3px; padding: 3px; overflow: hidden; color: var(--ui-alp-muted); font-size: 11px; line-height: 16px; }
@container (max-width: 168px) { .ui-alp__step-model > span:not(.ui-alp__tile) { display: none; } }
.ui-alp__step-model > span:last-child:not(.ui-alp__tile) { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__step-sum { min-width: 0; overflow: hidden; color: var(--ui-alp-muted); font-size: 12px; line-height: 18px; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__step-meta { display: flex; align-items: center; gap: 6px; min-width: 0; color: var(--ui-alp-muted); font-size: 11px; line-height: 16px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.ui-alp__step-meta > span:first-child { flex: 0 0 auto; max-width: 100%; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
/* The tools it works with: small white tiles with their logos, lying a little over each other – short of room they give way first */
.ui-alp__tiles { display: inline-flex; flex: 0 1 auto; flex-wrap: wrap; justify-content: flex-end; min-width: 0; height: 24px; margin: -3px -3px -3px auto; padding: 4px 3px 4px 4px; overflow: hidden; }
/* An empty first item: a tile that doesn't fit wraps onto the hidden second line instead of showing cut off */
.ui-alp__tiles::before { content: ""; width: 0; height: 16px; margin-bottom: 8px; }
.ui-alp__tiles > .ui-alp__tile { margin-bottom: 8px; }
.ui-alp__tiles > .ui-alp__tile + .ui-alp__tile { margin-left: -4px; }
.ui-alp__tiles > .ui-alp__tile:nth-child(even) { transform: translateY(-0.5px) rotate(4deg); }
.ui-alp__tiles > .ui-alp__tile:nth-child(odd):not(:first-child) { transform: rotate(-3deg); }
.ui-alp__tile > b { font-size: 9px; line-height: 1; color: var(--ui-alp-text); }
.ui-alp__tile--more { width: auto; min-width: 16px; padding: 0 3px; font-size: 9px; font-weight: 500; color: var(--ui-alp-text); }
.ui-alp__step[data-status="queued"] { background: var(--ui-alp-well); box-shadow: 0 0 0 0.5px var(--ui-alp-line); }
.ui-alp__step[data-status="queued"] :is(.ui-alp__step-name, .ui-alp__step-model) { color: var(--ui-alp-muted); }
.ui-alp__step[data-status="queued"] :is(.ui-alp__mark, .ui-alp__tile) { opacity: 0.45; }
/* The step running now: a soft wash in the agent's blue, a sheen running over it and a light grey shadow lifting it – no blue edge */
.ui-alp__step[data-status="running"] { background: radial-gradient(90% 130% at 0% 0%, color-mix(in srgb, var(--ui-alp-agent) 14%, transparent), transparent 70%), radial-gradient(70% 120% at 100% 100%, color-mix(in srgb, var(--ui-alp-agent) 8%, transparent), transparent 70%), var(--ui-alp-box); box-shadow: var(--ui-alp-shadow-on), 0 4px 10px -4px rgba(0, 0, 0, 0.1); }
.ui-alp__step[data-status="running"]::after { content: ""; position: absolute; inset: 0; border-radius: inherit; background: linear-gradient(100deg, transparent 30%, color-mix(in srgb, var(--ui-alp-agent) 11%, transparent) 50%, transparent 70%); background-size: 250% 100%; animation: ui-alp-sheen 1.8s ease-in-out infinite; pointer-events: none; }
.ui-alp__step[data-status="failed"] { box-shadow: 0 0 0 1px color-mix(in srgb, var(--ui-alp-bad) 50%, transparent); }
/* Its progress: a light tint with a hairline edge, a sheen sweeping over it and a glowing leading edge */
.ui-alp__bar { position: absolute; left: 11px; right: 11px; bottom: 8px; height: 4px; overflow: hidden; border-radius: 2px; background: color-mix(in srgb, var(--ui-alp-agent) 10%, transparent); }
.ui-alp__bar > i { position: absolute; inset: 0 auto 0 0; border-radius: inherit; background: linear-gradient(90deg, color-mix(in srgb, var(--ui-alp-agent) 30%, transparent), color-mix(in srgb, var(--ui-alp-agent) 75%, transparent)); box-shadow: inset 0 0 0 0.5px color-mix(in srgb, var(--ui-alp-agent) 60%, transparent); transition: width 600ms var(--ui-alp-ease); }
.ui-alp__bar > i::before { content: ""; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.55), transparent); background-size: 50% 100%; background-repeat: no-repeat; animation: ui-alp-shine 1.6s ease-in-out infinite; }
.ui-alp__bar > i::after { content: ""; position: absolute; top: -2px; right: -1px; bottom: -2px; width: 3px; border-radius: 2px; background: var(--ui-alp-agent); box-shadow: 0 0 6px 1px color-mix(in srgb, var(--ui-alp-agent) 70%, transparent); }
.ui-alp__bar[data-sweep] > i { width: 35%; animation: ui-alp-sweep 1.4s ease-in-out infinite; }
.ui-alp__bar[data-sweep] > i::after { display: none; }

/* The status icon – grey; a failed step's is red */
.ui-alp__icon { flex: none; margin-left: auto; padding-left: 2px; box-sizing: content-box; color: var(--ui-alp-muted); }
.ui-alp__icon[data-status="queued"] { color: var(--ui-alp-faint); }
.ui-alp__icon[data-status="failed"] { color: var(--ui-alp-bad); }

/* Status tags – the only color on a card */
.ui-alp__status { flex: none; padding: 0 6px; border-radius: 5px; background: var(--ui-alp-tag); color: var(--ui-alp-text); font-size: 11px; font-weight: 500; line-height: 18px; white-space: nowrap; }
.ui-alp__status[data-status="running"] { background: var(--ui-alp-run-bg); color: var(--ui-alp-run-fg); }
.ui-alp__status[data-status="done"] { background: var(--ui-alp-ok-bg); color: var(--ui-alp-ok-fg); }
.ui-alp__status[data-status="failed"] { background: var(--ui-alp-bad-bg); color: var(--ui-alp-bad-fg); }
.ui-alp__status[data-status="queued"] { background: transparent; box-shadow: inset 0 0 0 0.5px var(--ui-alp-line); color: var(--ui-alp-muted); }

/* The model maker's logo on a small white tile */
.ui-alp__tile { display: grid; flex: none; place-items: center; width: 16px; height: 16px; border-radius: 4px; background: var(--ui-alp-box); box-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.1), 0 1px 2px rgba(0, 0, 0, 0.08); }
.ui-alp__tile > svg, .ui-alp__tile > img { width: 10px; height: 10px; }

/* How often the run went back: a small white tag on the arc, it pops when the count goes up */
.ui-alp__count { position: absolute; z-index: 3; display: inline-flex; align-items: center; gap: 5px; height: 20px; padding: 0 7px; border-radius: 10px; background: var(--ui-alp-box); box-shadow: var(--ui-alp-shadow); color: var(--ui-alp-text); font-size: 11px; line-height: 16px; white-space: nowrap; transform: translate(-50%, -50%); transition: box-shadow 200ms ease, opacity 280ms ease, color 200ms ease; animation: ui-alp-chip 300ms var(--ui-alp-ease) 760ms backwards; }
.ui-alp__count:hover, .ui-alp__count[aria-expanded="true"] { box-shadow: var(--ui-alp-shadow-on); color: var(--ui-alp-ink); }
.ui-alp__count:focus-visible { outline: 2px solid var(--ui-alp-focus); outline-offset: 2px; }
.ui-alp__count[data-never] { color: var(--ui-alp-faint); }
.ui-alp__canvas[data-focus] .ui-alp__count:not([data-lit]) { opacity: 0.35; }
.ui-alp__count-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
.ui-alp__count-n { display: inline-block; flex: none; color: var(--ui-alp-ink); font-weight: 500; font-variant-numeric: tabular-nums; animation: ui-alp-tick 420ms var(--ui-alp-ease); }
.ui-alp__count[data-never] .ui-alp__count-n { color: inherit; }

/* ----- The artifacts ----- */
.ui-alp__arts { display: grid; gap: 12px; min-width: 0; padding-top: 22px; border-top: 0.5px solid var(--ui-alp-line); }
.ui-alp__arts-head { display: flex; align-items: center; gap: 6px; font-size: 12px; line-height: 16px; font-weight: 500; color: var(--ui-alp-ink); }
.ui-alp__arts-head > span:last-child { color: var(--ui-alp-muted); font-weight: 400; font-variant-numeric: tabular-nums; }
.ui-alp__arts-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); gap: 10px; margin: 0; padding: 0; list-style: none; }
.ui-alp__arts-grid > li { min-width: 0; animation: ui-alp-in 360ms var(--ui-alp-ease) calc(300ms + var(--ui-alp-i, 0) * 50ms) backwards; }
.ui-alp__art { display: grid; grid-template-columns: minmax(0, 1fr); gap: 2px; width: 100%; padding: 4px 4px 7px; border-radius: 10px; text-align: left; transition: background-color 160ms ease, opacity 280ms ease; }
.ui-alp__art:hover, .ui-alp__art[aria-expanded="true"] { background: var(--ui-alp-tag); }
.ui-alp__art:focus-visible { outline: 2px solid var(--ui-alp-focus); outline-offset: 2px; }
.ui-alp__art[data-dim] { opacity: 0.4; }
.ui-alp__art-pic { position: relative; display: block; min-width: 0; }
/* Pass or fail sits on the picture's corner, on a solid backing so it reads on any screenshot */
.ui-alp__art-badge { position: absolute; top: 6px; right: 6px; background: linear-gradient(var(--ui-alp-tag), var(--ui-alp-tag)), var(--ui-alp-box); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08); }
.ui-alp__art-badge[data-status="done"] { background: linear-gradient(var(--ui-alp-ok-bg), var(--ui-alp-ok-bg)), var(--ui-alp-box); }
.ui-alp__art-badge[data-status="failed"] { background: linear-gradient(var(--ui-alp-bad-bg), var(--ui-alp-bad-bg)), var(--ui-alp-box); }
.ui-alp__art-foot { display: flex; align-items: center; gap: 6px; min-width: 0; margin-top: 8px; padding: 0 2px; }
.ui-alp__art-title { flex: 1 1 auto; min-width: 0; overflow: hidden; color: var(--ui-alp-ink); font-size: 12px; font-weight: 500; line-height: 18px; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__art-step { min-width: 0; padding: 0 2px; overflow: hidden; color: var(--ui-alp-muted); font-size: 11px; line-height: 16px; white-space: nowrap; text-overflow: ellipsis; }
/* The picture: a grey well with a white window on it, grey and white like a placeholder – color only in the badge */
.ui-alp__thumb { position: relative; display: block; width: 100%; aspect-ratio: 16 / 10; overflow: hidden; border-radius: 8px; background: var(--ui-alp-well); box-shadow: 0 0 0 0.5px var(--ui-alp-line); }
.ui-alp__thumb > img { display: block; width: 100%; height: 100%; object-fit: cover; object-position: top; }
.ui-alp__thumb--log { display: flex; padding: 12px 12px 0; }
.ui-alp__log { display: flex; flex: 1; flex-direction: column; justify-content: flex-end; gap: 1px; min-width: 0; padding: 7px 8px; border-radius: 6px 6px 0 0; background: var(--ui-alp-box); box-shadow: 0 0 0 0.5px var(--ui-alp-line), 0 1px 2px rgba(0, 0, 0, 0.04); font-family: var(--ui-alp-mono); font-size: 8.5px; line-height: 12px; letter-spacing: 0; color: var(--ui-alp-muted); }
.ui-alp__log > span { overflow: hidden; white-space: pre; text-overflow: ellipsis; }
/* In its card the log reads in full, with failing lines red and passing ones green */
.ui-alp__card .ui-alp__log > span[data-tone="bad"] { color: var(--ui-alp-bad-fg); }
.ui-alp__card .ui-alp__log > span[data-tone="ok"] { color: var(--ui-alp-ok-fg); }
.ui-alp__thumb[data-pending] { background: linear-gradient(100deg, transparent 30%, color-mix(in srgb, var(--ui-alp-strong) 5%, transparent) 50%, transparent 70%) var(--ui-alp-well); background-size: 250% 100%; animation: ui-alp-sheen 1.6s ease-in-out infinite; }
.ui-alp__slot { min-width: 0; }

/* ----- The card ----- */
.ui-alp__card { position: fixed; inset: auto; margin: 0; border: 0; overflow: visible; display: grid; gap: 8px; width: min(264px, calc(100vw - 24px)); padding: 10px 10px 11px; border-radius: calc(var(--aui-radius-lg, 10px) - 2px); background: var(--aui-overlay, var(--ui-alp-card)); box-shadow: var(--aui-shadow-popover, var(--ui-alp-pop)); color: var(--ui-alp-text); font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); font-size: 12px; line-height: 16px; letter-spacing: -0.15px; text-align: left; -webkit-font-smoothing: antialiased; animation: ui-alp-pop 180ms var(--ui-alp-ease) both; }
.ui-alp__card[data-wide] { width: min(360px, calc(100vw - 24px)); }
.ui-alp__card:not(:popover-open) { display: none; }
.ui-alp__card[data-side="above"] { animation-name: ui-alp-pop-up; }
.ui-alp__card *, .ui-alp__card *::before, .ui-alp__card *::after { box-sizing: border-box; }
.ui-alp__card p { margin: 0; }
.ui-alp__card svg { display: block; flex: none; }
.ui-alp__card-top { display: flex; align-items: center; gap: 6px; min-width: 0; min-height: 20px; }
.ui-alp__card-close { display: grid; place-items: center; flex: none; width: 22px; height: 22px; margin: -2px -4px -2px auto; border-radius: 5px; color: var(--ui-alp-muted); }
.ui-alp__card-close:hover { background: var(--ui-alp-tag); color: var(--ui-alp-ink); }
.ui-alp__card-close:focus-visible { outline: 2px solid var(--ui-alp-focus); outline-offset: 2px; }
.ui-alp__card-title { overflow-wrap: anywhere; font-size: 13px; line-height: 18px; font-weight: 500; color: var(--ui-alp-strong); }
.ui-alp__card-who { display: flex; align-items: center; gap: 6px; min-width: 0; color: var(--ui-alp-ink); }
.ui-alp__card-who > span { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__card-text { display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; }
.ui-alp__card-muted { min-width: 0; overflow: hidden; color: var(--ui-alp-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__card-route { display: flex; align-items: center; gap: 5px; min-width: 0; color: var(--ui-alp-muted); }
.ui-alp__card-route > span { min-width: 0; overflow: hidden; color: var(--ui-alp-ink); font-weight: 500; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__chip { flex: none; padding: 1px 6px; border-radius: 5px; background: var(--ui-alp-tag); color: var(--ui-alp-text); font-size: 11px; line-height: 16px; white-space: nowrap; }
.ui-alp__card-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; margin: 0; padding-top: 8px; border-top: 0.5px solid var(--ui-alp-line); }
.ui-alp__card-stats div { min-width: 0; }
.ui-alp__card-stats dt { color: var(--ui-alp-muted); font-size: 11px; line-height: 14px; }
.ui-alp__card-stats dd { margin: 0; overflow: hidden; color: var(--ui-alp-ink); font-weight: 500; font-variant-numeric: tabular-nums; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__card-list, .ui-alp__card-reasons { display: grid; gap: 4px; margin: 0; padding: 8px 0 0; border-top: 0.5px solid var(--ui-alp-line); list-style: none; }
.ui-alp__card-list > li { display: flex; align-items: center; gap: 5px; min-width: 0; color: var(--ui-alp-muted); }
.ui-alp__card-list > li > span[dir] { min-width: 0; overflow: hidden; color: var(--ui-alp-ink); white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__card-reasons > li { display: flex; gap: 8px; min-width: 0; color: var(--ui-alp-ink); }
.ui-alp__card-reasons > li > span[dir] { min-width: 0; overflow-wrap: anywhere; }
.ui-alp__card-reasons .ui-alp__card-n { margin-left: 0; }
.ui-alp__card-tools { display: grid; gap: 4px; margin: 0; padding: 0; list-style: none; }
.ui-alp__card-tools > li { display: flex; align-items: center; gap: 6px; min-width: 0; color: var(--ui-alp-ink); }
.ui-alp__card-tools > li > span[dir] { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.ui-alp__card-n { flex: none; margin-left: auto; color: var(--ui-alp-muted); font-variant-numeric: tabular-nums; }
.ui-alp__card .ui-alp__thumb { margin-top: 2px; }
.ui-alp__card .ui-alp__thumb--log { aspect-ratio: auto; max-height: 240px; }
.ui-alp__card .ui-alp__log { justify-content: flex-start; font-size: 11px; line-height: 16px; color: var(--ui-alp-text); }

@keyframes ui-alp-in { from { opacity: 0; transform: scale(0.96); } }
@keyframes ui-alp-fade { from { opacity: 0; } }
@keyframes ui-alp-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes ui-alp-chip { from { opacity: 0; transform: translate(-50%, -50%) scale(0.85); } }
@keyframes ui-alp-tick { from { opacity: 0; transform: translateY(5px); } }
@keyframes ui-alp-sheen { from { background-position: 150% 0; } to { background-position: -50% 0; } }
@keyframes ui-alp-shine { from { background-position: -100% 0; } to { background-position: 200% 0; } }
@keyframes ui-alp-sweep { from { left: -35%; } to { left: 100%; } }
@keyframes ui-alp-pixel { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
@keyframes ui-alp-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }
@keyframes ui-alp-pop { from { opacity: 0; transform: translateY(-3px) scale(0.98); } }
@keyframes ui-alp-pop-up { from { opacity: 0; transform: translateY(3px) scale(0.98); } }

@media (prefers-reduced-motion: reduce) {
  .ui-alp *, .ui-alp *::before, .ui-alp *::after, .ui-alp__card { animation: none !important; transition: none !important; }
  .ui-alp__sparks { display: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-alp, :where(.dark, [data-theme="dark"]) .ui-alp__card {
  --ui-alp-card: var(--aui-surface, #1c1c1e);
  --ui-alp-strong: var(--aui-ink, #ffffff);
  --ui-alp-ink: var(--aui-ink, rgba(255, 255, 255, 0.9));
  --ui-alp-text: var(--aui-muted, rgba(255, 255, 255, 0.62));
  --ui-alp-muted: var(--aui-muted, rgba(255, 255, 255, 0.46));
  --ui-alp-faint: rgba(255, 255, 255, 0.28);
  --ui-alp-line: var(--aui-border, rgba(255, 255, 255, 0.08));
  --ui-alp-tag: rgba(255, 255, 255, 0.07);
  --ui-alp-box: #2c2c2f;
  --ui-alp-well: #242427;
  --ui-alp-edge: color-mix(in srgb, var(--ui-alp-strong) 32%, var(--ui-alp-card));
  --ui-alp-edge-never: color-mix(in srgb, var(--ui-alp-strong) 18%, var(--ui-alp-card));
  --ui-alp-edge-strong: color-mix(in srgb, var(--ui-alp-strong) 56%, var(--ui-alp-card));
  --ui-alp-agent: rgba(77, 141, 255, 0.85);
  --ui-alp-run-fg: #7fb0ff;
  --ui-alp-run-bg: rgba(77, 141, 255, 0.14);
  --ui-alp-ok: #46c878;
  --ui-alp-ok-fg: #6fd398;
  --ui-alp-ok-bg: rgba(70, 200, 120, 0.14);
  --ui-alp-bad: #ff6369;
  --ui-alp-bad-fg: #ff8f8a;
  --ui-alp-bad-bg: rgba(255, 90, 80, 0.16);
  --ui-alp-focus: rgba(77, 141, 255, 0.8);
  --ui-alp-spark: #4d8dff;
  --ui-alp-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.08), 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-alp-shadow-on: 0 0 0 0.5px rgba(255, 255, 255, 0.2), 0 1px 3px rgba(0, 0, 0, 0.5);
  --ui-alp-pop: 0 0 0 0.5px rgba(255, 255, 255, 0.1), 0 12px 28px -10px rgba(0, 0, 0, 0.6);
}
:where(.dark, [data-theme="dark"]) .ui-alp__tile { box-shadow: 0 0 0 0.5px rgba(255, 255, 255, 0.14), 0 1px 2px rgba(0, 0, 0, 0.4); }
/* ----- The classic style ----- */
.ui-alp, .ui-alp__card {
  --ui-alp-card: var(--aui-surface, #ffffff);
  --ui-alp-strong: var(--aui-ink, #171717);
  --ui-alp-ink: var(--aui-ink, #171717);
  --ui-alp-text: var(--aui-muted, #6b6b6b);
  --ui-alp-muted: var(--aui-muted, #8a8a8a);
  --ui-alp-line: var(--aui-border, #ececec);
  --ui-alp-tag: #f3f3f3;
  --ui-alp-well: #f8f8f8;
  --ui-alp-shadow: 0 0 0 1px var(--ui-alp-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-alp-shadow-on: 0 0 0 1px #d6d6d6, 0 2px 6px rgba(0, 0, 0, 0.06);
  --ui-alp-pop: var(--aui-shadow-popover, 0 0 0 1px var(--ui-alp-line), 0 16px 32px -12px rgba(0, 0, 0, 0.2));
  --ui-alp-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
}
.ui-alp { border-radius: var(--aui-radius-lg, 16px); font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); font-size: 14px; letter-spacing: -0.006em; }
.ui-alp b, .ui-alp__card-title, .ui-alp__step-name { font-weight: 600; }
.ui-alp__step { border-radius: 14px; }
.ui-alp__thumb { border-radius: 9px; }
.ui-alp__art { border-radius: 12px; }
.ui-alp__badge, .ui-alp__chip, .ui-alp__status { border-radius: 999px; padding-left: 8px; padding-right: 8px; }
.ui-alp__tile { border-radius: 5px; }
.ui-alp__card { border-radius: 14px; padding: 12px 12px 13px; }
:where(.dark, [data-theme="dark"]) .ui-alp, :where(.dark, [data-theme="dark"]) .ui-alp__card {
  --ui-alp-card: var(--aui-surface, #232326);
  --ui-alp-strong: var(--aui-ink, #ededed);
  --ui-alp-ink: var(--aui-ink, #ededed);
  --ui-alp-text: var(--aui-muted, #a1a1a6);
  --ui-alp-muted: var(--aui-muted, #7c7c82);
  --ui-alp-line: var(--aui-border, #2a2a2e);
  --ui-alp-tag: #2f2f33;
  --ui-alp-box: #2a2a2e;
  --ui-alp-well: #26262a;
  --ui-alp-shadow: 0 0 0 1px var(--ui-alp-line), 0 1px 2px rgba(0, 0, 0, 0.3);
  --ui-alp-shadow-on: 0 0 0 1px #3a3a40, 0 2px 6px rgba(0, 0, 0, 0.4);
  --ui-alp-pop: var(--aui-shadow-popover, 0 0 0 1px var(--ui-alp-line), 0 16px 32px -12px rgba(0, 0, 0, 0.6));
}
`;
```

### Diff Timeline
- Tier: Pro
- File path it installs to: components/ui/diff-timeline.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";

/*
 * Diff Timeline – what an agent changed in a pull request, edit by edit, in a single self-contained file.
 *   · on top, the run as a chart: lines added and lines removed, both counted up from zero and laid over each other,
 *     each with a soft tint below it, and the net as a quiet dashed line
 *   · below, one row per file as the agent reaches it: a glyph tinted by file type, the name, its own diff bar – one
 *     piece per edit, green for added and red for removed lines – and the counts; a soft wash glides to the file
 *     being edited now
 *   · hover or use the arrow keys: the nearest edit opens with the totals at that moment, what it changed and the
 *     lines it touched; the other files fade back
 * Classic style: a gray tray holds two white panels – the chart on top, the files below – and the legend sits on the
 * tray. While the agent works (`live`), its mark twinkles and the line ends glow where it's writing now.
 */

export type DiffLine = { kind: "add" | "del" | "ctx"; text: string };

export type DiffEdit = {
  /** Seconds after the run started */
  at: number;
  /** Path of the file, e.g. "components/hero.tsx" */
  file: string;
  added: number;
  removed: number;
  /** A few changed lines for the tooltip – optional */
  diff?: DiffLine[];
};

export type DiffTimelineProps = {
  /** The agent that made the edits – its id gives it its own pixel mark */
  agent: { id: string; name: string };
  /** Quiet text after the name, e.g. "PR #214" */
  context?: string;
  /** Every edit of the run – the chart's scale comes from all of them, so it never jumps while the run plays */
  edits: DiffEdit[];
  /** Seconds since the run started – edits after it stay hidden (default: the whole run) */
  elapsed?: number;
  /** Still writing: the mark twinkles, the line ends glow and the status names the file it's on */
  live?: boolean;
  /** Length of the time axis in seconds (default: the run rounded up to a full minute) */
  duration?: number;
  /** Rows shown before the file list scrolls (default 7) – the card keeps one height however many files the run touches */
  maxRows?: number;
  className?: string;
};

const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
const clock = (s: number) => {
  const t = Math.max(0, Math.round(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
};
const signed = (n: number, sign: "+" | "−") => `${sign}${n.toLocaleString("en-US")}`;
/** Counts on narrow cards: 4,824 → 4.8k */
const brief = (n: number, sign: "+" | "−") => (n >= 1000 ? `${sign}${+(n / 1000).toFixed(n >= 10_000 ? 0 : 1)}k` : `${sign}${n}`);
/** Axis labels stay short: 12,500 → 12.5k */
const short = (n: number, k = false) => (n >= 10_000 || (k && n > 0) ? `${+(n / 1000).toFixed(n >= 100_000 ? 0 : 1)}k` : n.toLocaleString("en-US"));
/** A round step for the time axis – at most six labels, whether the run takes a minute or an afternoon */
const timeStep = (end: number) => [15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200].find((s) => end / s <= 6) ?? 14400;
const split = (path: string) => {
  const i = path.lastIndexOf("/");
  return { dir: i >= 0 ? path.slice(0, i + 1) : "", name: path.slice(i + 1) };
};
/** A round step for the y axis, so three or four gridlines cover the biggest total with a little room */
const niceScale = (max: number) => {
  // Whole lines only, and a little scale even before the first edit
  const want = Math.max(30, max) * 1.04;
  const mag = Math.max(1, 10 ** Math.floor(Math.log10(want / 4)));
  for (const m of [1, 2, 2.5, 5, 10]) {
    const step = m * mag;
    const rows = Math.ceil(want / step);
    if (rows <= 4) return { step, rows: Math.max(3, rows) };
  }
  return { step: 10 * mag, rows: 4 };
};
const smoothstep = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t));

/* ---------- Agent mark: affectUI's default agent icon, as in Collaboration Stream ---------- */
const WAVE = [0, 120, 240, 120, 240, 360, 240, 360, 480];
/** An agent's own 3×3 pattern, mirrored left to right, from its id – never fewer than five squares */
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
function AgentMark({ id, busy }: { id: string; busy?: boolean }) {
  return (
    <span className="ui-dtl__mark" data-busy={busy ? "" : undefined} aria-hidden="true">
      {pattern(id).map((on, i) => (
        <i key={i} data-on={on ? "" : undefined} style={{ animationDelay: `${WAVE[i]}ms` }} />
      ))}
    </span>
  );
}

const TIP_W = 236;

const kindOf = (e: DiffEdit) => (e.added + e.removed === 0 ? "bin" : e.added >= e.removed ? "add" : "del");

/* File glyphs: the two-tone ones from the App Shell – a soft page, a solid corner and a mark for the type, colored by type */
type GlyphType = "doc" | "sheet" | "code" | "image" | "folder";
const typeOf = (file: string): GlyphType => {
  const name = file.slice(file.lastIndexOf("/") + 1);
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1).toLowerCase() : "";
  if (!ext) return "folder";
  if (["csv", "xls", "xlsx", "ods", "tsv"].includes(ext)) return "sheet";
  if (["png", "jpg", "jpeg", "gif", "webp", "svg", "avif", "ico"].includes(ext)) return "image";
  if (["json", "yaml", "yml", "js", "ts", "tsx", "jsx", "mjs", "py", "sh", "toml", "sql", "css", "scss", "html"].includes(ext)) return "code";
  return "doc";
};
const PAGE = "M3.3 1h3.9L10 3.8v6.4c0 .72-.58 1.3-1.3 1.3H3.3c-.72 0-1.3-.58-1.3-1.3V2.3C2 1.58 2.58 1 3.3 1Z";
const CORNER = "M7.2 1v1.8c0 .55.45 1 1 1H10Z";
function FileGlyph({ file }: { file: string }) {
  const type = typeOf(file);
  return (
    <svg className="ui-dtl__glyph" data-type={type} width="14" height="14" viewBox="0 0 12 12" fill="none" aria-hidden="true">
      {type === "folder" ? (
        <>
          <path d="M1.4 3.1c0-.72.58-1.3 1.3-1.3h1.72c.38 0 .73.19.94.5l.6.9h3.34c.72 0 1.3.58 1.3 1.3V6H1.4Z" fill="currentColor" />
          <path d="M1 6.95C.86 6.3 1.36 5.7 2.02 5.7h7.96c.66 0 1.16.6 1.02 1.25l-.5 2.4a1.3 1.3 0 0 1-1.27 1.05H2.77A1.3 1.3 0 0 1 1.5 9.35Z" fill="currentColor" opacity="0.45" />
        </>
      ) : (
        <>
          <path d={PAGE} fill="currentColor" opacity="0.45" />
          <path d={CORNER} fill="currentColor" />
          {type === "sheet" ? (
            <>
              <rect x="3.4" y="5.6" width="2.3" height="1.6" rx="0.4" fill="currentColor" />
              <rect x="6.3" y="5.6" width="2.3" height="1.6" rx="0.4" fill="currentColor" />
              <rect x="3.4" y="7.8" width="2.3" height="1.6" rx="0.4" fill="currentColor" />
              <rect x="6.3" y="7.8" width="2.3" height="1.6" rx="0.4" fill="currentColor" />
            </>
          ) : (
            <path d="M4 6.6h4M4 8.6h2.6" stroke="currentColor" strokeWidth="1.1" strokeLinecap="round" />
          )}
        </>
      )}
    </svg>
  );
}

export function DiffTimeline({ agent, context, edits, elapsed, live = false, duration, maxRows = 7, className }: DiffTimelineProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const all = useMemo(() => [...edits].sort((a, b) => a.at - b.at), [edits]);
  const last = all.length ? all[all.length - 1].at : 0;
  const now = elapsed ?? last;
  const shown = useMemo(() => all.filter((e) => e.at <= now), [all, now]);

  // Fixed scales from the whole run – nothing rescales while it plays
  const end = duration ?? Math.max(60, Math.ceil((last * 1.04 + 1) / 60) * 60);
  const ramp = end * 0.03;
  const peak = useMemo(() => {
    let a = 0;
    let r = 0;
    for (const e of all) {
      a += e.added;
      r += e.removed;
    }
    return Math.max(a, r);
  }, [all]);
  const { step, rows } = niceScale(peak);
  const top = step * rows;
  const levels = Array.from({ length: rows + 1 }, (_, k) => rows - k);

  // One row per file, in the order the run first touches them – every row is there from the start
  const files = useMemo(() => [...new Set(all.map((e) => e.file))], [all]);
  // The longest bar belongs to the file with the most changed lines over the whole run – a fixed scale too
  const fileMax = useMemo(() => {
    const sum = new Map<string, number>();
    for (const e of all) sum.set(e.file, (sum.get(e.file) ?? 0) + e.added + e.removed);
    return Math.max(1, ...sum.values());
  }, [all]);
  const [hoverFile, setHoverFile] = useState<string | null>(null);
  // The count column fits the longest count the run will reach – sized once, so nothing shifts while it plays
  const countCh = useMemo(() => {
    const sum = new Map<string, [number, number]>();
    for (const e of all) {
      const v = sum.get(e.file) ?? [0, 0];
      sum.set(e.file, [v[0] + e.added, v[1] + e.removed]);
    }
    const width = (fmt: typeof signed) => Math.max(6, ...[...sum.values()].map(([a, r]) => (a + r === 0 ? 6 : fmt(a, "+").length + fmt(r, "−").length + 1)));
    return { full: width(signed), brief: width(brief) };
  }, [all]);

  const totals = useMemo(() => {
    let added = 0;
    let removed = 0;
    for (const e of shown) {
      added += e.added;
      removed += e.removed;
    }
    return { added, removed, files: new Set(shown.map((e) => e.file)).size };
  }, [shown]);

  /* ---------- Size ---------- */
  const chart = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = chart.current;
    if (!el) return;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const X = (t: number) => (clamp(t, 0, end) / end) * size.w;
  const Y = (v: number) => size.h * (1 - clamp(v, 0, top) / top);
  const pct = (t: number) => `${(clamp(t, 0, end) / end) * 100}%`;

  /** The running totals at second `t` – every edit climbs in over a short ramp, so the steps get soft corners */
  const valueAt = (t: number) => {
    let a = 0;
    let r = 0;
    for (const e of shown) {
      if (e.at > t) break;
      const k = smoothstep((t - e.at) / ramp);
      a += e.added * k;
      r += e.removed * k;
    }
    return { a, r };
  };

  const head = clamp(now, 0, end);
  const lines = useMemo(() => {
    if (!size.w) return { add: "", del: "", net: "" };
    const hx = X(head);
    const xs: number[] = [];
    for (let x = 0; x < hx; x += 2) xs.push(x);
    xs.push(hx);
    const add: string[] = [];
    const del: string[] = [];
    const net: string[] = [];
    xs.forEach((x, i) => {
      const { a, r } = valueAt((x / size.w) * end);
      const c = i ? "L" : "M";
      add.push(`${c}${x.toFixed(1)} ${Y(a).toFixed(1)}`);
      del.push(`${c}${x.toFixed(1)} ${Y(r).toFixed(1)}`);
      net.push(`${c}${x.toFixed(1)} ${Y(a - r).toFixed(1)}`);
    });
    return { add: add.join(""), del: del.join(""), net: net.join("") };
  }, [shown, head, size.w, size.h, end, top]); // eslint-disable-line react-hooks/exhaustive-deps
  const area = (line: string) => (line ? `${line}L${X(head).toFixed(1)} ${size.h}L0 ${size.h}Z` : "");
  const atHead = valueAt(head);

  /* ---------- Hover and keys: the nearest edit opens ---------- */
  const [active, setActive] = useState<number | null>(null);
  const cur = active !== null && active < shown.length ? active : null;
  const nearest = (clientX: number, box: DOMRect) => {
    if (!shown.length) return null;
    const t = ((clientX - box.left) / box.width) * end;
    let best = 0;
    for (let i = 1; i < shown.length; i++) if (Math.abs(shown[i].at - t) < Math.abs(shown[best].at - t)) best = i;
    return best;
  };
  const onPointer = (e: ReactPointerEvent<HTMLDivElement>) => {
    const box = chart.current?.getBoundingClientRect();
    if (box) setActive(nearest(e.clientX, box));
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!shown.length) return;
    const n = shown.length;
    const from = cur ?? n;
    const next =
      e.key === "ArrowRight" ? Math.min(n - 1, cur === null ? n - 1 : from + 1)
      : e.key === "ArrowLeft" ? Math.max(0, from - 1)
      : e.key === "Home" ? 0
      : e.key === "End" ? n - 1
      : e.key === "Escape" ? null
      : undefined;
    if (next === undefined) return;
    e.preventDefault();
    setActive(next);
  };

  const edit = cur !== null ? shown[cur] : null;
  // The guide sits where the edit has fully landed, so the dots meet the top of its step
  const tAt = edit ? Math.min(edit.at + ramp, head) : 0;
  const vAt = edit ? valueAt(tAt) : null;
  const gx = edit ? X(tAt) : 0;
  const flip = gx > size.w / 2;
  const tipLeft = edit ? clamp(flip ? gx - 14 - TIP_W : gx + 14, -36, Math.max(-36, size.w - TIP_W)) : 0;

  const lastEdit = shown[shown.length - 1];
  const editing = live && lastEdit ? split(lastEdit.file) : null;
  const editingIndex = live && lastEdit ? files.indexOf(lastEdit.file) : -1;
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroller.current;
    if (!el || editingIndex < 0 || el.scrollHeight <= el.clientHeight) return;
    const row = el.querySelector("li")?.offsetHeight ?? 30;
    const top = editingIndex * row;
    if (top < el.scrollTop || top + row > el.scrollTop + el.clientHeight) {
      const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      el.scrollTo({ top: top - el.clientHeight / 2 + row / 2, behavior: reduced ? "auto" : "smooth" });
    }
  }, [editingIndex]);
  const tick = timeStep(end);
  const ticks = Array.from({ length: Math.floor(end / tick) + 1 }, (_, k) => k * tick);
  const net = totals.added - totals.removed;

  return (
    <section className={["ui-dtl", className].filter(Boolean).join(" ")} data-live={live ? "" : undefined}>
      <style href="ui-diff-timeline" precedence="default">
        {css}
      </style>

      <div className="ui-dtl__panel">
      <header className="ui-dtl__head">
        <span className="ui-dtl__tile">
          <AgentMark id={agent.id} busy={live} />
        </span>
        <div className="ui-dtl__heading">
          <h3 className="ui-dtl__title" title={context ? `${agent.name} · ${context}` : agent.name}>
            <span className="ui-dtl__name">{agent.name}</span>
            {context && <span className="ui-dtl__context"> · {context}</span>}
          </h3>
          <p className="ui-dtl__status" aria-live="polite">
            {editing ? (
              <>
                <span className="ui-dtl__editing">Editing</span>
                <span className="ui-dtl__dir">{editing.dir}</span>
                <span className="ui-dtl__file">{editing.name}</span>
              </>
            ) : !shown.length ? (
              live ? "Waiting for the first edit…" : "No edits"
            ) : (
              `Done · ${shown.length} ${shown.length === 1 ? "edit" : "edits"} in ${clock(now)}`
            )}
          </p>
        </div>
        <p className="ui-dtl__totals">
          <span className="ui-dtl__add">{signed(totals.added, "+")}</span>
          <span className="ui-dtl__del">{signed(totals.removed, "−")}</span>
          <span className="ui-dtl__across">
            across {totals.files} {totals.files === 1 ? "file" : "files"}
          </span>
        </p>
      </header>

      <div className="ui-dtl__body">
        <div className="ui-dtl__scale" aria-hidden="true">
          {levels.map((k) => (
            <span key={k} style={{ top: `${((rows - k) / rows) * 100}%` }}>
              {top >= 10_000 ? short(k * step, true) : short(k * step)}
            </span>
          ))}
        </div>

        <div
          className="ui-dtl__main"
          tabIndex={0}
          role="group"
          aria-label={`${agent.name} – lines added and removed over time; use the arrow keys to step through the edits`}
          aria-describedby={`${uid}-tip`}
          data-hover={edit ? "" : undefined}
          onPointerMove={onPointer}
          onPointerDown={onPointer}
          onPointerLeave={() => setActive(null)}
          onFocus={(e) => {
            if (e.currentTarget.matches(":focus-visible") && shown.length) setActive(shown.length - 1);
          }}
          onBlur={() => setActive(null)}
          onKeyDown={onKey}
        >
          <div ref={chart} className="ui-dtl__chart">
            <svg className="ui-dtl__svg" width={size.w} height={size.h} aria-hidden="true">
              <defs>
                <linearGradient id={`${uid}-add`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" className="ui-dtl__stop-add" />
                  <stop offset="1" className="ui-dtl__stop-add" stopOpacity="0" />
                </linearGradient>
                <linearGradient id={`${uid}-del`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0" className="ui-dtl__stop-del" />
                  <stop offset="1" className="ui-dtl__stop-del" stopOpacity="0" />
                </linearGradient>
              </defs>
              {levels.filter(Boolean).map((k) => {
                const y = Math.round(Y(k * step)) + 0.5;
                return <line key={k} className="ui-dtl__grid" x1="0" x2={size.w} y1={y} y2={y} />;
              })}
              <line className="ui-dtl__base" x1="0" x2={size.w} y1={size.h - 0.5} y2={size.h - 0.5} />
              <path d={area(lines.add)} fill={`url(#${uid}-add)`} />
              <path d={area(lines.del)} fill={`url(#${uid}-del)`} />
              <path className="ui-dtl__line" data-kind="net" d={lines.net} />
              <path className="ui-dtl__line" data-kind="del" d={lines.del} />
              <path className="ui-dtl__line" data-kind="add" d={lines.add} />
              {live && shown.length > 0 && <line className="ui-dtl__now" x1={X(head)} x2={X(head)} y1="0" y2={size.h} />}
            </svg>

            {/* Where the lines end: dots that glow while the agent writes */}
            {shown.length > 0 && size.w > 0 && !edit && (
              <>
                <span className="ui-dtl__dot" data-kind="net" style={{ left: X(head), top: Y(atHead.a - atHead.r) } as CSSProperties} aria-hidden="true" />
                <span className="ui-dtl__dot" data-kind="del" data-glow={live ? "" : undefined} style={{ left: X(head), top: Y(atHead.r) } as CSSProperties} aria-hidden="true" />
                <span className="ui-dtl__dot" data-kind="add" data-glow={live ? "" : undefined} style={{ left: X(head), top: Y(atHead.a) } as CSSProperties} aria-hidden="true" />
              </>
            )}
            {!shown.length && live && <span className="ui-dtl__dot" data-kind="wait" data-glow="" style={{ left: 0, top: size.h } as CSSProperties} aria-hidden="true" />}

            {hoverFile &&
              shown
                .filter((e) => e.file === hoverFile)
                .map((e, i) => <span key={i} className="ui-dtl__pin" data-kind={kindOf(e)} style={{ left: X(e.at) } as CSSProperties} aria-hidden="true" />)}

            {edit && vAt && (
              <>
                <span className="ui-dtl__dot" data-kind="del" style={{ left: gx, top: Y(vAt.r) } as CSSProperties} aria-hidden="true" />
                <span className="ui-dtl__dot" data-kind="add" style={{ left: gx, top: Y(vAt.a) } as CSSProperties} aria-hidden="true" />
              </>
            )}
          </div>

          <div className="ui-dtl__axis" aria-hidden="true">
            {ticks.map((t) => (
              <span key={t} style={{ left: pct(t) }} data-edge={t === 0 ? "start" : t >= end ? "end" : undefined}>
                {clock(t)}
              </span>
            ))}
          </div>

          {edit && <span className="ui-dtl__guide" style={{ left: gx }} aria-hidden="true" />}

          {/* The edit under the pointer: where, when, what it changed and the running totals */}
          <div id={`${uid}-tip`} className="ui-dtl__tip" data-open={edit ? "" : undefined} style={{ left: tipLeft } as CSSProperties} role="status" aria-live="polite">
            {edit && vAt && (
              <>
                <p className="ui-dtl__tip-head">
                  <span className="ui-dtl__tip-path">
                    <span className="ui-dtl__dir">{split(edit.file).dir}</span>
                    <span className="ui-dtl__file">{split(edit.file).name}</span>
                  </span>
                  <span className="ui-dtl__tip-time">{clock(edit.at)}</span>
                </p>
                <dl className="ui-dtl__tip-rows">
                  <div data-kind="add">
                    <dt>Added</dt>
                    <dd>
                      <b>{Math.round(vAt.a).toLocaleString("en-US")}</b>
                      <span>{signed(edit.added, "+")}</span>
                    </dd>
                  </div>
                  <div data-kind="del">
                    <dt>Removed</dt>
                    <dd>
                      <b>{Math.round(vAt.r).toLocaleString("en-US")}</b>
                      <span>{signed(edit.removed, "−")}</span>
                    </dd>
                  </div>
                </dl>
                {edit.added + edit.removed === 0 ? (
                  <p className="ui-dtl__tip-note">Binary file changed</p>
                ) : (
                  edit.diff && edit.diff.length > 0 && (
                    <pre className="ui-dtl__diff" aria-label="Changed lines">
                      {edit.diff.slice(0, 4).map((l, i) => (
                        <code key={i} data-kind={l.kind}>
                          <span aria-hidden="true">{l.kind === "add" ? "+" : l.kind === "del" ? "−" : " "}</span>
                          {l.text}
                        </code>
                      ))}
                    </pre>
                  )
                )}
              </>
            )}
          </div>
        </div>
      </div>

      </div>

      {/* One row per file, in the order the agent first touches it: a glyph, the name, its own diff bar – one piece
          per edit – and the counts. Rows wait in place, so nothing below them moves when one arrives */}
      <div className="ui-dtl__files ui-dtl__panel" data-hover={edit || hoverFile ? "" : undefined} style={{ ["--ui-dtl-rows" as string]: Math.max(1, Math.min(files.length, maxRows)), ["--ui-dtl-count" as string]: `${countCh.full}ch`, ["--ui-dtl-count-brief" as string]: `${countCh.brief}ch` } as CSSProperties}>
        <div
          ref={scroller}
          className="ui-dtl__scroll"
          data-more={files.length > maxRows ? "" : undefined}
          tabIndex={files.length > maxRows ? 0 : undefined}
          role={files.length > maxRows ? "region" : undefined}
          aria-label={files.length > maxRows ? `Files, ${files.length}` : undefined}
        >
        {editingIndex >= 0 && <span className="ui-dtl__current" style={{ transform: `translateY(${editingIndex * 100}%)` }} aria-hidden="true" />}
        {files.length === 0 && <p className="ui-dtl__none">{live ? "Files show up here as the agent edits them" : "No files changed"}</p>}
        <ul aria-label="Files">
          {files.map((f) => {
            const mine = shown.filter((e) => e.file === f);
            if (!mine.length) return <li key={f} className="ui-dtl__row" aria-hidden="true" />;
            const add = mine.reduce((n, e) => n + e.added, 0);
            const del = mine.reduce((n, e) => n + e.removed, 0);
            const { dir, name } = split(f);
            const on = (edit && edit.file === f) || hoverFile === f;
            return (
              <li
                key={f}
                className="ui-dtl__row"
                data-in=""
                data-on={on ? "" : undefined}
                data-now={live && lastEdit?.file === f ? "" : undefined}
                onPointerEnter={() => setHoverFile(f)}
                onPointerLeave={() => setHoverFile(null)}
              >
                <FileGlyph file={f} />
                <span className="ui-dtl__path" title={f}>
                  <span className="ui-dtl__dir">{dir}</span>
                  <span className="ui-dtl__file">{name}</span>
                </span>
                <span className="ui-dtl__track" aria-hidden="true">
                  <span className="ui-dtl__bar" style={{ width: `${(Math.max(add + del, 1) / fileMax) * 100}%` }}>
                    {mine.map((e, i) =>
                      e.added + e.removed === 0 ? (
                        <i key={i} className="ui-dtl__piece" data-kind="bin" data-on={edit === e ? "" : undefined} style={{ flexGrow: 0 }} />
                      ) : (
                        <span key={i} className="ui-dtl__edit" data-on={edit === e ? "" : undefined} style={{ flexGrow: e.added + e.removed }}>
                          {e.added > 0 && <i className="ui-dtl__piece" data-kind="add" style={{ flexGrow: e.added }} />}
                          {e.removed > 0 && <i className="ui-dtl__piece" data-kind="del" style={{ flexGrow: e.removed }} />}
                        </span>
                      ),
                    )}
                  </span>
                </span>
                <span className="ui-dtl__count">
                  {add + del === 0 ? (
                    <span className="ui-dtl__bin">binary</span>
                  ) : (
                    <>
                      <span data-kind="add" data-zero={add ? undefined : ""}>
                        <span className="ui-dtl__full">{signed(add, "+")}</span>
                        <span className="ui-dtl__brief">{brief(add, "+")}</span>
                      </span>
                      <span data-kind="del" data-zero={del ? undefined : ""}>
                        <span className="ui-dtl__full">{signed(del, "−")}</span>
                        <span className="ui-dtl__brief">{brief(del, "−")}</span>
                      </span>
                    </>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
        </div>
      </div>

      <footer className="ui-dtl__foot">
        <span className="ui-dtl__key" data-kind="add">Added</span>
        <span className="ui-dtl__key" data-kind="del">Removed</span>
        <span className="ui-dtl__key" data-kind="net">
          Net <b>{net >= 0 ? signed(net, "+") : signed(-net, "−")}</b>
        </span>
      </footer>
    </section>
  );
}

const css = /* css */ `
.ui-dtl {
  /* Every color is a design system token (--aui-*, see the Design System page); the fallbacks are the classic values */
  --ui-dtl-tray: var(--aui-subtle, #f0f0f0);
  --ui-dtl-card: var(--aui-surface, #ffffff);
  --ui-dtl-pop: var(--aui-overlay, #ffffff);
  --ui-dtl-ink: var(--aui-ink, #171717);
  --ui-dtl-muted: var(--aui-muted, #8f8f8f);
  --ui-dtl-faint: var(--aui-placeholder, #b5b5b5);
  --ui-dtl-line: var(--aui-border, #e6e6e8);
  --ui-dtl-hair: var(--aui-border-strong, #d4d4d8);
  --ui-dtl-subtle: var(--aui-subtle, #f0f0f0);
  --ui-dtl-add: var(--aui-green, #5fc88a);
  --ui-dtl-add-ink: var(--aui-success, #1e8a4f);
  --ui-dtl-add-bg: var(--aui-success-soft, rgba(95, 200, 138, 0.14));
  --ui-dtl-del: var(--aui-red, #f04438);
  --ui-dtl-del-ink: var(--aui-danger, #c4320a);
  --ui-dtl-del-bg: var(--aui-danger-soft, rgba(240, 68, 56, 0.1));
  --ui-dtl-blue: var(--aui-blue, #0190fe);
  --ui-dtl-pink: var(--aui-pink, #ee3e9e);
  --ui-dtl-green: var(--ui-dtl-add);
  --ui-dtl-amber: var(--aui-amber, #e8b000);
  /* The agent mark keeps the one agent blue the library uses for it everywhere */
  --ui-dtl-mark: rgba(0, 96, 226, 0.78);
  --ui-dtl-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-dtl-shadow: var(--aui-shadow-card, 0 0 0 1px #ececec, 0 1px 2px rgba(0, 0, 0, 0.04));
  --ui-dtl-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(0, 0, 0, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.18), 0 4px 12px -4px rgba(0, 0, 0, 0.06));
  --ui-dtl-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  --ui-dtl-mono: var(--aui-font-mono, ui-monospace, "SF Mono", Menlo, monospace);
  /* Derived from the tokens: tints for the areas under the lines, the net line and the bars */
  --ui-dtl-add-fill: color-mix(in srgb, var(--ui-dtl-add) 22%, transparent);
  --ui-dtl-del-fill: color-mix(in srgb, var(--ui-dtl-del) 16%, transparent);
  --ui-dtl-net: var(--ui-dtl-faint);
  --ui-dtl-scale: 40px;
  --ui-dtl-row: 32px;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-dtl-tray);
  container: ui-dtl / inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  line-height: 20px;
  letter-spacing: -0.006em;
  color: var(--ui-dtl-ink);
  font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased;
}
:where(.dark, [data-theme="dark"]) .ui-dtl {
  --ui-dtl-tray: var(--aui-subtle, #111113);
  --ui-dtl-card: var(--aui-surface, #19191b);
  --ui-dtl-pop: var(--aui-overlay, #19191b);
  --ui-dtl-ink: var(--aui-ink, #ededed);
  --ui-dtl-muted: var(--aui-muted, #8b8b92);
  --ui-dtl-faint: var(--aui-placeholder, #5c5c63);
  --ui-dtl-line: var(--aui-border, #2a2a2e);
  --ui-dtl-hair: var(--aui-border-strong, #3a3a40);
  --ui-dtl-subtle: var(--aui-subtle, #111113);
  --ui-dtl-add: var(--aui-green, #7dcf9f);
  --ui-dtl-add-ink: var(--aui-success, #7dcf9f);
  --ui-dtl-add-bg: var(--aui-success-soft, rgba(125, 207, 159, 0.14));
  --ui-dtl-del: var(--aui-red, #ff6b5f);
  --ui-dtl-del-ink: var(--aui-danger, #ff8a7a);
  --ui-dtl-del-bg: var(--aui-danger-soft, rgba(255, 107, 95, 0.14));
  --ui-dtl-blue: var(--aui-blue, #4fb0fe);
  --ui-dtl-pink: var(--aui-pink, #f06db5);
  --ui-dtl-amber: var(--aui-amber, #e6c24d);
  --ui-dtl-mark: rgba(77, 141, 255, 0.85);
  --ui-dtl-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-dtl-shadow: var(--aui-shadow-card, 0 0 0 1px #2a2a2e, 0 1px 2px rgba(0, 0, 0, 0.2));
  --ui-dtl-shadow-pop: var(--aui-shadow-popover, 0 0 0 1px rgba(255, 255, 255, 0.06), 0 18px 40px -12px rgba(0, 0, 0, 0.6));
  --ui-dtl-add-fill: color-mix(in srgb, var(--ui-dtl-add) 22%, transparent);
  --ui-dtl-del-fill: color-mix(in srgb, var(--ui-dtl-del) 18%, transparent);
}
.ui-dtl *, .ui-dtl *::before, .ui-dtl *::after { box-sizing: border-box; }
:where(.ui-dtl) :where(h3, p, ul, dl, dd, pre) { margin: 0; padding: 0; }

/* ----- The two white panels on the gray tray ----- */
.ui-dtl__panel { position: relative; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-dtl-card); box-shadow: var(--ui-dtl-shadow); }
.ui-dtl__panel + .ui-dtl__panel { margin-top: 4px; }

/* ----- Head: who, what it's doing, and the totals ----- */
.ui-dtl__head { display: flex; align-items: center; gap: 10px; padding: 16px 16px 0; }
.ui-dtl__tile { display: grid; flex: none; place-items: center; width: 16px; height: 32px; }
.ui-dtl__heading { flex: 1; min-width: 0; }
.ui-dtl__title { overflow: hidden; font-size: 14px; font-weight: 600; line-height: 20px; white-space: nowrap; text-overflow: ellipsis; }
.ui-dtl__name { color: var(--ui-dtl-ink); }
.ui-dtl__context { font-weight: 400; color: var(--ui-dtl-muted); }
/* The status keeps its one line, whatever file the agent is on */
.ui-dtl__status { overflow: hidden; font-size: 12.5px; line-height: 18px; color: var(--ui-dtl-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-dtl__dir { color: var(--ui-dtl-faint); }
/* Long paths: the folder gives way first, the file name stays whole as long as it can */
.ui-dtl__status, .ui-dtl__path, .ui-dtl__tip-path { display: flex; min-width: 0; }
.ui-dtl__editing { flex: none; margin-right: 0.3em; }
:is(.ui-dtl__status, .ui-dtl__path, .ui-dtl__tip-path) > .ui-dtl__dir { flex: 0 1000 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
:is(.ui-dtl__status, .ui-dtl__path, .ui-dtl__tip-path) > .ui-dtl__file { flex: 0 1 auto; min-width: 2em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
:is(.ui-dtl__status, .ui-dtl__path, .ui-dtl__tip-path) > .ui-dtl__dir:not(:empty) { min-width: 1.5em; }
.ui-dtl__file { color: var(--ui-dtl-ink); }
.ui-dtl__totals { display: flex; flex: none; align-items: center; gap: 6px; font-size: 12.5px; line-height: 16px; color: var(--ui-dtl-muted); white-space: nowrap; }
.ui-dtl__add, .ui-dtl__del { display: inline-flex; align-items: center; height: 22px; padding: 0 8px; border-radius: 999px; font-weight: 600; }
.ui-dtl__add { background: var(--ui-dtl-add-bg); color: var(--ui-dtl-add-ink); }
.ui-dtl__del { background: var(--ui-dtl-del-bg); color: var(--ui-dtl-del-ink); }
.ui-dtl__across { margin-left: 2px; }

/* ----- Body: the y scale on the left; chart, files and time share the rest ----- */
.ui-dtl__body { display: grid; grid-template-columns: var(--ui-dtl-scale) minmax(0, 1fr); padding: 22px 16px 4px 0; }
.ui-dtl__scale { position: relative; height: 156px; }
.ui-dtl__scale > span { position: absolute; right: 10px; margin-top: -8px; font-size: 11px; line-height: 16px; color: var(--ui-dtl-faint); }
.ui-dtl__main { position: relative; min-width: 0; border-radius: 4px; outline: none; cursor: crosshair; touch-action: pan-y; }
.ui-dtl__main:focus-visible { outline: 2px solid var(--ui-dtl-focus); outline-offset: 2px; }
.ui-dtl__chart { position: relative; height: 156px; }
.ui-dtl__svg { position: absolute; inset: 0; overflow: visible; }
.ui-dtl__stop-add { stop-color: var(--ui-dtl-add-fill); }
.ui-dtl__stop-del { stop-color: var(--ui-dtl-del-fill); }
.ui-dtl__grid { stroke: var(--ui-dtl-line); stroke-width: 1; stroke-dasharray: 2 4; }
.ui-dtl__base { stroke: var(--ui-dtl-hair); stroke-width: 1; }
.ui-dtl__line { fill: none; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.ui-dtl__line[data-kind="add"] { stroke: var(--ui-dtl-add); }
.ui-dtl__line[data-kind="del"] { stroke: var(--ui-dtl-del); }
.ui-dtl__line[data-kind="net"] { stroke: var(--ui-dtl-net); stroke-width: 1; stroke-dasharray: 3 3; }
.ui-dtl__now { stroke: var(--ui-dtl-hair); stroke-width: 1; stroke-dasharray: 2 3; }

/* Dots: where the lines end, or where the open edit sits */
.ui-dtl__dot { position: absolute; z-index: 1; width: 6px; height: 6px; margin: -3px 0 0 -3px; border-radius: 50%; box-shadow: 0 0 0 1.5px var(--ui-dtl-card); pointer-events: none; }
.ui-dtl__dot[data-kind="add"] { background: var(--ui-dtl-add); }
.ui-dtl__dot[data-kind="del"] { background: var(--ui-dtl-del); }
.ui-dtl__dot[data-kind="net"] { width: 5px; height: 5px; margin: -2.5px 0 0 -2.5px; background: var(--ui-dtl-net); }
.ui-dtl__dot[data-kind="wait"] { background: var(--ui-dtl-faint); }
/* The one motion that catches the eye: while the agent writes, the line ends breathe out a soft ring */
.ui-dtl__dot[data-glow]::after { content: ""; position: absolute; inset: -4px; border-radius: 50%; background: currentColor; opacity: 0; animation: ui-dtl-glow 1.6s ease-out infinite; }
.ui-dtl__dot[data-glow][data-kind="add"] { color: var(--ui-dtl-add); }
.ui-dtl__dot[data-glow][data-kind="del"] { color: var(--ui-dtl-del); }
.ui-dtl__dot[data-glow][data-kind="del"]::after { animation-delay: 0.4s; }
.ui-dtl__dot[data-glow][data-kind="wait"] { color: var(--ui-dtl-faint); }

/* Time under the chart */
.ui-dtl__axis { position: relative; height: 24px; }
.ui-dtl__axis > span { position: absolute; top: 6px; transform: translateX(-50%); font-size: 11px; line-height: 16px; color: var(--ui-dtl-faint); }
.ui-dtl__axis > span[data-edge="start"] { transform: none; }
.ui-dtl__axis > span[data-edge="end"] { transform: translateX(-100%); }

/* ----- Files: one row per file with its own diff bar ----- */
.ui-dtl__files { padding: 6px; }
.ui-dtl__files ul { position: relative; z-index: 0; display: grid; grid-auto-rows: var(--ui-dtl-row); min-height: calc(var(--ui-dtl-row) * var(--ui-dtl-rows)); list-style: none; }
/* More files than rows: the list scrolls inside a fixed height and fades at its edges */
.ui-dtl__scroll { position: relative; max-height: calc(var(--ui-dtl-row) * var(--ui-dtl-rows)); overflow: hidden auto; overscroll-behavior: contain; scrollbar-width: thin; border-radius: inherit; }
.ui-dtl__scroll[data-more] { -webkit-mask: linear-gradient(#000 calc(100% - 20px), transparent); mask: linear-gradient(#000 calc(100% - 20px), transparent); padding-bottom: 12px; max-height: calc(var(--ui-dtl-row) * var(--ui-dtl-rows) - 4px); }
.ui-dtl__scroll:focus-visible { outline: 2px solid var(--ui-dtl-focus); outline-offset: 2px; }
/* The file the agent is on now: a soft wash that glides from row to row */
.ui-dtl__current { position: absolute; top: 0; left: 0; right: 0; height: var(--ui-dtl-row); border-radius: var(--aui-radius, 10px); background: var(--ui-dtl-subtle); transition: transform 420ms var(--ui-dtl-ease); animation: ui-dtl-fade 300ms ease both; }
.ui-dtl__row { display: grid; grid-template-columns: 16px minmax(0, 0.9fr) minmax(0, 1fr) var(--ui-dtl-count, 72px); align-items: center; column-gap: 10px; padding: 0 10px; border-radius: var(--aui-radius, 10px); transition: opacity 200ms ease; }
/* A row arrives: it rises a few pixels out of a blur, and its bar grows out from the left */
.ui-dtl__row[data-in] { animation: ui-dtl-rise 520ms var(--ui-dtl-ease) both; }
.ui-dtl__files[data-hover] .ui-dtl__row[data-in]:not([data-on]) { opacity: 0.4; }
/* Two-tone glyphs by type, as in the App Shell: documents and code blue, images pink, sheets green, folders amber */
.ui-dtl__glyph { display: block; margin: 1px; color: var(--ui-dtl-blue); }
.ui-dtl__glyph[data-type="code"] { color: var(--ui-dtl-blue); }
.ui-dtl__glyph[data-type="image"] { color: var(--ui-dtl-pink); }
.ui-dtl__glyph[data-type="sheet"] { color: var(--ui-dtl-green); }
.ui-dtl__glyph[data-type="folder"] { color: var(--ui-dtl-amber); }
.ui-dtl__path { min-width: 0; overflow: hidden; font-size: 13px; line-height: 18px; white-space: nowrap; text-overflow: ellipsis; }
.ui-dtl__track { display: flex; align-items: center; height: 100%; min-width: 0; }
/* The bar: its length is the file's share of the busiest file, each edit one piece of it */
.ui-dtl__bar { display: flex; gap: 2px; height: 8px; min-width: 6px; transition: width 600ms var(--ui-dtl-ease); animation: ui-dtl-grow 700ms var(--ui-dtl-ease) both; transform-origin: left center; }
.ui-dtl__edit { display: flex; min-width: 3px; overflow: hidden; border-radius: 3px; transition: flex-grow 600ms var(--ui-dtl-ease), opacity 200ms ease; animation: ui-dtl-piece 600ms var(--ui-dtl-ease) both; }
.ui-dtl__piece { display: block; min-width: 1px; height: 100%; }
.ui-dtl__piece[data-kind="add"] { background: color-mix(in srgb, var(--ui-dtl-add) 75%, transparent); }
.ui-dtl__piece[data-kind="del"] { background: color-mix(in srgb, var(--ui-dtl-del) 75%, transparent); }
.ui-dtl__piece[data-kind="bin"] { flex: none; width: 6px; border-radius: 2px; background: var(--ui-dtl-faint); animation: ui-dtl-fade 400ms ease both; }
/* The open edit: its own piece stays bright, the rest of the bar steps back */
.ui-dtl__row[data-on] .ui-dtl__bar:has([data-on]) > :not([data-on]) { opacity: 0.3; }
.ui-dtl__count { display: flex; justify-content: flex-end; gap: 6px; font-size: 12.5px; line-height: 16px; font-weight: 600; white-space: nowrap; }
.ui-dtl__count [data-kind="add"] { color: var(--ui-dtl-add-ink); }
.ui-dtl__count [data-kind="del"] { color: var(--ui-dtl-del-ink); }
.ui-dtl__count [data-zero] { color: var(--ui-dtl-faint); }
.ui-dtl__brief { display: none; }
.ui-dtl__none { display: flex; align-items: center; height: var(--ui-dtl-row); padding: 0 10px; font-size: 12.5px; color: var(--ui-dtl-muted); }
.ui-dtl__bin { font-weight: 400; color: var(--ui-dtl-muted); }
/* Hovering a row pins its edits to the chart's baseline */
.ui-dtl__pin { position: absolute; bottom: -2.5px; width: 5px; height: 5px; margin-left: -2.5px; border-radius: 50%; box-shadow: 0 0 0 2px var(--ui-dtl-card); pointer-events: none; animation: ui-dtl-fade 200ms ease both; }
.ui-dtl__pin[data-kind="add"] { background: var(--ui-dtl-add); }
.ui-dtl__pin[data-kind="del"] { background: var(--ui-dtl-del); }
.ui-dtl__pin[data-kind="bin"] { background: var(--ui-dtl-faint); }

/* ----- Hover: a hairline guide through chart and files, and the edit as a popover ----- */
.ui-dtl__guide { position: absolute; top: 0; bottom: 24px; width: 0; margin-left: -0.5px; border-left: 1px solid var(--ui-dtl-hair); pointer-events: none; transition: left 90ms ease-out; }
.ui-dtl__tip { position: absolute; top: -10px; z-index: 3; width: ${TIP_W}px; max-width: calc(100cqw - 16px); padding: 10px 12px 12px; border-radius: var(--aui-radius-lg, 16px); background: var(--ui-dtl-pop); box-shadow: var(--ui-dtl-shadow-pop); pointer-events: none; opacity: 0; transform: scale(0.98); transform-origin: top center; transition: left 90ms ease-out, opacity 140ms ease, transform 180ms var(--ui-dtl-ease); }
.ui-dtl__tip[data-open] { opacity: 1; transform: none; }
.ui-dtl__tip-head { display: flex; align-items: baseline; gap: 8px; font-size: 12px; line-height: 18px; }
.ui-dtl__tip-path { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 500; }
.ui-dtl__tip-time { flex: none; color: var(--ui-dtl-muted); }
/* Two rows as in the chart's own colors: a short bar, the running total and what this edit added to it */
.ui-dtl__tip-rows { display: grid; gap: 4px; margin-top: 6px; padding-top: 6px; border-top: 1px solid var(--ui-dtl-line); }
.ui-dtl__tip-rows > div { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; column-gap: 8px; padding-left: 9px; box-shadow: inset 2px 0 0 var(--ui-dtl-add); }
.ui-dtl__tip-rows > div[data-kind="del"] { box-shadow: inset 2px 0 0 var(--ui-dtl-del); }
.ui-dtl__tip-rows dt { font-size: 12px; line-height: 18px; color: var(--ui-dtl-muted); }
.ui-dtl__tip-rows dd { display: contents; }
.ui-dtl__tip-rows dd b { grid-row: 2; font-size: 13px; font-weight: 500; line-height: 18px; color: var(--ui-dtl-ink); }
.ui-dtl__tip-rows dd span { grid-column: 2; grid-row: 2; font-size: 12px; font-weight: 500; line-height: 18px; color: var(--ui-dtl-add-ink); }
.ui-dtl__tip-rows div[data-kind="del"] dd span { color: var(--ui-dtl-del-ink); }
.ui-dtl__tip-note { margin-top: 8px; font-size: 11.5px; line-height: 16px; color: var(--ui-dtl-muted); }
.ui-dtl__diff { display: grid; margin-top: 8px; overflow: hidden; border-radius: var(--aui-radius-sm, 7px); background: var(--ui-dtl-subtle); box-shadow: inset 0 0 0 1px var(--ui-dtl-line); font-family: var(--ui-dtl-mono); font-size: 10.5px; line-height: 18px; color: var(--ui-dtl-muted); }
.ui-dtl__diff code { display: block; overflow: hidden; padding: 0 8px 0 0; font: inherit; white-space: pre; text-overflow: ellipsis; }
.ui-dtl__diff code > span { display: inline-block; width: 18px; text-align: center; color: var(--ui-dtl-faint); }
.ui-dtl__diff code[data-kind="add"] { background: var(--ui-dtl-add-bg); color: var(--ui-dtl-ink); }
.ui-dtl__diff code[data-kind="add"] > span { color: var(--ui-dtl-add-ink); }
.ui-dtl__diff code[data-kind="del"] { background: var(--ui-dtl-del-bg); color: var(--ui-dtl-ink); }
.ui-dtl__diff code[data-kind="del"] > span { color: var(--ui-dtl-del-ink); }

/* ----- Foot: the legend, with the net as its number ----- */
/* On the tray, under the panels */
.ui-dtl__foot { display: flex; align-items: center; gap: 16px; padding: 10px 12px 7px; font-size: 12.5px; line-height: 16px; color: var(--ui-dtl-muted); }
.ui-dtl__key { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.ui-dtl__key::before { content: ""; width: 12px; height: 2px; border-radius: 1px; background: var(--ui-dtl-add); }
.ui-dtl__key[data-kind="del"]::before { background: var(--ui-dtl-del); }
.ui-dtl__key[data-kind="net"]::before { height: 0; border-top: 1px dashed var(--ui-dtl-net); background: none; }
.ui-dtl__key b { font-weight: 600; color: var(--ui-dtl-ink); }

/* ----- Agent mark: its own 3×3 pattern in blue; a wave twinkles across it while it writes ----- */
.ui-dtl__mark { display: grid; flex: none; grid-template-columns: repeat(3, 3px); grid-auto-rows: 3px; gap: 1.5px; place-content: center; width: 16px; height: 16px; }
.ui-dtl__mark > i { border-radius: 0.75px; background: var(--ui-dtl-mark); opacity: 0; transition: opacity 240ms ease; }
.ui-dtl__mark > i[data-on] { opacity: 1; }
.ui-dtl__mark[data-busy] > i { animation: ui-dtl-pixel 1.2s ease-in-out infinite both; }
.ui-dtl__mark[data-busy] > i:not([data-on]) { opacity: 0.16; }

@keyframes ui-dtl-pixel { 0%, 100% { opacity: 1; } 50% { opacity: 0.2; } }
@keyframes ui-dtl-glow { 0% { opacity: 0.35; transform: scale(0.4); } 100% { opacity: 0; transform: scale(1.3); } }
@keyframes ui-dtl-rise { from { opacity: 0; transform: translateY(6px); filter: blur(3px); } }
@keyframes ui-dtl-grow { from { transform: scaleX(0); } }
@keyframes ui-dtl-piece { from { flex-grow: 0; opacity: 0; } }
@keyframes ui-dtl-fade { from { opacity: 0; } }

/* Narrow: the totals move under the name, the axis loses its lighter labels */
@container ui-dtl (max-width: 440px) {
  .ui-dtl__path .ui-dtl__dir { display: none; }
  .ui-dtl__row { grid-template-columns: 16px minmax(0, 1fr) minmax(0, 0.7fr) var(--ui-dtl-count-brief, 64px); }
  .ui-dtl__count .ui-dtl__full { display: none; }
  .ui-dtl__count .ui-dtl__brief { display: inline; }
  .ui-dtl__head { flex-wrap: wrap; }
  .ui-dtl__totals { order: 3; width: 100%; padding-left: 26px; }
  .ui-dtl__row { padding: 0 6px; column-gap: 8px; }
  .ui-dtl__across { display: none; }
  .ui-dtl { --ui-dtl-scale: 34px; }
  .ui-dtl__foot { gap: 12px; }
}

@media (prefers-reduced-motion: reduce) {
  .ui-dtl *, .ui-dtl *::before, .ui-dtl *::after { animation: none !important; transition: none !important; }
}
`;
```

### Tool Calls Network
- Tier: Pro
- File path it installs to: components/ui/tool-calls-network.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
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
```

### Decision Card
- Tier: Pro
- File path it installs to: components/ui/decision-card.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";

/*
 * Decision Card – a question from an agent, asked the way Claude asks one, in a single self-contained file.
 * It sits just above your chat composer as a card of its own: the composer stays for new prompts, the card takes the answer.
 * Classic style: a gray layer with the head on it – "Needs you", the task, "1 of 2", Later – and a white card with the rest.
 *   · the question, then three to five numbered rows – a title and one line each, one may be Recommended
 *   · approval: two or three facts (To, Subject, …), then Approve and Decline · pick: small preview tiles
 *   · the last row takes your own words – a round send arrow shows once you type, Enter sends
 *   · a click or 1–5 answers at once; ↑ ↓ move, ↓ from the last row goes into the field; Esc or Later folds it to one line
 *   · after the last answer it folds away smoothly
 * The styles are injected below, so no extra files are needed.
 */

export type DecisionKind = "decision" | "pick" | "approval";
/** A gray block of a preview tile, on a 120 × 80 grid */
export type DecisionBlock = { x: number; y: number; w: number; h: number; r?: number; tone?: "ink" | "mid" | "soft" };
export type DecisionOption = {
  id: string;
  title: string;
  /** One line – it ends in … when it doesn't fit */
  summary?: string;
  /** A small gray Recommended tag – the row is also where the focus starts */
  recommended?: boolean;
  /** pick: what the tile shows – your own node, or gray blocks on a 120 × 80 grid */
  preview?: ReactNode;
  blocks?: DecisionBlock[];
};
export type Decision = {
  id: string;
  question: string;
  /** The task it belongs to – shown muted in the head */
  task?: string;
  /** decision: rows to pick from · pick: preview tiles · approval: facts, then Approve / Decline (default: decision) */
  kind?: DecisionKind;
  /** decision and pick – three to five */
  options?: DecisionOption[];
  /** approval – two or three lines of what it will do */
  facts?: { label: string; value: string }[];
};
/** What you answered: an option or your own words – or approve / decline */
export type DecisionAnswer = { option?: string; text?: string } | "approve" | "decline";

export type DecisionCardLabels = {
  needsYou: string;
  later: string;
  show: string;
  recommended: string;
  approve: string;
  decline: string;
  own: string;
  send: string;
  answered: string;
  previous: string;
  next: string;
  allDone: string;
  waiting: (n: number) => string;
  of: (i: number, n: number) => string;
};

export type DecisionCardProps = {
  /** The open decisions, oldest first – answered ones leave the card at once; drop them from the array in onDecide */
  decisions: Decision[];
  onDecide?: (id: string, answer: DecisionAnswer) => void;
  /** Later or Esc folded the card to one line */
  onLater?: (id: string) => void;
  /** Start folded to "2 decisions waiting · Show" */
  defaultFolded?: boolean;
  /** Change it (e.g. a counter) to bring the card up from elsewhere – it unfolds, pulses gray once and takes the focus */
  reveal?: number;
  labels?: Partial<DecisionCardLabels>;
  className?: string;
};

const LABELS: DecisionCardLabels = {
  needsYou: "Needs you",
  later: "Later",
  show: "Show",
  recommended: "Recommended",
  approve: "Approve",
  decline: "Decline",
  own: "Something else…",
  send: "Send",
  answered: "Answered",
  previous: "Previous decision",
  next: "Next decision",
  allDone: "Nothing else waits",
  waiting: (n) => (n === 1 ? "1 decision waiting" : `${n.toLocaleString("en-US")} decisions waiting`),
  of: (i, n) => `${i} of ${n}`,
};

type Row = { id: string; title: string; summary?: string; recommended?: boolean; preview?: ReactNode; blocks?: DecisionBlock[]; answer: DecisionAnswer };

const rowsOf = (d: Decision, L: DecisionCardLabels): Row[] =>
  d.kind === "approval"
    ? [
        { id: "approve", title: L.approve, answer: "approve" },
        { id: "decline", title: L.decline, answer: "decline" },
      ]
    : (d.options ?? []).slice(0, 5).map((o) => ({ ...o, answer: { option: o.id } }));

const labelOf = (d: Decision, a: DecisionAnswer, L: DecisionCardLabels) =>
  a === "approve" ? L.approve : a === "decline" ? L.decline : a.option ? (d.options?.find((o) => o.id === a.option)?.title ?? a.option) : (a.text ?? "");

/* ---------- Icons: Hugeicons Free (MIT, © Hugeicons, hugeicons.com) ---------- */

const ArrowLeft = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M15 6C15 6 9 10.42 9 12C9 13.58 15 18 15 18" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" />
  </svg>
);
const ArrowRight = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M9 6C9 6 15 10.42 15 12C15 13.58 9 18 9 18" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" />
  </svg>
);
const ArrowUp = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M12 5.5V19" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" />
    <path d="M18 11C18 11 13.58 5 12 5C10.42 5 6 11 6 11" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.2" />
  </svg>
);

/** A pick's preview: gray blocks on a small white page */
const Blocks = ({ blocks }: { blocks: DecisionBlock[] }) => (
  <svg className="ui-dc__wire" viewBox="0 0 120 80" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
    <rect className="ui-dc__wire-page" x="0.5" y="0.5" width="119" height="79" rx="6" />
    {blocks.map((b, i) => (
      <rect key={i} data-tone={b.tone ?? "soft"} x={b.x} y={b.y} width={b.w} height={b.h} rx={b.r ?? 2} />
    ))}
  </svg>
);

/* ---------- The card ---------- */

export function DecisionCard({ decisions, onDecide, onLater, defaultFolded = false, reveal, labels, className }: DecisionCardProps) {
  const L: DecisionCardLabels = { ...LABELS, ...labels };
  // Answered here – hidden at once, until the array you pass drops them too
  const [gone, setGone] = useState<ReadonlySet<string>>(() => new Set());
  useEffect(() => {
    setGone((g) => {
      if (!g.size) return g;
      const ids = new Set(decisions.map((d) => d.id));
      const next = new Set([...g].filter((id) => ids.has(id)));
      return next.size === g.size ? g : next;
    });
  }, [decisions]);
  const open = decisions.filter((d) => !gone.has(d.id));
  const [curId, setCurId] = useState<string | null>(null);
  const [folded, setFolded] = useState(defaultFolded);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [pulse, setPulse] = useState(false);
  const [say, setSay] = useState("");
  const index = Math.max(0, open.findIndex((d) => d.id === curId));
  const current = open[index] ?? null;
  // The last one stays on screen while the card folds away
  const last = useRef(current);
  if (current) last.current = current;
  const shown = current ?? last.current;
  const mode = !current ? "none" : folded ? "min" : "full";
  const root = useRef<HTMLDivElement>(null);
  const want = useRef<"row" | "show" | "prev" | "next" | null>(null);
  // Was the focus inside the card while it rendered? If the focused row or button then leaves the page (an answer,
  // the pager, a decision dropped by your array), the focus moves to the next one instead of falling back to <body>
  const focusIn = useRef(false);
  focusIn.current = typeof document !== "undefined" && !!root.current?.contains(document.activeElement);

  const announce = (text: string) => setSay((s) => (s === text ? `${text} ` : text));

  // Focus moves once the next decision (or the folded line) is on screen
  useLayoutEffect(() => {
    const lost = focusIn.current && mode !== "none" && (!document.activeElement || document.activeElement === document.body);
    const w = want.current ?? (lost ? (mode === "min" ? "show" : "row") : null);
    want.current = null;
    if (!w) return;
    const box = root.current;
    const el =
      (w === "show" && box?.querySelector<HTMLElement>(".ui-dc__show")) ||
      ((w === "prev" || w === "next") && box?.querySelector<HTMLElement>(`.ui-dc__page[data-step="${w}"]`)) ||
      // No options: the field for your own words takes the focus
      box?.querySelector<HTMLElement>('[role="option"][tabindex="0"], .ui-dc__input');
    el?.focus({ preventScroll: true });
  });

  // Brought up from elsewhere: unfold, a short gray pulse, and the focus
  const firstReveal = useRef(reveal);
  useEffect(() => {
    if (reveal === firstReveal.current) return;
    firstReveal.current = reveal;
    setFolded(false);
    want.current = "row";
    setPulse(true);
    const t = window.setTimeout(() => setPulse(false), 700);
    return () => window.clearTimeout(t);
  }, [reveal]);

  const answer = (d: Decision, a: DecisionAnswer) => {
    const left = open.length - 1;
    const next = open[index + 1] ?? open[index - 1] ?? null;
    setGone((g) => new Set(g).add(d.id));
    setCurId(next?.id ?? null);
    setDrafts(({ [d.id]: _, ...rest }) => rest);
    announce(`${L.answered}: ${labelOf(d, a, L)}. ${left ? L.waiting(left) : L.allDone}`);
    onDecide?.(d.id, a);
  };
  const later = () => {
    if (!current) return;
    setFolded(true);
    want.current = "show";
    announce(`${L.later} – ${L.waiting(open.length)}`);
    onLater?.(current.id);
  };
  const show = () => {
    setFolded(false);
    want.current = "row";
  };
  const page = (step: number) => {
    if (open.length < 2) return;
    // The same arrow keeps the focus once the next decision is on screen
    if (root.current?.contains(document.activeElement)) want.current = step < 0 ? "prev" : "next";
    setCurId(open[(index + step + open.length) % open.length].id);
  };

  return (
    <div ref={root} className={["ui-dc", className].filter(Boolean).join(" ")} data-mode={mode}>
      <style href="ui-decision-card" precedence="default">
        {css}
      </style>
      <span className="ui-dc__sr" role="status" aria-live="polite">
        {say}
      </span>
      <div className="ui-dc__wrap" inert={mode === "none"}>
        <div className="ui-dc__inner">
          {mode === "min" ? (
            <div className="ui-dc__box ui-dc__box--min">
              <div className="ui-dc__head">
                <span className="ui-dc__badge">{L.needsYou}</span>
                <span className="ui-dc__task ui-dc__num">{L.waiting(open.length)}</span>
                <span className="ui-dc__tools">
                  <button type="button" className="ui-dc__link ui-dc__show" onClick={show}>
                    {L.show}
                  </button>
                </span>
              </div>
            </div>
          ) : shown ? (
            <Card
              key={shown.id}
              d={shown}
              L={L}
              count={open.length}
              index={index}
              pulse={pulse}
              draft={drafts[shown.id] ?? ""}
              onDraft={(text) => setDrafts((x) => ({ ...x, [shown.id]: text }))}
              onAnswer={(a) => answer(shown, a)}
              onLater={later}
              onPage={page}
            />
          ) : null}
        </div>
      </div>
    </div>
  );
}

function Card({
  d,
  L,
  count,
  index,
  pulse,
  draft,
  onDraft,
  onAnswer,
  onLater,
  onPage,
}: {
  d: Decision;
  L: DecisionCardLabels;
  count: number;
  index: number;
  pulse: boolean;
  draft: string;
  onDraft: (text: string) => void;
  onAnswer: (a: DecisionAnswer) => void;
  onLater: () => void;
  onPage: (step: number) => void;
}) {
  const qid = `ui-dc-q-${useId().replace(/:/g, "")}`;
  const rows = rowsOf(d, L);
  const tiles = d.kind === "pick";
  const [at, setAt] = useState(() => Math.max(0, rows.findIndex((r) => r.recommended)));
  const box = useRef<HTMLDivElement>(null);
  const own = useRef<HTMLInputElement>(null);

  const focusRow = (i: number) => {
    setAt(i);
    box.current?.querySelector<HTMLElement>(`[data-row="${i}"]`)?.focus();
  };
  const sendOwn = () => {
    const text = draft.trim();
    if (!text) return own.current?.focus();
    onAnswer({ text });
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.metaKey || e.ctrlKey || e.altKey || e.nativeEvent.isComposing) return;
    if (e.key === "Escape") {
      e.preventDefault();
      return onLater();
    }
    if ((e.target as HTMLElement).getAttribute("role") !== "option") return;
    const n = Number(e.key);
    if (n >= 1 && n <= rows.length) {
      e.preventDefault();
      return onAnswer(rows[n - 1].answer);
    }
    if (n === rows.length + 1 || (e.key === "ArrowDown" && at === rows.length - 1)) {
      e.preventDefault();
      return own.current?.focus();
    }
    const next = tiles ? ["ArrowRight", "ArrowDown"] : ["ArrowDown"];
    const prev = tiles ? ["ArrowLeft", "ArrowUp"] : ["ArrowUp"];
    if (next.includes(e.key)) (e.preventDefault(), focusRow(Math.min(rows.length - 1, at + 1)));
    else if (prev.includes(e.key)) (e.preventDefault(), focusRow(Math.max(0, at - 1)));
    else if (e.key === "Home") (e.preventDefault(), focusRow(0));
    else if (e.key === "End") (e.preventDefault(), focusRow(rows.length - 1));
    else if (e.key === "Enter" || e.key === " ") (e.preventDefault(), onAnswer(rows[at].answer));
  };

  return (
    <div ref={box} className="ui-dc__box" role="group" aria-labelledby={qid} data-pulse={pulse || undefined} onKeyDown={onKey}>
      <div className="ui-dc__head">
        <span className="ui-dc__badge">{L.needsYou}</span>
        <span className="ui-dc__task" dir="auto">
          {d.task}
        </span>
        <span className="ui-dc__tools">
          {count > 1 && (
            <span className="ui-dc__pager">
              <button type="button" className="ui-dc__page" data-step="prev" aria-label={L.previous} onClick={() => onPage(-1)}>
                <ArrowLeft />
              </button>
              {/* As wide as its longest count, so "9 of 12" → "10 of 12" doesn't shift the head */}
              <span className="ui-dc__num ui-dc__count" style={{ minWidth: `${L.of(count, count).length}ch` }}>
                {L.of(index + 1, count)}
              </span>
              <button type="button" className="ui-dc__page" data-step="next" aria-label={L.next} onClick={() => onPage(1)}>
                <ArrowRight />
              </button>
            </span>
          )}
          <button type="button" className="ui-dc__link" aria-keyshortcuts="Escape" onClick={onLater}>
            {L.later}
          </button>
        </span>
      </div>
      <div className="ui-dc__body">
        <p id={qid} className="ui-dc__q" dir="auto">
          {d.question}
        </p>
        {d.facts && d.facts.length > 0 && (
          <dl className="ui-dc__facts">
            {d.facts.slice(0, 3).map((f, i) => (
              <div key={i}>
                <dt title={f.label}>{f.label}</dt>
                <dd dir="auto">{f.value}</dd>
              </div>
            ))}
          </dl>
        )}
        <div
          className={tiles ? "ui-dc__tiles" : "ui-dc__rows"}
          role="listbox"
          aria-labelledby={qid}
          aria-orientation={tiles ? "horizontal" : "vertical"}
          data-many={tiles && rows.length > 3 ? "" : undefined}
          style={tiles ? ({ "--ui-dc-cols": Math.max(3, rows.length) } as CSSProperties) : undefined}
        >
          {rows.map((r, i) => (
            <button
              key={r.id}
              type="button"
              role="option"
              className={tiles ? "ui-dc__tile" : "ui-dc__opt"}
              data-row={i}
              aria-selected={i === at}
              aria-keyshortcuts={String(i + 1)}
              tabIndex={i === at ? 0 : -1}
              onFocus={() => setAt(i)}
              onClick={() => onAnswer(r.answer)}
            >
              {tiles && (
                <span className="ui-dc__frame" aria-hidden="true">
                  {r.preview ?? (r.blocks ? <Blocks blocks={r.blocks} /> : null)}
                </span>
              )}
              {tiles && r.recommended && <span className="ui-dc__tag ui-dc__tag--tile">{L.recommended}</span>}
              <span className="ui-dc__row">
                <span className="ui-dc__key ui-dc__num" aria-hidden="true">
                  {i + 1}
                </span>
                <span className="ui-dc__text">
                  <span className="ui-dc__title" dir="auto">
                    {r.title}
                  </span>
                  {!tiles && r.summary && (
                    <span className="ui-dc__summary" dir="auto">
                      {r.summary}
                    </span>
                  )}
                </span>
                {r.recommended && <span className="ui-dc__tag ui-dc__tag--row">{L.recommended}</span>}
              </span>
            </button>
          ))}
        </div>
        <div className="ui-dc__own" onClick={(e) => e.target === e.currentTarget && own.current?.focus()}>
          <span className="ui-dc__key ui-dc__num" aria-hidden="true">
            {rows.length + 1}
          </span>
          <input
            ref={own}
            className="ui-dc__input"
            value={draft}
            placeholder={L.own}
            aria-label={`${L.own.replace(/…$/, "")}: ${d.question}`}
            aria-keyshortcuts={String(rows.length + 1)}
            dir="auto"
            onChange={(e) => onDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return;
              if (e.key === "Enter") (e.preventDefault(), sendOwn());
              else if (e.key === "ArrowUp" && !draft) (e.preventDefault(), focusRow(rows.length - 1));
            }}
          />
          <button type="button" className="ui-dc__send" aria-label={L.send} title={L.send} aria-disabled={!draft.trim() || undefined} data-shown={draft.trim() ? "" : undefined} tabIndex={draft.trim() ? 0 : -1} onClick={sendOwn}>
            <ArrowUp />
          </button>
        </div>
      </div>
    </div>
  );
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors, sizes and motion as variables – override them on .ui-dc */
.ui-dc {
  --ui-dc-tray: var(--aui-subtle, #f0f0f0);
  --ui-dc-tray-pulse: #e4e4e4;
  --ui-dc-card: #ffffff;
  --ui-dc-ink: var(--aui-ink, #171717);
  --ui-dc-text: var(--aui-muted, #6b6b6b);
  --ui-dc-muted: var(--aui-muted, #8a8a8a);
  --ui-dc-faint: var(--aui-placeholder, #b8b8b8);
  --ui-dc-line: var(--aui-border, #ececec);
  --ui-dc-fill: var(--aui-subtle, #f2f2f2);
  --ui-dc-well: var(--aui-subtle, #f7f7f7);
  --ui-dc-wait-bg: #fff1e0;
  --ui-dc-wait-fg: var(--aui-warning, #b25e00);
  --ui-dc-wire-ink: rgba(0, 0, 0, 0.42);
  --ui-dc-wire-mid: rgba(0, 0, 0, 0.16);
  --ui-dc-wire-soft: rgba(0, 0, 0, 0.07);
  --ui-dc-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-dc-solid: var(--aui-primary, #171717);
  --ui-dc-on-solid: var(--aui-on-primary, #ffffff);
  --ui-dc-placeholder: var(--aui-placeholder, #a3a3a3);
  --ui-dc-shadow: 0 0 0 1px var(--ui-dc-line), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-dc-ease: cubic-bezier(0.23, 1, 0.32, 1);
  position: relative;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  container: ui-dc / inline-size;
  font-family: var(--aui-font, "Inter", "InterVariable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  font-weight: 400;
  line-height: 20px;
  color: var(--ui-dc-text);
  text-align: left;
  -webkit-font-smoothing: antialiased;
}
.ui-dc *, .ui-dc *::before, .ui-dc *::after { box-sizing: border-box; }
:where(.ui-dc) button { margin: 0; padding: 0; border: 0; background: none; font: inherit; color: inherit; text-align: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.ui-dc button:focus-visible { outline: 2px solid var(--ui-dc-focus); outline-offset: 2px; }
.ui-dc :is(p, dl, dd) { margin: 0; }
.ui-dc svg { display: block; flex: none; }
.ui-dc__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.ui-dc__num { font-variant-numeric: tabular-nums; }

/* Folds away after the last answer: the row shrinks to nothing, the content fades */
.ui-dc__wrap { display: grid; grid-template-rows: 1fr; opacity: 1; transition: grid-template-rows 420ms var(--ui-dc-ease), opacity 260ms ease; }
.ui-dc[data-mode="none"] .ui-dc__wrap { grid-template-rows: 0fr; opacity: 0; }
/* Room for the focus rings and the card's edge while it clips */
.ui-dc__inner { min-width: 0; min-height: 0; margin: -8px; padding: 8px; overflow: hidden; }
/* Open: the card's shadow may spill past the fold – it only clips while it grows open */
.ui-dc:not([data-mode="none"]) .ui-dc__inner { overflow: visible; animation: ui-dc-clip 420ms both; }
@keyframes ui-dc-clip { 0%, 99.9% { overflow: hidden; } 100% { overflow: visible; } }

/* ----- The gray layer, with the head on it ----- */
.ui-dc__box { display: flex; flex-direction: column; gap: 0; min-width: 0; padding: 4px; border-radius: calc(var(--aui-radius-lg, 16px) + 2px); background: var(--ui-dc-tray); animation: ui-dc-in 260ms ease both; transition: background-color 400ms ease; }
.ui-dc__box[data-pulse] { background: var(--ui-dc-tray-pulse); }
.ui-dc__head { display: flex; align-items: center; gap: 8px; min-width: 0; height: 32px; padding: 0 4px 0 8px; }
.ui-dc__badge { flex: none; padding: 0 6px; border-radius: calc(var(--aui-radius-sm, 7px) - 2px); background: var(--ui-dc-wait-bg); font-size: 11px; font-weight: 500; line-height: 18px; color: var(--ui-dc-wait-fg); white-space: nowrap; }
.ui-dc__task { flex: 1; min-width: 0; overflow: hidden; font-size: 12px; color: var(--ui-dc-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-dc__tools { display: flex; flex: none; align-items: center; gap: 4px; margin-left: auto; }
.ui-dc__count { text-align: center; }
.ui-dc__pager { display: inline-flex; align-items: center; gap: 2px; font-size: 12px; color: var(--ui-dc-muted); white-space: nowrap; }
.ui-dc__page { display: grid; place-items: center; width: 22px; height: 22px; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); color: var(--ui-dc-muted); transition: background-color 140ms ease, color 140ms ease; }
.ui-dc__page:hover { background: var(--ui-dc-card); color: var(--ui-dc-ink); }
.ui-dc__link { display: inline-flex; align-items: center; height: 24px; padding: 0 8px; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); font-size: 12px; font-weight: 500; color: var(--ui-dc-text); white-space: nowrap; transition: background-color 140ms ease, color 140ms ease; }
.ui-dc__link:hover { background: var(--ui-dc-card); color: var(--ui-dc-ink); }
.ui-dc__box--min { animation-duration: 200ms; }

/* ----- The white card: question, rows and your own answer ----- */
.ui-dc__body { display: flex; flex-direction: column; gap: 4px; min-width: 0; padding: 6px; border-radius: calc(var(--aui-radius-lg, 16px) - 2px); background: var(--aui-surface, var(--ui-dc-card)); box-shadow: var(--aui-shadow-card, var(--ui-dc-shadow)); }
.ui-dc__q { padding: 4px 6px 2px; font-size: 14px; font-weight: 500; line-height: 20px; color: var(--ui-dc-ink); overflow-wrap: anywhere; }
/* The labels share one column, as wide as the longest (up to 112px) – values wrap to two lines, then end in … */
.ui-dc__facts { display: grid; grid-template-columns: minmax(56px, max-content) minmax(0, 1fr); gap: 2px 12px; padding: 2px 6px 4px; }
.ui-dc__facts > div { display: grid; grid-column: 1 / -1; grid-template-columns: subgrid; font-size: 13px; line-height: 20px; }
.ui-dc__facts dt { max-width: 112px; overflow: hidden; color: var(--ui-dc-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-dc__facts dd { display: -webkit-box; min-width: 0; overflow: hidden; color: var(--ui-dc-ink); overflow-wrap: break-word; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; }

.ui-dc__rows { display: grid; grid-template-columns: minmax(0, 1fr); }
.ui-dc__opt { display: flex; align-items: center; width: 100%; min-width: 0; min-height: 36px; padding: 4px 8px 4px 6px; border-radius: calc(var(--aui-radius-sm, 7px) + 1px); color: var(--ui-dc-ink); transition: background-color 120ms ease; }
.ui-dc__opt:hover, .ui-dc__rows:focus-within .ui-dc__opt[aria-selected="true"] { background: var(--ui-dc-fill); }
.ui-dc :is(.ui-dc__opt, .ui-dc__tile):focus-visible { outline-offset: -2px; }
.ui-dc__row { display: flex; flex: 1; align-items: center; gap: 10px; min-width: 0; }
.ui-dc__key { display: grid; flex: none; place-items: center; width: 22px; height: 22px; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); background: var(--ui-dc-fill); font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-dc-muted); transition: background-color 120ms ease, box-shadow 120ms ease; }
.ui-dc__text { display: flex; flex: 1; flex-direction: column; min-width: 0; }
/* A long title wraps to a second line, then ends in … – the summary stays on one */
.ui-dc__title { display: -webkit-box; overflow: hidden; font-size: 13px; font-weight: 500; line-height: 20px; overflow-wrap: break-word; -webkit-box-orient: vertical; -webkit-line-clamp: 2; line-clamp: 2; }
.ui-dc__summary { overflow: hidden; font-size: 12px; line-height: 16px; color: var(--ui-dc-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-dc__tag { flex: none; padding: 0 6px; border-radius: calc(var(--aui-radius-sm, 7px) - 2px); background: var(--ui-dc-fill); font-size: 11px; font-weight: 500; line-height: 18px; color: var(--ui-dc-muted); white-space: nowrap; transition: background-color 120ms ease, box-shadow 120ms ease; }
/* On a gray row the number and the tag turn white, so they stay apart from it */
.ui-dc__opt:hover :is(.ui-dc__key, .ui-dc__tag), .ui-dc__rows:focus-within .ui-dc__opt[aria-selected="true"] :is(.ui-dc__key, .ui-dc__tag) { background: var(--ui-dc-card); box-shadow: var(--ui-dc-shadow); }

/* ----- pick: preview tiles ----- */
.ui-dc__tiles { display: grid; grid-template-columns: repeat(var(--ui-dc-cols, 3), minmax(0, 1fr)); gap: 4px; }
.ui-dc__tile { display: flex; flex-direction: column; gap: 6px; min-width: 0; padding: 4px; border-radius: calc(var(--aui-radius-lg, 16px) - 6px); color: var(--ui-dc-ink); transition: background-color 120ms ease; }
.ui-dc__tile:hover, .ui-dc__tiles:focus-within .ui-dc__tile[aria-selected="true"] { background: var(--ui-dc-fill); }
.ui-dc__frame { position: relative; display: grid; place-items: center; aspect-ratio: 3 / 2; overflow: hidden; padding: 6px; border-radius: 7px; background: var(--ui-dc-well); box-shadow: inset 0 0 0 1px var(--ui-dc-line); }
.ui-dc__frame > * { width: 100%; height: 100%; }
.ui-dc__tile { position: relative; }
.ui-dc__tile .ui-dc__tag--tile { position: absolute; top: 10px; right: 10px; background: var(--ui-dc-card); box-shadow: var(--ui-dc-shadow); }
.ui-dc__tile .ui-dc__tag--row { display: none; }
.ui-dc__wire-page { fill: var(--ui-dc-card); }
.ui-dc__wire [data-tone="ink"] { fill: var(--ui-dc-wire-ink); }
.ui-dc__wire [data-tone="mid"] { fill: var(--ui-dc-wire-mid); }
.ui-dc__wire [data-tone="soft"] { fill: var(--ui-dc-wire-soft); }
.ui-dc__tile .ui-dc__row { align-items: flex-start; gap: 8px; padding: 0 2px 2px; }
.ui-dc__tile .ui-dc__key { width: 20px; height: 20px; font-size: 11px; }
.ui-dc__tile:hover .ui-dc__key, .ui-dc__tiles:focus-within .ui-dc__tile[aria-selected="true"] .ui-dc__key { background: var(--ui-dc-card); box-shadow: var(--ui-dc-shadow); }

/* ----- Your own answer: the last row ----- */
.ui-dc__own { display: flex; align-items: center; gap: 10px; min-width: 0; min-height: 36px; padding: 4px 6px; border-radius: calc(var(--aui-radius-sm, 7px) + 1px); cursor: text; transition: background-color 120ms ease, box-shadow 120ms ease; }
.ui-dc__own:hover { background: var(--ui-dc-well); }
/* Typing: no ring – the caret shows where you are, the edge only firms up a little */
.ui-dc__own:focus-within { background: var(--ui-dc-well); box-shadow: inset 0 0 0 1px var(--ui-dc-line); }
.ui-dc__input { flex: 1; min-width: 0; height: 28px; margin: 0; padding: 0; border: 0; background: none; font: inherit; font-size: 13px; color: var(--ui-dc-ink); outline: none; }
.ui-dc__input::placeholder { color: var(--ui-dc-placeholder); }
.ui-dc__send { display: grid; flex: none; place-items: center; width: 24px; height: 24px; border-radius: 999px; background: var(--ui-dc-solid); color: var(--ui-dc-on-solid); opacity: 0; transform: scale(0.8); pointer-events: none; transition: opacity 140ms ease, transform 180ms var(--ui-dc-ease); }
.ui-dc__send[data-shown] { opacity: 1; transform: none; pointer-events: auto; }
.ui-dc__send[data-shown]:active { transform: scale(0.92); }

/* Phones: everything stays inside the card's edges */
@container ui-dc (max-width: 560px) {
  .ui-dc__facts > div { grid-template-columns: 56px minmax(0, 1fr); }
  .ui-dc__tiles[data-many] { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .ui-dc__pager { gap: 0; }
}
/* Small phones: the tiles turn into rows – the number and title first, the preview small on the right */
@container ui-dc (max-width: 420px) {
  .ui-dc__tiles, .ui-dc__tiles[data-many] { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .ui-dc__tile { flex-direction: row; align-items: center; gap: 10px; min-height: 44px; padding: 4px 6px; border-radius: calc(var(--aui-radius-sm, 7px) + 1px); }
  .ui-dc__tile .ui-dc__row { flex: 1; align-items: center; gap: 10px; padding: 0; }
  .ui-dc__tile .ui-dc__key { width: 22px; height: 22px; font-size: 12px; }
  .ui-dc__frame { order: 1; flex: none; width: 54px; padding: 3px; border-radius: 6px; }
  .ui-dc__tile .ui-dc__tag--tile { display: none; }
  .ui-dc__tile .ui-dc__tag--row { display: block; }
  .ui-dc__tile:hover .ui-dc__tag--row, .ui-dc__tiles:focus-within .ui-dc__tile[aria-selected="true"] .ui-dc__tag--row { background: var(--ui-dc-card); box-shadow: var(--ui-dc-shadow); }
}

/* Touch: every row at least 44px, every button 32px to see and 40px to hit */
@media (pointer: coarse) {
  .ui-dc__opt, .ui-dc__own { min-height: 44px; }
  .ui-dc__page, .ui-dc__send { position: relative; width: 32px; height: 32px; }
  .ui-dc__link { position: relative; height: 32px; }
  .ui-dc__page::after, .ui-dc__send::after, .ui-dc__link::after { content: ""; position: absolute; inset: -4px; }
  .ui-dc__head, .ui-dc__box--min .ui-dc__head { height: 40px; }
}

@keyframes ui-dc-in { from { opacity: 0; } }

@media (prefers-reduced-motion: reduce) {
  .ui-dc *, .ui-dc *::before, .ui-dc *::after { animation: none !important; transition: none !important; }
  .ui-dc__wrap { transition: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-dc {
  --ui-dc-tray: var(--aui-subtle, #19191c);
  --ui-dc-tray-pulse: #26262a;
  --ui-dc-card: #232326;
  --ui-dc-ink: var(--aui-ink, #ededed);
  --ui-dc-text: var(--aui-muted, #a1a1a6);
  --ui-dc-muted: var(--aui-muted, #7c7c82);
  --ui-dc-faint: var(--aui-placeholder, #4a4a50);
  --ui-dc-line: var(--aui-border, #2f2f34);
  --ui-dc-fill: var(--aui-subtle, #2c2c30);
  --ui-dc-well: var(--aui-subtle, #28282b);
  --ui-dc-wait-bg: #3a2712;
  --ui-dc-wait-fg: var(--aui-warning, #ffb35c);
  --ui-dc-wire-ink: rgba(255, 255, 255, 0.5);
  --ui-dc-wire-mid: rgba(255, 255, 255, 0.2);
  --ui-dc-wire-soft: rgba(255, 255, 255, 0.08);
  --ui-dc-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-dc-solid: var(--aui-primary, #ededed);
  --ui-dc-on-solid: var(--aui-on-primary, #141416);
  --ui-dc-placeholder: var(--aui-placeholder, #6a6a70);
  --ui-dc-shadow: 0 0 0 1px var(--ui-dc-line), 0 1px 2px rgba(0, 0, 0, 0.3);
}
`;
```

### Segmented Control
- Tier: Free
- File path it installs to: components/ui/segmented-control.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";

/*
 * Segmented Control – switch between two to six options, in a single self-contained file.
 * "tray": a gray track with a white raised pill; "underline": text tabs with a sliding line.
 * The indicator glides to the picked option – its leading edge runs ahead, so it stretches a little and settles.
 * Labels crossfade to semibold without the width jumping, and when a label or count changes the control morphs to its new size.
 * Arrow keys, Home and End move and select; press the pill and drag it across the options to pick as you go.
 * If it doesn't fit (phones), it scrolls sideways with soft edges and keeps the active option in view.
 * The styles are injected below, so no extra files are needed.
 */

export type SegmentOption<T extends string = string> = {
  value: T;
  label?: ReactNode;
  icon?: ReactNode;
  /** A small gray number after the label, e.g. unread items */
  count?: number | string;
  /** A small tinted tag after the label, e.g. "Save 20%" */
  badge?: ReactNode;
  disabled?: boolean;
  /** Accessible name – needed when the option only shows an icon */
  ariaLabel?: string;
  /** With kind="tabs": the id of the panel this tab shows */
  controls?: string;
};

export type SegmentedControlProps<T extends string = string> = {
  options: SegmentOption<T>[];
  /** Controlled value */
  value?: T;
  /** Starting value when uncontrolled – defaults to the first enabled option */
  defaultValue?: T;
  onChange?: (value: T) => void;
  size?: "sm" | "md" | "lg";
  /** "tray" = gray track with a raised pill, "underline" = text tabs with a sliding line */
  variant?: "tray" | "underline";
  /** Fill the container with equal segments */
  fullWidth?: boolean;
  /** "radio" (a radiogroup, the default) or "tabs" (a tablist that switches panels) */
  kind?: "radio" | "tabs";
  disabled?: boolean;
  "aria-label"?: string;
  "aria-labelledby"?: string;
  className?: string;
};

export function SegmentedControl<T extends string = string>({
  options: rawOptions,
  value,
  defaultValue,
  onChange,
  size: sizeProp = "md",
  variant: variantProp = "tray",
  fullWidth = false,
  kind = "radio",
  disabled = false,
  "aria-label": ariaLabel,
  "aria-labelledby": ariaLabelledby,
  className,
}: SegmentedControlProps<T>) {
  // Gaps and repeated values are dropped – one value, one option
  const options = useMemo(() => {
    const seen = new Set<string>();
    return (Array.isArray(rawOptions) ? rawOptions : []).filter((o): o is SegmentOption<T> => {
      if (!o || o.value == null || seen.has(String(o.value))) return false;
      seen.add(String(o.value));
      return true;
    });
  }, [rawOptions]);
  // Unknown sizes and variants fall back to the defaults
  const size = sizeProp === "sm" || sizeProp === "lg" ? sizeProp : "md";
  const variant = variantProp === "underline" ? variantProp : "tray";
  const [inner, setInner] = useState<T | undefined>(() => defaultValue ?? options.find((o) => !o.disabled)?.value);
  const current = value !== undefined ? value : inner;

  const root = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const pill = useRef<HTMLSpanElement>(null);
  // Latest value without waiting for a render – dragging picks several options in one frame
  const latest = useRef(current);
  latest.current = current;
  const gliding = useRef(false);
  const glideTimer = useRef(0);
  const placed = useRef<T | undefined>(undefined);
  const press = useRef<{ id: number; touch: boolean; drag: boolean; x: number; moved: boolean } | null>(null);

  const buttons = () => Array.from(track.current?.querySelectorAll<HTMLElement>(":scope > .ui-seg__opt") ?? []);
  const activeIndex = options.findIndex((o) => o.value === current);
  const tabbable = activeIndex >= 0 ? activeIndex : options.findIndex((o) => !o.disabled);

  const select = (v: T) => {
    const opt = options.find((o) => o.value === v);
    if (!opt || opt.disabled || disabled || v === latest.current) return;
    latest.current = v;
    if (value === undefined) setInner(v);
    onChange?.(v);
  };

  /** Buttons get the width of their content, so a changed label or count makes them – and the control – glide to the new size */
  const measure = () => {
    const els = buttons();
    if (!els.length || !track.current) return;
    const cs = getComputedStyle(els[0]);
    const pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
    const widths = els.map((b) => (b.firstElementChild as HTMLElement).offsetWidth + pad);
    if (fullWidth) {
      track.current.style.setProperty("--ui-seg-min", `${Math.max(...widths)}px`);
      els.forEach((b) => (b.style.width = ""));
    } else els.forEach((b, i) => (b.style.width = `${widths[i]}px`));
  };

  /** Moves the pill (or line) under the active option. Without `animate` it follows at once – unless a glide is still running */
  const place = (animate: boolean) => {
    const t = track.current;
    const p = pill.current;
    if (!t || !p) return;
    const btn = t.querySelector<HTMLElement>(":scope > .ui-seg__opt[data-active]");
    if (!btn || !btn.offsetWidth) {
      p.style.opacity = "0";
      return;
    }
    let x = btn.offsetLeft;
    let w = btn.offsetWidth;
    // The line sits under the text only, not under the whole button
    if (variant === "underline") {
      const content = btn.firstElementChild as HTMLElement;
      x += content.offsetLeft;
      w = content.offsetWidth;
    }
    const instant = !p.dataset.ready || (!animate && !gliding.current);
    const prev = parseFloat(p.style.left) || 0;
    // The edge facing the target leads, the other one trails – the stretch
    if (!instant && x !== prev) p.dataset.dir = x > prev ? "right" : "left";
    if (instant) p.style.transition = "none";
    p.style.opacity = "1";
    p.style.left = `${x}px`;
    p.style.right = `${t.clientWidth - x - w}px`;
    if (instant) {
      p.dataset.ready = "1";
      void p.offsetWidth;
      p.style.transition = "";
    }
  };

  /** Soft edges only on the sides that can scroll */
  const fades = () => {
    const s = scroller.current;
    if (!s) return;
    const max = s.scrollWidth - s.clientWidth;
    root.current?.toggleAttribute("data-overflow", max > 1);
    s.style.setProperty("--ui-seg-fade-l", s.scrollLeft > 1 ? "24px" : "0px");
    s.style.setProperty("--ui-seg-fade-r", s.scrollLeft < max - 1 ? "24px" : "0px");
  };

  /** Keeps the active option in view when the control scrolls */
  const reveal = (smooth: boolean) => {
    const s = scroller.current;
    const t = track.current;
    const btn = t?.querySelector<HTMLElement>(":scope > .ui-seg__opt[data-active]");
    if (!s || !t || !btn || s.scrollWidth <= s.clientWidth + 1) return;
    const left = t.offsetLeft + btn.offsetLeft - (s.clientWidth - btn.offsetWidth) / 2;
    s.scrollTo({ left: Math.max(0, left), behavior: smooth ? "smooth" : "auto" });
  };

  // Sizes: measured on mount and whenever a label, the container or the font changes
  useLayoutEffect(() => {
    const t = track.current;
    const s = scroller.current;
    if (!t || !s) return;
    const sync = () => {
      measure();
      place(false);
      fades();
    };
    sync();
    // Width transitions only after the first measure, so nothing grows in on load
    const ready = requestAnimationFrame(() => root.current?.setAttribute("data-ready", ""));
    // One frame later, so setting widths inside the observer never loops
    let frame = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(sync);
    });
    ro.observe(s);
    ro.observe(t);
    t.querySelectorAll(".ui-seg__opt, .ui-seg__content").forEach((el) => ro.observe(el));
    return () => {
      ro.disconnect();
      cancelAnimationFrame(frame);
      cancelAnimationFrame(ready);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [options.length, fullWidth, variant, size]);

  // A new value: the pill glides there, focus follows if it was inside, and a scrolling control brings it into view
  useLayoutEffect(() => {
    if (placed.current === current) return;
    const first = placed.current === undefined;
    placed.current = current;
    if (!first) {
      gliding.current = true;
      clearTimeout(glideTimer.current);
      glideTimer.current = window.setTimeout(() => (gliding.current = false), 440);
    }
    place(!first);
    reveal(!first);
    const t = track.current;
    if (!first && t && t.contains(document.activeElement)) buttons()[activeIndex]?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current]);

  useEffect(() => () => clearTimeout(glideTimer.current), []);

  /* ---------- Keyboard ---------- */

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const enabled = options.filter((o) => !o.disabled);
    if (!enabled.length || disabled) return;
    const prevKeys = kind === "radio" ? ["ArrowLeft", "ArrowUp"] : ["ArrowLeft"];
    const nextKeys = kind === "radio" ? ["ArrowRight", "ArrowDown"] : ["ArrowRight"];
    const at = enabled.findIndex((o) => o.value === latest.current);
    let target: SegmentOption<T> | undefined;
    if (prevKeys.includes(e.key)) target = enabled[(at - 1 + enabled.length) % enabled.length];
    else if (nextKeys.includes(e.key)) target = enabled[(at + 1) % enabled.length];
    else if (e.key === "Home") target = enabled[0];
    else if (e.key === "End") target = enabled[enabled.length - 1];
    if (!target) return;
    e.preventDefault();
    select(target.value);
    buttons()[options.indexOf(target)]?.focus();
  };

  /* ---------- Pointer: press feedback and dragging across options ---------- */

  /** The option under (or nearest to) a horizontal pointer position */
  const optionAt = (clientX: number) => {
    let best = -1;
    let dist = Infinity;
    buttons().forEach((b, i) => {
      const r = b.getBoundingClientRect();
      const d = clientX < r.left ? r.left - clientX : clientX > r.right ? clientX - r.right : 0;
      if (d < dist) {
        dist = d;
        best = i;
      }
    });
    return options[best];
  };

  const endPress = () => {
    press.current = null;
    root.current?.removeAttribute("data-pressed");
  };

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (disabled || e.button !== 0) return;
    const opt = optionAt(e.clientX);
    if (!opt || opt.disabled) return;
    const touch = e.pointerType === "touch";
    // Touch: picks on lift (so swiping to scroll doesn't pick), but the pill itself can be dragged right away
    const drag = !touch || opt.value === latest.current;
    press.current = { id: e.pointerId, touch, drag, x: e.clientX, moved: false };
    if (drag) root.current?.setAttribute("data-pressed", "");
    if (!touch) {
      select(opt.value);
      try {
        e.currentTarget.setPointerCapture(e.pointerId);
      } catch {
        /* capture is a nicety */
      }
    }
  };

  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const p = press.current;
    if (!p || p.id !== e.pointerId) return;
    if (!p.moved && Math.abs(e.clientX - p.x) < (p.touch ? 8 : 3)) return;
    p.moved = true;
    if (!p.drag) return;
    const opt = optionAt(e.clientX);
    if (opt && !opt.disabled) select(opt.value);
  };

  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const p = press.current;
    if (!p || p.id !== e.pointerId) return;
    if (p.touch && !p.moved) {
      const opt = optionAt(e.clientX);
      if (opt) select(opt.value);
    }
    endPress();
  };

  const isTabs = kind === "tabs";

  return (
    <div
      ref={root}
      className={["ui-seg", className].filter(Boolean).join(" ")}
      data-size={size}
      data-variant={variant}
      data-full={fullWidth || undefined}
      data-disabled={disabled || undefined}
    >
      {/* React 19 hoists this into <head> once, no matter how many controls render */}
      <style href="ui-segmented-control" precedence="default">
        {css}
      </style>

      <div ref={scroller} className="ui-seg__scroller" onScroll={fades}>
        <div
          ref={track}
          className="ui-seg__track"
          role={isTabs ? "tablist" : "radiogroup"}
          aria-label={ariaLabel}
          aria-labelledby={ariaLabelledby}
          aria-disabled={disabled || undefined}
          aria-orientation={isTabs ? "horizontal" : undefined}
          onKeyDown={onKeyDown}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={endPress}
          onLostPointerCapture={endPress}
        >
          <span ref={pill} className="ui-seg__pill" aria-hidden="true" />
          {options.map((o, i) => {
            const active = i === activeIndex;
            // Without a label or icon the value names the option; NaN counts show nothing
            const label = o.label ?? (o.icon ? null : String(o.value));
            const count = countText(o.count);
            return (
              <button
                key={String(o.value)}
                type="button"
                className="ui-seg__opt"
                role={isTabs ? "tab" : "radio"}
                aria-checked={isTabs ? undefined : active}
                aria-selected={isTabs ? active : undefined}
                aria-controls={isTabs ? o.controls : undefined}
                aria-label={o.ariaLabel}
                data-active={active || undefined}
                disabled={o.disabled || disabled}
                tabIndex={i === tabbable ? 0 : -1}
                // Keyboard (Enter / Space) and screen readers – pointers are handled on the track
                onClick={() => select(o.value)}
              >
                <span className="ui-seg__content">
                  {o.icon && (
                    <span className="ui-seg__icon" onErrorCapture={(e) => ((e.target as HTMLElement).style.visibility = "hidden")}>
                      {o.icon}
                    </span>
                  )}
                  {label != null && (
                    // The semibold copy reserves the width; the two crossfade, so nothing shifts
                    <span className="ui-seg__label" dir="auto">
                      <span className="ui-seg__text">{label}</span>
                      <span className="ui-seg__text ui-seg__text-bold" aria-hidden="true">
                        {label}
                      </span>
                    </span>
                  )}
                  {count != null && count !== "" && (
                    <span key={String(count)} className="ui-seg__count">
                      {count}
                    </span>
                  )}
                  {o.badge != null && <span className="ui-seg__badge">{o.badge}</span>}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** 1284 → "1,284"; NaN and Infinity show nothing */
const countText = (c: number | string | undefined) => (typeof c === "number" ? (Number.isFinite(c) ? c.toLocaleString("en-US") : null) : c);

const css = /* css */ `
/* Animatable custom properties: the equal segment width and the soft edges glide too */
@property --ui-seg-min { syntax: "<length>"; inherits: true; initial-value: 0px; }
@property --ui-seg-fade-l { syntax: "<length>"; inherits: false; initial-value: 0px; }
@property --ui-seg-fade-r { syntax: "<length>"; inherits: false; initial-value: 0px; }

.ui-seg {
  --ui-seg-tray: var(--aui-subtle, #f0f0f0);
  --ui-seg-pill: var(--aui-surface, #ffffff);
  --ui-seg-line: var(--aui-border, #ececec);
  --ui-seg-ink: var(--aui-ink, #171717);
  --ui-seg-text: var(--aui-ink, #404040);
  --ui-seg-soft: var(--aui-muted, #737373);
  --ui-seg-muted: var(--aui-muted, #8f8f8f);
  --ui-seg-count: rgba(0, 0, 0, 0.06);
  --ui-seg-accent: var(--aui-blue, #4fb0fe);
  --ui-seg-accent-soft: color-mix(in srgb, var(--aui-blue, #0190fe) 10%, transparent);
  --ui-seg-pill-shadow: 0 0 0 0.5px rgba(0, 0, 0, 0.08), 0 1px 2px rgba(0, 0, 0, 0.08), 0 2px 8px -2px rgba(0, 0, 0, 0.06);
  --ui-seg-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-seg-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  /* Size: md */
  --ui-seg-h: 30px;
  --ui-seg-px: 12px;
  --ui-seg-fs: 13.5px;
  --ui-seg-r: calc(var(--aui-radius, 10px) + 1px);
  --ui-seg-pad: 3px;
  --ui-seg-icon: 15px;
  --ui-seg-gap: 20px;
  box-sizing: border-box;
  display: inline-flex;
  max-width: 100%;
  min-width: 0;
  vertical-align: middle;
  border-radius: var(--ui-seg-r);
  background: var(--ui-seg-tray);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: var(--ui-seg-fs);
  line-height: 1;
  color: var(--ui-seg-soft);
  -webkit-font-smoothing: antialiased;
}
.ui-seg[data-size="sm"] { --ui-seg-h: 26px; --ui-seg-px: 10px; --ui-seg-fs: 12.5px; --ui-seg-r: calc(var(--aui-radius, 10px) - 1px); --ui-seg-pad: 2px; --ui-seg-icon: 14px; --ui-seg-gap: 16px; }
.ui-seg[data-size="lg"] { --ui-seg-h: 36px; --ui-seg-px: 16px; --ui-seg-fs: 14px; --ui-seg-r: calc(var(--aui-radius, 10px) + 3px); --ui-seg-pad: 4px; --ui-seg-icon: 16px; --ui-seg-gap: 24px; }
.ui-seg[data-full] { display: flex; width: 100%; }
.ui-seg[data-disabled] { opacity: 0.5; pointer-events: none; }
.ui-seg *, .ui-seg *::before, .ui-seg *::after { box-sizing: border-box; }
:where(.ui-seg) button { margin: 0; border: 0; background: none; font: inherit; color: inherit; cursor: pointer; }
:where(.ui-seg) svg { display: block; flex: none; }

/* Scrolls sideways only when it doesn't fit; the padding keeps focus rings from being cut off */
.ui-seg__scroller {
  position: relative;
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  overflow-y: hidden;
  padding: var(--ui-seg-pad);
  border-radius: inherit;
  overscroll-behavior-x: contain;
  scrollbar-width: none;
  -webkit-mask-image: linear-gradient(to right, transparent, #000 var(--ui-seg-fade-l), #000 calc(100% - var(--ui-seg-fade-r)), transparent);
  mask-image: linear-gradient(to right, transparent, #000 var(--ui-seg-fade-l), #000 calc(100% - var(--ui-seg-fade-r)), transparent);
  transition: --ui-seg-fade-l 200ms ease, --ui-seg-fade-r 200ms ease;
}
.ui-seg__scroller::-webkit-scrollbar { display: none; }

.ui-seg__track {
  position: relative;
  display: flex;
  width: max-content;
  min-width: 100%;
  /* Horizontal drags move the pill; vertical ones still scroll the page */
  touch-action: pan-y;
  -webkit-user-select: none;
  user-select: none;
  -webkit-tap-highlight-color: transparent;
}
/* When it scrolls, swipes scroll it instead of dragging the pill */
.ui-seg[data-overflow] .ui-seg__track { touch-action: pan-x pan-y; }
/* Equal segments, each as wide as the widest one needs */
.ui-seg[data-full] .ui-seg__track { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(var(--ui-seg-min), 1fr); }
.ui-seg[data-ready] .ui-seg__track { transition: --ui-seg-min 320ms var(--ui-seg-ease); }

/* An option */
.ui-seg__opt {
  position: relative;
  z-index: 1;
  display: flex;
  flex: none;
  align-items: center;
  justify-content: center;
  height: var(--ui-seg-h);
  padding: 0 var(--ui-seg-px);
  overflow: clip;
  border-radius: calc(var(--ui-seg-r) - var(--ui-seg-pad));
  white-space: nowrap;
  transition: color 200ms ease;
}
.ui-seg[data-ready]:not([data-full]) .ui-seg__opt { transition: color 200ms ease, width 320ms var(--ui-seg-ease); }
.ui-seg__opt[data-active] { color: var(--ui-seg-ink); }
.ui-seg__opt:disabled { opacity: 0.4; cursor: not-allowed; }
.ui-seg__opt:focus-visible { outline: 2px solid var(--ui-seg-focus); outline-offset: -2px; }
@media (hover: hover) {
  .ui-seg__opt:not([data-active]):not(:disabled):hover { color: var(--ui-seg-text); }
}

.ui-seg__content { display: inline-flex; flex: none; align-items: center; gap: 6px; }
.ui-seg__icon { display: grid; place-items: center; width: var(--ui-seg-icon); height: var(--ui-seg-icon); }
.ui-seg__icon svg, .ui-seg__icon img { width: 100%; height: 100%; }
/* Images fill the tile without leaving it, whatever their shape */
.ui-seg__icon { overflow: hidden; }
.ui-seg__icon img { display: block; object-fit: contain; }

/* Regular and semibold copies of the label crossfade */
.ui-seg__label { display: grid; justify-items: center; }
.ui-seg__text { grid-area: 1 / 1; font-weight: 500; transition: opacity 200ms ease; }
.ui-seg__text-bold { font-weight: 600; opacity: 0; }
.ui-seg__opt[data-active] .ui-seg__text { opacity: 0; }
.ui-seg__opt[data-active] .ui-seg__text-bold { opacity: 1; }

.ui-seg__count {
  display: inline-grid;
  place-items: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 9px;
  background: var(--ui-seg-count);
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ui-seg-text);
  animation: ui-seg-in 260ms var(--ui-seg-ease) both;
}
.ui-seg[data-size="sm"] .ui-seg__count { min-width: 16px; height: 16px; padding: 0 4px; font-size: 10.5px; }
.ui-seg__badge {
  display: inline-flex;
  align-items: center;
  height: 18px;
  padding: 0 6px;
  border-radius: calc(var(--aui-radius-sm, 7px) - 1px);
  background: var(--ui-seg-accent-soft);
  font-size: 11px;
  font-weight: 500;
  color: var(--ui-seg-accent);
}

/* The indicator: left and right edges glide separately – the one facing the target leads, so it stretches and settles */
.ui-seg__pill {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  right: 100%;
  z-index: 0;
  border-radius: calc(var(--ui-seg-r) - var(--ui-seg-pad));
  background: var(--ui-seg-pill);
  box-shadow: var(--ui-seg-pill-shadow);
  opacity: 0;
  pointer-events: none;
  transition: left 380ms var(--ui-seg-ease), right 380ms var(--ui-seg-ease), scale 200ms var(--ui-seg-ease), opacity 160ms ease;
}
.ui-seg__pill[data-dir="right"] { transition-duration: 400ms, 270ms, 200ms, 160ms; }
.ui-seg__pill[data-dir="left"] { transition-duration: 270ms, 400ms, 200ms, 160ms; }
/* Press feedback: the pill gives a little while held or dragged */
.ui-seg[data-pressed]:not([data-variant="underline"]) .ui-seg__pill { scale: 0.97; }

/* Underline variant: text tabs on a hairline */
.ui-seg[data-variant="underline"] { --ui-seg-px: 2px; border-radius: 0; background: none; box-shadow: inset 0 -1px 0 var(--ui-seg-line); }
.ui-seg[data-variant="underline"] .ui-seg__scroller { padding: 0; }
.ui-seg[data-variant="underline"]:not([data-full]) .ui-seg__track { gap: var(--ui-seg-gap); }
.ui-seg[data-variant="underline"][data-full] { --ui-seg-px: 10px; }
.ui-seg[data-variant="underline"] .ui-seg__opt { height: calc(var(--ui-seg-h) + 6px); border-radius: 6px; }
.ui-seg[data-variant="underline"] .ui-seg__opt:focus-visible { outline-offset: -2px; }
.ui-seg[data-variant="underline"] .ui-seg__pill { top: auto; height: 2px; border-radius: 2px 2px 0 0; background: var(--ui-seg-ink); box-shadow: none; }

@keyframes ui-seg-in { from { opacity: 0; transform: translateY(3px); filter: blur(2px); } to { opacity: 1; transform: none; filter: none; } }

/* Touch screens: every option at least 40px tall */
@media (hover: none) and (pointer: coarse) {
  .ui-seg[data-size] { --ui-seg-h: 40px; }
  .ui-seg[data-size="lg"] { --ui-seg-h: 44px; }
  .ui-seg[data-variant="underline"] .ui-seg__opt { height: var(--ui-seg-h); }
}
@media (prefers-reduced-motion: reduce) {
  .ui-seg *, .ui-seg *::before, .ui-seg *::after { animation: none !important; transition: none !important; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-seg {
  --ui-seg-tray: var(--aui-subtle, #111113);
  --ui-seg-pill: var(--aui-surface, #26262a);
  --ui-seg-line: var(--aui-border, #2a2a2e);
  --ui-seg-ink: var(--aui-ink, #ededed);
  --ui-seg-text: var(--aui-ink, #c8c8cc);
  --ui-seg-soft: var(--aui-muted, #8b8b92);
  --ui-seg-muted: var(--aui-muted, #8b8b92);
  --ui-seg-count: rgba(255, 255, 255, 0.08);
  --ui-seg-accent: var(--aui-blue, #4fb0fe);
  --ui-seg-accent-soft: color-mix(in srgb, var(--aui-blue, #4fb0fe) 14%, transparent);
  --ui-seg-pill-shadow: 0 0 0 1px rgba(255, 255, 255, 0.06), 0 1px 2px rgba(0, 0, 0, 0.4);
  --ui-seg-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
}
`;
```

### Approval Card
- Tier: Pro
- File path it installs to: components/ui/approval-card.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

/*
 * Approval Card – an AI agent asks before it does something consequential, in a single self-contained file.
 * A header with the action, a risk badge and a preview (recipients, key-value details), then
 * "Always allow this action" in a white card; Approve / Deny (⌘↵ / Esc) sit on the gray tray below it.
 * An optional countdown ("Expires in 0:42") sits quietly in the tray and pauses while you hover or
 * focus the card. After a decision the tray footer folds away into a compact row: the check or cross
 * draws in and the height glides down.
 * The styles are injected below, so no extra files are needed.
 */

export type ApprovalStatus = "pending" | "approved" | "denied";
export type ApprovalRisk = "low" | "medium" | "high";
export type ApprovalDetail = { label: string; value: ReactNode };
export type DenyReason = "user" | "timeout";

export type ApprovalCardProps = {
  /** The action, e.g. "Send campaign email" */
  title: string;
  /** One line of context below the title */
  description?: ReactNode;
  /** Tinted badge in the header; leave out to hide it */
  risk?: ApprovalRisk;
  /** Icon in the header tile – defaults to a small shield */
  icon?: ReactNode;
  /** Key-value rows in the preview, e.g. To, Subject, Scheduled */
  details?: ApprovalDetail[];
  /** Anything to show above the details, e.g. a recipient list – children work too */
  preview?: ReactNode;
  children?: ReactNode;
  /** Controlled status */
  status?: ApprovalStatus;
  /** Starting status when uncontrolled */
  defaultStatus?: ApprovalStatus;
  /** Return a promise to show a spinner and lock the card until it settles; a rejection keeps it pending */
  onApprove?: (decision: { always: boolean }) => void | Promise<unknown>;
  onDeny?: (decision: { reason: DenyReason }) => void;
  /** Shows an "Edit" button */
  onEdit?: () => void;
  /** Seconds until the request expires and is denied with reason "timeout" */
  expiresIn?: number;
  /** Called when the countdown runs out (onDeny is called too) */
  onExpire?: () => void;
  /** Show the "Always allow this action" checkbox */
  allowAlways?: boolean;
  alwaysLabel?: string;
  approveLabel?: string;
  denyLabel?: string;
  editLabel?: string;
  /** Show ⌘↵ / Esc hints on the buttons (the shortcuts work either way) */
  shortcuts?: boolean;
  /** Small label on the gray tray above the card, e.g. "Step 4 · gmail.send" */
  label?: ReactNode;
  /** Where the buttons sit: on the gray tray below the card (default) or inside the white card */
  actions?: "tray" | "card";
  className?: string;
};

const RISK_LABEL: Record<ApprovalRisk, string> = { low: "Low", medium: "Medium", high: "High" };

export function ApprovalCard({
  title,
  description,
  risk,
  icon,
  details,
  preview,
  children,
  status: statusProp,
  defaultStatus = "pending",
  onApprove,
  onDeny,
  onEdit,
  expiresIn,
  onExpire,
  allowAlways = true,
  alwaysLabel = "Always allow this action",
  approveLabel = "Approve",
  denyLabel = "Deny",
  editLabel = "Edit",
  shortcuts = true,
  label,
  actions = "tray",
  className,
}: ApprovalCardProps) {
  const id = useId();
  const [inner, setInner] = useState<ApprovalStatus>(defaultStatus);
  const status = statusProp ?? inner;
  const resolved = status !== "pending";

  const [always, setAlways] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState<DenyReason>("user");
  const [decidedAt, setDecidedAt] = useState<number | null>(() => (resolved ? Date.now() : null));
  const [announce, setAnnounce] = useState("");
  const [hover, setHover] = useState(false);
  const [focusIn, setFocusIn] = useState(false);
  const [mod, setMod] = useState("⌘");

  // Status changes are handled during render, so the leaving view and the new one animate in the same frame
  const [prev, setPrev] = useState(status);
  const [leaving, setLeaving] = useState(false);
  const [entering, setEntering] = useState(false);
  if (prev !== status) {
    setPrev(status);
    if (status === "pending") {
      setLeaving(false);
      setEntering(true);
      setAlways(false);
      setBusy(false);
      setReason("user");
      setDecidedAt(null);
      setAnnounce("");
    } else {
      setLeaving(prev === "pending");
      setEntering(false);
      setDecidedAt(Date.now());
      setAnnounce(`${status === "approved" ? "Approved" : reason === "timeout" ? "Expired" : "Denied"}: ${title}`);
    }
  }

  const root = useRef<HTMLDivElement>(null);
  const row = useRef<HTMLDivElement>(null);
  const approveBtn = useRef<HTMLButtonElement>(null);
  const rowFocused = useRef(false);

  // ⌘ on Apple devices, Ctrl elsewhere
  useEffect(() => {
    const p = (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ?? navigator.platform ?? "";
    if (!/mac|iphone|ipad|ipod/i.test(p || navigator.userAgent)) setMod("Ctrl");
  }, []);

  /* ---------- Decisions ---------- */

  const approve = async () => {
    if (resolved || busy) return;
    const result = onApprove?.({ always });
    if (result && typeof (result as Promise<unknown>).then === "function") {
      setBusy(true);
      try {
        await result;
      } catch {
        setBusy(false);
        return;
      }
      setBusy(false);
    }
    if (statusProp === undefined) setInner("approved");
  };

  const deny = (why: DenyReason = "user") => {
    if (resolved || (busy && why === "user")) return;
    setReason(why);
    if (why === "timeout") onExpire?.();
    onDeny?.({ reason: why });
    if (statusProp === undefined) setInner("denied");
  };

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (resolved || busy || e.defaultPrevented) return;
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      void approve();
    } else if (e.key === "Escape") {
      e.preventDefault();
      deny("user");
    }
  };

  /* ---------- Countdown ---------- */

  // NaN, Infinity and 0 mean no countdown
  const total = typeof expiresIn === "number" && Number.isFinite(expiresIn) && expiresIn > 0 ? expiresIn * 1000 : 0;
  const left = useRef(total);
  const [secondsLeft, setSecondsLeft] = useState(Math.ceil(total / 1000));
  const expire = useRef(() => {});
  useLayoutEffect(() => {
    expire.current = () => deny("timeout");
  });

  // A fresh request gets the full time again
  useEffect(() => {
    if (status !== "pending") return;
    left.current = total;
    setSecondsLeft(Math.ceil(total / 1000));
  }, [status, total]);

  const paused = hover || focusIn || busy;
  useEffect(() => {
    if (!total || resolved || paused) return;
    let last = performance.now();
    let raf = 0;
    const tick = (now: number) => {
      left.current -= now - last;
      last = now;
      setSecondsLeft(Math.max(0, Math.ceil(left.current / 1000)));
      if (left.current <= 0) {
        expire.current();
        return;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [total, resolved, paused]);

  /* ---------- Height morph ---------- */

  const lastH = useRef(0);
  const animating = useRef(false);
  const mounted = useRef(false);

  // Remember the settled height, so a status change knows where to animate from
  useEffect(() => {
    const el = root.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (!animating.current) lastH.current = el.offsetHeight;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useLayoutEffect(() => {
    const el = root.current;
    if (!el) return;
    if (!mounted.current) {
      mounted.current = true;
      lastH.current = el.offsetHeight;
      return;
    }

    // Keep focus in the card: on the resolved row, or back on Approve for a new request
    const active = document.activeElement;
    if (resolved && active && el.contains(active)) row.current?.focus({ preventScroll: true });
    if (!resolved && rowFocused.current) approveBtn.current?.focus({ preventScroll: true });
    rowFocused.current = false;

    const from = lastH.current;
    el.style.height = "";
    const to = el.offsetHeight;
    if (!from || from === to) return;
    animating.current = true;
    el.style.height = `${from}px`;
    void el.offsetHeight;
    el.style.height = `${to}px`;
    const t = window.setTimeout(() => {
      el.style.height = "";
      animating.current = false;
      lastH.current = el.offsetHeight;
    }, 560);
    return () => {
      window.clearTimeout(t);
      el.style.height = "";
      animating.current = false;
    };
  }, [resolved]);

  // "just now" turns into "2 min ago" over time
  const [, setNow] = useState(0);
  useEffect(() => {
    if (!resolved) return;
    const t = window.setInterval(() => setNow((n) => n + 1), 30000);
    return () => window.clearInterval(t);
  }, [resolved]);

  /* ---------- Render ---------- */

  const titleId = `${id}-title`;
  const rowTitleId = `${id}-row`;
  const descId = `${id}-desc`;
  const timerId = `${id}-timer`;
  const body = preview ?? children;
  const resolvedLabel =
    status === "approved" ? "Approved" : reason === "timeout" ? "Expired" : "Denied";
  const describedBy = [description ? descId : null, total && !resolved ? timerId : null].filter(Boolean).join(" ");

  // The countdown and the decision – on the tray below the card, or inside it with actions="card"
  const foot = (
    <div className="ui-ap__foot">
      {total > 0 && (
        <span className="ui-ap__expires" data-paused={paused || undefined} data-low={secondsLeft <= 10 || undefined} aria-hidden="true">
          <svg viewBox="0 0 16 16">
            <circle cx="8" cy="8" r="6" />
            <path d="M8 5v3.2l2 1.3" />
          </svg>
          Expires in {clock(secondsLeft)}
        </span>
      )}
      <div className="ui-ap__actions">
        {onEdit && (
          <button
            type="button"
            className="ui-ap__btn ui-ap__btn--ghost"
            aria-disabled={busy || undefined}
            onClick={() => !busy && onEdit()}
          >
            {editLabel}
          </button>
        )}
        <button
          type="button"
          className="ui-ap__btn ui-ap__btn--quiet ui-ap__deny"
          aria-keyshortcuts="Escape"
          aria-disabled={busy || undefined}
          onClick={() => deny("user")}
        >
          {denyLabel}
          {shortcuts && (
            <kbd className="ui-ap__kbd" aria-hidden="true">
              Esc
            </kbd>
          )}
        </button>
        <button
          ref={approveBtn}
          type="button"
          className="ui-ap__btn ui-ap__btn--primary ui-ap__approve"
          aria-keyshortcuts="Meta+Enter Control+Enter"
          aria-disabled={busy || undefined}
          onClick={() => void approve()}
        >
          {approveLabel}
          {busy ? (
            <svg className="ui-ap__spinner" viewBox="0 0 16 16" aria-hidden="true">
              <circle cx="8" cy="8" r="6" />
            </svg>
          ) : (
            shortcuts && (
              <kbd className="ui-ap__kbd" aria-hidden="true">
                {mod === "⌘" ? "⌘↵" : "Ctrl ↵"}
              </kbd>
            )
          )}
        </button>
      </div>
    </div>
  );

  return (
    <div
      ref={root}
      className={["ui-ap", className].filter(Boolean).join(" ")}
      role="group"
      aria-labelledby={resolved ? rowTitleId : titleId}
      aria-describedby={describedBy || undefined}
      aria-busy={busy || undefined}
      data-status={status}
      data-busy={busy || undefined}
      data-label={label ? "" : undefined}
      data-actions={actions}
      onKeyDown={onKeyDown}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
      onFocus={() => setFocusIn(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocusIn(false);
      }}
    >
      {/* React 19 hoists this into <head> once, no matter how many cards render */}
      <style href="ui-approval-card" precedence="default">
        {css}
      </style>

      {/* The label sits on the gray tray, above the card */}
      {label && (
        <div className="ui-ap__label" title={typeof label === "string" ? label : undefined}>
          {label}
        </div>
      )}

      {(!resolved || leaving) && (
        <div
          className="ui-ap__pending"
          data-leaving={leaving || undefined}
          data-entering={entering || undefined}
          inert={leaving}
          aria-hidden={leaving || undefined}
          onAnimationEnd={(e) => {
            if (e.target !== e.currentTarget) return;
            if (leaving) setLeaving(false);
            if (entering) setEntering(false);
          }}
        >
          <div className="ui-ap__card">
            <div className="ui-ap__head">
              <span className="ui-ap__icon" aria-hidden="true">
                {icon ?? (
                  <svg viewBox="0 0 24 24">
                    <path d="M12 3 5 5.8v5.4c0 4.3 2.9 8.2 7 9.8 4.1-1.6 7-5.5 7-9.8V5.8L12 3Z" />
                    <path d="m9.2 12.2 2 2 3.8-4" />
                  </svg>
                )}
              </span>
              <div className="ui-ap__titles">
                <h3 className="ui-ap__title" dir="auto" title={title} id={leaving ? undefined : titleId}>
                  {title}
                </h3>
                {description && (
                  <p className="ui-ap__desc" dir="auto" title={typeof description === "string" ? description : undefined} id={leaving ? undefined : descId}>
                    {description}
                  </p>
                )}
              </div>
              {risk && (
                <span className="ui-ap__risk" data-risk={risk}>
                  <span className="ui-ap__risk-dot" aria-hidden="true" />
                  {RISK_LABEL[risk]}
                  <span className="ui-ap__risk-word"> risk</span>
                </span>
              )}
            </div>

            {(body || details?.length) && (
              <div className="ui-ap__preview">
                {body && <div className="ui-ap__custom">{body}</div>}
                {details?.length ? (
                  <dl className="ui-ap__details">
                    {details.map((d, i) => (
                      <div className="ui-ap__detail" key={d.label + i}>
                        <dt dir="auto" title={d.label}>{d.label}</dt>
                        <dd dir="auto">{d.value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
              </div>
            )}

            {allowAlways && (
              <label className="ui-ap__always">
                <span className="ui-ap__box">
                  <input
                    type="checkbox"
                    checked={always}
                    disabled={busy}
                    onChange={(e) => setAlways(e.target.checked)}
                  />
                  <svg viewBox="0 0 16 16" aria-hidden="true">
                    <path d="M4 8.3 6.8 11 12 5.2" />
                  </svg>
                </span>
                <span className="ui-ap__always-label">{alwaysLabel}</span>
              </label>
            )}
            {actions === "card" && foot}
          </div>

          {actions === "tray" && foot}

          {total > 0 && (
            <span className="ui-ap__sr" id={leaving ? undefined : timerId}>
              {`Expires in ${spoken(secondsLeft)} unless approved. The timer pauses while the card is hovered or focused.`}
            </span>
          )}
        </div>
      )}

      {resolved && (
        <div
          ref={row}
          className="ui-ap__card ui-ap__resolved"
          tabIndex={-1}
          data-status={status}
          onFocus={() => (rowFocused.current = true)}
          onBlur={(e) => {
            // A blur from being removed (the card resets) keeps the flag, so focus can return to Approve
            if (e.relatedTarget || e.currentTarget.isConnected) rowFocused.current = false;
          }}
        >
          <span className="ui-ap__mark" aria-hidden="true">
            <svg viewBox="0 0 16 16">
              {status === "approved" ? (
                <path d="M4.2 8.4 6.9 11 11.8 5.6" pathLength={1} />
              ) : (
                <path d="M5.2 5.2 10.8 10.8M10.8 5.2 5.2 10.8" pathLength={1} />
              )}
            </svg>
          </span>
          <span className="ui-ap__row-title" dir="auto" title={title} id={rowTitleId}>
            {title}
          </span>
          <span className="ui-ap__row-status">
            {resolvedLabel}
            {status === "approved" && always && <span className="ui-ap__row-extra"> · Always</span>}
            {decidedAt !== null && <span className="ui-ap__row-time"> · {ago(decidedAt)}</span>}
          </span>
        </div>
      )}

      <span className="ui-ap__sr" role="status" aria-live="polite">
        {announce}
      </span>
    </div>
  );
}

/** 0:42, 2:05 – and 1:05:00 once it runs past an hour */
function clock(s: number) {
  const pad = (n: number) => String(n).padStart(2, "0");
  if (s < 3600) return `${Math.floor(s / 60)}:${pad(s % 60)}`;
  return `${Math.floor(s / 3600)}:${pad(Math.floor(s / 60) % 60)}:${pad(s % 60)}`;
}

/** For screen readers: 42 seconds, 5 minutes, 26 hours */
function spoken(s: number) {
  const [n, unit] = s < 120 ? [s, "second"] : s < 7200 ? [Math.round(s / 60), "minute"] : [Math.round(s / 3600), "hour"];
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
}

/** just now, 4 min ago, 2 h ago */
function ago(t: number) {
  const s = Math.floor((Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-ap */
.ui-ap {
  --ui-ap-tray: var(--aui-subtle, #f0f0f0);
  --ui-ap-bg: var(--aui-surface, #ffffff);
  --ui-ap-ink: var(--aui-ink, #171717);
  --ui-ap-text: var(--aui-muted, #6b6b6b);
  --ui-ap-muted: var(--aui-muted, #8a8a8a);
  --ui-ap-line: var(--aui-border, #ececec);
  --ui-ap-soft: #fafafa;
  --ui-ap-tile: #f4f4f4;
  --ui-ap-hover: #e4e4e5;
  --ui-ap-primary: var(--aui-primary, #171717);
  --ui-ap-primary-hover: #2e2e2e;
  --ui-ap-primary-ink: var(--aui-on-primary, #ffffff);
  --ui-ap-primary-kbd: rgba(255, 255, 255, 0.14);
  --ui-ap-primary-kbd-ink: rgba(255, 255, 255, 0.72);
  --ui-ap-kbd: rgba(0, 0, 0, 0.055);
  --ui-ap-box: var(--aui-border-strong, #d4d4d4);
  --ui-ap-box-hover: #b5b5b5;
  --ui-ap-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-ap-timer-low: var(--aui-warning, #b25e00);
  --ui-ap-low-bg: #f2f2f2;
  --ui-ap-low-ink: #6b6b6b;
  --ui-ap-med-bg: #fbf5e2;
  --ui-ap-med-ink: #8f6c00;
  --ui-ap-high-bg: #fdedeb;
  --ui-ap-high-ink: var(--aui-danger, #c4320a);
  --ui-ap-ok-bg: #e9f6ee;
  --ui-ap-ok-ink: var(--aui-success, #1e8a4f);
  --ui-ap-no-bg: #f2f2f2;
  --ui-ap-no-ink: #6b6b6b;
  --ui-ap-ease: var(--aui-ease, cubic-bezier(0.22, 1, 0.36, 1));
  position: relative;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  overflow: hidden;
  container-type: inline-size;
  padding: 4px;
  border-radius: calc(var(--aui-radius-lg, 16px) + 4px);
  background: var(--ui-ap-tray);
  color: var(--ui-ap-text);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 13px;
  line-height: 1.45;
  letter-spacing: -0.006em;
  text-align: left;
  -webkit-font-smoothing: antialiased;
  transition: height 520ms var(--ui-ap-ease);
}
.ui-ap *,
.ui-ap *::before,
.ui-ap *::after {
  box-sizing: border-box;
}

/* The white card – the pending request and the resolved row both live in one */
.ui-ap__card {
  position: relative;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-ap-bg);
  box-shadow: var(--aui-shadow-card, 0 0 0 1px var(--ui-ap-line), 0 1px 2px rgba(0, 0, 0, 0.04));
}

/* ---------- Pending ---------- */
.ui-ap__pending > .ui-ap__card {
  padding: 16px;
}
.ui-ap__pending[data-leaving] {
  position: absolute;
  top: 4px;
  left: 4px;
  right: 4px;
  pointer-events: none;
  animation: ui-ap-out 280ms var(--ui-ap-ease) both;
}
.ui-ap__pending[data-entering] {
  animation: ui-ap-in 420ms var(--ui-ap-ease) 80ms both;
}
.ui-ap[data-busy] .ui-ap__pending {
  pointer-events: none;
}

.ui-ap__head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: 12px;
}
.ui-ap__icon {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: var(--ui-ap-tile);
  box-shadow: inset 0 0 0 1px var(--ui-ap-line);
  color: var(--ui-ap-ink);
}
.ui-ap__icon svg {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.ui-ap__titles {
  min-width: 0;
  padding-top: 1px;
}
.ui-ap__title {
  margin: 0;
  overflow: hidden;
  color: var(--ui-ap-ink);
  font-size: 14px;
  font-weight: 550;
  line-height: 20px;
  letter-spacing: -0.011em;
  text-align: start;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* Secondary context: one line, the whole of it in the tooltip */
.ui-ap__desc {
  margin: 1px 0 0;
  overflow: hidden;
  font-size: 13px;
  line-height: 18px;
  text-align: start;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.ui-ap__risk {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 22px;
  margin-top: 1px;
  padding: 0 9px 0 8px;
  border-radius: 999px;
  background: var(--ui-ap-low-bg);
  color: var(--ui-ap-low-ink);
  font-size: 12px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
}
.ui-ap__risk-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.8;
}
.ui-ap__risk-word {
  white-space: pre;
}
.ui-ap__risk[data-risk="medium"] {
  background: var(--ui-ap-med-bg);
  color: var(--ui-ap-med-ink);
}
.ui-ap__risk[data-risk="high"] {
  background: var(--ui-ap-high-bg);
  color: var(--ui-ap-high-ink);
}

/* Preview: custom content and key-value rows in one soft panel */
.ui-ap__preview {
  display: grid;
  gap: 12px;
  max-height: 360px;
  overflow-y: auto;
  overscroll-behavior: contain;
  margin-top: 14px;
  padding: 12px;
  border-radius: calc(var(--aui-radius-lg, 16px) - 6px);
  background: var(--ui-ap-soft);
  box-shadow: inset 0 0 0 1px var(--ui-ap-line);
}
.ui-ap__custom {
  min-width: 0;
}
.ui-ap__custom + .ui-ap__details {
  padding-top: 12px;
  border-top: 1px solid var(--ui-ap-line);
}
.ui-ap__details {
  display: grid;
  /* Long labels take at most 40% (and 180px) – the values are what you approve */
  grid-template-columns: fit-content(min(40%, 180px)) minmax(0, 1fr);
  gap: 6px 16px;
  margin: 0;
}
.ui-ap__detail {
  display: contents;
}
.ui-ap__detail dt {
  min-width: 0;
  overflow: hidden;
  color: var(--ui-ap-muted);
  /* Wraps between words only – a word too long for the column ends in an ellipsis, the full label is in the tooltip */
  overflow-wrap: normal;
  text-overflow: ellipsis;
}
.ui-ap__detail dd {
  min-width: 0;
  margin: 0;
  overflow-x: auto;
  color: var(--ui-ap-ink);
  text-align: start;
  overflow-wrap: anywhere;
}

/* "Always allow" closes the card */
.ui-ap__always {
  display: flex;
  width: fit-content;
  max-width: 100%;
  margin-top: 14px;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
  cursor: pointer;
  user-select: none;
}
.ui-ap__always-label {
  min-width: 0;
  overflow-wrap: anywhere;
}
.ui-ap__box {
  position: relative;
  display: grid;
  flex: none;
  margin-top: 1.5px;
  width: 16px;
  height: 16px;
}
.ui-ap__box input {
  appearance: none;
  -webkit-appearance: none;
  width: 16px;
  height: 16px;
  margin: 0;
  border-radius: 5px;
  background: var(--ui-ap-bg);
  box-shadow: inset 0 0 0 1px var(--ui-ap-box);
  cursor: pointer;
  transition: background-color 160ms ease, box-shadow 160ms ease;
}
.ui-ap__box input:hover {
  box-shadow: inset 0 0 0 1px var(--ui-ap-box-hover);
}
.ui-ap__box input:checked {
  background: var(--ui-ap-primary);
  box-shadow: inset 0 0 0 1px var(--ui-ap-primary);
}
.ui-ap__box input:focus-visible {
  outline: 2px solid var(--ui-ap-focus);
  outline-offset: 2px;
}
.ui-ap__box svg {
  position: absolute;
  inset: 0;
  width: 16px;
  height: 16px;
  fill: none;
  stroke: var(--ui-ap-primary-ink);
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0;
  transform: scale(0.6);
  transition: opacity 160ms ease, transform 260ms var(--ui-ap-ease);
  pointer-events: none;
}
.ui-ap__box input:checked + svg {
  opacity: 1;
  transform: none;
}

/* Optional label on the gray tray above the card */
.ui-ap__label {
  overflow: hidden;
  padding: 6px 8px 4px;
  color: var(--ui-ap-muted);
  font-size: 12.5px;
  line-height: 16px;
  white-space: nowrap;
  text-overflow: ellipsis;
}
/* The leaving request is laid over the resolved row – below the label when there is one */
.ui-ap[data-label] .ui-ap__pending[data-leaving] { top: 30px; }

/* actions="card": the buttons close the white card instead of sitting on the tray */
.ui-ap__card > .ui-ap__foot { min-height: 0; margin-top: 14px; padding: 0; }

/* The tray below the card: countdown on the left, buttons on the right */
.ui-ap__foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  min-height: 44px;
  padding: 6px 2px 2px 10px;
}
.ui-ap__expires {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: var(--ui-ap-muted);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  transition: color 300ms ease;
}
.ui-ap__expires svg {
  width: 14px;
  height: 14px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.5;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.ui-ap__expires[data-low] {
  color: var(--ui-ap-timer-low);
}
.ui-ap__actions {
  display: flex;
  flex: 0 1 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
  min-width: 0;
  margin-left: auto;
}
.ui-ap__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 34px;
  padding: 0 12px;
  border: 0;
  border-radius: var(--aui-radius, 10px);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
  transition: background-color 160ms ease, box-shadow 160ms ease, transform 160ms var(--ui-ap-ease), opacity 160ms ease;
}
.ui-ap__btn:active,
.ui-ap__btn[data-pressed] {
  transform: scale(0.97);
}
.ui-ap__btn:focus-visible {
  outline: 2px solid var(--ui-ap-focus);
  outline-offset: 2px;
}
.ui-ap__btn--primary {
  padding-right: 8px;
  background: var(--ui-ap-primary);
  color: var(--ui-ap-primary-ink);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.12);
}
.ui-ap__btn--primary:hover,
.ui-ap__btn--primary[data-pressed] {
  background: var(--ui-ap-primary-hover);
}
/* Quiet: transparent on the tray, a soft fill on hover */
.ui-ap__btn--quiet {
  padding-right: 8px;
  background: transparent;
  color: var(--ui-ap-ink);
}
.ui-ap__btn--quiet:hover,
.ui-ap__btn--quiet[data-pressed] {
  background: var(--ui-ap-hover);
}
.ui-ap__btn--ghost {
  background: transparent;
  color: var(--ui-ap-text);
}
.ui-ap__btn--ghost:hover {
  background: var(--ui-ap-hover);
  color: var(--ui-ap-ink);
}
.ui-ap[data-busy] .ui-ap__btn:not(.ui-ap__approve),
.ui-ap[data-busy] .ui-ap__always {
  opacity: 0.5;
}
.ui-ap[data-busy] .ui-ap__approve {
  cursor: progress;
}

.ui-ap__kbd {
  display: inline-grid;
  place-items: center;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border-radius: calc(var(--aui-radius-sm, 7px) - 1px);
  background: var(--ui-ap-kbd);
  color: var(--ui-ap-muted);
  font: inherit;
  font-size: 11px;
  font-weight: 500;
  line-height: 1;
}
.ui-ap__btn--primary .ui-ap__kbd {
  background: var(--ui-ap-primary-kbd);
  color: var(--ui-ap-primary-kbd-ink);
}
.ui-ap__spinner {
  width: 20px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-dasharray: 26 38;
  transform-origin: 50% 50%;
  animation: ui-ap-spin 800ms linear infinite;
}

/* ---------- Resolved row ---------- */
.ui-ap__resolved {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  padding: 12px 14px;
  outline: none;
  animation: ui-ap-in 420ms var(--ui-ap-ease) 120ms both;
}
.ui-ap__resolved:focus-visible {
  outline: 2px solid var(--ui-ap-focus);
  outline-offset: -2px;
}
.ui-ap__mark {
  display: grid;
  flex: none;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--ui-ap-ok-bg);
  color: var(--ui-ap-ok-ink);
  animation: ui-ap-pop 460ms var(--ui-ap-ease) 140ms both;
}
.ui-ap__resolved[data-status="denied"] .ui-ap__mark {
  background: var(--ui-ap-no-bg);
  color: var(--ui-ap-no-ink);
}
.ui-ap__mark svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.ui-ap__mark path {
  stroke-dasharray: 1;
  stroke-dashoffset: 1;
  animation: ui-ap-draw 420ms var(--ui-ap-ease) 300ms forwards;
}
.ui-ap__row-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--ui-ap-ink);
  font-size: 13.5px;
  font-weight: 500;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ui-ap__row-status {
  flex: none;
  color: var(--ui-ap-muted);
  white-space: nowrap;
}

.ui-ap__sr {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}

/* Narrow cards: buttons share the full width, the hints go */
@container (max-width: 400px) {
  .ui-ap__actions {
    flex: 1 1 100%;
    margin-left: 0;
  }
  .ui-ap__foot {
    padding-left: 2px;
  }
  .ui-ap__expires {
    padding-left: 8px;
  }
  /* Equal widths – unless a long label needs more, then it takes a row of its own */
  .ui-ap__actions .ui-ap__btn {
    flex: 1 1 0;
    padding: 0 10px;
  }
  .ui-ap__kbd {
    display: none;
  }
}
@container (max-width: 340px) {
  .ui-ap__pending > .ui-ap__card { padding: 14px; }
  .ui-ap__head { gap: 10px; }
  .ui-ap__risk-word { display: none; }
  .ui-ap__row-time { display: none; }
  .ui-ap__details { column-gap: 12px; }
}
/* Touch screens have no shortcuts */
@media (hover: none) {
  .ui-ap__kbd { display: none; }
}

@keyframes ui-ap-out {
  to { opacity: 0; transform: translateY(-6px) scale(0.985); filter: blur(2px); }
}
@keyframes ui-ap-in {
  from { opacity: 0; transform: translateY(4px); filter: blur(2px); }
  to { opacity: 1; transform: none; filter: none; }
}
@keyframes ui-ap-pop {
  from { opacity: 0; transform: scale(0.5); }
  to { opacity: 1; transform: none; }
}
@keyframes ui-ap-draw {
  to { stroke-dashoffset: 0; }
}
@keyframes ui-ap-spin {
  to { transform: rotate(360deg); }
}

@media (prefers-reduced-motion: reduce) {
  .ui-ap,
  .ui-ap *,
  .ui-ap *::before,
  .ui-ap *::after {
    animation-duration: 1ms !important;
    animation-delay: 0ms !important;
    transition-duration: 1ms !important;
  }
  .ui-ap__spinner { animation: ui-ap-spin 1.6s linear infinite !important; }
  .ui-ap__mark path { stroke-dashoffset: 0; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-ap {
  --ui-ap-tray: var(--aui-subtle, #111113);
  --ui-ap-bg: var(--aui-surface, #19191b);
  --ui-ap-ink: var(--aui-ink, #ededed);
  --ui-ap-text: var(--aui-muted, #a1a1a1);
  --ui-ap-muted: var(--aui-muted, #8b8b92);
  --ui-ap-line: var(--aui-border, #2a2a2e);
  --ui-ap-soft: #1f1f22;
  --ui-ap-tile: #1f1f22;
  --ui-ap-hover: #222225;
  --ui-ap-primary: var(--aui-primary, #ededed);
  --ui-ap-primary-hover: #ffffff;
  --ui-ap-primary-ink: var(--aui-on-primary, #19191b);
  --ui-ap-primary-kbd: rgba(0, 0, 0, 0.08);
  --ui-ap-primary-kbd-ink: rgba(25, 25, 27, 0.6);
  --ui-ap-kbd: rgba(255, 255, 255, 0.07);
  --ui-ap-box: var(--aui-border-strong, rgba(255, 255, 255, 0.2));
  --ui-ap-box-hover: rgba(255, 255, 255, 0.32);
  --ui-ap-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-ap-timer-low: var(--aui-amber, #e6c24d);
  --ui-ap-low-bg: rgba(255, 255, 255, 0.07);
  --ui-ap-low-ink: #a1a1a1;
  --ui-ap-med-bg: color-mix(in srgb, var(--aui-amber, #e6c24d) 12%, transparent);
  --ui-ap-med-ink: var(--aui-amber, #e6c24d);
  --ui-ap-high-bg: color-mix(in srgb, var(--aui-red, #ff6b5f) 12%, transparent);
  --ui-ap-high-ink: var(--aui-danger, #ff8a7a);
  --ui-ap-ok-bg: color-mix(in srgb, var(--aui-green, #7dcf9f) 13%, transparent);
  --ui-ap-ok-ink: var(--aui-green, #5fc88a);
  --ui-ap-no-bg: rgba(255, 255, 255, 0.07);
  --ui-ap-no-ink: #a1a1a1;
}
`;
```

### Agent Trail
- Tier: Pro
- File path it installs to: components/ui/agent-trail.tsx
- npm dependencies it needs: none
- Other affectUI components or shared files it imports: none

```tsx
"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

/*
 * Agent Trail – the way an agent works through a task, in a single self-contained file.
 * A small header names the task and counts the steps ("3/5"). Under it one quiet trail: done steps get a tinted check
 * and how long they took, the one the agent is on spins and says what it does with a live timer, and the work inside
 * that step branches off to the side as small sub-steps with a detail each. A step that needs your approval before it
 * runs has a dashed ring and an "Approval" badge. While it works, a short fading light runs down the trail from the
 * step into the sub-step it is on.
 * Classic style: a gray tray with the task on it and the trail on a white card inside.
 * The styles are injected below, so no extra files are needed.
 */

export type TrailStepState = "done" | "running" | "pending" | "waiting" | "failed" | "declined";
export type TrailSubstepState = "done" | "running" | "pending";

export type TrailSubstep = {
  id?: string;
  title: string;
  /** done by default */
  state?: TrailSubstepState;
  /** A short fact on the right – a file, "+18 −3", "182/214" */
  detail?: string;
};

export type TrailStep = {
  id: string;
  title: string;
  state: TrailStepState;
  /** How long it took – ms as a number ("12s", "1m 4s"), or your own text */
  duration?: number | string;
  /** What it is doing right now, on the right of a running step – "Testing" */
  status?: string;
  /** When a running step started (ms, Date.now()) – shows a live timer next to its status */
  startedAt?: number;
  /** Needs a person's approval before it runs – a dashed ring and "Approval" while it waits its turn */
  gate?: boolean;
  /** What it does inside the step – branches off the trail under it */
  substeps?: TrailSubstep[];
  /** The tool or system the step works in – its logo sits before the title (GitHub, Linear, Notion …) */
  tool?: { logo: ReactNode; name: string };
  /** What a waiting step asks you to approve – shown when you open "Needs you" */
  ask?: string;
};

export type AgentTrailLabels = {
  title: string;
  running: string;
  approval: string;
  waiting: string;
  failed: string;
  /** A step you declined at "Needs you" */
  declined: string;
  done: string;
  pending: string;
  /** No steps at all */
  empty: string;
  /** A step or sub-step without a title */
  untitled: string;
  /** "+35 earlier" / "+3 more" over and under a long list of sub-steps */
  earlier: string;
  more: string;
  fewer: string;
  approve: string;
  decline: string;
};

export type AgentTrailProps = {
  steps: TrailStep[];
  /** The task, in the header – leave it out for no header */
  title?: string;
  /** Who works on it, on the right of the header – the agent or model's name and logo */
  agent?: { name: string; logo?: ReactNode };
  /** Which steps show their sub-steps – by default only the running one */
  expanded?: string[];
  onExpandedChange?: (ids: string[]) => void;
  /** A waiting step was approved – "Needs you" opens with Approve and Decline when either is set */
  onApprove?: (step: TrailStep) => void;
  onDecline?: (step: TrailStep) => void;
  labels?: Partial<AgentTrailLabels>;
  className?: string;
};

const defaults: AgentTrailLabels = {
  title: "Progress",
  running: "Working",
  approval: "Approval",
  waiting: "Needs you",
  failed: "Failed",
  declined: "Declined",
  done: "Done",
  pending: "Up next",
  empty: "No steps yet",
  untitled: "Untitled step",
  earlier: "earlier",
  more: "more",
  fewer: "Show fewer",
  approve: "Approve",
  decline: "Decline",
};

/* ---------- Helpers ---------- */

/** 12s, 1m 4s, 1h 2m – a string is shown as it is, anything broken as nothing */
export function formatDuration(d: number | string | undefined) {
  if (typeof d === "string") return d;
  if (typeof d !== "number" || !Number.isFinite(d) || d < 0) return "";
  const s = Math.round(d / 1000);
  if (s < 1) return "<1s";
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return s % 60 ? `${m}m ${s % 60}s` : `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
  const days = Math.floor(h / 24);
  return h % 24 ? `${days}d ${h % 24}h` : `${days}d`;
}

/** Long details keep their end – a path's file and line, a hash's tail: "src/…/PaymentElementWrapper.tsx:1284" */
function shorten(text: string, max = 22) {
  const chars = [...text];
  if (chars.length <= max) return text;
  const tail = Math.ceil(max * 0.62);
  return `${chars.slice(0, max - tail - 1).join("")}…${chars.slice(-tail).join("")}`;
}

const STATES: TrailStepState[] = ["done", "running", "pending", "waiting", "failed", "declined"];
const cleanSteps = (steps: unknown) =>
  (Array.isArray(steps) ? steps : [])
    .filter((s): s is TrailStep => !!s && typeof s === "object" && !!(s as TrailStep).id)
    .map((s) => ({ ...s, title: String(s.title ?? ""), state: STATES.includes(s.state) ? s.state : "pending" }) as TrailStep);
const subsOf = (s: TrailStep) => (Array.isArray(s.substeps) ? s.substeps.filter((x) => !!x && typeof x === "object") : []);

/** The time now, once a second – only while something needs it */
function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [active]);
  return now;
}

/** Touch screens get taller rows – the same media query the styles use */
const TOUCH = "(hover: none) and (pointer: coarse)";
function useTouch() {
  const [touch, setTouch] = useState(false);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia(TOUCH);
    const on = () => setTouch(mq.matches);
    on();
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return touch;
}

/* Geometry – every row has a fixed height, so the trail can be drawn from counts alone (taller on touch screens) */
const ROW = 32;
const SUB = 24;
const ROW_TOUCH = 40;
const SUB_TOUCH = 28;
const PAD = 2;
/** Sub-steps shown before the rest folds into "+N earlier" */
const VISIBLE = 5;
/** The marker's center, and where the sub-steps' line runs */
const X = 9;
const XS = 21;
/** The light: this many slices of this length, from 0 at the back to full at the front */
const SLICES = 14;
const SLICE = 2;

/* ---------- Component ---------- */

export function AgentTrail({ steps, title, agent, expanded: expandedProp, onExpandedChange, onApprove, onDecline, labels: labelsProp, className }: AgentTrailProps) {
  const labels: AgentTrailLabels = { ...defaults, ...labelsProp };
  const list = cleanSteps(steps);
  const uid = useId();
  const now = useNow(list.some((s) => s.state === "running" && typeof s.startedAt === "number"));
  const touch = useTouch();
  const geo = { row: touch ? ROW_TOUCH : ROW, sub: touch ? SUB_TOUCH : SUB };

  // Which steps are open: the running one by default, until someone opens or closes one by hand
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const isOpen = (s: TrailStep) => {
    if (!subsOf(s).length) return false;
    if (expandedProp) return expandedProp.includes(s.id);
    return toggled[s.id] ?? s.state === "running";
  };
  const toggle = (s: TrailStep) => {
    const next = !isOpen(s);
    if (!expandedProp) setToggled((t) => ({ ...t, [s.id]: next }));
    onExpandedChange?.(list.filter((x) => (x.id === s.id ? next : isOpen(x))).map((x) => x.id));
  };

  const seen = useRef<Map<string, TrailStepState> | null>(null);
  const [announce, setAnnounce] = useState("");
  useEffect(() => {
    const before = seen.current;
    seen.current = new Map(list.map((s) => [s.id, s.state]));
    if (!before) return;
    const said: string[] = [];
    // Steps that start or stop running go back to their default: open while running, closed after
    const reset: string[] = [];
    for (const s of list) {
      const was = before.get(s.id);
      if (was === undefined || was === s.state) continue;
      if (s.state === "running" || was === "running") reset.push(s.id);
      if (s.state === "done") said.push(`${s.title}: ${labels.done.toLowerCase()}`);
      if (s.state === "waiting") said.push(`${s.title}: ${labels.waiting.toLowerCase()}`);
      if (s.state === "failed") said.push(`${s.title}: ${labels.failed.toLowerCase()}`);
      if (s.state === "declined") said.push(`${s.title}: ${labels.declined.toLowerCase()}`);
    }
    if (reset.some((id) => toggled[id] !== undefined)) setToggled((t) => Object.fromEntries(Object.entries(t).filter(([k]) => !reset.includes(k))));
    if (said.length) setAnnounce(said.join(". "));
  });

  const reached = (s?: TrailStep) => !!s && s.state !== "pending";
  const doneCount = list.filter((s) => s.state === "done").length;

  return (
    <>
      <style href="ui-agent-trail" precedence="default">
        {css}
      </style>
      <div className={["ui-atr", className].filter(Boolean).join(" ")}>
        {title ? (
          <div className="ui-atr__head">
            <span className="ui-atr__task" dir="auto" title={title}>
              {title}
            </span>
            {agent ? (
              <span className="ui-atr__agent" title={agent.name}>
                {agent.logo ? <span className="ui-atr__logo" aria-hidden="true">{agent.logo}</span> : null}
                <span className="ui-atr__agent-name" dir="auto">
                  {agent.name}
                </span>
              </span>
            ) : null}
            <span className="ui-atr__count" aria-label={`${doneCount} of ${list.length} steps done`}>
              {doneCount}/{list.length}
            </span>
          </div>
        ) : null}
        <div className="ui-atr__card">
        {list.length ? null : <p className="ui-atr__empty">{labels.empty}</p>}
        <ol className="ui-atr__list" aria-label={title || labels.title} hidden={!list.length}>
          {list.map((s, i) => {
            const prev = list[i - 1];
            const next = list[i + 1];
            // The line between two steps fills once the agent has walked it
            const linkIn = !prev ? undefined : prev.state === "done" && reached(s) ? "on" : "off";
            const linkOut = !next ? undefined : s.state === "done" && reached(next) ? "on" : "off";
            return (
              <Step
                key={s.id}
                step={s}
                subs={subsOf(s)}
                open={isOpen(s)}
                linkIn={linkIn}
                linkOut={linkOut}
                afterBranch={!!prev && isOpen(prev)}
                labels={labels}
                now={now}
                geo={geo}
                panelId={`${uid}-${i}`}
                onToggle={() => toggle(s)}
                onApprove={onApprove ? () => onApprove(s) : undefined}
                onDecline={onDecline ? () => onDecline(s) : undefined}
              />
            );
          })}
        </ol>
        </div>
        <span className="ui-atr__sr" role="status" aria-live="polite">
          {announce}
        </span>
      </div>
    </>
  );
}

function Step({
  step: s,
  subs,
  open,
  linkIn,
  linkOut,
  afterBranch,
  labels,
  now,
  geo,
  panelId,
  onToggle,
  onApprove,
  onDecline,
}: {
  step: TrailStep;
  subs: TrailSubstep[];
  open: boolean;
  linkIn?: "on" | "off";
  linkOut?: "on" | "off";
  afterBranch: boolean;
  labels: AgentTrailLabels;
  now: number;
  geo: { row: number; sub: number };
  panelId: string;
  onToggle: () => void;
  onApprove?: () => void;
  onDecline?: () => void;
}) {
  const time = formatDuration(s.duration);
  const gated = !!s.gate && (s.state === "pending" || s.state === "waiting");
  const status = s.status || labels.running;
  const elapsed = s.state === "running" && typeof s.startedAt === "number" && Number.isFinite(s.startedAt) ? formatDuration(Math.max(0, now - s.startedAt)) : "";
  const stateWord =
    s.state === "running" ? status : s.state === "waiting" ? labels.waiting : s.state === "failed" ? labels.failed : s.state === "declined" ? labels.declined : s.state === "done" ? labels.done : gated ? labels.approval : labels.pending;

  // The sub-step the agent is on – the light runs down to it
  const current = s.state === "running" ? subs.findIndex((x) => x.state === "running") : -1;
  // A long list shows five around where the agent is; the rest folds into "+N earlier" / "+N more"
  const [all, setAll] = useState(false);
  const long = subs.length > VISIBLE + 1;
  const anchor = current >= 0 ? current : subs.length - 1;
  const end = long && !all ? Math.max(Math.min(subs.length, anchor + 2), VISIBLE) : subs.length;
  const start = long && !all ? end - VISIBLE : 0;
  const shown = subs.slice(start, end);
  const later = subs.length - end;
  // The light counts the fold row on top as one row
  const target = current >= start && current < end ? current - start + (long ? 1 : 0) : -1;
  const name = s.title.trim() || labels.untitled;

  // A step that loses its sub-steps while focused turns from a button into a plain row – focus stays on it
  const rowRef = useRef<HTMLElement | null>(null);
  const focused = useRef(false);
  const expandable = subs.length > 0;
  useLayoutEffect(() => {
    if (focused.current && (document.activeElement === document.body || !document.activeElement)) rowRef.current?.focus();
  }, [expandable]);
  const focusProps = {
    onFocus: () => (focused.current = true),
    onBlur: () => (focused.current = false),
  };

  // "Needs you" with a decision: a small panel under the row asks, Approve or Decline answers
  const decides = s.state === "waiting" && !!(onApprove || onDecline) && !subs.length;
  const [asking, setAsking] = useState(false);
  const askRef = useRef<HTMLDivElement>(null);
  const needsRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!decides) setAsking(false);
  }, [decides]);
  useEffect(() => {
    if (asking) askRef.current?.querySelector<HTMLButtonElement>("[data-approve]")?.focus({ preventScroll: true });
  }, [asking]);
  const answer = (fn?: () => void) => {
    setAsking(false);
    fn?.();
  };

  const meta =
    s.state === "running" ? (
      <span className="ui-atr__live">
        <span className="ui-atr__status" dir="auto" title={status}>
          {status}
        </span>
        {elapsed ? (
          <span className="ui-atr__clock" dir="auto">
            {elapsed}
          </span>
        ) : null}
      </span>
    ) : s.state === "waiting" && decides ? (
      <button
        ref={needsRef}
        type="button"
        className="ui-atr__badge ui-atr__needs"
        aria-expanded={asking}
        aria-controls={`${panelId}-ask`}
        onClick={() => setAsking((v) => !v)}
      >
        {labels.waiting}
        <svg viewBox="0 0 24 24" width="10" height="10" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>
    ) : s.state === "waiting" ? (
      <span className="ui-atr__badge" dir="auto" title={labels.waiting}>
        {labels.waiting}
      </span>
    ) : gated ? (
      <span className="ui-atr__badge" dir="auto" title={labels.approval}>
        {labels.approval}
      </span>
    ) : s.state === "failed" ? (
      <span className="ui-atr__fail" dir="auto">
        {labels.failed}
      </span>
    ) : s.state === "declined" ? (
      <span className="ui-atr__declined" dir="auto">
        {labels.declined}
      </span>
    ) : s.state === "done" && time ? (
      <span className="ui-atr__time" dir="auto">
        {time}
      </span>
    ) : null;

  const inner = (
    <>
      <Marker state={s.state} gated={gated} />
      {s.tool ? (
        <span className="ui-atr__tool ui-atr__logo" title={s.tool.name} aria-hidden="true">
          {s.tool.logo}
        </span>
      ) : null}
      <span className="ui-atr__title" dir="auto" title={name} data-untitled={s.title.trim() ? undefined : ""}>
        {name}
      </span>
      {subs.length ? <Chevron /> : null}
      <span className="ui-atr__meta" key={`${s.state}-${gated}`}>
        {meta}
      </span>
    </>
  );
  const sr = `${name}${s.tool ? ` (${s.tool.name})` : ""} – ${stateWord}${s.state === "done" && time ? `, ${time}` : ""}`;

  return (
    <li
      className="ui-atr__step"
      data-state={s.state}
      data-gate={gated || undefined}
      data-open={open || undefined}
      data-in={linkIn}
      data-out={linkOut}
      data-after-branch={afterBranch || undefined}
      aria-current={s.state === "running" ? "step" : undefined}
    >
      {subs.length ? (
        <button ref={(el) => void (rowRef.current = el)} type="button" className="ui-atr__row" aria-expanded={open} aria-controls={panelId} aria-label={sr} onClick={onToggle} {...focusProps}>
          {inner}
        </button>
      ) : (
        <div ref={(el) => void (rowRef.current = el)} className="ui-atr__row" role="group" aria-label={sr} tabIndex={-1} {...focusProps}>
          {inner}
        </div>
      )}
      {decides ? (
        <div
          ref={askRef}
          id={`${panelId}-ask`}
          className="ui-atr__ask"
          data-open={asking || undefined}
          inert={!asking || undefined}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              setAsking(false);
              needsRef.current?.focus();
            }
          }}
        >
          <div className="ui-atr__ask-in">
            {s.ask ? (
              <p className="ui-atr__ask-text" dir="auto">
                {s.ask}
              </p>
            ) : null}
            <div className="ui-atr__ask-actions">
              {onDecline ? (
                <button type="button" className="ui-atr__ask-btn" onClick={() => answer(onDecline)}>
                  {labels.decline}
                </button>
              ) : null}
              {onApprove ? (
                <button type="button" className="ui-atr__ask-btn" data-approve="" onClick={() => answer(onApprove)}>
                  {labels.approve}
                </button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
      {subs.length ? (
        <>
          {/* The branch: off the marker, down past the sub-steps and back onto the trail */}
          <span className="ui-atr__wire" aria-hidden="true">
            <svg className="ui-atr__bend" viewBox="0 0 28 14" width="28" height="14">
              <path d={`M${X} 0 C${X} 8 ${XS} 6 ${XS} 14`} />
            </svg>
            <span className="ui-atr__spine" />
            <svg className="ui-atr__bend ui-atr__bend--out" viewBox="0 0 28 14" width="28" height="14">
              <path d={`M${XS} 0 C${XS} 8 ${X} 6 ${X} 14`} />
            </svg>
          </span>
          {open && target >= 0 ? <Spark index={target} geo={geo} /> : null}
          <div className="ui-atr__subs" id={panelId} data-open={open || undefined} inert={!open || undefined}>
            <ul className="ui-atr__sublist">
              {long ? (
                <li className="ui-atr__sub ui-atr__sub--fold">
                  <button type="button" className="ui-atr__fold" aria-expanded={all} onClick={() => setAll((v) => !v)}>
                    <span className="ui-atr__dot" aria-hidden="true" />
                    {all ? labels.fewer : `+${start} ${labels.earlier}`}
                  </button>
                </li>
              ) : null}
              {shown.map((x, i) => {
                const k = start + i;
                const st = x.state ?? "done";
                const subName = String(x.title ?? "").replace(/\s+/g, " ").trim();
                return (
                  <li key={x.id ?? `${k}-${x.title}`} className="ui-atr__sub" data-state={st} aria-current={st === "running" ? "step" : undefined}>
                    <span className="ui-atr__dot" aria-hidden="true" />
                    <span className="ui-atr__subtitle" dir="auto" title={subName || labels.untitled} data-untitled={subName ? undefined : ""}>
                      {subName || labels.untitled}
                    </span>
                    {x.detail ? (
                      <span className="ui-atr__detail" dir="auto" title={x.detail}>
                        {shorten(String(x.detail))}
                      </span>
                    ) : null}
                  </li>
                );
              })}
              {long && later > 0 && !all ? (
                <li className="ui-atr__sub ui-atr__sub--fold">
                  <button type="button" className="ui-atr__fold" aria-expanded={false} onClick={() => setAll(true)}>
                    <span className="ui-atr__dot" aria-hidden="true" />
                    {`+${later} ${labels.more}`}
                  </button>
                </li>
              ) : null}
            </ul>
          </div>
        </>
      ) : null}
    </li>
  );
}

/**
 * The light that runs from the step's marker down the branch into the sub-step it is on.
 * One line that fades from full at the front to nothing at the back: thin slices along the same path, each a little
 * fainter than the one ahead, all moving together. Past the path's end they are simply not drawn, so the light drains
 * into the dot.
 */
function Spark({ index, geo }: { index: number; geo: { row: number; sub: number } }) {
  // From the marker's bottom edge (marker 16, centered in the row): the bend ends 14 lower, then straight down to the dot
  const end = geo.row / 2 - 8 + PAD + geo.sub / 2 + geo.sub * index;
  const d = `M${X} 0 C${X} 8 ${XS} 6 ${XS} 14 L${XS} ${end}`;
  const ref = useRef<SVGPathElement>(null);
  // The path's real length, so the whole light leaves it before the loop starts over
  const [len, setLen] = useState(() => Math.round(19 + (end - 14)));
  useLayoutEffect(() => {
    const l = ref.current?.getTotalLength?.();
    if (l && Number.isFinite(l)) setLen(Math.ceil(l));
  }, [d]);
  return (
    <svg
      className="ui-atr__spark"
      viewBox={`0 0 28 ${end + 2}`}
      width="28"
      height={end + 2}
      aria-hidden="true"
      style={{ "--len": len, "--tail": SLICES * SLICE } as CSSProperties}
    >
      <path ref={ref} d={d} className="ui-atr__probe" />
      {Array.from({ length: SLICES }, (_, i) => (
        <path
          key={i}
          d={d}
          className="ui-atr__slice"
          style={{ "--k": (SLICES - i) * SLICE, opacity: (i + 1) / SLICES, strokeDasharray: `${SLICE} 9999` } as CSSProperties}
        />
      ))}
    </svg>
  );
}

function Marker({ state, gated }: { state: TrailStepState; gated: boolean }) {
  if (state === "done")
    return (
      <span className="ui-atr__mark" data-kind="done" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <path d="M5 8.3L7 10.2L11 6" pathLength={1} />
        </svg>
      </span>
    );
  if (state === "declined")
    return (
      <span className="ui-atr__mark" data-kind="declined" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <path d="M5.5 8h5" />
        </svg>
      </span>
    );
  if (state === "failed")
    return (
      <span className="ui-atr__mark" data-kind="failed" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <path d="M6 6L10 10M10 6L6 10" />
        </svg>
      </span>
    );
  if (state === "running")
    return (
      <span className="ui-atr__mark" data-kind="running" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <circle className="ui-atr__track" cx="8" cy="8" r="6.25" />
          <circle className="ui-atr__arc" cx="8" cy="8" r="6.25" pathLength={40} />
        </svg>
      </span>
    );
  if (gated && state === "waiting")
    return (
      <span className="ui-atr__mark" data-kind="waiting" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <path d="M6.4 5.6v4.8M9.6 5.6v4.8" />
        </svg>
      </span>
    );
  if (gated)
    return (
      <span className="ui-atr__mark" data-kind="gate" aria-hidden="true">
        <svg viewBox="0 0 16 16" width="16" height="16">
          <circle cx="8" cy="8" r="6.25" />
        </svg>
      </span>
    );
  return <span className="ui-atr__mark" data-kind={state} aria-hidden="true" />;
}

const Chevron = () => (
  <svg className="ui-atr__chev" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M18 9C18 9 13.58 15 12 15C10.42 15 6 9 6 9" />
  </svg>
);

/* ---------- Styles ---------- */

const css = /* css */ `
/* Colors and motion as variables – override them on .ui-atr (e.g. --ui-atr-accent: #ee3e9e for pink) */
.ui-atr {
  --ui-atr-tray: var(--aui-subtle, #f0f0f0);
  --ui-atr-card: var(--aui-surface, #ffffff);
  --ui-atr-strong: var(--aui-ink, #171717);
  --ui-atr-ink: var(--aui-ink, #171717);
  --ui-atr-text: var(--aui-muted, #6b6b6b);
  --ui-atr-muted: var(--aui-muted, #8a8a8a);
  --ui-atr-faint: var(--aui-placeholder, #b8b8b8);
  --ui-atr-line: var(--aui-border-strong, #e4e4e4);
  --ui-atr-divider: var(--aui-border, #ececec);
  --ui-atr-hover: var(--aui-subtle, rgba(0, 0, 0, 0.03));
  --ui-atr-focus: var(--aui-focus, rgba(0, 96, 226, 0.7));
  --ui-atr-logo-edge: var(--aui-border, rgba(0, 0, 0, 0.08));
  --ui-atr-logo-shadow: rgba(0, 0, 0, 0.08);
  --ui-atr-accent: var(--aui-blue, #0190fe);
  --ui-atr-wash: #e3f3ff;
  --ui-atr-orange: var(--aui-orange, #f28a2e);
  --ui-atr-badge: var(--aui-warning, #b25e00);
  --ui-atr-badge-wash: var(--aui-warning-soft, rgba(242, 138, 46, 0.12));
  --ui-atr-red: var(--aui-red, #f04438);
  --ui-atr-red-wash: #fdecea;
  /* A 1px edge and a soft lift for the white card on the tray */
  --ui-atr-edge: 0 0 0 1px var(--ui-atr-divider), 0 1px 2px rgba(0, 0, 0, 0.04);
  --ui-atr-ease: cubic-bezier(0.32, 0.72, 0.24, 1);
  /* One loop of the light down the trail */
  --ui-atr-loop: 2400ms;
  /* Row heights – the trail is drawn from them, so change them only together with ROW / SUB in the code */
  --ui-atr-row: ${ROW}px;
  --ui-atr-sub: ${SUB}px;
  display: block;
  box-sizing: border-box;
  width: 100%;
  max-width: 392px;
  padding: 4px;
  border-radius: var(--aui-radius-lg, 16px);
  background: var(--ui-atr-tray);
  font-family: var(--aui-font, "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif);
  font-size: 14px;
  line-height: 20px;
  letter-spacing: -0.006em;
  font-weight: 400;
  color: var(--ui-atr-ink);
  text-align: start;
  -webkit-font-smoothing: antialiased;
}
.ui-atr *, .ui-atr *::before, .ui-atr *::after { box-sizing: border-box; }
.ui-atr :is(ol, ul) { margin: 0; padding: 0; list-style: none; }
.ui-atr svg { display: block; flex: none; }
.ui-atr__sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
/* The trail sits on a white card inside the tray */
.ui-atr__card { padding: 6px 4px; border-radius: calc(var(--aui-radius-lg, 16px) - 4px); background: var(--ui-atr-card); box-shadow: var(--aui-shadow-card, var(--ui-atr-edge)); }

/* ----- Header: the task and how many steps are done ----- */
.ui-atr__head { display: flex; align-items: center; gap: 12px; height: 36px; padding: 0 12px 2px; }
.ui-atr__task { flex: 1; min-width: 0; overflow: hidden; font-weight: 500; color: var(--ui-atr-strong); white-space: nowrap; text-overflow: ellipsis; }
/* Who works on it: the agent's logo and name, quiet, before the count */
.ui-atr__agent { display: inline-flex; flex: 0 1 auto; align-items: center; gap: 6px; min-width: 0; height: 22px; padding: 0 8px 0 7px; border-radius: var(--aui-radius-sm, 5px); background: var(--ui-atr-hover); font-size: 12px; line-height: 16px; color: var(--ui-atr-text); }
.ui-atr__agent-name { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
/* A logo: small, in its own colors, on a white disc with a fine edge and a soft shadow – single-color marks take the ink */
.ui-atr__logo { display: grid; flex: none; place-items: center; width: 20px; height: 20px; border-radius: 50%; background: var(--ui-atr-card); box-shadow: 0 0 0 0.5px var(--ui-atr-logo-edge), 0 1px 2px var(--ui-atr-logo-shadow); color: var(--ui-atr-strong); }
.ui-atr__logo > svg, .ui-atr__logo > img { display: block; width: 11px; height: 11px; }
/* In the header chip the logo stands on its own – no disc, no edge, no shadow */
.ui-atr__agent .ui-atr__logo { width: 12px; height: 12px; border-radius: 0; background: none; box-shadow: none; }
.ui-atr__agent .ui-atr__logo > :is(svg, img) { width: 12px; height: 12px; }
/* The step's tool, between the marker and the title */
.ui-atr__tool { margin-inline-end: 6px; transition: opacity 300ms ease; }
.ui-atr__step[data-state="pending"] .ui-atr__tool { opacity: 0.55; }
.ui-atr__count { flex: none; font-size: 13px; line-height: 16px; color: var(--ui-atr-muted); font-variant-numeric: tabular-nums; }

/* ----- One step: a 32px row, the sub-steps under it ----- */
.ui-atr__step { position: relative; }
.ui-atr__row {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  height: var(--ui-atr-row);
  margin: 0;
  padding: 0 8px;
  border: 0;
  border-radius: calc(var(--aui-radius-sm, 7px) - 1px);
  background: none;
  font: inherit;
  color: inherit;
  text-align: inherit;
}
button.ui-atr__row { cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 140ms ease; }
button.ui-atr__row:hover { background: var(--ui-atr-hover); }
.ui-atr__row:focus-visible { outline: 2px solid var(--ui-atr-focus); outline-offset: -2px; }
div.ui-atr__row:focus:not(:focus-visible) { outline: none; }

/* The trail between markers: half a line above the marker, half below – they meet between two rows */
.ui-atr__row::before, .ui-atr__row::after {
  content: "";
  position: absolute;
  inset-inline-start: calc(8px + ${X}px - 0.75px);
  width: 1.5px;
  height: calc((var(--ui-atr-row) - 16px) / 2);
  background: var(--ui-atr-line);
  transition: background-color 400ms ease, opacity 420ms var(--ui-atr-ease);
}
.ui-atr__row::before { top: 0; }
.ui-atr__row::after { bottom: 0; }
.ui-atr__step:not([data-in]) > .ui-atr__row::before,
.ui-atr__step:not([data-out]) > .ui-atr__row::after { visibility: hidden; }
/* Opening a step: the straight line fades out while the branch fades in and grows with the sub-steps – in step, so the
   trail never breaks or jumps; closing runs the same way back */
.ui-atr__step[data-open] > .ui-atr__row::after,
.ui-atr__step[data-after-branch] > .ui-atr__row::before { opacity: 0; }
.ui-atr__step[data-in="on"] > .ui-atr__row::before,
.ui-atr__step[data-out="on"] > .ui-atr__row::after { background: var(--ui-atr-accent); }

/* ----- Markers, 16px ----- */
.ui-atr__mark { position: relative; display: grid; flex: none; place-items: center; width: 18px; height: 16px; margin-inline-end: 14px; }
.ui-atr__mark::before { content: ""; position: absolute; inset-inline-start: ${X - 8}px; width: 16px; height: 16px; border-radius: 50%; transition: background-color 300ms ease, box-shadow 300ms ease; }
.ui-atr__mark > svg { position: relative; }
.ui-atr__mark :is(path, circle) { fill: none; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
/* Up next: an empty ring */
.ui-atr__mark[data-kind="pending"]::before { background: var(--ui-atr-card); box-shadow: inset 0 0 0 1.5px var(--ui-atr-line); }
/* Done: a tinted disc, the check draws itself */
.ui-atr__mark[data-kind="done"]::before { background: var(--ui-atr-wash); animation: ui-atr-pop 380ms var(--ui-atr-ease) both; }
.ui-atr__mark[data-kind="done"] path { stroke: var(--ui-atr-accent); stroke-width: 1.7; stroke-dasharray: 1; animation: ui-atr-draw 360ms 120ms var(--ui-atr-ease) both; }
/* Running: a faint ring with an arc going round */
.ui-atr__mark[data-kind="running"]::before { background: var(--ui-atr-card); }
.ui-atr__track { stroke: var(--ui-atr-wash); }
.ui-atr__arc { stroke: var(--ui-atr-accent); stroke-dasharray: 12 28; transform-origin: 8px 8px; animation: ui-atr-spin 900ms linear infinite; }
/* Needs approval before it runs: a dashed ring – a stop ahead */
.ui-atr__mark[data-kind="gate"]::before { background: var(--ui-atr-card); }
.ui-atr__mark[data-kind="gate"] circle { stroke: var(--ui-atr-orange); stroke-dasharray: 2.4 2.5; }
/* Waiting for you: a tinted orange disc with a pause – like done and failed, a disc with its sign */
.ui-atr__mark[data-kind="waiting"]::before { background: var(--ui-atr-badge-wash); animation: ui-atr-pop 380ms var(--ui-atr-ease) both; }
.ui-atr__mark[data-kind="waiting"] path { stroke: var(--ui-atr-badge); stroke-width: 1.7; }
/* Failed */
.ui-atr__mark[data-kind="failed"]::before { background: var(--ui-atr-red-wash); animation: ui-atr-pop 380ms var(--ui-atr-ease) both; }
.ui-atr__mark[data-kind="failed"] path { stroke: var(--ui-atr-red); stroke-width: 1.7; }
/* Declined by you: a quiet gray disc with a dash – a choice, not an error */
.ui-atr__mark[data-kind="declined"]::before { background: var(--ui-atr-hover); box-shadow: inset 0 0 0 1px var(--ui-atr-divider); animation: ui-atr-pop 380ms var(--ui-atr-ease) both; }
.ui-atr__mark[data-kind="declined"] path { stroke: var(--ui-atr-muted); stroke-width: 1.7; }

/* ----- Title and what's on the right ----- */
.ui-atr__title { flex: 0 1 auto; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--ui-atr-text); transition: color 300ms ease; }
.ui-atr__step:is([data-state="running"], [data-state="failed"], [data-state="waiting"]) .ui-atr__title { color: var(--ui-atr-ink); }
.ui-atr__step[data-state="pending"] .ui-atr__title { color: var(--ui-atr-muted); }
.ui-atr__title[data-untitled], .ui-atr__subtitle[data-untitled] { color: var(--ui-atr-faint) !important; font-weight: 400 !important; }
.ui-atr__empty { margin: 0; padding: 8px 10px; font-size: 13px; line-height: 16px; color: var(--ui-atr-muted); }
.ui-atr__list[hidden] { display: none; }
.ui-atr__chev { flex: none; margin-inline-start: 4px; color: var(--ui-atr-faint); opacity: 0; rotate: -90deg; transition: rotate 200ms var(--ui-atr-ease), opacity 140ms ease; }
.ui-atr:dir(rtl) .ui-atr__chev { rotate: 90deg; }
.ui-atr__step[data-open] .ui-atr__chev { rotate: 0deg; }
.ui-atr__row:is(:hover, :focus-visible) .ui-atr__chev { opacity: 1; }
.ui-atr__meta { display: flex; flex: none; justify-content: flex-end; max-width: 40%; min-width: 0; margin-inline-start: auto; padding-inline-start: 12px; animation: ui-atr-in 260ms var(--ui-atr-ease) both; }
.ui-atr__time { font-size: 12px; line-height: 16px; color: var(--ui-atr-faint); font-variant-numeric: tabular-nums; white-space: nowrap; }
.ui-atr__declined { font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-atr-muted); white-space: nowrap; }
.ui-atr__step[data-state="declined"] .ui-atr__title { color: var(--ui-atr-muted); text-decoration: line-through; text-decoration-color: var(--ui-atr-faint); }
.ui-atr__fail { font-size: 12px; font-weight: 500; line-height: 16px; color: var(--ui-atr-red); white-space: nowrap; }
/* Running: what it does, shimmering, and how long it has been at it */
.ui-atr__live { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ui-atr__status {
  min-width: 0;
  overflow: hidden;
  font-size: 12px;
  font-weight: 500;
  line-height: 16px;
  white-space: nowrap;
  text-overflow: ellipsis;
  background: linear-gradient(90deg, var(--ui-atr-accent) 0 40%, color-mix(in srgb, var(--ui-atr-accent) 35%, var(--ui-atr-card)) 50%, var(--ui-atr-accent) 60% 100%) 0 0 / 250% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: ui-atr-shine 1300ms linear infinite;
}
.ui-atr__clock { flex: none; min-width: 3ch; font-size: 12px; line-height: 16px; color: var(--ui-atr-faint); font-variant-numeric: tabular-nums; text-align: end; }
/* "Needs you" you can answer: the badge opens a small panel under the row */
.ui-atr__needs { display: inline-flex; align-items: center; gap: 4px; margin: 0; border: 0; font-family: inherit; cursor: pointer; transition: background-color 140ms ease, box-shadow 140ms ease; }
.ui-atr__needs:hover, .ui-atr__needs[aria-expanded="true"] { box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--ui-atr-badge) 30%, transparent); }
.ui-atr__needs > svg { flex: none; transition: rotate 200ms var(--ui-atr-ease); }
.ui-atr__needs[aria-expanded="true"] > svg { rotate: 180deg; }
.ui-atr__needs:focus-visible { outline: 2px solid var(--ui-atr-focus); outline-offset: 2px; }
.ui-atr__ask { position: relative; display: grid; grid-template-rows: 0fr; transition: grid-template-rows 360ms var(--ui-atr-ease); }
.ui-atr__ask[data-open] { grid-template-rows: 1fr; }
/* The trail runs on through the panel when a step follows */
.ui-atr__step[data-out] > .ui-atr__ask::before { content: ""; position: absolute; top: 0; bottom: 0; inset-inline-start: calc(8px + ${X}px - 0.75px); width: 1.5px; background: var(--ui-atr-line); }
.ui-atr__ask-in { min-height: 0; overflow: hidden; padding-inline: 40px 8px; opacity: 0; translate: 0 -4px; transition: opacity 220ms ease, translate 320ms var(--ui-atr-ease); }
.ui-atr__ask[data-open] .ui-atr__ask-in { opacity: 1; translate: 0 0; }
.ui-atr__ask-text { margin: 2px 0 0; font-size: 12px; line-height: 17px; color: var(--ui-atr-text); overflow-wrap: anywhere; }
.ui-atr__ask-actions { display: flex; justify-content: flex-end; gap: 6px; padding: 8px 0 8px; }
.ui-atr__ask-btn { height: 26px; margin: 0; padding: 0 10px; border: 0; border-radius: var(--aui-radius, 7px); background: var(--ui-atr-card); box-shadow: 0 0 0 0.5px var(--ui-atr-divider), 0 1px 2px rgba(0, 0, 0, 0.06); font: inherit; font-size: 12px; font-weight: 500; color: var(--ui-atr-ink); cursor: pointer; transition: box-shadow 140ms ease, opacity 140ms ease; }
.ui-atr__ask-btn:hover { box-shadow: 0 0 0 0.5px var(--ui-atr-line), 0 1px 3px rgba(0, 0, 0, 0.1); }
.ui-atr__ask-btn[data-approve] { background: var(--aui-primary, var(--ui-atr-ink)); box-shadow: none; color: var(--aui-on-primary, var(--ui-atr-card)); }
.ui-atr__ask-btn[data-approve]:hover { opacity: 0.86; }
.ui-atr__ask-btn:focus-visible { outline: 2px solid var(--ui-atr-focus); outline-offset: 2px; }
.ui-atr__badge { overflow: hidden; height: 20px; padding: 0 7px; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); background: var(--ui-atr-badge-wash); font-size: 12px; font-weight: 500; line-height: 20px; color: var(--ui-atr-badge); white-space: nowrap; text-overflow: ellipsis; }

/* ----- The branch: sub-steps under a step, on their own line a little to the side ----- */
.ui-atr__subs { display: grid; grid-template-rows: 0fr; transition: grid-template-rows 420ms var(--ui-atr-ease); }
.ui-atr__subs[data-open] { grid-template-rows: 1fr; }
.ui-atr__sublist { min-height: 0; overflow: hidden; }
.ui-atr__sublist::before, .ui-atr__sublist::after { content: ""; display: block; height: ${PAD}px; }
.ui-atr__sub { display: flex; align-items: center; gap: 12px; height: var(--ui-atr-sub); padding-inline: calc(8px + ${XS}px - 2.5px) 8px; opacity: 0; translate: 0 -4px; transition: opacity 260ms ease, translate 360ms var(--ui-atr-ease); }
.ui-atr__subs[data-open] .ui-atr__sub { opacity: 1; translate: 0 0; }
.ui-atr__dot { position: relative; flex: none; width: 5px; height: 5px; margin-inline-end: ${32 - XS - 2.5 - 12 + 6}px; border-radius: 50%; background: linear-gradient(var(--ui-atr-faint), var(--ui-atr-faint)), var(--ui-atr-card); transition: background-color 300ms ease; }
.ui-atr__sub[data-state="pending"] .ui-atr__dot { background: var(--ui-atr-card); box-shadow: inset 0 0 0 1px var(--ui-atr-faint); }
.ui-atr__sub[data-state="running"] .ui-atr__dot { background: var(--ui-atr-accent); }
/* Once the whole step is done, its sub-steps turn blue too, when you open it again; while it runs they stay gray */
.ui-atr__step[data-state="done"] .ui-atr__sub[data-state="done"] .ui-atr__dot { background: var(--ui-atr-accent); }
/* When the light arrives, the dot rings once */
.ui-atr__sub[data-state="running"] .ui-atr__dot::after { content: ""; position: absolute; inset: -3px; border-radius: 50%; box-shadow: 0 0 0 1.5px var(--ui-atr-accent); opacity: 0; animation: ui-atr-ring var(--ui-atr-loop) ease-out infinite; }
.ui-atr__subtitle { flex: 0 1 auto; min-width: 0; overflow: hidden; font-size: 13px; line-height: 16px; color: var(--ui-atr-muted); white-space: nowrap; text-overflow: ellipsis; }
.ui-atr__sub[data-state="running"] .ui-atr__subtitle { color: var(--ui-atr-text); }
.ui-atr__sub[data-state="pending"] .ui-atr__subtitle { color: var(--ui-atr-faint); }
.ui-atr__detail { flex: none; max-width: 45%; margin-inline-start: auto; overflow: hidden; font-size: 11px; line-height: 16px; color: var(--ui-atr-faint); font-variant-numeric: tabular-nums; white-space: nowrap; text-overflow: ellipsis; }

/* "+35 earlier" / "+3 more": a quiet row on the branch that opens the rest */
.ui-atr__sub--fold { padding-inline-end: 0; }
.ui-atr__fold { display: flex; flex: 1; align-items: center; gap: 12px; min-width: 0; height: 100%; margin: 0; margin-inline-start: -6px; padding: 0; padding-inline: 6px 8px; border: 0; border-radius: calc(var(--aui-radius-sm, 7px) - 1px); background: none; font: inherit; font-size: 12px; line-height: 16px; color: var(--ui-atr-muted); text-align: start; cursor: pointer; -webkit-tap-highlight-color: transparent; transition: background-color 140ms ease, color 140ms ease; }
.ui-atr__fold:hover { background: var(--ui-atr-hover); color: var(--ui-atr-text); }
.ui-atr__fold:focus-visible { outline: 2px solid var(--ui-atr-focus); outline-offset: -2px; }
.ui-atr__fold .ui-atr__dot { background: var(--ui-atr-card); box-shadow: inset 0 0 0 1px var(--ui-atr-faint); }

/* The branch line: a bend out of the marker, straight down, a bend back onto the trail */
.ui-atr__wire { position: absolute; top: calc(var(--ui-atr-row) / 2 + 8px); bottom: calc((16px - var(--ui-atr-row)) / 2); inset-inline-start: 8px; width: 28px; pointer-events: none; opacity: 0; transition: opacity 420ms var(--ui-atr-ease); }
.ui-atr__step[data-open] > .ui-atr__wire { opacity: 1; }
.ui-atr__step:not([data-out]) > .ui-atr__wire > .ui-atr__bend--out { display: none; }
.ui-atr__bend { position: absolute; top: 0; left: 0; }
.ui-atr__bend--out { top: auto; bottom: 0; }
.ui-atr__bend path { fill: none; stroke: var(--ui-atr-line); stroke-width: 1.5; }
/* A finished step opened by hand: its branch is part of the walked trail */
.ui-atr__step[data-out="on"] > .ui-atr__wire .ui-atr__bend path { stroke: var(--ui-atr-accent); }
.ui-atr__step[data-out="on"] > .ui-atr__wire .ui-atr__spine { background: var(--ui-atr-accent); }
.ui-atr__spine { position: absolute; top: 14px; bottom: 14px; left: calc(${XS}px - 0.75px); width: 1.5px; background: var(--ui-atr-line); }
.ui-atr__step:not([data-out]) > .ui-atr__wire > .ui-atr__spine { bottom: calc((var(--ui-atr-row) - 16px) / 2 + ${PAD}px + var(--ui-atr-sub) / 2); }
.ui-atr:dir(rtl) :is(.ui-atr__wire, .ui-atr__spark) { scale: -1 1; }

/* The light: one line, full at the front and fading to nothing at the back */
.ui-atr__spark { position: absolute; top: calc(var(--ui-atr-row) / 2 + 8px); inset-inline-start: 8px; overflow: visible; pointer-events: none; }
.ui-atr__probe { fill: none; stroke: none; }
.ui-atr__slice { fill: none; stroke: var(--ui-atr-accent); stroke-width: 1.5; stroke-linecap: butt; animation: ui-atr-run var(--ui-atr-loop) linear infinite; }

/* An even glide down – most of the loop – then a short rest before the next one */
@keyframes ui-atr-run {
  0% { stroke-dashoffset: calc(var(--k) * 1px); animation-timing-function: cubic-bezier(0.45, 0, 0.3, 1); }
  62%, 100% { stroke-dashoffset: calc((var(--k) - var(--len) - var(--tail)) * 1px); }
}
@keyframes ui-atr-ring {
  0%, 50% { opacity: 0; transform: scale(0.5); }
  56% { opacity: 0.6; }
  85%, 100% { opacity: 0; transform: scale(1.4); }
}
@keyframes ui-atr-spin { to { transform: rotate(360deg); } }
@keyframes ui-atr-pop { from { transform: scale(0.5); } }
@keyframes ui-atr-draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes ui-atr-in { from { opacity: 0; transform: translateY(3px); } }
@keyframes ui-atr-shine { from { background-position: 100% 0; } to { background-position: 0 0; } }

/* Touch screens: taller rows to tap, and the chevron shows without hover */
@media (hover: none) and (pointer: coarse) {
  .ui-atr { --ui-atr-row: ${ROW_TOUCH}px; --ui-atr-sub: ${SUB_TOUCH}px; }
  .ui-atr__chev { opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
  .ui-atr *, .ui-atr *::before, .ui-atr *::after { animation: none !important; transition: none !important; }
  .ui-atr__spark { display: none; }
  .ui-atr__status { color: var(--ui-atr-accent); background: none; }
}

/* Dark mode: follows a .dark class or data-theme="dark" on any ancestor, e.g. <html> */
:where(.dark, [data-theme="dark"]) .ui-atr {
  --ui-atr-tray: var(--aui-subtle, #19191b);
  --ui-atr-card: var(--aui-surface, #232326);
  --ui-atr-strong: var(--aui-ink, #ededed);
  --ui-atr-ink: var(--aui-ink, #ededed);
  --ui-atr-text: var(--aui-muted, #a1a1a6);
  --ui-atr-muted: var(--aui-muted, #7c7c82);
  --ui-atr-faint: var(--aui-placeholder, #5a5a60);
  --ui-atr-line: var(--aui-border-strong, #3a3a3f);
  --ui-atr-divider: var(--aui-border, #2e2e33);
  --ui-atr-hover: var(--aui-subtle, rgba(255, 255, 255, 0.04));
  --ui-atr-focus: var(--aui-focus, rgba(77, 141, 255, 0.8));
  --ui-atr-logo-edge: var(--aui-border, rgba(255, 255, 255, 0.12));
  --ui-atr-logo-shadow: rgba(0, 0, 0, 0.4);
  --ui-atr-accent: var(--aui-blue, #4fb0fe);
  --ui-atr-wash: #1d3850;
  --ui-atr-orange: var(--aui-orange, #f2a15c);
  --ui-atr-badge: var(--aui-warning, #ffb35c);
  --ui-atr-badge-wash: var(--aui-warning-soft, rgba(242, 161, 92, 0.14));
  --ui-atr-red: var(--aui-red, #ff6b5f);
  --ui-atr-red-wash: #40261f;
  --ui-atr-edge: 0 0 0 1px var(--ui-atr-divider);
}
`;
```

## Requirements
- React 19 (components hoist their own <style> tags). No Tailwind, cn() or shared files needed.

## Could not fetch
- none
