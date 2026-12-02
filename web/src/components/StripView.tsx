"use client";

import { useContext, useEffect, useRef, useState } from "react";
import type { Line } from "@/lib/types";
import { lineBox } from "@/lib/geometry";
import { DoubtContext, wordMarks } from "./doubt";

/** The scan, decoded once, for cutting lines out of it. */
export function useLoadedImage(src: string): HTMLImageElement | null {
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    let alive = true;
    const i = new Image();
    i.src = src;
    i.decode().then(() => { if (alive) setImg(i); }).catch(() => { if (alive) setImg(null); });
    return () => { alive = false; };
  }, [src]);
  return img;
}

/** One line cut from the scan, as wide as its box allows and at most `maxHeight` pixels tall.
 *  The words the engine was unsure of are framed (only on the line being edited). */
export function LineCrop({ img, line, maxHeight, minHeight = 0, marks = true, label }: {
  img: HTMLImageElement; line: Line; maxHeight: number; marks?: boolean; label: string;
  /** Never smaller than this, even if the line is then wider than its box (it scrolls). */
  minHeight?: number;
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
    const scale = Math.min(Math.max(Math.min(avail / sw, maxHeight / sh), minHeight / sh), 2.5);
    const dpr = Math.min(devicePixelRatio || 1, 2);
    c.width = Math.round(sw * scale * dpr);
    c.height = Math.round(sh * scale * dpr);
    setCssW(Math.round(sw * scale));
    const g = c.getContext("2d")!;
    g.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    g.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
    if (!marks) return;
    const css = getComputedStyle(c);
    g.lineWidth = 2.5 / scale;
    for (const m of wordMarks(line, doubt)) {
      if (!m.box) continue;
      g.strokeStyle = m.level === "high" ? (css.getPropertyValue("--danger") || "#9b2c1f") : (css.getPropertyValue("--doubt-line") || "#8a5a00");
      g.strokeRect(m.box[0] - sx - 2, m.box[1] - sy, m.box[2] + 4, m.box[3]);
    }
  }, [img, line, maxHeight, minHeight, marks, doubt, avail]);
  return <canvas ref={ref} style={{ width: cssW || undefined, maxWidth: minHeight ? "none" : "100%", height: "auto", display: "block", flex: "none" }} role="img" aria-label={label} />;
}

/** The scan strip of the line view: the line before (small, faded), the line being edited
 *  (large), the text field right under it, and the line after. The eye moves a few pixels
 *  between the writing and the transcription, not across the screen. */
export function StripScan({ src, lines, index, onGo, children }: {
  src: string; lines: Line[]; index: number; onGo: (i: number) => void; children: React.ReactNode;
}) {
  const img = useLoadedImage(src);
  const narrow = useNarrow();
  const prev = lines[index - 1], cur = lines[index], next = lines[index + 1];
  const ctx = (l: Line | undefined, i: number, where: string) => l && (
    <button type="button" onClick={() => onGo(i)} title={`ל${where}, שורה ${i + 1}`}
            className="grid w-full cursor-pointer grid-cols-[36px_minmax(0,1fr)] items-center gap-2 px-3 py-1 text-start opacity-55 hover:opacity-80 max-sm:grid-cols-[24px_minmax(0,1fr)] max-sm:px-1.5">
      <span className="num text-center text-[13px] text-muted">{i + 1}</span>
      <span className="flex min-w-0 justify-start">
        {img ? <LineCrop img={img} line={l} maxHeight={34} marks={false} label={`שורה ${i + 1} בסריקה`} /> : <span className="block h-8" />}
      </span>
    </button>
  );
  return (
    <div className="border border-line bg-scan">
      {ctx(prev, index - 1, "שורה הקודמת")}
      <div className={`grid grid-cols-[36px_minmax(0,1fr)] items-center gap-2 px-3 pt-2 max-sm:grid-cols-[24px_minmax(0,1fr)] max-sm:px-1.5 ${prev ? "border-t border-line/60" : ""}`}>
        <span className="num text-center text-[15px] font-bold text-accent">{index + 1}</span>
        {/* On a narrow screen a long line stays readable and scrolls sideways inside its box. */}
        <span className="flex min-w-0 justify-start overflow-x-auto">
          {cur && (img ? <LineCrop img={img} line={cur} maxHeight={narrow ? 64 : 96} minHeight={narrow ? 44 : 52} label={`שורה ${index + 1} בסריקה`} /> : <span className="block h-20" />)}
        </span>
      </div>
      <div className="px-3 pb-3 ps-[56px] pt-1 max-sm:px-2">{children}</div>
      {ctx(next, index + 1, "שורה הבאה")}
    </div>
  );
}

/** A phone-sized screen (as Tailwind's "sm"), followed as the window changes. */
function useNarrow(): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const q = matchMedia("(max-width: 639px)");
    const set = () => setNarrow(q.matches);
    set();
    q.addEventListener("change", set);
    return () => q.removeEventListener("change", set);
  }, []);
  return narrow;
}
