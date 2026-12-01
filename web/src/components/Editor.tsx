"use client";

import Link from "next/link";
import { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Check, CheckCheck, ChevronLeft, ChevronRight, Combine, Crop, Keyboard, Plus, Scissors, Search, SkipBack, Trash2, X, ZoomIn, ZoomOut, Undo2 } from "lucide-react";
import { EngineError, exportUrl, getPage, imageUrl, newLineId, rereadLineBox, savePage, waitForJob } from "@/lib/api";
import { clampPoint, columnKinds, drawnLine, lineBox, mergedGeometry, readingPair, splitGeometry, splitText, windowGroups } from "@/lib/geometry";
import { diffSegments } from "@/lib/diff";
import { useScrollSync } from "@/lib/scroll-sync";
import type { Line, Manuscript, Page, Point, Region } from "@/lib/types";
import { REGION_LABEL } from "@/lib/types";
import { DoubtContext, MarkedText, firstDoubtSpan, wordMarks } from "./doubt";
import { LineCards } from "./LineCards";
import { ScanView, type Box4 } from "./ScanView";
import { SearchDialog } from "./SearchDialog";
import { TopBar, type BarUser } from "./TopBar";
import { TrainButton } from "./TrainButton";
import { Toast, useToast } from "./Toast";

type Mode = "side" | "lines";
type ScanFilter = "original" | "no_shadow" | "paper" | "magic" | "invert";
// DocScan's filters, for reading a hard passage. Measured on Toledano: none of them helps
// recognition (STATUS.md), so they only change what the person sees.
const VIEW_LABEL: Record<ScanFilter, string> = {
  original: "מקור", no_shadow: "ללא צללים", paper: "ניקוי נייר", magic: "צבע קסם", invert: "נגטיב",
};
type SaveState = { kind: "saved" | "pending" | "saving" } | { kind: "error"; message: string; conflict: boolean };

const ICON = { size: 18, strokeWidth: 1.5 } as const;
// Headings, page numbers and catchwords: approved one by one, never by "approve the page".
const OUTSIDE_TEXT: Region[] = ["heading", "folio", "catchword", "decoration"];
const sortLines = (ls: Line[]) => [...ls].sort((a, b) => a.order - b.order).map((l, i) => ({ ...l, order: i }));

export function Editor({ slug, pageNo, manuscript, pages, user }: {
  slug: string; pageNo: number; manuscript: Manuscript; pages: number[]; user?: BarUser | null;
}) {
  const [page, setPage] = useState<Page | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("side");
  const [zoom, setZoom] = useState(1);
  // Line numbers on the scan: on unless the person turned them off (remembered).
  const [showOrder, setShowOrder] = useState(true);
  // How the scan is shown, for reading only. Recognition and training always use the scan itself.
  const [view, setView] = useState<ScanFilter>("original");
  // Show, under every line, what the model read on its own where it differs from the text.
  const [showModel, setShowModel] = useState(false);
  // Scroll the transcription and the scan together (on by default).
  const [together, setTogether] = useState(true);
  const listBox = useRef<HTMLDivElement | null>(null);
  const scanBox = useRef<HTMLDivElement | null>(null);
  const [drawing, setDrawing] = useState<Point[] | null>(null);
  // Fixing the lines the engine found: merge the active line with one the person picks,
  // or cut it in two where the person clicks on the scan.
  const [tool, setTool] = useState<"merge" | "split" | null>(null);
  // Changing the active line's box on the scan; the engine then reads that line again.
  const [boxEdit, setBoxEdit] = useState<{ id: string; box: Box4 } | null>(null);
  const [boxBusy, setBoxBusy] = useState(false);
  const [keysOpen, setKeysOpen] = useState(false);
  const [save, setSave] = useState<SaveState>({ kind: "saved" });
  const [trainOpen, setTrainOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState<string | null>(null);
  const [confirmPage, setConfirmPage] = useState(false);
  const toast = useToast();

  const pageRef = useRef<Page | null>(null);
  const history = useRef<Line[][]>([]);
  const lastEdited = useRef<string | null>(null);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlight = useRef(false);
  const dirty = useRef(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const draftKey = `maatik-draft-${slug}-${pageNo}`;

  // ---------------------------------------------------------------- load
  useEffect(() => {
    try { const m = localStorage.getItem("maatik-mode"); if (m === "side" || m === "lines") setMode(m); } catch { /* no storage */ }
    try { const v = localStorage.getItem("maatik-view") as ScanFilter | null; if (v && v in VIEW_LABEL) setView(v); } catch { /* no storage */ }
    try { setShowModel(localStorage.getItem("maatik-show-model") === "1"); } catch { /* no storage */ }
    try { setTogether(localStorage.getItem("maatik-scroll-together") !== "0"); } catch { /* no storage */ }
    try { setShowOrder(localStorage.getItem("maatik-show-order") !== "0"); } catch { /* no storage */ }
  }, []);
  function changeShowModel(on: boolean) {
    setShowModel(on);
    try { localStorage.setItem("maatik-show-model", on ? "1" : "0"); } catch { /* no storage */ }
  }
  function changeView(v: ScanFilter) {
    setView(v);
    try { localStorage.setItem("maatik-view", v); } catch { /* no storage */ }
  }
  const scanSrc = imageUrl(slug, pageNo) + (view === "original" ? "" : `?filter=${view}`);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const p = await getPage(slug, pageNo);
        if (cancelled) return;
        p.lines = sortLines(p.lines);
        let restored = false;
        try {
          const raw = localStorage.getItem(draftKey);
          if (raw) {
            const d = JSON.parse(raw) as { revision: number; lines: Line[] };
            if (d.revision === p.revision) { p.lines = d.lines; restored = true; dirty.current = true; }
            else localStorage.removeItem(draftKey);
          }
        } catch { /* no storage */ }
        pageRef.current = p;
        setPage(p);
        const asked = new URLSearchParams(location.search).get("line");
        const first = p.lines.find((l) => l.id === asked)
          ?? p.lines.find((l) => l.status !== "approved" && !OUTSIDE_TEXT.includes(l.region))
          ?? p.lines.find((l) => l.status !== "approved") ?? p.lines[0];
        setActiveId(first?.id ?? null);
        if (restored) { toast.show("שוחזרו שינויים שלא נשמרו בפעם הקודמת. שומר אותם עכשיו."); scheduleSave(0); }
      } catch (e) {
        if (!cancelled) setLoadError((e as Error).message);
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, pageNo]);

  // ---------------------------------------------------------------- save
  const doSave = useCallback(async () => {
    const p = pageRef.current;
    if (!p || inFlight.current || !dirty.current) return;
    inFlight.current = true;
    dirty.current = false;
    setSave({ kind: "saving" });
    try {
      const { revision } = await savePage(slug, pageNo, p);
      const next = { ...pageRef.current!, revision };
      pageRef.current = next;
      setPage(next);
      try { localStorage.removeItem(draftKey); } catch { /* no storage */ }
      setSave({ kind: dirty.current ? "pending" : "saved" });
    } catch (e) {
      dirty.current = true;
      const conflict = e instanceof EngineError && e.status === 409;
      try { localStorage.setItem(draftKey, JSON.stringify({ revision: p.revision, lines: p.lines })); } catch { /* no storage */ }
      setSave({
        kind: "error", conflict,
        message: conflict
          ? "העמוד נשמר בינתיים ממקום אחר, ולכן השינויים שלך לא נשמרו. הם עדיין כאן ושמורים בדפדפן."
          : `השמירה נכשלה (${(e as Error).message}). השינויים עדיין כאן ושמורים בדפדפן.`,
      });
    } finally {
      inFlight.current = false;
      if (dirty.current && saveTimer.current === null) scheduleSave(1500);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, pageNo, draftKey]);

  function scheduleSave(ms = 700) {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => { saveTimer.current = null; void doSave(); }, ms);
  }

  /** Save now and wait for it. True when nothing is left unsaved. */
  async function flush(): Promise<boolean> {
    if (saveTimer.current) { clearTimeout(saveTimer.current); saveTimer.current = null; }
    for (let i = 0; i < 100 && inFlight.current; i++) await new Promise((ok) => setTimeout(ok, 100));
    if (dirty.current) await doSave();
    return !dirty.current && !inFlight.current;
  }

  /** Load the page again from the engine (after a change made elsewhere, e.g. a replace). */
  async function reload() {
    const p = await getPage(slug, pageNo);
    p.lines = sortLines(p.lines);
    pageRef.current = p;
    setPage(p);
    history.current = [];
    lastEdited.current = null;
    setSave({ kind: "saved" });
    if (!p.lines.some((l) => l.id === activeId)) setActiveId(p.lines[0]?.id ?? null);
  }

  // Working time: once a minute, if the person typed or clicked in the last two minutes and
  // the page is visible, tell the engine. Idle time is not counted.
  useEffect(() => {
    let last = Date.now();
    const touch = () => { last = Date.now(); };
    const events = ["keydown", "pointerdown", "input", "wheel"] as const;
    events.forEach((ev) => addEventListener(ev, touch, { passive: true }));
    const t = setInterval(() => {
      if (document.visibilityState !== "visible" || Date.now() - last > 120_000) return;
      void fetch("/api/engine/v1/activity", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "active", slug, page: pageNo }),
      }).catch(() => { /* a missed minute is not worth an error */ });
    }, 60_000);
    return () => { clearInterval(t); events.forEach((ev) => removeEventListener(ev, touch)); };
  }, [slug, pageNo]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty.current || inFlight.current) e.preventDefault(); };
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, []);

  /** Every change goes through here: it records undo history and schedules a save. */
  function change(lines: Line[], { record = true } = {}) {
    const p = pageRef.current;
    if (!p) return;
    if (record) {
      history.current.push(p.lines);
      if (history.current.length > 100) history.current.shift();
    }
    const next = { ...p, lines: sortLines(lines) };
    pageRef.current = next;
    setPage(next);
    dirty.current = true;
    if (save.kind !== "error" || !save.conflict) setSave({ kind: "pending" });
    scheduleSave();
  }

  function undo() {
    const prev = history.current.pop();
    if (!prev) { toast.show("אין מה לבטל."); return; }
    lastEdited.current = null;
    change(prev, { record: false });
    if (!prev.some((l) => l.id === activeId)) setActiveId(prev[0]?.id ?? null);
    toast.show("בוטל.");
  }

  // ---------------------------------------------------------------- line actions
  const lines = page?.lines ?? [];
  const idx = lines.findIndex((l) => l.id === activeId);
  const active = idx >= 0 ? lines[idx] : null;

  const focusField = (select?: [number, number]) => requestAnimationFrame(() => {
    field.current?.focus({ preventScroll: true });
    if (select) field.current?.setSelectionRange(select[0], select[1]);
  });
  function go(i: number) {
    if (!lines.length) return;
    const j = Math.max(0, Math.min(lines.length - 1, i));
    setActiveId(lines[j].id);
    lastEdited.current = null;
    focusField();
  }
  const update = (id: string, patch: Partial<Line>, record = true) =>
    change(lines.map((l) => (l.id === id ? { ...l, ...patch } : l)), { record });

  function editText(text: string) {
    if (!active) return;
    // One undo step per line edited, not per keystroke (the text field has its own undo for that).
    const first = lastEdited.current !== active.id;
    lastEdited.current = active.id;
    update(active.id, { text }, first);
  }
  function approve() {
    if (!active) return;
    const text = active.text.replace(/\s+/g, " ").trim();
    if (!text) { toast.show("שורה ריקה לא מאושרת. הקלד את מה שכתוב, או מחק את השורה."); return; }
    update(active.id, { text, status: "approved" });
    if (idx < lines.length - 1) go(idx + 1);
    else toast.show("זו השורה האחרונה בעמוד.");
  }
  /** To the next line (after this one, wrapping) with a word the engine was unsure of,
   *  with that word selected, so typing replaces it. */
  function nextDoubt() {
    if (!lines.length) return;
    for (let k = 1; k <= lines.length; k++) {
      const l = lines[(idx + k + lines.length) % lines.length];
      const span = OUTSIDE_TEXT.includes(l.region) ? null : firstDoubtSpan(l, page?.doubt);
      if (span) {
        setActiveId(l.id);
        lastEdited.current = null;
        focusField(span);
        return;
      }
    }
    toast.show(pending.length ? "אין עוד מילים מסופקות בעמוד. אפשר לקרוא את השאר ולאשר את העמוד." : "כל השורות בעמוד מאושרות.");
  }

  function approvePage() {
    const ok = lines.map((l) => (l.status !== "approved" && l.text.trim() && !OUTSIDE_TEXT.includes(l.region)
      ? { ...l, text: l.text.replace(/\s+/g, " ").trim(), status: "approved" as const } : l));
    const n = ok.filter((l, i) => l.status !== lines[i].status).length;
    setConfirmPage(false);
    if (!n) { toast.show("אין שורות לאשר."); return; }
    change(ok);
    const empty = lines.filter((l) => l.status !== "approved" && !l.text.trim() && !OUTSIDE_TEXT.includes(l.region)).length;
    toast.show(`אושרו ${n} שורות.${empty ? ` ${empty} שורות ריקות לא אושרו.` : ""} Ctrl+Z מבטל.`, 6000);
  }

  function leaveUnsure() {
    if (!active) return;
    if (active.status === "approved") update(active.id, { status: "pending" });
    if (idx < lines.length - 1) go(idx + 1);
    toast.show("השורה נשארה לא מאושרת, ולא תיכנס לאימון.");
  }
  function remove() {
    if (!active) return;
    const next = lines[idx + 1] ?? lines[idx - 1] ?? null;
    change(lines.filter((l) => l.id !== active.id));
    setActiveId(next?.id ?? null);
    toast.show("השורה נמחקה. Ctrl+Z מחזיר אותה.");
  }
  function setRegion(region: Region) { if (active) update(active.id, { region }); }

  function startDrawing() {
    setMode("side");
    setDrawing([]);
    toast.show("לחץ בסריקה על תחילת השורה החסרה ואחר כך על סופה, על קו הכתיבה.", 6000);
  }
  function addPoint(p: Point) {
    if (!drawing || !page) return;
    const pt = clampPoint(p, page.image.width, page.image.height);
    if (drawing.length === 0) { setDrawing([pt]); return; }
    const geo = drawnLine(drawing[0], pt, lines);
    const fit = (ps: Point[]) => ps.map((q) => clampPoint(q, page.image.width, page.image.height));
    const line: Line = {
      id: newLineId(), order: active ? active.order + 0.5 : lines.length, region: "main",
      baseline: fit(geo.baseline), boundary: fit(geo.boundary), text: "", words: [], engine_text: "",
      llm: null, source: "manual", status: "pending", model_version: null,
    };
    change([...lines, line]);
    setDrawing(null);
    setActiveId(line.id);
    focusField();
    toast.show("נוספה שורה. הקלד את מה שכתוב בה ואשר.");
  }

  // ---------------------------------------------------------------- fixing the lines
  /** Two lines the engine cut apart become one. What the engine read is kept (the engine
   *  takes it from the two originals); an undo brings the two back. */
  /** Pieces of one line (in reading order) as one line. */
  function joined(pieces: Line[]): Line {
    const geo = pieces.slice(1).reduce((g, p) => mergedGeometry({ ...pieces[0], ...g }, p),
                                       { baseline: pieces[0].baseline, boundary: pieces[0].boundary });
    return {
      id: newLineId(), order: Math.min(...pieces.map((p) => p.order)), region: pieces[0].region,
      baseline: geo.baseline, boundary: geo.boundary, text: pieces.map((p) => p.text).filter((t) => t.trim()).join(" "),
      words: pieces.flatMap((p) => p.words), engine_text: pieces.map((p) => p.engine_text).filter(Boolean).join(" "),
      llm: null, source: pieces.every((p) => p.source === "engine") ? "engine" : "manual",
      status: "pending", model_version: pieces[0].model_version, derived_from: pieces.map((p) => p.id),
    };
  }
  function mergeWith(otherId: string) {
    setTool(null);
    if (!active || otherId === active.id) return;
    const other = lines.find((l) => l.id === otherId);
    if (!other) return;
    const pair = readingPair(active, other);
    const merged = joined(pair);
    change([...lines.filter((l) => l.id !== pair[0].id && l.id !== pair[1].id), merged]);
    setActiveId(merged.id);
    focusField();
    toast.show("השורות אוחדו. בדוק את הטקסט ואשר. Ctrl+Z מחזיר אותן.", 6000);
  }
  /** Lines cut by a window in the writing: join every such group into one line (one undo). */
  function mergeWindows(groups: string[][]) {
    if (!groups.length) return;
    const byId = new Map(lines.map((l) => [l.id, l]));
    const gone = new Set(groups.flat());
    const made = groups.map((g) => joined(g.map((id) => byId.get(id)!).filter(Boolean)));
    change([...lines.filter((l) => !gone.has(l.id)), ...made]);
    const keep = made.find((m) => m.derived_from!.includes(activeId ?? "")) ?? made[0];
    setActiveId(keep.id);
    focusField();
    toast.show(groups.length === 1 ? "השורה אוחדה לשורה אחת. Ctrl+Z מחזיר את החלקים." : `${groups.length} שורות אוחדו, כל אחת לשורה אחת. Ctrl+Z מחזיר את החלקים.`, 6000);
  }
  function mergeNext() {
    const next = lines[idx + 1];
    if (!next) { toast.show("זו השורה האחרונה בעמוד."); return; }
    mergeWith(next.id);
  }
  /** Cut the active line in two at the clicked point (image x). */
  function splitAt(p: Point) {
    setTool(null);
    if (!active || !page) return;
    const geo = splitGeometry(active, p[0]);
    if (!geo) { toast.show("לחץ בתוך השורה המסומנת, לא קרוב מדי לקצה שלה."); return; }
    const [rightText, leftText] = splitText(active, p[0]);
    const piece = (g: { baseline: Point[]; boundary: Point[] }, text: string, order: number): Line => ({
      id: newLineId(), order, region: active.region, baseline: g.baseline, boundary: g.boundary, text,
      words: [], engine_text: "", llm: null, source: active.source, status: "pending",
      model_version: active.model_version, derived_from: [active.id],
    });
    const right = piece(geo.right, rightText, active.order), left = piece(geo.left, leftText, active.order + 0.5);
    change([...lines.filter((l) => l.id !== active.id), right, left]);
    setActiveId(right.id);
    focusField();
    toast.show("השורה פוצלה לשתיים. בדוק את הטקסט של כל חלק. Ctrl+Z מבטל.", 6000);
  }
  function startTool(t: "merge" | "split") {
    if (t === "split") setMode("side");
    setDrawing(null);
    setBoxEdit(null);
    setTool(t);
  }
  function startBox() {
    if (!active) return;
    setMode("side");
    setDrawing(null);
    setTool(null);
    const b = lineBox(active);
    setBoxEdit({ id: active.id, box: [Math.round(b.x), Math.round(b.y), Math.round(b.x + b.w), Math.round(b.y + b.h)] });
  }
  async function saveBox() {
    if (!boxEdit || boxBusy) return;
    setBoxBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      const rev = pageRef.current!.revision;
      const { job_id } = await rereadLineBox(slug, pageNo, boxEdit.id, rev, boxEdit.box);
      const r = await waitForJob<{ status: string; revision: number; line?: Line }>(job_id);
      if (r.status === "conflict" || !r.line) {
        toast.show("העמוד השתנה בינתיים ממקום אחר. טוען אותו מחדש; נסה שוב.", 6000);
        await reload();
        return;
      }
      const p = pageRef.current!;
      const next = { ...p, revision: r.revision, lines: p.lines.map((l) => (l.id === r.line!.id ? r.line! : l)) };
      pageRef.current = next;
      setPage(next);
      history.current = []; // the new box is stored in the engine; an undo could not bring the old one back
      setBoxEdit(null);
      toast.show(r.line.engine_text ? `השורה נקראה מחדש: ${r.line.engine_text}` : "השורה נשמרה, אבל המנוע לא קרא בה מילים.", 7000);
      focusField();
    } catch (e) {
      toast.show(`הקריאה מחדש נכשלה: ${(e as Error).message}`, 7000);
    } finally {
      setBoxBusy(false);
    }
  }
  function setLayoutChecked(on: boolean) {
    const p = pageRef.current;
    if (!p) return;
    const next = { ...p, layout_checked: on };
    pageRef.current = next;
    setPage(next);
    dirty.current = true;
    setSave({ kind: "pending" });
    scheduleSave();
  }
  const pickLine = (id: string) => {
    if (tool === "merge") { mergeWith(id); return; }
    setActiveId(id); lastEdited.current = null; focusField();
  };

  // ---------------------------------------------------------------- keyboard
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  keys.current = (e: KeyboardEvent) => {
    if (trainOpen || searchOpen !== null) return;
    if (keysOpen) { if (e.key === "Escape") setKeysOpen(false); return; }
    const inField = (e.target as HTMLElement)?.id === "line-field";
    if (e.key === "Escape" && drawing) { setDrawing(null); toast.show("ההוספה בוטלה."); return; }
    if (e.key === "Escape" && tool) { setTool(null); return; }
    if (e.key === "Escape" && boxEdit && !boxBusy) { setBoxEdit(null); return; }
    if (e.altKey && e.key === "ArrowDown") { e.preventDefault(); go(idx + 1); return; }
    if (e.altKey && e.key === "ArrowUp") { e.preventDefault(); go(idx - 1); return; }
    if (e.altKey && e.code === "Digit1") { e.preventDefault(); approve(); return; }
    if (e.altKey && e.code === "Digit2") { e.preventDefault(); leaveUnsure(); return; }
    if (e.altKey && e.code === "Digit3") { e.preventDefault(); nextDoubt(); return; }
    if (e.altKey && e.code === "KeyF") { e.preventDefault(); openSearch(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey && !inField) { e.preventDefault(); undo(); return; }
    if (e.key === "Enter" && inField && !e.isComposing) { e.preventDefault(); approve(); }
    if (e.key === "?" && !inField && !(e.target instanceof HTMLInputElement) && !(e.target instanceof HTMLTextAreaElement)) { e.preventDefault(); setKeysOpen(true); }
  };
  useEffect(() => {
    const h = (e: KeyboardEvent) => keys.current(e);
    addEventListener("keydown", h);
    return () => removeEventListener("keydown", h);
  }, []);

  function openSearch() {
    const f = field.current;
    const sel = f && document.activeElement === f && f.selectionStart !== f.selectionEnd
      ? f.value.slice(f.selectionStart ?? 0, f.selectionEnd ?? 0).trim() : "";
    setSearchOpen(sel);
  }

  function switchMode(m: Mode) {
    setMode(m);
    try { localStorage.setItem("maatik-mode", m); } catch { /* no storage */ }
  }

  // ---------------------------------------------------------------- render
  const approved = lines.filter((l) => l.status === "approved").length;
  const pending = lines.filter((l) => l.status !== "approved" && !OUTSIDE_TEXT.includes(l.region));
  const pendingDoubt = pending.filter((l) => wordMarks(l, page?.doubt).length > 0).length;
  useScrollSync(listBox, scanBox, lines, page?.image.width ?? 1, together && mode === "side");
  const modelDiffers = lines.filter((l) => l.source === "engine" && l.engine_text && l.engine_text !== l.text).length;
  const pos = pages.indexOf(pageNo);
  const prevPage = pos > 0 ? pages[pos - 1] : null;
  const nextPage = pos >= 0 && pos < pages.length - 1 ? pages[pos + 1] : null;
  const label = manuscript.page_labels[String(pageNo)];
  const isTest = manuscript.split?.test.includes(pageNo) ?? false;
  const kinds = useMemo(() => columnKinds(lines), [lines]);
  const twoColumns = [...kinds.values()].includes("L") && [...kinds.values()].includes("R");
  // Lines cut in pieces by a window in the writing (a gap inside the line).
  const windows = useMemo(() => (page ? windowGroups(lines, page.image.width) : []), [lines, page]);
  const activeWindow = windows.find((g) => g.includes(activeId ?? "")) ?? null;
  const windowHint = activeWindow && {
    numbers: activeWindow.map((id) => lines.findIndex((l) => l.id === id) + 1),
    onMerge: () => mergeWindows([activeWindow]),
  };
  const windowsBanner = windows.length > 0 && (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="status">
      <span className="min-w-0 flex-[1_1_260px]">
        {windows.length === 1 ? "שורה אחת בעמוד הזה נחתכה לחלקים" : <><span className="num">{windows.length}</span> שורות בעמוד הזה נחתכו לחלקים</>}
        {" "}בגלל חלון בכתב (רווח באמצע השורה): שורות{" "}
        <span className="num">{windows.map((g) => g.map((id) => lines.findIndex((l) => l.id === id) + 1).join("+")).join(", ")}</span>.
      </span>
      <button className="btn" onClick={() => mergeWindows(windows)}><Combine {...ICON} /> {windows.length === 1 ? "אחד לשורה אחת" : "אחד כל אחת לשורה אחת"}</button>
    </div>
  );

  const crumbs = (
    <>
      <Link href={`/m/${slug}`} className="font-medium text-ink">{manuscript.name ?? slug}</Link>
      <span className="inline-flex items-center gap-1">
        {prevPage ? <Link href={`/m/${slug}/p/${prevPage}`} className="btn btn-quiet btn-icon" aria-label="לעמוד הקודם"><ChevronRight {...ICON} /></Link>
                  : <span className="btn btn-quiet btn-icon opacity-30" aria-hidden><ChevronRight {...ICON} /></span>}
        <span className="num">עמוד {pageNo} מתוך {pages.length}{label ? ` · ${label}` : ""}</span>
        {nextPage ? <Link href={`/m/${slug}/p/${nextPage}`} className="btn btn-quiet btn-icon" aria-label="לעמוד הבא"><ChevronLeft {...ICON} /></Link>
                  : <span className="btn btn-quiet btn-icon opacity-30" aria-hidden><ChevronLeft {...ICON} /></span>}
      </span>
      {page && <span className="num">אושרו {approved} מתוך {lines.length} שורות</span>}
      {isTest && <span className="chip chip-test" title="עמוד בדיקה: לא נכנס לאימון, משמש למדידה">עמוד בדיקה</span>}
      <SaveBadge state={save} onRetry={() => { setSave({ kind: "pending" }); void doSave(); }} />
    </>
  );

  return (
    <DoubtContext.Provider value={page?.doubt}>
    <div className={`flex min-h-dvh flex-col ${mode === "side" ? "lg:h-dvh" : ""}`}>
      <TopBar crumbs={crumbs} user={user}>
        <div className="flex" role="group" aria-label="תצוגה">
          {(["side", "lines"] as Mode[]).map((m) => (
            <button key={m} className={`btn min-h-10 ${mode === m ? "border-2 border-accent bg-accent-tint" : ""} ${m === "side" ? "rounded-e-none" : "rounded-s-none border-s-0"}`}
                    aria-pressed={mode === m} onClick={() => switchMode(m)}>
              {m === "side" ? "צד מול צד" : "שורה מעל שורה"}
            </button>
          ))}
        </div>
        <button className="btn" onClick={openSearch} title="Alt+F"><Search {...ICON} /> חיפוש והחלפה</button>
        <button className="btn" onClick={() => setKeysOpen(true)} title="?"><Keyboard {...ICON} /> קיצורי מקלדת</button>
        <a className="link" href={exportUrl(slug, "docx")} title="כל כתב היד, עם כותרת לכל דף">ייצוא ל-Word</a>
        <TrainButton slug={slug} onOpenChange={(o) => { setTrainOpen(o); if (!o) focusField(); }}
                     onFinished={(t) => toast.show(t.job?.status === "done"
                       ? (t.job.result?.metrics?.promoted ? `האימון הסתיים: ${t.job.result.metrics.version} טועה פחות והוחלפה לפעילה.` : "האימון הסתיים. הגרסה החדשה לא שיפרה, והקודמת נשארה.")
                       : "האימון נכשל. פתח את \"שפר את המודל\" לפרטים.", 8000)} />
      </TopBar>

      {save.kind === "error" && (
        <div className="gutter flex flex-wrap items-center gap-3 border-b border-danger bg-surface py-3" role="alert">
          <span className="text-danger">{save.message}</span>
          {save.conflict
            ? <button className="btn" onClick={() => { try { localStorage.removeItem(draftKey); } catch { /* */ } location.reload(); }}>טען את הגרסה השמורה (השינויים שלי יימחקו)</button>
            : <button className="btn" onClick={() => void doSave()}>נסה לשמור שוב</button>}
        </div>
      )}

      {loadError && <main className="gutter py-10"><p className="border border-line bg-surface p-4">לא הצלחתי לטעון את העמוד: {loadError}</p></main>}
      {!page && !loadError && <main className="gutter py-10 text-muted">טוען את העמוד…</main>}

      {page && mode === "side" && (
        <main className="gutter grid min-h-0 flex-1 grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] gap-7 py-5 max-lg:grid-cols-1 lg:grid-rows-[minmax(0,1fr)]">
          <section className="flex min-h-0 min-w-0 flex-col gap-3 max-lg:h-[48dvh]" aria-label="הסריקה">
            <div className="flex flex-wrap items-center gap-2">
              <span className="subtitle">הסריקה</span>
              <span className="flex-1" />
              <label className="inline-flex items-center gap-2 text-[15px]" title="לקריאה בלבד. הזיהוי והאימון תמיד על הסריקה עצמה.">
                תצוגה
                <select className="border border-line bg-surface px-2 py-0.5 text-[15px] text-ink" value={view}
                        onChange={(e) => changeView(e.target.value as ScanFilter)}>
                  {(Object.keys(VIEW_LABEL) as ScanFilter[]).map((v) => <option key={v} value={v}>{VIEW_LABEL[v]}</option>)}
                </select>
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={showOrder} onChange={(e) => { setShowOrder(e.target.checked); try { localStorage.setItem("maatik-show-order", e.target.checked ? "1" : "0"); } catch { /* no storage */ } }} />
                מספרי שורות (סדר קריאה)
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px] max-lg:hidden" title="גלילה בתעתוק מזיזה גם את הסריקה, ולהפך">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={together}
                       onChange={(e) => { setTogether(e.target.checked); try { localStorage.setItem("maatik-scroll-together", e.target.checked ? "1" : "0"); } catch { /* */ } }} />
                גלילה משותפת
              </label>
              <button className="btn btn-icon" onClick={() => setZoom((z) => Math.max(1, z - 0.5))} aria-label="הקטן" disabled={zoom <= 1}><ZoomOut {...ICON} /></button>
              <span className="num eyebrow w-12 text-center">{Math.round(zoom * 100)}%</span>
              <button className="btn btn-icon" onClick={() => setZoom((z) => Math.min(3, z + 0.5))} aria-label="הגדל" disabled={zoom >= 3}><ZoomIn {...ICON} /></button>
            </div>
            {tool && (
              <div className="flex flex-wrap items-center gap-3 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="status">
                <span>{tool === "merge"
                  ? "לחץ על השורה שצריך לאחד עם השורה המסומנת, בסריקה או ברשימה."
                  : "לחץ בסריקה על המקום בשורה המסומנת שבו צריך לחתוך אותה."}</span>
                <button className="link" onClick={() => setTool(null)}>ביטול</button>
              </div>
            )}
            {boxEdit && (
              <div className="flex flex-wrap items-center gap-3 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="status">
                <span className="min-w-0 flex-[1_1_260px]">
                  {boxBusy ? "קורא את השורה מחדש עם המודל של כתב היד…"
                    : "גרור את הקצוות או הפינות של המסגרת כך שכל השורה בתוכה, ורק היא. הגדלה עוזרת לדייק; החצים מזיזים קצה שנבחר."}
                </span>
                <button className="btn btn-primary" onClick={saveBox} disabled={boxBusy}><Check {...ICON} /> {boxBusy ? "קורא…" : "שמור וקרא את השורה מחדש"}</button>
                <button className="link" onClick={() => setBoxEdit(null)} disabled={boxBusy}>ביטול</button>
              </div>
            )}
            {drawing && (
              <div className="flex flex-wrap items-center gap-3 border border-accent bg-accent-tint px-3 py-2 text-[15px]">
                <span>{drawing.length === 0 ? "לחץ על תחילת השורה החסרה, על קו הכתיבה." : "עכשיו לחץ על סוף השורה."}</span>
                <button className="link" onClick={() => setDrawing(null)}>ביטול</button>
              </div>
            )}
            <ScanView src={scanSrc} width={page.image.width} height={page.image.height} lines={lines}
                      activeId={activeId} zoom={zoom} showOrder={showOrder} drawing={drawing ?? (tool === "split" ? [] : null)} frameRef={scanBox}
                      onPick={pickLine} onPoint={(pt) => (tool === "split" ? splitAt(pt) : addPoint(pt))}
                      box={boxEdit && boxEdit.id === activeId ? boxEdit.box : null}
                      onBox={(b) => setBoxEdit((x) => (x ? { ...x, box: b } : x))} />
          </section>

          <section className="flex min-h-0 min-w-0 flex-col gap-3" aria-label="התעתוק">
            <div className="flex flex-wrap items-baseline gap-2">
              <span className="subtitle">התעתוק</span>
              {twoColumns && <span className="eyebrow">שני טורים: טור ימין נקרא לפני טור שמאל</span>}
              <span className="flex-1" />
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]" title="מה המודל קרא בעצמו, לפני ההגהה והתעתוק">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={showModel} onChange={(e) => changeShowModel(e.target.checked)} />
                הצג מה המודל קרא <span className="num eyebrow">({modelDiffers} שורות שונות)</span>
              </label>
            </div>
            {windowsBanner}
            <PageTools pending={pending.length} doubt={pendingDoubt} confirm={confirmPage}
                         onAsk={() => setConfirmPage(true)} onCancel={() => setConfirmPage(false)}
                         onApprove={approvePage} onNextDoubt={nextDoubt}
                         layoutChecked={!!page.layout_checked} onLayoutChecked={setLayoutChecked} />
            <LineList lines={lines} kinds={kinds} activeId={activeId} showModel={showModel} listRef={listBox}
                      onPick={pickLine}
                      editor={active && (
                        <LineEditor line={active} index={idx} total={lines.length} fieldRef={field} size={22}
                                    onText={editText} onApprove={approve} onUnsure={leaveUnsure} onPrev={() => go(idx - 1)}
                                    onMissing={startDrawing} onDelete={remove} onRegion={setRegion} onUndo={undo}
                                    onMergeNext={mergeNext} onMergePick={() => startTool("merge")} onSplit={() => startTool("split")} onBox={startBox} windowHint={windowHint} />
                      )} />
          </section>
        </main>
      )}

      {page && mode === "lines" && (
        <main className="gutter flex-1 py-5">
          <div className="mx-auto mb-3 grid max-w-[1000px] gap-3">
            <PageTools pending={pending.length} doubt={pendingDoubt} confirm={confirmPage}
                         onAsk={() => setConfirmPage(true)} onCancel={() => setConfirmPage(false)}
                         onApprove={approvePage} onNextDoubt={nextDoubt}
                         layoutChecked={!!page.layout_checked} onLayoutChecked={setLayoutChecked} />
          </div>
          {windowsBanner && <div className="mx-auto mb-3 max-w-[1000px]">{windowsBanner}</div>}
          <div className="mx-auto mb-3 flex max-w-[1000px] justify-end">
            <label className="inline-flex items-center gap-2 text-[15px]" title="לקריאה בלבד. הזיהוי והאימון תמיד על הסריקה עצמה.">
              תצוגת הסריקה
              <select className="border border-line bg-surface px-2 py-0.5 text-[15px] text-ink" value={view}
                      onChange={(e) => changeView(e.target.value as ScanFilter)}>
                {(Object.keys(VIEW_LABEL) as ScanFilter[]).map((v) => <option key={v} value={v}>{VIEW_LABEL[v]}</option>)}
              </select>
            </label>
          </div>
          <LineCards src={scanSrc} page={page} kinds={kinds} activeId={activeId}
                     onPick={pickLine}
                     editor={active && (
                       <LineEditor line={active} index={idx} total={lines.length} fieldRef={field} size={24} inCard
                                   onText={editText} onApprove={approve} onUnsure={leaveUnsure} onPrev={() => go(idx - 1)}
                                   onMissing={startDrawing} onDelete={remove} onRegion={setRegion} onUndo={undo}
                                    onMergeNext={mergeNext} onMergePick={() => startTool("merge")} onSplit={() => startTool("split")} onBox={startBox} windowHint={windowHint} />
                     )} />
        </main>
      )}

      {searchOpen !== null && (
        <SearchDialog slug={slug} pageNo={pageNo} initial={searchOpen} onClose={() => { setSearchOpen(null); focusField(); }}
                      beforeReplace={flush}
                      afterReplace={async (revs) => { if (String(pageNo) in revs) await reload(); }}
                      onPickHere={(id) => { setSearchOpen(null); setActiveId(id); lastEdited.current = null; focusField(); }} />
      )}
      {keysOpen && <KeysDialog onClose={() => { setKeysOpen(false); focusField(); }} />}
      <Toast state={toast} />
    </div>
    </DoubtContext.Provider>
  );
}

function SaveBadge({ state, onRetry }: { state: SaveState; onRetry: () => void }) {
  if (state.kind === "error") return <button className="link text-danger" onClick={onRetry}>לא נשמר</button>;
  const text = { saved: "נשמר", pending: "יישמר בעוד רגע", saving: "שומר…" }[state.kind];
  return <span aria-live="polite" className="text-muted">{text}</span>;
}

function LineList({ lines, kinds, activeId, onPick, editor, showModel, listRef }: {
  lines: Line[]; kinds: Map<string, "full" | "R" | "L">; activeId: string | null; showModel: boolean;
  listRef: React.MutableRefObject<HTMLDivElement | null>;
  onPick: (id: string) => void; editor: React.ReactNode;
}) {
  const list = listRef;
  useEffect(() => {
    const row = list.current?.querySelector<HTMLElement>(`[data-id="${activeId}"]`);
    if (!row || !list.current) return;
    const lt = list.current.getBoundingClientRect(), rt = row.getBoundingClientRect();
    if (list.current.scrollHeight > list.current.clientHeight && (rt.top < lt.top || rt.bottom > lt.bottom)) {
      list.current.scrollBy({ top: rt.top - lt.top - 60, behavior: "smooth" });
    } else if (list.current.scrollHeight <= list.current.clientHeight && (rt.top < 90 || rt.bottom > innerHeight)) {
      scrollBy({ top: rt.top - 140, behavior: "smooth" });
    }
  }, [activeId]);

  let prev: string | null = null;
  return (
    <div ref={list} className="min-h-0 flex-1 overflow-auto border-t border-line max-lg:overflow-visible">
      {lines.map((l, i) => {
        const k = kinds.get(l.id) ?? "full";
        const head = k !== prev && (k === "R" || k === "L") ? (k === "R" ? "טור ימין" : "טור שמאל")
          : k !== prev && k === "full" && (prev === "R" || prev === "L") ? "רוחב מלא" : null;
        prev = k;
        const on = l.id === activeId;
        return (
          <div key={l.id} data-id={l.id}>
            {head && <div className="sticky top-0 z-[1] border-b border-line bg-paper px-2 pb-1 pt-2.5 text-[15px] text-muted">{head}</div>}
            {on ? (
              <div className="grid grid-cols-[36px_minmax(0,1fr)] gap-3 border-b border-line bg-accent-tint px-2 py-2 max-sm:grid-cols-[24px_minmax(0,1fr)] max-sm:gap-2">
                <span className="num pt-1 text-end text-[15px] text-muted">{i + 1}</span>
                <div className="grid gap-3 pb-2">{editor}</div>
              </div>
            ) : (
              <button onClick={() => onPick(l.id)}
                      className={`grid w-full cursor-pointer grid-cols-[36px_minmax(0,1fr)_28px] items-baseline gap-3 border-b border-line px-2 py-1.5 text-start hover:bg-surface max-sm:grid-cols-[24px_minmax(0,1fr)_24px] max-sm:gap-2 ${l.status === "approved" ? "bg-[var(--approved-bg)] text-ink" : "text-muted"}`}>
                <span className="num text-end text-[15px] text-muted">{i + 1}</span>
                <span className="font-text text-[19px] leading-[33px] [overflow-wrap:anywhere]">
                  {l.region !== "main" && <span className="chip me-2 align-middle">{REGION_LABEL[l.region]}</span>}
                  <MarkedText line={l} />
                  {showModel && <ModelReading line={l} compact />}
                </span>
                <span className="self-center">
                  {l.status === "approved"
                    ? <span className="grid h-6 w-6 place-items-center rounded-full bg-accent text-accent-ink" title="מאושרת"><Check size={15} strokeWidth={2.5} aria-label="מאושרת" /></span>
                    : <span className="block h-6 w-6 rounded-full border-[1.5px] border-line-strong" title="עוד לא אושרה" aria-label="עוד לא אושרה" />}
                </span>
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function LineEditor({ line, index, total, fieldRef, size, inCard = false, onText, onApprove, onUnsure, onPrev, onMissing, onDelete, onRegion, onUndo, onMergeNext, onMergePick, onSplit, onBox, windowHint }: {
  line: Line; index: number; total: number; fieldRef: React.RefObject<HTMLTextAreaElement | null>; size: number; inCard?: boolean;
  onText: (t: string) => void; onApprove: () => void; onUnsure: () => void; onPrev: () => void;
  onMissing: () => void; onDelete: () => void; onRegion: (r: Region) => void; onUndo: () => void;
  onMergeNext: () => void; onMergePick: () => void; onSplit: () => void; onBox?: () => void;
  /** This line is one piece of a line cut by a window in the writing. */
  windowHint?: { numbers: number[]; onMerge: () => void } | null;
}) {
  // Grow the field to fit the whole line (also when the width changes).
  useLayoutEffect(() => {
    const el = fieldRef.current;
    if (!el) return;
    // scrollHeight leaves out the border (the 3px underline), so add it back.
    const fit = () => { el.style.height = "auto"; el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`; };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [fieldRef, line.text, size]);
  const marks = wordMarks(line, useContext(DoubtContext));
  const sure = marks.filter((m) => m.level === "high").map((m) => m.text);
  const check = marks.filter((m) => m.level === "check").map((m) => m.text);
  const next = Math.min(index + 2, total);
  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <label htmlFor="line-field" className="eyebrow">
          {inCard ? "התעתוק" : <>שורה <span className="num">{index + 1}</span></>}
          {line.source === "manual" ? " · נוספה ידנית" : ""}
        </label>
        {line.status === "approved" && <span className="chip chip-ok inline-flex items-center gap-1"><Check size={14} strokeWidth={2} aria-hidden="true" /> מאושרת</span>}
        <span className="flex-1" />
        <label className="eyebrow inline-flex items-center gap-2" title="כותרת, מספר עמוד ומילת קישור לא נכנסים לתעתוק הרציף">
          סוג השורה
          <select className="border border-line bg-surface px-2 py-0.5 text-[15px] text-ink" value={line.region}
                  onChange={(e) => onRegion(e.target.value as Region)}>
            {(Object.keys(REGION_LABEL) as Region[]).map((r) => <option key={r} value={r}>{REGION_LABEL[r]}</option>)}
          </select>
        </label>
      </div>
      {/* A text area that wraps and grows, so the whole line is always in view. A line has
          no line breaks: Enter approves (see the keyboard handler) and pasted breaks become spaces. */}
      <textarea id="line-field" ref={fieldRef} className="field field-wrap" dir="rtl" lang="he" autoComplete="off"
                spellCheck={false} rows={1}
                style={{ fontSize: size, lineHeight: `${Math.round(size * 1.5)}px` }}
                value={line.text} onChange={(e) => onText(e.target.value.replace(/\s*[\r\n]+\s*/g, " "))} />
      <ModelReading line={line} />
      {windowHint && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border border-line bg-surface px-3 py-2 text-[15px]">
          <span className="min-w-0 flex-[1_1_240px]">
            שורות <span className="num">{windowHint.numbers.join(" ו-")}</span> נראות כמו שורה אחת עם חלון באמצע (רווח בכתב).
          </span>
          <button className="btn" onClick={windowHint.onMerge}><Combine {...ICON} /> אחד לשורה אחת</button>
        </div>
      )}
      {marks.length > 0 && (
        <div className="grid gap-1 border border-line bg-surface px-4 py-3">
          {sure.length > 0 && (
            <p className="m-0">
              <b className="text-danger">כנראה שגוי:</b>{" "}
              {sure.map((w, i) => <span key={i}><span className="doubt-high font-text">{w}</span>{i < sure.length - 1 ? ", " : ""}</span>)}
            </p>
          )}
          {check.length > 0 && (
            <p className="m-0">
              <b>כדאי לבדוק:</b>{" "}
              {check.map((w, i) => <span key={i}><span className="doubt-word font-text">{w}</span>{i < check.length - 1 ? ", " : ""}</span>)}
            </p>
          )}
          <p className="eyebrow m-0">המילים מסומנות גם בסריקה, במסגרת.</p>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-primary btn-big max-sm:basis-full" onClick={onApprove}>
          <Check {...ICON} /> אשר והמשך לשורה <span className="num">{next}</span>
        </button>
        <button className="btn max-sm:flex-1" onClick={onUnsure} title="השורה נשארת לא מאושרת ולא תיכנס לאימון">קריאה מסופקת</button>
        <button className="btn max-sm:flex-1" onClick={onPrev} disabled={index === 0}>חזרה לשורה <span className="num">{Math.max(index, 1)}</span></button>
      </div>
      <div className="flex flex-wrap items-center gap-1">
        <button className="btn btn-quiet" onClick={onMissing}><Plus {...ICON} /> חסרה כאן שורה</button>
        <button className="btn btn-danger" onClick={onDelete}><Trash2 {...ICON} /> מחק שורה</button>
        <button className="btn btn-quiet" onClick={onUndo}><Undo2 {...ICON} /> בטל</button>
      </div>
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="תיקון זיהוי השורה">
        <span className="eyebrow me-1">השורה נחתכה לא נכון?</span>
        <button className="btn btn-quiet" onClick={onMergeNext} disabled={index >= total - 1} title="אחד את השורה המסומנת עם השורה שאחריה ברשימה">
          <Combine {...ICON} /> אחד עם הבאה
        </button>
        <button className="btn btn-quiet" onClick={onMergePick}><Combine {...ICON} /> אחד עם שורה שאבחר</button>
        <button className="btn btn-quiet" onClick={onSplit}><Scissors {...ICON} /> פצל לשתיים</button>
        {onBox && (
          <button className="btn btn-quiet" onClick={onBox} title="מילה בתחילת השורה או בסופה נשארה מחוץ לשורה? גרור את הקצוות בסריקה, והמנוע יקרא את השורה מחדש">
            <Crop {...ICON} /> התאם את גבולות השורה
          </button>
        )}
      </div>
    </>
  );
}

/** Page-wide actions: jump between the words the engine was unsure of, and approve what is left. */
function PageTools({ pending, doubt, confirm, onAsk, onCancel, onApprove, onNextDoubt, layoutChecked, onLayoutChecked }: {
  pending: number; doubt: number; confirm: boolean;
  onAsk: () => void; onCancel: () => void; onApprove: () => void; onNextDoubt: () => void;
  layoutChecked: boolean; onLayoutChecked: (on: boolean) => void;
}) {
  if (confirm) {
    return (
      <div className="flex flex-wrap items-center gap-3 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="alertdialog" aria-label="אישור העמוד">
        <span className="min-w-0 flex-1 basis-[280px]">
          לאשר את <span className="num">{pending}</span> השורות שנותרו בעמוד?
          {doubt > 0 && <> ב-<span className="num">{doubt}</span> מהן יש מילים שהמנוע לא בטוח בהן.</>}
          {" "}שורה מאושרת נכנסת לאימון, אז אשר רק אם קראת אותן מול הסריקה. כותרות, מספרי עמוד ומילות קישור לא נכללים.
        </span>
        <button className="btn btn-primary" onClick={onApprove} autoFocus>אשר <span className="num">{pending}</span> שורות</button>
        <button className="link" onClick={onCancel}>ביטול</button>
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button className="btn" onClick={onNextDoubt} disabled={doubt === 0} title="Alt+3">
        <SkipBack {...ICON} /> למילה המסופקת הבאה{doubt > 0 && <span className="num eyebrow">({doubt} שורות)</span>}
      </button>
      <button className="btn" onClick={onAsk} disabled={pending === 0}>
        <CheckCheck {...ICON} /> אשר את כל העמוד
      </button>
      <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]"
             title="סמן אחרי שתיקנת את השורות בעמוד: איחוד, פיצול, הוספה, מחיקה וסוגי שורות. עמודים כאלה ילמדו את מודל זיהוי השורות.">
        <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={layoutChecked}
               onChange={(e) => onLayoutChecked(e.target.checked)} />
        השורות בעמוד מזוהות נכון
      </label>
    </div>
  );
}

/** What the model read on its own, with the places where it differs from the line's text
 *  marked. Nothing when they are the same, or when the line was drawn by hand. */
function ModelReading({ line, compact = false }: { line: Line; compact?: boolean }) {
  if (line.source !== "engine" || !line.engine_text || line.engine_text === line.text) return null;
  const segs = diffSegments(line.engine_text, line.text);
  return (
    <span className={compact ? "block text-[16px] leading-7 text-muted" : "block text-[15px] leading-7 text-muted"}>
      <span className="me-2 font-[family-name:var(--font-ui)] text-[14px]">המודל קרא{line.model_version ? ` (${line.model_version.replace(/^base:/, "בסיס ")})` : ""}:</span>
      <span className="font-text text-[18px] text-ink">
        {segs.map((sg, i) => sg.t === "same" ? <span key={i}>{sg.hyp}</span>
          : sg.hyp ? <mark key={i} className="bg-transparent text-danger [border-block-end:2px_solid_var(--danger)]">{sg.hyp}</mark>
          : <span key={i} className="mx-px inline-block w-[3px] bg-danger align-middle" style={{ height: "1em" }} title="כאן המודל השמיט" />)}
      </span>
    </span>
  );
}

const KEYS: [string[][], string][] = [
  [[["Enter"]], "אשר את השורה ועבור לבאה"],
  [[["Alt", "↓"], ["Alt", "↑"]], "לשורה הבאה / הקודמת"],
  [[["Alt", "1"]], "אשר את השורה"],
  [[["Alt", "2"]], "קריאה מסופקת (השורה נשארת לא מאושרת)"],
  [[["Alt", "3"]], "למילה המסופקת הבאה"],
  [[["Alt", "F"]], "חיפוש והחלפה בכל כתב היד"],
  [[["Ctrl", "Z"]], "בטל את הפעולה האחרונה (מחוץ לשדה העריכה)"],
  [[["Esc"]], "בטל כלי פתוח (איחוד, פיצול, גבולות שורה, הוספת שורה)"],
  [[["←"], ["→"], ["↑"], ["↓"]], "בגבולות שורה: הזז את הידית שנבחרה (עם Shift: צעד גדול)"],
  [[["?"]], "החלון הזה"],
];

/** Every keyboard shortcut of the editor, in one place (opened from the top bar or with ?). */
function KeysDialog({ onClose }: { onClose: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => { close.current?.focus(); }, []);
  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="dialog max-w-[620px]" role="dialog" aria-modal="true" aria-labelledby="keys-title">
        <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 max-sm:px-4">
          <h2 id="keys-title" className="title m-0 flex-1">קיצורי מקלדת</h2>
          <button ref={close} className="btn btn-icon" onClick={onClose} aria-label="סגור"><X {...ICON} /></button>
        </header>
        <table className="kbd m-0 w-full border-collapse px-7 text-[16px]">
          <tbody>
            {KEYS.map(([combos, what]) => (
              <tr key={what} className="border-b border-line last:border-0">
                <td className="whitespace-nowrap py-2.5 pe-4 ps-7 align-top max-sm:ps-4">
                  {combos.map((keys, i) => (
                    <span key={i}>{i > 0 && " / "}<span dir="ltr">{keys.map((k, j) => <span key={j}>{j > 0 && "+"}<kbd>{k}</kbd></span>)}</span></span>
                  ))}
                </td>
                <td className="py-2.5 pe-7 max-sm:pe-4">{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
