import { useCallback, useEffect, useRef, useState } from "react";
import type { Line, Point } from "@/lib/types";
import type { FramesAnswer, FramesAsk } from "@/lib/frames.worker";

const LONG_SIDE = 1800;     // the scan is looked at no larger than this: enough for a letter's stroke
const SHOW_BY_MS = 2500;    // after this the stored outlines are shown, frames or not

/** The tight frame of each line on the scan (lib/frames.ts), by line id. `ready` is false for the
 *  moment before the first answer, so the stored outlines do not flash first. A line with no
 *  frame of its own is drawn by its stored outline. `onPicture` goes on the scan's <img>. */
export function useFrames(lines: Line[], width: number, page: string): { frames: Map<string, Point[]>; ready: boolean; onPicture: (img: HTMLImageElement | null) => void } {
  const [got, setGot] = useState<{ page: string; frames: Map<string, Point[]> } | null>(null);
  const [late, setLate] = useState("");
  const worker = useRef<Worker | null>(null);
  const has = useRef("");            // the page whose picture the worker holds
  const [pic, setPic] = useState("");
  const n = useRef(0);
  const pageNow = useRef(page);
  pageNow.current = page;

  useEffect(() => () => { worker.current?.terminate(); worker.current = null; has.current = ""; }, []);
  useEffect(() => {
    const t = setTimeout(() => setLate(page), SHOW_BY_MS);
    return () => clearTimeout(t);
  }, [page]);

  // Only what shapes a frame: typing in a line must not ask again.
  const shape = lines.map((l) => `${l.id}:${l.region}:${l.baseline.join(" ")}:${l.boundary.join(" ")}`).join("|");
  const now = useRef({ lines, width, shape });
  now.current = { lines, width, shape };
  const asked = useRef("");

  const ask = useCallback((scan?: FramesAsk["scan"]) => {
    const w = worker.current;
    if (!w) return;
    const { lines: ls, width: wide } = now.current;
    asked.current = now.current.shape;
    const msg: FramesAsk = { n: ++n.current, scan, width: wide, lines: ls.map(({ id, region, baseline, boundary }) => ({ id, region, baseline, boundary })) };
    w.postMessage(msg, scan ? [scan.data.buffer as ArrayBuffer] : []);
  }, []);

  const onPicture = useCallback((img: HTMLImageElement | null) => {
    // The first picture of a page is enough (the lighter copy); the whole scan shows the same.
    if (!img?.complete || !img.naturalWidth || has.current === pageNow.current) return;
    try {
      const s = Math.min(1, LONG_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
      const w = Math.max(1, Math.round(img.naturalWidth * s)), h = Math.max(1, Math.round(img.naturalHeight * s));
      const c = document.createElement("canvas");
      c.width = w; c.height = h;
      const g = c.getContext("2d", { willReadFrequently: true });
      if (!g) return;
      g.drawImage(img, 0, 0, w, h);
      const px = g.getImageData(0, 0, w, h).data;
      const data = new Uint8Array(w * h);
      for (let i = 0; i < data.length; i++) data[i] = (px[4 * i] * 299 + px[4 * i + 1] * 587 + px[4 * i + 2] * 114) / 1000;
      if (!worker.current) {
        const k = new Worker(new URL("../../lib/frames.worker.ts", import.meta.url));
        k.onmessage = (e: MessageEvent<FramesAnswer>) => {
          if (e.data.n === n.current) setGot({ page: has.current, frames: new Map(e.data.frames) });
        };
        k.onerror = () => setLate(pageNow.current);
        worker.current = k;
      }
      has.current = pageNow.current;
      ask({ data, w, h });
      setPic(has.current);
    } catch { setLate(pageNow.current); }   // no frames: the stored outlines are drawn
  }, [ask]);

  useEffect(() => { if (pic === page && asked.current !== shape) ask(); }, [shape, pic, page, ask]);

  const mine = got?.page === page ? got.frames : null;
  return { frames: mine ?? NONE, ready: !!mine || late === page, onPicture };
}
const NONE = new Map<string, Point[]>();
