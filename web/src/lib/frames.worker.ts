/* The frames around the lines (frames.ts), off the page's own thread: about a third of a second for
 * a full page, during which typing must not wait. Keeps the scan, so after a change to the lines
 * only the lines are sent. */
import { tightFrames, type FrameLine, type Gray } from "./frames";

export type FramesAsk = { n: number; scan?: Gray; width: number; lines: FrameLine[] };
export type FramesAnswer = { n: number; frames: [string, [number, number][]][] };

let scan: Gray | null = null;
self.onmessage = (e: MessageEvent<FramesAsk>) => {
  if (e.data.scan) scan = e.data.scan;
  let frames: FramesAnswer["frames"] = [];
  try { if (scan) frames = [...tightFrames(scan, e.data.width, e.data.lines)]; } catch { /* drawn as stored */ }
  self.postMessage({ n: e.data.n, frames } satisfies FramesAnswer);
};
