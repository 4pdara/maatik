"use client";

import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";

/** One tool in the toolbox: a name and an icon always in view, and a sentence on what it does
 *  (shown at the bottom of the box while the pointer or the keyboard is on it). */
export interface Tool {
  id: string;
  label: string;
  icon: React.ReactNode;
  hint: string;
  onClick: () => void;
  /** A tool that stays on (drawing, splitting) or a switch (the full scan): drawn pressed. */
  on?: boolean;
  disabled?: boolean;
  danger?: boolean;
  /** A small number at the end (doubtful lines left). */
  badge?: number | string;
  /** A link (export) instead of a button. */
  href?: string;
}

export interface ToolGroup { title: string; tools: Tool[] }

/** The editor's tools in one fixed column beside the work (the owner, 13.12.2026: no menus in
 *  menus; every tool one click away, with its name and what it does). The two AI tools come
 *  first and larger; then the groups; rare tools wait under "more tools", which opens in place,
 *  in the same column, over nothing. On a computer only: a phone keeps its bar and sheet. */
export function Toolbox({ ai, groups, more }: { ai: Tool[]; groups: ToolGroup[]; more: Tool[] }) {
  const [moreOpen, setMoreOpen] = useState(false);
  const [hover, setHover] = useState<Tool | null>(null);
  useEffect(() => { try { setMoreOpen(localStorage.getItem("maatik-tools-more") === "1"); } catch { /* no storage */ } }, []);
  const toggleMore = () => setMoreOpen((v) => { try { localStorage.setItem("maatik-tools-more", v ? "0" : "1"); } catch { /* */ } return !v; });
  const shown = hover ?? groups.flatMap((g) => g.tools).find((t) => t.on) ?? null;
  const row = (t: Tool) => {
    const cls = `tbx-tool ${t.danger ? "tbx-danger" : ""}`;
    const inner = <>{t.icon}<span className="min-w-0 flex-1 truncate">{t.label}</span>{t.badge !== undefined && t.badge !== 0 && <span className="num tbx-badge">{t.badge}</span>}</>;
    const hov = { onMouseEnter: () => setHover(t), onMouseLeave: () => setHover(null), onFocus: () => setHover(t), onBlur: () => setHover(null) };
    return t.href
      ? <a key={t.id} href={t.href} className={cls} title={t.hint} {...hov}>{inner}</a>
      : <button key={t.id} type="button" className={cls} onClick={t.onClick} disabled={t.disabled} aria-pressed={t.on === undefined ? undefined : t.on} title={t.hint} {...hov}>{inner}</button>;
  };
  return (
    <aside className="tbx" aria-label="כלים">
      <div className="tbx-scroll">
        {ai.length > 0 && (
          <div className="tbx-ai">
            {ai.map((t) => (
              <button key={t.id} type="button" className="tbx-ai-btn" onClick={t.onClick} disabled={t.disabled} title={t.hint}
                      onMouseEnter={() => setHover(t)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(t)} onBlur={() => setHover(null)}>
                {t.icon}<span>{t.label}</span>
              </button>
            ))}
          </div>
        )}
        {groups.map((g) => g.tools.length > 0 && (
          <div key={g.title} className="tbx-group" role="group" aria-label={g.title}>
            <div className="tbx-title">{g.title}</div>
            {g.tools.map(row)}
          </div>
        ))}
        {more.length > 0 && (
          <div className="tbx-group">
            <button type="button" className="tbx-tool tbx-more" onClick={toggleMore} aria-expanded={moreOpen}>
              {moreOpen ? <ChevronUp size={18} strokeWidth={1.5} aria-hidden="true" /> : <ChevronDown size={18} strokeWidth={1.5} aria-hidden="true" />}
              <span className="flex-1">{moreOpen ? "פחות כלים" : "עוד כלים"}</span>
            </button>
            {moreOpen && more.map(row)}
          </div>
        )}
      </div>
      <div className="tbx-what" aria-live="polite">
        {shown ? <><b>{shown.label}</b>{shown.hint}</> : <span className="text-muted">העבר את העכבר על כלי כדי לראות מה הוא עושה.</span>}
      </div>
    </aside>
  );
}

/** The toolbox is shown from this width up (a computer); below it the editor keeps its menus. */
export function useToolbox(): boolean {
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const q = matchMedia("(min-width: 1280px) and (pointer: fine)");
    const set = () => setWide(q.matches);
    set();
    q.addEventListener("change", set);
    return () => q.removeEventListener("change", set);
  }, []);
  return wide;
}

/** The same tools on a phone (or a tablet held upright): one row of buttons with their names,
 *  above the proofreading bar, scrolled sideways. The AI tools first, then the groups, then the
 *  rare ones, all in the same row: nothing opens a menu (the owner, 13.12.2026). */
export function ToolBelt({ ai, groups, more, low = false }: { ai: Tool[]; groups: ToolGroup[]; more: Tool[]; low?: boolean }) {
  const btn = (t: Tool, extra = "") => {
    const inner = <>{t.icon}<span>{t.label}{t.badge !== undefined && t.badge !== 0 ? <span className="num tbelt-badge"> {t.badge}</span> : null}</span></>;
    const cls = `tbelt-tool ${t.danger ? "tbx-danger" : ""} ${extra}`;
    return t.href
      ? <a key={t.id} href={t.href} className={cls}>{inner}</a>
      : <button key={t.id} type="button" className={cls} onClick={t.onClick} disabled={t.disabled} aria-pressed={t.on === undefined ? undefined : t.on}>{inner}</button>;
  };
  const parts: React.ReactNode[] = [];
  ai.forEach((t) => parts.push(btn(t, "tbelt-ai")));
  [...groups.map((g) => g.tools), more].filter((ts) => ts.length).forEach((ts, i) => {
    if (parts.length || i) parts.push(<span key={`sep${i}`} className="tbelt-sep" aria-hidden="true" />);
    ts.forEach((t) => parts.push(btn(t)));
  });
  return <div className={`tbelt ${low ? "tbelt-low" : ""}`} role="toolbar" aria-label="כלים">{parts}</div>;
}

/** The phone's bars are shown (a phone, or a tablet held upright): the same rule as the "bars"
 *  variant in globals.css. */
export function useBars(): boolean {
  const [on, setOn] = useState(false);
  useEffect(() => {
    const q = matchMedia("(max-width: 639px), (pointer: coarse) and (max-height: 500px), (pointer: coarse) and (orientation: portrait) and (max-width: 1100px)");
    const set = () => setOn(q.matches);
    set();
    q.addEventListener("change", set);
    return () => q.removeEventListener("change", set);
  }, []);
  return on;
}
