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

/** The same tools as one strip across the whole width, above the page (the owner, 14.12.2026:
 *  "the whole toolbox as a row above the pages, along the full length", so the scan gets the
 *  column the box took). The AI tools first, then each group with its name; the rare tools open
 *  in place at the strip's end under "more tools" (pushing the page down, covering nothing), as
 *  in the box. It wraps to another row when the window is narrow. What a tool does is in its
 *  tooltip. */
export function ToolStrip({ ai, groups, more }: { ai: Tool[]; groups: ToolGroup[]; more: Tool[] }) {
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => { try { setMoreOpen(localStorage.getItem("maatik-tools-more") === "1"); } catch { /* no storage */ } }, []);
  const toggleMore = () => setMoreOpen((v) => { try { localStorage.setItem("maatik-tools-more", v ? "0" : "1"); } catch { /* */ } return !v; });
  const btn = (t: Tool, cls: string) => {
    const inner = <>{t.icon}<span>{t.label}</span>{t.badge !== undefined && t.badge !== 0 && <span className="num tstrip-badge">{t.badge}</span>}</>;
    const c = `${cls} ${t.danger ? "tbx-danger" : ""}`;
    return t.href
      ? <a key={t.id} href={t.href} className={c} title={t.hint}>{inner}</a>
      : <button key={t.id} type="button" className={c} onClick={t.onClick} disabled={t.disabled} aria-pressed={t.on === undefined ? undefined : t.on} title={t.hint}>{inner}</button>;
  };
  // A group's name stays on the same row as its first tool.
  const group = (title: string, tools: Tool[]) => tools.length > 0 && (
    <div key={title} className="tstrip-group" role="group" aria-label={title}>
      <span className="tstrip-lead"><span className="tstrip-title" aria-hidden="true">{title}</span>{btn(tools[0], "tstrip-tool")}</span>
      {tools.slice(1).map((t) => btn(t, "tstrip-tool"))}
    </div>
  );
  return (
    <div className="tstrip gutter" role="toolbar" aria-label="כלים">
      {ai.length > 0 && <div className="tstrip-group" role="group" aria-label="בינה מלאכותית">{ai.map((t) => btn(t, "tstrip-ai"))}</div>}
      {groups.map((g) => group(g.title, g.tools))}
      {more.length > 0 && <>
        <button type="button" className="tstrip-tool tstrip-more" onClick={toggleMore} aria-expanded={moreOpen}>
          {moreOpen ? <ChevronUp size={18} strokeWidth={1.5} aria-hidden="true" /> : <ChevronDown size={18} strokeWidth={1.5} aria-hidden="true" />}
          <span>{moreOpen ? "פחות כלים" : "עוד כלים"}</span>
        </button>
        {moreOpen && <div className="tstrip-group" role="group" aria-label="עוד כלים">{more.map((t) => btn(t, "tstrip-tool"))}</div>}
      </>}
    </div>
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
