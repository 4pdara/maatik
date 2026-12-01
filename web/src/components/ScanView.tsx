"use client";

import { useContext, useEffect, useRef, useState } from "react";
import type { Line, Point } from "@/lib/types";
import { lineBox } from "@/lib/geometry";
import { DoubtContext, wordMarks } from "./doubt";

/** The whole scan with every line's shape on it. The active line is framed, and the
 *  view scrolls to it whenever it changes. In drawing mode clicks become points. */
export type Box4 = [number, number, number, number]; // x0, y0, x1, y1 in image pixels

export function ScanView({
  src, width, height, lines, activeId, zoom, showOrder, drawing, onPick, onPoint, frameRef, box, onBox,
}: {
  src: string; width: number; height: number; lines: Line[]; activeId: string | null; zoom: number;
  showOrder: boolean; drawing: Point[] | null; onPick: (id: string) => void; onPoint: (p: Point) => void;
  /** Editing the active line's box: the frame with handles, and where a drag moves it. */
  box?: Box4 | null; onBox?: (b: Box4) => void;
  /** The scroll box, for scrolling it together with the transcription. */
  frameRef?: React.MutableRefObject<HTMLDivElement | null>;
}) {
  const frame = useRef<HTMLDivElement | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  // Image pixels per screen pixel, so handles stay the same size on screen at any zoom.
  const [k, setK] = useState(1);
  useEffect(() => {
    const el = svg.current;
    if (!el) return;
    const fit = () => setK(width / Math.max(1, el.getBoundingClientRect().width));
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [width, zoom]);
  const drag = useRef<{ edge: string; start: Point; box: Box4 } | null>(null);

  function toImage(e: { clientX: number; clientY: number }): Point | null {
    const m = svg.current?.getScreenCTM();
    if (!m) return null;
    const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    return [pt.x, pt.y];
  }
  function moved(b: Box4, edge: string, dx: number, dy: number): Box4 {
    let [x0, y0, x1, y1] = b;
    if (edge.includes("w")) x0 = Math.min(x1 - 10, x0 + dx);
    if (edge.includes("e")) x1 = Math.max(x0 + 10, x1 + dx);
    if (edge.includes("n")) y0 = Math.min(y1 - 10, y0 + dy);
    if (edge.includes("s")) y1 = Math.max(y0 + 10, y1 + dy);
    const c = (v: number, hi: number) => Math.round(Math.max(0, Math.min(hi, v)));
    return [c(x0, width), c(y0, height), c(x1, width), c(y1, height)];
  }
  const active = lines.find((l) => l.id === activeId) ?? null;

  useEffect(() => {
    const f = frame.current;
    if (!f || !active) return;
    const s = f.scrollWidth / width;
    const b = lineBox(active);
    f.scrollTo({ top: (b.y + b.h / 2) * s - f.clientHeight / 2, left: (b.x + b.w / 2) * s - f.clientWidth / 2, behavior: "smooth" });
  }, [activeId, zoom, width, active]);

  function click(e: React.MouseEvent<SVGSVGElement>) {
    if (box || !drawing || !svg.current) return;
    const m = svg.current.getScreenCTM();
    if (!m) return;
    const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse());
    onPoint([pt.x, pt.y]);
  }

  const doubtMap = useContext(DoubtContext);
  const doubt = active ? wordMarks(active, doubtMap).filter((m) => m.box) : [];

  return (
    // The scan is a picture, not text: it is laid out left to right so scrolling maths is simple.
    <div ref={(el) => { frame.current = el; if (frameRef) frameRef.current = el; }} dir="ltr" className={`relative min-h-0 flex-1 overflow-auto border border-line bg-scan ${drawing ? "cursor-crosshair" : ""}`}>
      <div className="relative" style={{ width: `${zoom * 100}%` }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt="סריקת העמוד" className="block h-auto w-full max-w-none select-none" draggable={false} />
        <svg ref={svg} viewBox={`0 0 ${width} ${height}`} className="absolute inset-0 h-full w-full" onClick={click}
             role="group" aria-label="השורות על הסריקה">
          {lines.map((l, i) => (
            <polygon key={l.id} points={(l.boundary.length ? l.boundary : l.baseline).map((p) => p.join(",")).join(" ")}
                     className={`ln ${l.status === "approved" ? "ln-done" : ""} ${l.source === "manual" ? "ln-manual" : ""} ${l.region === "decoration" ? "ln-deco" : ""} ${l.id === activeId ? "ln-on" : ""}`}
                     onClick={(e) => { if (!drawing && !box) { e.stopPropagation(); onPick(l.id); } }}
                     style={drawing || box ? { pointerEvents: "none" } : undefined}>
              <title>{`שורה ${i + 1}`}</title>
            </polygon>
          ))}
          {doubt.map((w, i) => (
            <rect key={i} className={w.level === "high" ? "wbox-high" : "wbox"} x={w.box![0] - 2} y={w.box![1]} width={w.box![2] + 4} height={w.box![3]} />
          ))}
          {showOrder && lines.map((l, i) => {
            const b = lineBox(l);
            return <text key={l.id} className="ord" x={b.x + b.w + 10} y={b.y + b.h * 0.72}>{i + 1}</text>;
          })}
          {drawing && drawing.length === 1 && <circle cx={drawing[0][0]} cy={drawing[0][1]} r={8} fill="var(--accent)" />}
          {box && onBox && (() => {
            const [x0, y0, x1, y1] = box;
            const hs = 14 * k; // handle size: 14 screen pixels
            const handles: { edge: string; x: number; y: number; label: string; cursor: string }[] = [
              { edge: "e", x: x1, y: (y0 + y1) / 2, label: "הקצה הימני (תחילת השורה)", cursor: "ew-resize" },
              { edge: "w", x: x0, y: (y0 + y1) / 2, label: "הקצה השמאלי (סוף השורה)", cursor: "ew-resize" },
              { edge: "n", x: (x0 + x1) / 2, y: y0, label: "הקצה העליון", cursor: "ns-resize" },
              { edge: "s", x: (x0 + x1) / 2, y: y1, label: "הקצה התחתון", cursor: "ns-resize" },
              { edge: "ne", x: x1, y: y0, label: "הפינה הימנית העליונה", cursor: "nesw-resize" },
              { edge: "nw", x: x0, y: y0, label: "הפינה השמאלית העליונה", cursor: "nwse-resize" },
              { edge: "se", x: x1, y: y1, label: "הפינה הימנית התחתונה", cursor: "nwse-resize" },
              { edge: "sw", x: x0, y: y1, label: "הפינה השמאלית התחתונה", cursor: "nesw-resize" },
            ];
            return (
              <g>
                <rect className="box-edit" x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
                {handles.map((h) => (
                  <rect key={h.edge} className="box-handle" x={h.x - hs / 2} y={h.y - hs / 2} width={hs} height={hs}
                        tabIndex={0} role="slider" aria-label={`${h.label}. החצים מזיזים אותו`} aria-valuenow={Math.round(h.edge.includes("e") || h.edge.includes("w") ? h.x : h.y)}
                        style={{ cursor: h.cursor, touchAction: "none" }}
                        onPointerDown={(e) => {
                          const p = toImage(e);
                          if (!p) return;
                          e.preventDefault(); e.stopPropagation();
                          (e.target as Element).setPointerCapture(e.pointerId);
                          drag.current = { edge: h.edge, start: p, box };
                        }}
                        onPointerMove={(e) => {
                          const d = drag.current, p = toImage(e);
                          if (!d || !p || d.edge !== h.edge) return;
                          onBox(moved(d.box, d.edge, p[0] - d.start[0], p[1] - d.start[1]));
                        }}
                        onPointerUp={() => { drag.current = null; }}
                        onKeyDown={(e) => {
                          const step = e.shiftKey ? 10 : 2;
                          const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
                          if (!d) return;
                          e.preventDefault(); e.stopPropagation();
                          onBox(moved(box, h.edge, d[0], d[1]));
                        }} />
                ))}
              </g>
            );
          })()}
        </svg>
      </div>
    </div>
  );
}
