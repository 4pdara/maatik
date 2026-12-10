"use client";

import { useContext, useEffect, useRef, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import type { Line } from "@/lib/types";
import { lineBox } from "@/lib/geometry";
import { DoubtContext, wordMarks } from "./doubt";

/** The scan, loaded once, for cutting lines out of it. If loading fails (the engine was
 *  restarting, a dropped connection) it tries again, up to three times, instead of leaving the
 *  strip empty until the page is reloaded. `decode()` is only a speed-up: on some phones it
 *  fails for large images that load fine, so the load event is enough. */
export function useLoadedImage(src: string): HTMLImageElement | null {
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    setImg(null);
    const load = (attempt: number) => {
      const i = new Image();
      i.onload = () => {
        if (!alive) return;
        i.decode().catch(() => undefined).finally(() => { if (alive) setImg(i); });
      };
      i.onerror = () => {
        if (!alive || attempt >= 3) return;
        timer = setTimeout(() => load(attempt + 1), 1500 * (attempt + 1));
      };
      i.src = attempt ? `${src}${src.includes("?") ? "&" : "?"}retry=${attempt}` : src;
    };
    load(0);
    return () => { alive = false; if (timer) clearTimeout(timer); };
  }, [src]);
  return img;
}

/** Height of the baseline at x (scan pixels), between its points; null without a baseline. */
function baselineAt(line: Line, x: number): number | null {
  const pts = [...line.baseline].sort((p, q) => p[0] - q[0]);
  if (!pts.length) return null;
  if (x <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
    if (x <= x1) return x1 === x0 ? y1 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  }
  return pts[pts.length - 1][1];
}

/** One line cut from the scan, whole, as wide as its box allows and at most `maxHeight`
 *  pixels tall: a long line on a phone comes out smaller, like the lines around it, never
 *  folded (the owner, 10.12.2026: the line being proofed is seen whole, like the line before).
 *  The words the engine was unsure of are underlined (only on the line being edited): a thin
 *  line right under the word's own writing, along the line's baseline, so it points at that
 *  word and not at the line below it. Nothing is drawn over the letters (the owner,
 *  10.12.2026: frames on the words hid them). */
export function LineCrop({ img, line, maxHeight, marks = true, label }: {
  img: HTMLImageElement; line: Line; maxHeight: number; marks?: boolean; label: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const doubt = useContext(DoubtContext);
  const [avail, setAvail] = useState(0);
  const [cssW, setCssW] = useState(0);
  // Redraw when the space for the line changes (window resized, side panel opened).
  useEffect(() => {
    const parent = ref.current?.parentElement;
    if (!parent) return;
    const fit = () => setAvail(parent.clientWidth);
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(parent);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const c = ref.current;
    if (!c || !avail) return;
    const pad = 6;
    const b = lineBox(line);
    const sx = Math.max(0, b.x - pad), sy = Math.max(0, b.y - pad);
    const sw = Math.min(img.naturalWidth - sx, b.w + 2 * pad), sh = Math.min(img.naturalHeight - sy, b.h + 2 * pad);
    if (sw <= 0 || sh <= 0) return;
    const scale = Math.min(avail / sw, maxHeight / sh, 2.5);
    const dpr = Math.min(devicePixelRatio || 1, 2);
    c.width = Math.round(sw * scale * dpr);
    c.height = Math.round(sh * scale * dpr);
    setCssW(Math.round(sw * scale));
    const g = c.getContext("2d")!;
    g.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    g.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
    const ms = marks ? wordMarks(line, doubt).filter((m) => m.box) : [];
    if (!ms.length) return;
    const css = getComputedStyle(c);
    g.lineCap = "round";
    // In scan pixels: the line sits this far under the baseline, and is this thick, on screen.
    const below = 3 / scale, inset = 2 / scale;
    for (const m of ms) {
      const [wx, wy, ww, wh] = m.box!;
      const a = wx + inset, z = wx + ww - inset;
      if (z <= a) continue;
      // Under the word: its baseline there, or, without a baseline, the bottom of its box.
      const ya = (baselineAt(line, a) ?? wy + wh) + below, yz = (baselineAt(line, z) ?? wy + wh) + below;
      const high = m.level === "high";
      g.lineWidth = (high ? 3 : 2.5) / scale;
      g.strokeStyle = high ? (css.getPropertyValue("--danger").trim() || "#9b2c1f") : (css.getPropertyValue("--doubt-line").trim() || "#8a5a00");
      g.beginPath();
      g.moveTo(a - sx, Math.min(ya - sy, sh - g.lineWidth / 2));
      g.lineTo(z - sx, Math.min(yz - sy, sh - g.lineWidth / 2));
      g.stroke();
    }
  }, [img, line, maxHeight, marks, doubt, avail]);
  return <canvas ref={ref} style={{ width: cssW || undefined, maxWidth: "100%", height: "auto", display: "block", flex: "none" }} role="img" aria-label={label} />;
}

/** The scan strip of the line view: the line before (small, faded), the line being edited
 *  (large), the text field right under it, and the line after. The eye moves a few pixels
 *  between the writing and the transcription, not across the screen. */
export function StripScan({ src, lines, index, onGo, marks = true, onMarks, children }: {
  src: string; lines: Line[]; index: number; onGo: (i: number) => void; children: React.ReactNode;
  /** The doubt underlines under the line ("marks on the scan", the same choice as in the page view). */
  marks?: boolean; onMarks?: (on: boolean) => void;
}) {
  const img = useLoadedImage(src);
  const narrow = useNarrow();
  const prev = lines[index - 1], cur = lines[index], next = lines[index + 1];
  const ctx = (l: Line | undefined, i: number, where: string) => l && (
    <button type="button" onClick={() => onGo(i)} title={`ל${where}, שורה ${i + 1}`}
            className="grid w-full cursor-pointer grid-cols-[36px_minmax(0,1fr)] items-center gap-2 px-3 py-1 text-start opacity-55 hover:opacity-80 phone:grid-cols-[24px_minmax(0,1fr)] phone:px-1.5">
      <span className="num text-center text-[13px] text-muted">{i + 1}</span>
      <span className="flex min-w-0 justify-start">
        {img ? <LineCrop img={img} line={l} maxHeight={34} marks={false} label={`שורה ${i + 1} בסריקה`} /> : <span className="block h-8" />}
      </span>
    </button>
  );
  return (
    <div className="border border-line bg-scan">
      {ctx(prev, index - 1, "שורה הקודמת")}
      <div className={`grid grid-cols-[36px_minmax(0,1fr)] items-center gap-2 px-3 pt-2 phone:grid-cols-[24px_minmax(0,1fr)] phone:px-1.5 ${prev ? "border-t border-line/60" : ""}`}>
        <span className="grid justify-items-center gap-1">
          <span className="num text-center text-[15px] font-bold text-accent">{index + 1}</span>
          {onMarks && (
            <button type="button" onClick={() => onMarks(!marks)} aria-pressed={marks}
                    title={marks ? "הסתר את סימוני הספק מתחת לשורה" : "הצג את סימוני הספק מתחת לשורה"}
                    className="grid h-7 w-7 cursor-pointer place-items-center text-muted hover:text-ink phone:h-6 phone:w-6">
              {marks ? <Eye size={16} strokeWidth={1.5} aria-hidden="true" /> : <EyeOff size={16} strokeWidth={1.5} aria-hidden="true" />}
              <span className="sr-only">{marks ? "סימונים על הסריקה: מוצגים" : "סימונים על הסריקה: מוסתרים"}</span>
            </button>
          )}
        </span>
        {/* The whole line is in view, in one piece: on a phone a long line just comes out smaller. */}
        <span className="flex min-w-0 justify-start">
          {cur && (img ? <LineCrop img={img} line={cur} maxHeight={narrow ? 64 : 96} marks={marks} label={`שורה ${index + 1} בסריקה`} /> : <span className="block h-20" />)}
        </span>
      </div>
      <div className="px-3 pb-3 ps-[56px] pt-1 phone:px-2">{children}</div>
      {ctx(next, index + 1, "שורה הבאה")}
    </div>
  );
}

/** A phone: narrow, or a phone turned on its side (touch, low). Same as the "phone" variant in globals.css. */
export function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const q = matchMedia("(max-width: 639px), (pointer: coarse) and (max-height: 500px)");
    const set = () => setNarrow(q.matches);
    set();
    q.addEventListener("change", set);
    return () => q.removeEventListener("change", set);
  }, []);
  return narrow;
}
