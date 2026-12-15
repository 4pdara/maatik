"use client";

import Link from "next/link";
import { useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ListChecks, ScanLine, ScanSearch, Sparkles, Check, CheckCheck, ChevronDown, ClipboardPaste, Eraser, PenLine, ChevronLeft, ChevronRight, BookPlus, CircleHelp, Combine, Crop, ListOrdered, Download, Eye, FileText, Keyboard, MoreHorizontal, Plus, Scissors, Search, SkipBack, Tag, Trash2, X, ZoomIn, ZoomOut, Undo2 } from "lucide-react";
import { PAGE_OFF_LINES, PAGE_OFF_SHARE, suspectPlacement } from "@/lib/placement";
import { addToDictionary, cutAndReadLines, decideReview, EngineError, exportUrl, getPage, getReview, imageUrl, markTranscription, newLineId, pastePageTranscription, readSideways, realignPage, recognizePage, rereadLineBox, savePage, waitForJob, type AssistantAction, type Review } from "@/lib/api";
import { hasTwoColumns, gutterX, isTwoColumns, pagesOfScan, addArea, clampPoint, columnGaps, columnOrder, inColumnOrder, movedBaselineEnd, removeArea, slantedFrame, columnKinds, drawnLine, lineBox, mergedGeometry, readingPair, splitGeometry, splitText, windowGroups } from "@/lib/geometry";
import { diffSegments } from "@/lib/diff";
import { alignScanToRow, useScrollSync } from "@/lib/scroll-sync";
import type { Line, Manuscript, Page, PageSummary, Point, Region } from "@/lib/types";
import { REGION_LABEL } from "@/lib/types";
import { DoubtContext, MarkedText, dictionaryOnly, fieldMarkClass, firstDoubtSpan, formOf, markClass, markLabel, wordMarks, type AiSuggestion, type DoubtMap } from "./doubt";
import { ScanView, boxOf, quadFrom, quadOf, type Quad } from "./ScanView";
import { LineCrop, StripScan, useLoadedImage, useNarrow } from "./StripView";
import { ToolBelt, ToolStrip, useBars, useToolbox, type Tool, type ToolGroup } from "./Toolbox";
import { createPortal } from "react-dom";
import { LAST_KEY } from "./MobileNav";
import { Sheet } from "./MobileMenu";
import { Modal } from "./Modal";
import { canRunCostly } from "@/lib/roles";
import { AssistantDialog } from "./Assistant";
import { ReviewDialog } from "./ReviewDialog";
import { SearchDialog } from "./SearchDialog";
import { TopBar, type BarUser } from "./TopBar";
import { TrainButton } from "./TrainButton";
import { Toast, useToast } from "./Toast";

/** "strip": one line at a time, the field inside the scan strip (the default).
 *  "side": the whole scan beside the list of lines (also where lines are drawn, split and boxed). */
type Mode = "strip" | "side";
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
  slug: string; pageNo: number; manuscript: Manuscript; pages: PageSummary[]; user?: BarUser | null;
}) {
  const [page, setPage] = useState<Page | null>(null);
  // The words of the dictionary seen on this page (and those added here): never marked.
  const [known, setKnown] = useState<Set<string>>(() => new Set());
  // The AI review of this page (its last check): the corrections still offered are marked in
  // the lines themselves, beside the dictionary's marks (the owner, 15.12.2026).
  const [aiReview, setAiReview] = useState<Review | null>(null);
  useEffect(() => {
    let alive = true;
    setAiReview(null);
    getReview(slug, pageNo).then((r) => { if (alive) setAiReview(r); }).catch(() => { /* no check yet */ });
    return () => { alive = false; };
  }, [slug, pageNo]);
  const aiMap = useMemo(() => {
    const m = new Map<string, AiSuggestion[]>();
    for (const it of aiReview?.items ?? []) if (it.status === "suggested") m.set(it.line_id, [...(m.get(it.line_id) ?? []), it]);
    return m;
  }, [aiReview]);
  const doubtMap: DoubtMap = useMemo(() => (page ? { marks: page.doubt, known, ai: aiMap } : undefined), [page?.doubt, known, aiMap]); // eslint-disable-line react-hooks/exhaustive-deps
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("strip");
  // The size of the transcription in the line view's field (remembered).
  const [fsize, setFsize] = useState(30);
  const [panelTab, setPanelTab] = useState<"text" | "scan">("text");
  // On a phone, "the whole page" opens as a sheet from the bottom.
  const [pageSheet, setPageSheet] = useState(false);
  const [zoom, setZoom] = useState(1);
  // Line numbers on the scan: on unless the person turned them off (remembered).
  const [showOrder, setShowOrder] = useState(true);
  // The frames and doubt marks drawn on the scan (off: the writing is seen as it is).
  const [showMarks, setShowMarks] = useState(true);
  useEffect(() => { try { if (localStorage.getItem("maatik-show-marks") === "0") setShowMarks(false); } catch { /* no storage */ } }, []);
  const changeMarks = (on: boolean) => { setShowMarks(on); try { localStorage.setItem("maatik-show-marks", on ? "1" : "0"); } catch { /* no storage */ } };
  /** The size of the line numbers on the scan (the person's choice, kept in the browser). */
  const [ordSize, setOrdSize] = useState<"s" | "m" | "l">("m");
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
  const [tool, setTool] = useState<"merge" | "split" | "order" | null>(null);
  /** Putting lines in order by clicking them: the line the new order continues from (null: the
   *  top of the page), and the lines clicked so far, in order. */
  const [orderFrom, setOrderFrom] = useState<string | null>(null);
  const [placed, setPlaced] = useState<string[]>([]);
  /** After the lines were put in order on a manuscript with an uploaded transcription: offer
   *  to split the transcription over them again (it was split in the old order). */
  const [realignAsk, setRealignAsk] = useState<boolean | "added">(false);
  const [realignBusy, setRealignBusy] = useState(false);
  /** "Paste this page's transcription": the window, and what is typed in it. */
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [pasteBusy, setPasteBusy] = useState(false);
  /** Where the transcription starts and ends, as the person marked it (for the next split). */
  const [spanMarks, setSpanMarks] = useState(manuscript.transcription_marks ?? {});
  // Changing the active line's box on the scan; the engine then reads that line again.
  /** Changing the active line's frame: four corners (box), or, once the person drew an area onto
   *  it, the line's outline with that area (outline); draw: drawing is on. */
  const [boxEdit, setBoxEdit] = useState<{
    id: string; box: Quad; start: Quad; outline?: Point[]; draw?: "add" | "remove";
    /** "line": the ends of the baseline are moved and the engine cuts the line again around it
     *  (as the line finder does); "frame": the frame is shaped by hand. */
    kind: "line" | "frame"; bl?: Point[]; blStart?: Point[]; ends?: [Point | null, Point | null];
  } | null>(null);
  const [boxBusy, setBoxBusy] = useState(false);
  /** Lines the engine is cutting to the writing and reading now (added by hand, or split). */
  const [reading, setReading] = useState<string[]>([]);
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
  /** While the engine cuts and reads lines it writes the page itself: saves wait until its
   *  answer is in, so neither write overwrites the other. */
  const holdSave = useRef(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const draftKey = `maatik-draft-${slug}-${pageNo}`;

  // ---------------------------------------------------------------- load
  useEffect(() => {
    try { setMode(localStorage.getItem("maatik-mode") === "side" ? "side" : "strip"); } catch { /* no storage */ }
    try { const f = Number(localStorage.getItem("maatik-field-size")); if (f >= 22 && f <= 42) setFsize(f); } catch { /* no storage */ }
    try { const v = localStorage.getItem("maatik-view") as ScanFilter | null; if (v && v in VIEW_LABEL) setView(v); } catch { /* no storage */ }
    try { setShowModel(localStorage.getItem("maatik-show-model") === "1"); } catch { /* no storage */ }
    try { setTogether(localStorage.getItem("maatik-scroll-together") !== "0"); } catch { /* no storage */ }
    try { const z = localStorage.getItem("maatik-ord-size"); if (z === "s" || z === "m" || z === "l") setOrdSize(z); } catch { /* no storage */ }
    try { setShowOrder(localStorage.getItem("maatik-show-order") !== "0"); } catch { /* no storage */ }
  }, []);
  function changeShowModel(on: boolean) {
    setShowModel(on);
    try { localStorage.setItem("maatik-show-model", on ? "1" : "0"); } catch { /* no storage */ }
  }
  function changeFsize(d: number) {
    setFsize((f) => {
      const n = Math.max(22, Math.min(42, f + d));
      try { localStorage.setItem("maatik-field-size", String(n)); } catch { /* no storage */ }
      return n;
    });
  }
  function changeView(v: ScanFilter) {
    setView(v);
    try { localStorage.setItem("maatik-view", v); } catch { /* no storage */ }
  }
  const scanSrc = imageUrl(slug, pageNo, manuscript.numbering) + (view === "original" ? "" : `${manuscript.numbering ? "&" : "?"}filter=${view}`);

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
        setKnown(new Set(p.known_words ?? []));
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
    if (!p || inFlight.current || !dirty.current || holdSave.current) return;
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
    for (let i = 0; i < 3000 && holdSave.current; i++) await new Promise((ok) => setTimeout(ok, 100));
    if (dirty.current) await doSave();
    return !dirty.current && !inFlight.current;
  }

  /** Load the page again from the engine (after a change made elsewhere, e.g. a replace). */
  async function reload() {
    const p = await getPage(slug, pageNo);
    p.lines = sortLines(p.lines);
    pageRef.current = p;
    setPage(p);
    setKnown(new Set(p.known_words ?? []));
    history.current = [];
    lastEdited.current = null;
    setSave({ kind: "saved" });
    if (!p.lines.some((l) => l.id === activeId)) setActiveId(p.lines[0]?.id ?? null);
  }

  /** A correction the AI review offers on a word of the line, taken or turned down there. The
   *  engine puts it in (review/decide), as from the review's table: kept with the words it
   *  replaced, and it can be taken back there. Taking it does not approve the line. */
  const [aiBusy, setAiBusy] = useState(false);
  async function decideAi(s: AiSuggestion, take: boolean) {
    if (aiBusy) return;
    setAiBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      const p = await getPage(slug, pageNo);
      const r = await decideReview(slug, pageNo, p.revision, take ? [s.id] : [], take ? [] : [s.id]);
      setAiReview(r.review);
      if (take) {
        await reload();
        toast.show(r.result.missing.length ? `"${s.from}" כבר לא בשורה, ולכן התיקון לא נכנס.`
          : `"${s.from}" הוחלף ב"${s.to}". השורה עוד לא אושרה. ביטול: בטבלת בדיקת ה-AI.`, 6000);
      } else {
        toast.show(`ההצעה "${s.to}" נדחתה. אפשר להחזיר אותה בטבלת בדיקת ה-AI.`);
      }
    } catch (e) {
      toast.show(e instanceof EngineError && e.status === 409 ? "העמוד השתנה בינתיים. נסה שוב." : (e as Error).message);
    } finally {
      setAiBusy(false);
    }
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
    if (tool === "order") setPlaced((ps) => ps.slice(0, -1));
    if (!prev.some((l) => l.id === activeId)) setActiveId(prev[0]?.id ?? null);
    toast.show("בוטל.");
  }

  // ---------------------------------------------------------------- line actions
  const lines = page?.lines ?? [];
  const idx = lines.findIndex((l) => l.id === activeId);
  const active = idx >= 0 ? lines[idx] : null;

  /** Put the cursor in the field after moving to a line. On a touch screen only if the person
   *  was already typing (the keyboard is open), or asked for a word: otherwise moving between
   *  lines would open the phone's keyboard every time. */
  const focusField = (select?: [number, number]) => {
    const typing = document.activeElement === field.current;
    const touch = typeof matchMedia === "function" && matchMedia("(pointer: coarse)").matches;
    if (touch && !typing && !select) return;
    requestAnimationFrame(() => {
      field.current?.focus({ preventScroll: true });
      if (select) field.current?.setSelectionRange(select[0], select[1]);
    });
  };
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
  /** "הוסף למילון": the word is correct, the dictionary did not know it. It is not marked any
   *  more, on this page at once and on every page from now on; "בטל" takes it out again. */
  async function addWord(word: string) {
    const f = formOf(word);
    if (!f) return;
    setKnown((k) => new Set(k).add(f));
    try {
      await addToDictionary(f, slug);
      toast.show(`"${f}" נוסף למילון ולא יסומן יותר. אפשר להוציא אותו בעמוד "המילון" (עוד).`, 6000);
    } catch (e) {
      setKnown((k) => { const n = new Set(k); n.delete(f); return n; });
      toast.show(`"${f}" לא נוסף למילון: ${(e as Error).message}`);
    }
  }
  /** Alt+4: the marked word under the cursor (or the line's only marked word) to the dictionary. */
  function addWordAtCursor() {
    if (!active) return;
    const marks = dictionaryOnly(wordMarks(active, doubtMap));
    const at = field.current?.selectionStart ?? -1;
    const m = marks.find((x) => at >= x.start && at <= x.end) ?? (marks.length === 1 ? marks[0] : null);
    if (!m) { toast.show(marks.length ? "שים את הסמן על המילה המסומנת, ואז Alt+4." : "אין בשורה הזו מילה מסומנת."); return; }
    void addWord(m.text);
  }
  /** To the next line (after this one, wrapping) with a word the engine was unsure of,
   *  with that word selected, so typing replaces it. */
  function nextDoubt() {
    if (!lines.length) return;
    for (let k = 1; k <= lines.length; k++) {
      const l = lines[(idx + k + lines.length) % lines.length];
      const span = OUTSIDE_TEXT.includes(l.region) ? null : firstDoubtSpan(l, doubtMap);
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

  /** Choosing lines to approve together: a tick on each line in the list, Shift+click for a run. */
  const [picking, setPicking] = useState(false);
  const suspectIds = useMemo(() => lines.filter(suspectPlacement).map((l) => l.id), [lines]);
  // Several such lines on one page: the transcription has slipped here, not one stray line.
  const mainCount = useMemo(() => lines.filter((l) => l.region === "main").length, [lines]);
  const placementOff = suspectIds.length >= PAGE_OFF_LINES && suspectIds.length >= PAGE_OFF_SHARE * mainCount;
  // A line whose text looks like another line's is never offered as "likely right".
  const likelyIds = useMemo(() => lines.filter((l) => l.likely && l.status !== "approved" && l.text.trim() && !suspectPlacement(l)).map((l) => l.id), [lines]);
  // Lines the model is sure of (the owner, 14.12.2026): still as the engine read them, the doubt
  // check ran on them (its score weighs the lexicon, BEREL and a second model) and marked no word.
  // Never approved by themselves: they are only chosen, for a look and one approval (Ctrl+Z undoes).
  const sureIds = useMemo(() => lines.filter((l) => l.status !== "approved" && l.source === "engine" && !OUTSIDE_TEXT.includes(l.region)
    && l.text.trim() && l.text === l.engine_text && !l.unplaced && !suspectPlacement(l)
    && !!page?.doubt && l.id in page.doubt && page.doubt[l.id].length === 0 && !aiMap.get(l.id)?.length).map((l) => l.id), [lines, page?.doubt, aiMap]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const lastPicked = useRef<string | null>(null);
  function togglePick(id: string, range: boolean) {
    const anchor = lastPicked.current;  // read now: the update below runs later
    setPicked((cur) => {
      const next = new Set(cur);
      if (range && anchor) {
        const a = lines.findIndex((l) => l.id === anchor), b = lines.findIndex((l) => l.id === id);
        const [lo, hi] = a < b ? [a, b] : [b, a];
        lines.slice(lo, hi + 1).forEach((l) => next.add(l.id));
      } else if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    lastPicked.current = id;
  }
  function stopPicking() { setPicking(false); setPicked(new Set()); lastPicked.current = null; }
  /** Choose lines to approve together: the list of lines shows the ticks, so the page view opens. */
  function startPicking(ids: string[]) {
    if (mode !== "side") switchMode("side");
    setPicking(true); setPicked(new Set(ids));
  }
  function approvePicked() {
    const ok = lines.map((l) => (picked.has(l.id) && l.status !== "approved" && l.text.trim()
      ? { ...l, text: l.text.replace(/\s+/g, " ").trim(), status: "approved" as const } : l));
    const n = ok.filter((l, i) => l.status !== lines[i].status).length;
    const empty = lines.filter((l) => picked.has(l.id) && l.status !== "approved" && !l.text.trim()).length;
    if (n) change(ok);
    stopPicking();
    toast.show(n ? `${n === 1 ? "אושרה שורה אחת" : `אושרו ${n} שורות`}.${empty ? ` ${empty} שורות ריקות לא אושרו.` : ""} Ctrl+Z מבטל.`
      : "אין בין השורות שנבחרו שורות לאשר.", 6000);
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
    // Put where its place on the page puts it: inside a window or a column, not just after
    // the line that happened to be selected (Birdugo p10, 13.12.2026).
    change(placedByColumns(lines, [...lines, line], [line.id]));
    setDrawing(null);
    setActiveId(line.id);
    focusField();
    toast.show("נוספה שורה. המודל חותך אותה לפי הכתב וקורא אותה, וזה לוקח עד חצי דקה. אפשר להקליד בינתיים.", 8000);
    void cutAndRead([{ id: line.id, fill: true }], "added");
  }

  /** Lines made here (a missing line added with two clicks, or the pieces of a split line):
   *  saved first, then the engine cuts each to the writing around its baseline, as the line
   *  finder cuts, and reads it. Text typed meanwhile stays; "fill" lines whose text was not
   *  touched take what the engine read. */
  async function cutAndRead(items: { id: string; fill: boolean }[], what: "added" | "split") {
    if (!items.length) return;
    const ids = items.map((i) => i.id);
    setReading((r) => [...r, ...ids]);
    const one = what === "added" ? "השורה החדשה" : items.length === 2 ? "שני החלקים" : "החלקים";
    try {
      if (!(await flush())) { toast.show(`לא הצלחתי לשמור את העמוד, ולכן המודל לא קרא את ${one}. נסה "התאם את גבולות השורה" ב"עוד פעולות".`, 8000); return; }
      const p = pageRef.current!;
      const asked = items.map((i) => ({ ...i, line: p.lines.find((l) => l.id === i.id) })).filter((i) => i.line);
      if (!asked.length) return; // undone before it was saved
      const sent = new Map(asked.map((i) => [i.id, i.line!.text]));
      holdSave.current = true;
      const { job_id } = await cutAndReadLines(slug, pageNo, p.revision, asked.map((i) => ({ id: i.id, baseline: i.line!.baseline })));
      const r = await waitForJob<{ status: string; revision: number; lines?: Line[]; uncut?: string[] }>(job_id);
      if (r.status === "conflict" || !r.lines) {
        holdSave.current = false;
        toast.show("העמוד השתנה בינתיים ממקום אחר. טוען אותו מחדש.", 6000);
        await reload();
        return;
      }
      const got = new Map(r.lines.map((l) => [l.id, l]));
      const fill = new Map(asked.map((i) => [i.id, i.fill]));
      const cur = pageRef.current!;
      let differs = false;
      const merged = cur.lines.map((l) => {
        const n = got.get(l.id);
        if (!n) return l;
        const take = fill.get(l.id) && l.status !== "approved" && l.text === sent.get(l.id) && n.engine_text.trim() !== "";
        const m = { ...l, baseline: n.baseline, boundary: n.boundary, words: n.words, engine_text: n.engine_text,
                    model_version: n.model_version, text: take ? n.engine_text : l.text };
        if (m.text !== n.text || m.status !== n.status || m.region !== n.region) differs = true;
        return m;
      });
      const next = { ...cur, revision: r.revision, lines: merged };
      pageRef.current = next;
      setPage(next);
      holdSave.current = false;
      if (differs) dirty.current = true;
      if (dirty.current) { setSave({ kind: "pending" }); scheduleSave(0); }
      const uncut = (r.uncut ?? []).filter((i) => got.has(i)).length;
      const read = r.lines.filter((l) => l.engine_text.trim()).length;
      if (what === "added") {
        const n = r.lines[0];
        toast.show((uncut ? "לא הצלחתי לחתוך את השורה סביב הקו שסימנת, ולכן היא נקראה בתוך המסגרת שלה. " : "השורה נחתכה לפי הכתב. ")
          + (n.engine_text.trim() ? `המודל קרא: ${n.engine_text}` : "המודל לא קרא בה מילים. בדוק ב\"התאם את גבולות השורה\" שהיא מסומנת על הכתב."), 9000);
        if (manuscript.has_transcription) setRealignAsk("added");
      } else {
        toast.show(`${r.lines.length === 2 ? "שני החלקים" : `${r.lines.length} החלקים`} נחתכו לפי הכתב ונקראו מחדש`
          + (read < r.lines.length ? ` (ב-${r.lines.length - read} המודל לא קרא מילים)` : "")
          + (uncut ? `. ${uncut === 1 ? "חלק אחד לא נחתך ונקרא" : `${uncut} חלקים לא נחתכו ונקראו`} בתוך המסגרת שלו` : "") + ".", 8000);
      }
    } catch (e) {
      toast.show(`המודל לא הצליח לחתוך ולקרוא את ${one}: ${(e as Error).message}. אפשר להקליד, או לנסות שוב ב"התאם את גבולות השורה".`, 9000);
    } finally {
      if (holdSave.current) { holdSave.current = false; if (dirty.current) scheduleSave(0); }
      setReading((r) => r.filter((x) => !ids.includes(x)));
    }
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
    const next = placedByColumns(lines, [...lines.filter((l) => l.id !== active.id), right, left], [left.id]);
    change(next);
    setActiveId(right.id);
    // Each piece is cut to its own writing and read again; a piece whose text was still what
    // the engine read takes the new reading.
    const untouched = active.status !== "approved" && active.text === active.engine_text;
    void cutAndRead([{ id: right.id, fill: untouched }, { id: left.id, fill: untouched }], "split");
    focusField();
    const moved = next.find((l) => l.id === left.id)!.order !== next.find((l) => l.id === right.id)!.order + 1;
    toast.show(moved ? "השורה פוצלה לשתיים, והחלק השמאלי עבר לטור השמאלי. בדוק את הטקסט של כל חלק. Ctrl+Z מבטל."
      : "השורה פוצלה לשתיים. בדוק את הטקסט של כל חלק. Ctrl+Z מבטל.", 7000);
    if (moved && manuscript.has_transcription) setRealignAsk(true);
  }
  /** Writing that runs sideways along a margin, which the line finder leaves as specks: the
   *  engine reads the area turned and adds margin lines (nothing else on the page changes). */
  const [sidewaysBusy, setSidewaysBusy] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  // Who wrote this page (the owner, 14.12.2026: a file can hold several hands); the manuscript's
  // writer applies when the page has none of its own.
  const [pageWriters, setPageWriters] = useState<Record<string, string>>(manuscript.page_writers ?? {});
  const [writerOpen, setWriterOpen] = useState(false);
  const [writerDraft, setWriterDraft] = useState("");
  const pageWriter = pageWriters[String(pageNo)] ?? null;
  // Our writer finder's guess for this page (writers.py; not an AI service), asked for when the
  // page has no writer, or when the owner opens "the page's writer".
  type WriterGuess = { writer: string | null; closeness: "very" | "close" | "unknown" | "none"; note?: string;
    candidates: { writer: string; distance: number }[]; known_writers?: number };
  const [guessW, setGuessW] = useState<WriterGuess | null>(null);
  const askGuess = useCallback(async () => {
    try {
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/pages/${pageNo}/writer-guess`);
      if (r.ok) setGuessW(await r.json());
    } catch { /* no guess, nothing shown */ }
  }, [slug, pageNo]);
  useEffect(() => { setGuessW(null); if (!pageWriters[String(pageNo)] && !manuscript.writer) void askGuess(); }, [pageNo]); // eslint-disable-line react-hooks/exhaustive-deps
  async function saveWriter(name: string) {
    const r = await fetch(`/api/engine/v1/manuscripts/${slug}/meta`, { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page_writers: { [String(pageNo)]: name } }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { toast.show(typeof data.detail === "string" ? data.detail : "לא נשמר.", 6000); return; }
    setPageWriters(data.page_writers ?? {});
    setWriterOpen(false);
    toast.show(name.trim() ? `כותב העמוד: ${name.trim()}.` : "לעמוד אין כותב משלו; חל הכותב של כתב היד.");
  }
  // The AI tools (review, assistant) are open to every signed-in user, editors too (15.12.2026).
  const signedIn = user != null;
  // "Mark doubtful words" on this page (admins only, 15.12.2026: no longer after every reading).
  // First the cost (from the doubt runs logged so far), then the run on the admin's word.
  const [doubtAsk, setDoubtAsk] = useState<{ usd: number | null } | null>(null);
  const [doubtBusy, setDoubtBusy] = useState(false);
  async function askPageDoubt() {
    try {
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/doubt/estimate`);
      const d = await r.json().catch(() => ({}));
      setDoubtAsk({ usd: r.ok ? d.usd_billed_per_page ?? null : null });
    } catch { setDoubtAsk({ usd: null }); }
  }
  async function runPageDoubt() {
    setDoubtAsk(null);
    setDoubtBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      toast.show("מסמן מילים מסופקות בעמוד… זה לוקח דקה-שתיים.", 120000);
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/pages/${pageNo}/doubt`, { method: "POST" });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `שגיאה ${r.status}`);
      await waitForJob(d.job_id, 10 * 60_000);
      await reload();
      toast.show("הסימון הסתיים: המילים המסופקות מסומנות בשורות.", 7000);
    } catch (e) {
      toast.show(`הסימון נכשל: ${(e as Error).message}`, 8000);
    } finally {
      setDoubtBusy(false);
    }
  }
  async function readSidewaysNow() {
    if (sidewaysBusy) return;
    setSidewaysBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      toast.show("קורא כתב שכתוב לרוחב… זה לוקח כחצי דקה.", 30000);
      const { job_id } = await readSideways(slug, pageNo);
      const r = await waitForJob<{ status: string; report?: { added?: number; specks_removed?: number; areas?: unknown[] } }>(job_id);
      if (r.status === "conflict") { toast.show("העמוד השתנה בינתיים. טוען אותו מחדש; נסה שוב.", 6000); await reload(); return; }
      const added = r.report?.added ?? 0;
      if (added > 0) {
        await reload();
        toast.show(`נוספו ${added} שורות של כתב לרוחב (שוליים). בדוק אותן. הסימון "השורות בעמוד מזוהות נכון" הוסר עד שתבדוק.`, 9000);
      } else {
        toast.show((r.report?.areas?.length ?? 0) === 0 ? "לא נמצא בעמוד אזור של כתמים שיכול להיות כתב לרוחב."
          : "נבדק האזור שנראה כמו כתב לרוחב, אבל לא נמצאו בו שורות ברורות. לא השתנה כלום.", 7000);
      }
    } catch (e) {
      toast.show(`הקריאה נכשלה: ${(e as Error).message}`, 7000);
    } finally {
      setSidewaysBusy(false);
    }
  }
  /** Every line that runs across the gap between the two columns, cut at the gap, and the page
   *  in column order (right column, then left). One Ctrl+Z brings it all back. */
  function splitAcrossGutter() {
    if (!page || !gapOf.size) return;
    const out: Line[] = [];
    const pieces: { id: string; fill: boolean }[] = [];
    let n = 0;
    for (const l of lines) {
      const X = gapOf.get(l.id);
      const geo = X === undefined ? null : splitGeometry(l, X);
      if (!geo || X === undefined) { out.push(l); continue; }
      const [rt, lt] = splitText(l, X);
      const base = { region: l.region, words: [], engine_text: "", llm: null, source: l.source, status: "pending" as const,
        model_version: l.model_version, derived_from: [l.id] };
      const r = { ...base, id: newLineId(), order: l.order, baseline: geo.right.baseline, boundary: geo.right.boundary, text: rt };
      const lf = { ...base, id: newLineId(), order: l.order + 0.5, baseline: geo.left.baseline, boundary: geo.left.boundary, text: lt };
      out.push(r, lf);
      const untouched = l.status !== "approved" && l.text === l.engine_text;
      pieces.push({ id: r.id, fill: untouched }, { id: lf.id, fill: untouched });
      n++;
    }
    if (!n) { toast.show("לא מצאתי שורות שחוצות את הרווח בין הטורים."); return; }
    change(columnOrder(out));
    toast.show(`${n === 1 ? "שורה אחת פוצלה" : `${n} שורות פוצלו`} בין הטורים, והעמוד מסודר: הטור הימני ואחריו השמאלי. המודל חותך עכשיו כל חלק לפי הכתב וקורא אותו מחדש.`, 9000);
    void cutAndRead(pieces, "split");
    if (manuscript.has_transcription) setRealignAsk(true);
  }
  /** The page in column order (right column, then left), keeping texts and approvals. */
  function orderByColumns() {
    if (inColumnOrder(lines)) { toast.show("השורות כבר מסודרות לפי הטורים."); return; }
    change(columnOrder(lines));
    if (manuscript.has_transcription) setRealignAsk(true);
    else toast.show("השורות סודרו: הטור הימני ואחריו השמאלי. Ctrl+Z מבטל.", 6000);
  }
  /** Lines after a split: on a page in column order it stays in column order; otherwise only
   *  the new pieces move, each after the line column order puts before it. */
  function placedByColumns(before: Line[], after: Line[], moved: string[]): Line[] {
    // A line cut into a right-column piece and a left-column piece: the page is read by
    // columns, so all of it is put in column order (Ctrl+Z brings the old order back).
    const kinds = columnKinds(after);
    const across = moved.some((id) => {
      const piece = after.find((l) => l.id === id);
      const sibling = after.find((l) => l.id !== id && piece?.derived_from?.length && l.derived_from?.[0] === piece.derived_from[0]);
      return kinds.get(id) === "L" && !!sibling && kinds.get(sibling.id) === "R";
    });
    if (across || inColumnOrder(before)) return columnOrder(after);
    const col = columnOrder(after);
    const at = new Map(after.map((l) => [l.id, l.order]));
    for (const id of moved) {
      const i = col.findIndex((l) => l.id === id);
      const prev = i > 0 ? col[i - 1].id : null;
      at.set(id, prev === null ? -1 : at.get(prev)! + 0.25);
    }
    return after.map((l) => ({ ...l, order: at.get(l.id)! }));
  }
  /** Put the lines in reading order by clicking them, from the given line on (null: from the top). */
  function startOrder(fromId: string | null) {
    setMode("side");
    setDrawing(null);
    setBoxEdit(null);
    setOrderFrom(fromId);
    setPlaced([]);
    setTool("order");
  }
  function finishOrder() {
    setTool(null);
    if (placed.length > 0 && manuscript.has_transcription) setRealignAsk(true);
    else toast.show("הסדר נשמר.");
  }
  /** The transcription again over this page's lines, in their order now. One undo brings back
   *  the texts as they were. */
  async function realign() {
    if (realignBusy) return;
    setRealignBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      const p = pageRef.current!;
      const r = await realignPage(slug, pageNo, p.revision);
      history.current.push(p.lines);
      const next = { ...p, revision: r.page_json.revision, lines: sortLines(r.page_json.lines) };
      pageRef.current = next;
      setPage(next);
      setRealignAsk(false);
      toast.show(r.changed === 0 ? "התעתוק כבר היה משובץ נכון. לא השתנה כלום."
        : `התעתוק שובץ מחדש: ${r.approved} שורות אושרו, ${r.suggested} מחכות לבדיקה${r.unmatched ? `, ב-${r.unmatched} לא נמצא טקסט מתאים` : ""}. Ctrl+Z מחזיר.`, 9000);
    } catch (e) {
      if (e instanceof EngineError && e.status === 409) { toast.show("העמוד השתנה בינתיים. טוען אותו מחדש; נסה שוב.", 6000); await reload(); }
      else toast.show(`השיבוץ נכשל: ${(e as Error).message}`, 7000);
    } finally {
      setRealignBusy(false);
    }
  }
  /** The person's own transcription of this page, pasted: split over its lines in their order
   *  now. One undo brings back the texts as they were. */
  async function pastePage() {
    if (pasteBusy || !pasteText.trim()) return;
    setPasteBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      const p = pageRef.current!;
      const r = await pastePageTranscription(slug, pageNo, p.revision, pasteText);
      history.current.push(p.lines);
      const next = { ...p, revision: r.page_json.revision, lines: sortLines(r.page_json.lines) };
      pageRef.current = next;
      setPage(next);
      setPasteOpen(false);
      setPasteText("");
      toast.show(`התעתוק שובץ בעמוד: ${r.approved} שורות אושרו, ${r.suggested} מחכות לבדיקה`
        + `${r.unmatched ? `, ב-${r.unmatched} לא נמצא טקסט מתאים` : ""}`
        + `${r.unused_tail_chars > 40 ? `. סוף הטקסט (${r.unused_tail_chars} אותיות) לא שובץ: אולי הוא מהעמוד הבא` : ""}. Ctrl+Z מחזיר.`, 10000);
    } catch (e) {
      if (e instanceof EngineError && e.status === 409) { toast.show("העמוד השתנה בינתיים. טוען אותו מחדש; נסה שוב.", 6000); await reload(); }
      else toast.show(`השיבוץ נכשל: ${(e as Error).message}`, 7000);
    } finally {
      setPasteBusy(false);
    }
  }
  async function markSpan(which: "start" | "end", on: boolean) {
    if (!active) return;
    try {
      const r = await markTranscription(slug, which, on ? pageNo : null, on ? active.id : null);
      setSpanMarks(r.transcription_marks);
      const what = which === "start" ? "מתחיל" : "נגמר";
      toast.show(on
        ? `סומן: התעתוק ${what} בשורה ${idx + 1} בעמוד ${pageNo}. השיבוץ הבא יתחשב בזה: ב-⋮ של כתב היד, "העלה תעתוק" ← "שבץ שוב את התעתוק שהועלה".`
        : `הסימון בוטל. השיבוץ הבא ימצא לבד איפה התעתוק ${what}.`, 10000);
    } catch (e) {
      toast.show(`הסימון לא נשמר: ${(e as Error).message}`, 7000);
    }
  }
  /** The column of one line, set by hand (or back to found automatically). */
  function setLineColumn(id: string, col: "R" | "L" | "full" | null) {
    change(lines.map((l) => {
      if (l.id !== id) return l;
      const { column: _old, ...rest } = l; // eslint-disable-line @typescript-eslint/no-unused-vars
      return col ? { ...rest, column: col } : rest;
    }));
    toast.show(col ? `שורה ${lines.findIndex((l) => l.id === id) + 1}: ${col === "R" ? "טור ימין" : col === "L" ? "טור שמאל" : "רוחב מלא"}. Ctrl+Z מחזיר.` : "הטור של השורה יזוהה שוב לבד.");
  }
  /** A line moved to another number on the page; the others keep their order. */
  function moveLineTo(id: string, n: number) {
    const from = lines.findIndex((l) => l.id === id);
    const to = Math.max(0, Math.min(lines.length - 1, n - 1));
    if (from < 0 || from === to) return;
    const rest = lines.filter((l) => l.id !== id);
    const next = [...rest.slice(0, to), lines[from], ...rest.slice(to)].map((l, i) => ({ ...l, order: i }));
    change(next);
    setActiveId(id);
    if (manuscript.has_transcription) setRealignAsk(true);
    toast.show(`שורה ${from + 1} עברה למקום ${to + 1}. Ctrl+Z מחזיר.`, 6000);
  }
  /** The clicked line comes right after the last line placed. The others keep their order. */
  function placeNext(id: string) {
    if (placed.includes(id) || id === orderFrom) { toast.show("השורה הזו כבר במקומה. לחץ על השורה שבאה אחריה."); return; }
    const last = placed[placed.length - 1] ?? orderFrom;
    const rest = lines.filter((l) => l.id !== id);
    const at = last ? rest.findIndex((l) => l.id === last) + 1 : 0;
    const moved = lines.find((l) => l.id === id)!;
    const next = [...rest.slice(0, at), moved, ...rest.slice(at)].map((l, i) => ({ ...l, order: i }));
    change(next);
    setPlaced([...placed, id]);
    setActiveId(id);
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
    // A frame shaped freely before (four corners) is shown as it is; otherwise the line's box.
    // Otherwise a frame turned to the line's slant, just around it: an upright box around a
    // slanted line is much taller than the line and covers the lines above and below.
    const own = active.boundary.length === 4 ? quadFrom(active.boundary.map((p) => [Math.round(p[0]), Math.round(p[1])])) : null;
    const slant = own ? null : slantedFrame(active);
    const b = lineBox(active);
    const q = own ?? (slant ? quadFrom(slant) : null) ?? quadOf([Math.round(b.x), Math.round(b.y), Math.round(b.x + b.w), Math.round(b.y + b.h)]);
    const bl = active.baseline.length >= 2 ? active.baseline.map((p) => [Math.round(p[0]), Math.round(p[1])] as Point) : null;
    setBoxEdit({ id: active.id, box: q, start: q, kind: bl ? "line" : "frame", bl: bl ?? undefined, blStart: bl ?? undefined, ends: [null, null] });
  }
  /** An end of the baseline dragged: the baseline with both ends where they are now. */
  function moveBaselineEnd(which: 0 | 1, to: Point) {
    setBoxEdit((x) => {
      if (!x?.blStart) return x;
      const ends: [Point | null, Point | null] = [...(x.ends ?? [null, null])] as [Point | null, Point | null];
      ends[which] = to;
      let bl = x.blStart;
      if (ends[1]) bl = movedBaselineEnd(bl, 1, ends[1]);
      if (ends[0]) bl = movedBaselineEnd(bl, 0, ends[0]);
      return { ...x, ends, bl };
    });
  }
  /** Drawing on: the outline starts from the line's own outline (or from the frame, if its
   *  corners were moved), and each loop drawn adds its area to it. */
  function startDrawArea(mode: "add" | "remove" = "add") {
    setBoxEdit((x) => {
      if (!x) return x;
      const line = lines.find((l) => l.id === x.id);
      const moved = JSON.stringify(x.box) !== JSON.stringify(x.start);
      const base = x.outline ?? (moved || !line || line.boundary.length < 3 ? x.box.map((p) => [...p] as Point) : line.boundary.map((p) => [Math.round(p[0]), Math.round(p[1])] as Point));
      return { ...x, outline: base, draw: mode };
    });
  }
  function addLoop(loop: Point[]) {
    const x = boxEdit;
    if (!x?.outline) return;
    const next = x.draw === "remove" ? removeArea(x.outline, loop) : addArea(x.outline, loop);
    if (!next) {
      toast.show(x.draw === "remove"
        ? "צייר את ההסרה כך שתקיף את החלק שצריך לצאת מהשורה, מלמעלה או מלמטה, ולא את כל השורה."
        : "צייר את התוספת כך שתתחיל בתוך השורה או צמוד אליה, ותקיף את המילה.");
      return;
    }
    setBoxEdit({ ...x, outline: next });
  }
  async function saveBox() {
    if (!boxEdit || boxBusy) return;
    setBoxBusy(true);
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      const rev = pageRef.current!.revision;
      const { job_id } = await rereadLineBox(slug, pageNo, boxEdit.id, rev,
        boxEdit.kind === "line" && boxEdit.bl ? { baseline: boxEdit.bl }
          : boxEdit.outline ? { polygon: boxEdit.outline } : boxOf(boxEdit.box) ?? boxEdit.box);
      const r = await waitForJob<{ status: string; revision: number; line?: Line; wrapped?: boolean }>(job_id);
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
      const how = boxEdit.kind === "frame" ? (r.wrapped ? "המסגרת נעטפה לפי הכתב. " : "לא מצאתי כתב בתוך המסגרת, אז היא נשארה כמו שציירת. ") : "";
      toast.show(how + (r.line.engine_text ? `השורה נקראה מחדש: ${r.line.engine_text}` : "המנוע לא קרא בה מילים."), 8000);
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
    if (tool === "order") { placeNext(id); return; }
    setActiveId(id); lastEdited.current = null; focusField();
  };

  // ---------------------------------------------------------------- keyboard
  const keys = useRef<(e: KeyboardEvent) => void>(() => {});
  keys.current = (e: KeyboardEvent) => {
    if (trainOpen || searchOpen !== null || pasteOpen) return;
    if (keysOpen) { if (e.key === "Escape") setKeysOpen(false); return; }
    const inField = (e.target as HTMLElement)?.id === "line-field";
    if (e.key === "Escape" && drawing) { setDrawing(null); toast.show("ההוספה בוטלה."); return; }
    if (e.key === "Escape" && tool === "order") { finishOrder(); return; }
    if (e.key === "Escape" && tool) { setTool(null); return; }
    if (e.key === "Escape" && boxEdit && !boxBusy) { setBoxEdit(null); return; }
    if (e.altKey && e.key === "ArrowDown") { e.preventDefault(); go(idx + 1); return; }
    if (e.altKey && e.key === "ArrowUp") { e.preventDefault(); go(idx - 1); return; }
    if (e.altKey && e.code === "Digit1") { e.preventDefault(); approve(); return; }
    if (e.altKey && e.code === "Digit2") { e.preventDefault(); leaveUnsure(); return; }
    if (e.altKey && e.code === "Digit3") { e.preventDefault(); nextDoubt(); return; }
    if (e.altKey && e.code === "Digit4") { e.preventDefault(); addWordAtCursor(); return; }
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
  const pendingDoubt = pending.filter((l) => wordMarks(l, doubtMap).length > 0).length;
  useScrollSync(listBox, scanBox, lines, page?.image.width ?? 1, together && mode === "side");
  // "The page and the scan": the active line on the scan level with its row of text, once the
  // list has scrolled the row into view. Always, also with "scroll together" off (the owner,
  // 15.12.2026: the line of the manuscript stays opposite its line in the editor).
  useEffect(() => {
    if (mode !== "side" || !active || !page) return;
    const t = setTimeout(() => alignScanToRow(listBox.current, scanBox.current, active, page.image.width), 60);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId, mode, together, zoom]);
  const modelDiffers = lines.filter((l) => l.source === "engine" && l.engine_text && l.engine_text !== l.text).length;
  const pageNos = pages.map((p) => p.page);
  const pos = pageNos.indexOf(pageNo);
  const prevPage = pos > 0 ? pageNos[pos - 1] : null;
  const nextPage = pos >= 0 && pos < pageNos.length - 1 ? pageNos[pos + 1] : null;
  const label = manuscript.page_labels[String(pageNo)];
  const isTest = manuscript.split?.test.includes(pageNo) ?? false;
  const kinds = useMemo(() => columnKinds(lines), [lines]);
  // A page number or a heading off to one side is not a second column.
  const twoColumns = useMemo(() => hasTwoColumns(lines), [lines]);
  // Lines cut in pieces by a window in the writing (a gap inside the line).
  const windows = useMemo(() => (page ? windowGroups(lines, page.image.width) : []), [lines, page]);
  // Per page of the scan (a scan can hold two pages side by side, each with its own columns).
  const gaps = useMemo(() => (page ? columnGaps(lines, page.image.width) : []), [lines, page]);
  // Column headings ("right column", "left column") only where the page really has a gap between
  // two columns on three rows or more (15.12.2026: short lines of large words beside small text
  // were headed as columns), or where the person set a line's column by hand.
  const autoColumns = useMemo(() => !!page
    && pagesOfScan(lines).some((h) => isTwoColumns(h) && gutterX(h, page.image.width) !== null), [lines, page]);
  const realColumns = autoColumns || lines.some((l) => l.column === "R" || l.column === "L");
  const shownKinds = useMemo(() => new Map(lines.map((l) => [l.id, l.column ?? (autoColumns ? kinds.get(l.id) ?? "full" : "full")] as const)),
    [lines, autoColumns, kinds]);
  const gutter = gaps.length ? gaps[0].x : null;
  const gapOf = useMemo(() => {
    const m = new Map<string, number>();
    for (const g of gaps) for (const id of g.across) m.set(id, g.x);
    return m;
  }, [gaps]);
  const across = useMemo(() => [...gapOf.keys()], [gapOf]);
  /** An action the assistant suggested, run by the owner's press (the dialog asked first where
   *  it changes lines at once). Tools that need a click on the scan start on the line named. */
  const [queued, setQueued] = useState<{ a: AssistantAction; id: string } | null>(null);
  function doAssistantAction(a: AssistantAction) {
    const ids = a.lines.map((n) => lines[n - 1]?.id).filter((x): x is string => !!x);
    switch (a.action) {
      case "realign": setRealignAsk(true); return;
      case "order_columns": orderByColumns(); return;
      case "split_across": splitAcrossGutter(); return;
      case "merge_windows": {
        const mine = windows.filter((g) => g.some((id) => ids.includes(id)));
        if (!windows.length) { toast.show("לא מצאתי בעמוד שורה שנחתכה בחלון."); return; }
        mergeWindows(mine.length ? mine : windows);
        return;
      }
      case "read_sideways": void readSidewaysNow(); return;
      case "paste_page": setPasteOpen(true); return;
      case "recognize_again": void recognizeAgain(); return;
      case "order_lines": {
        const at = ids.length ? lines.findIndex((l) => l.id === ids[0]) : 0;
        startOrder(at > 0 ? lines[at - 1].id : null);
        toast.show("לחץ על השורות לפי סדר הקריאה הנכון. Ctrl+Z מבטל.", 7000);
        return;
      }
      case "delete_line": {
        if (!ids.length) { toast.show("העוזר לא ציין איזו שורה למחוק."); return; }
        const next = lines.filter((l) => !ids.includes(l.id));
        change(next);
        setActiveId(next[Math.min(lines.findIndex((l) => l.id === ids[0]), next.length - 1)]?.id ?? null);
        toast.show(ids.length === 1 ? "השורה נמחקה. Ctrl+Z מחזיר אותה." : `${ids.length} שורות נמחקו. Ctrl+Z מחזיר אותן.`, 6000);
        return;
      }
    }
    if (!ids.length) { toast.show("העוזר לא ציין שורה לפעולה הזו."); return; }
    pickLine(ids[0]);
    setQueued({ a, id: ids[0] });
  }
  useEffect(() => {
    if (!queued || active?.id !== queued.id) return;
    const { a } = queued;
    setQueued(null);
    switch (a.action) {
      case "merge": mergeNext(); break;
      case "split": startTool("split"); toast.show("לחץ בסריקה, על השורה המסומנת, במקום שבו לפצל אותה.", 7000); break;
      case "edit_box": case "reread_line": startBox(); break;
      case "add_line": startDrawing(); break;
      default: focusField();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [queued, active?.id]);
  async function recognizeAgain() {
    try {
      if (!(await flush())) { toast.show("לא הצלחתי לשמור קודם את השינויים בעמוד. נסה שוב."); return; }
      toast.show("המנוע מזהה את העמוד מחדש… זה לוקח עד דקה.", 60000);
      const { job_id } = await recognizePage(slug, pageNo);
      await waitForJob(job_id);
      await reload();
      toast.show("הזיהוי הסתיים. אם כבר עבדת על העמוד, הוא נשאר כמו שהיה.", 7000);
    } catch (e) {
      toast.show(`הזיהוי נכשל: ${(e as Error).message}`, 7000);
    }
  }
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

  // Where the person is, for the phone's "proofreading" tab and the "continue" card.
  useEffect(() => {
    if (!page) return;
    try { localStorage.setItem(LAST_KEY, JSON.stringify({ slug, page: pageNo, name: manuscript.name ?? slug, line: idx >= 0 ? idx + 1 : undefined })); } catch { /* no storage */ }
  }, [slug, pageNo, manuscript.name, page, idx]);
  const saveText = { saved: "נשמר", pending: "יישמר בעוד רגע", saving: "שומר…", error: "לא נשמר" }[save.kind];
  const modeSwitch = (
    <div className="flex" role="group" aria-label="תצוגה">
      {(["strip", "side"] as Mode[]).map((m) => (
        <button key={m} className={`btn min-h-10 flex-1 ${mode === m ? "border-accent bg-accent-tint font-semibold" : ""} ${m === "strip" ? "rounded-e-none" : "rounded-s-none border-s-0"}`}
                aria-pressed={mode === m} onClick={() => switchMode(m)}
                title={m === "strip" ? "שורה אחת בכל פעם, השדה בתוך הסריקה" : "כל הסריקה מול רשימת השורות. כאן מוסיפים, מפצלים ומתאימים גבולות"}>
          {m === "strip" ? "שורה" : "הדף והסריקה"}
        </button>
      ))}
    </div>
  );
  const trainButton = (
    <TrainButton slug={slug} onOpenChange={(o) => { setTrainOpen(o); if (!o) focusField(); }}
                 onFinished={(t) => toast.show(t.job?.status === "done"
                   ? (t.job.result?.metrics?.promoted ? `האימון הסתיים: ${t.job.result.metrics.version} טועה פחות והוחלפה לפעילה.` : "האימון הסתיים. הגרסה החדשה לא שיפרה, והקודמת נשארה.")
                   : "האימון נכשל. פתח את \"שפר את המודל\" לפרטים.", 8000)} />
  );
  const crumbs = (
    <>
      <Link href={`/m/${slug}`} className="font-medium text-ink">{manuscript.name ?? slug}</Link>
      <SaveBadge state={save} onRetry={() => { setSave({ kind: "pending" }); void doSave(); }} />
    </>
  );
  const fieldProps = {
    line: active!, index: idx, fieldRef: field, onText: editText, reading: !!active && reading.includes(active.id),
  };
  const actionProps = {
    line: active!, index: idx, total: lines.length, onMoveTo: (n: number) => active && moveLineTo(active.id, n),
    column: active ? { value: active.column ?? null, auto: (autoColumns ? kinds.get(active.id) : "full") ?? "full", set: (c: "R" | "L" | "full" | null) => setLineColumn(active.id, c) } : undefined,
    onApprove: approve, onUnsure: leaveUnsure, onPrev: () => go(idx - 1), onMissing: startDrawing, onDelete: remove,
    onRegion: setRegion, onUndo: undo, onMergeNext: mergeNext, onMergePick: () => startTool("merge"),
    span: active ? {
      start: spanMarks.start?.page === pageNo && spanMarks.start?.line === active.id,
      end: spanMarks.end?.page === pageNo && spanMarks.end?.line === active.id,
      mark: markSpan,
    } : undefined,
    onSplit: () => startTool("split"), onBox: startBox, onOrder: () => startOrder(active?.id ?? null), windowHint,
    // Select the word now (not a frame later), so the first key typed already replaces it.
    onPickWord: (span: [number, number]) => { field.current?.focus({ preventScroll: true }); field.current?.setSelectionRange(span[0], span[1]); },
    onAddWord: (word: string) => { void addWord(word); },
    onAi: (sug: AiSuggestion, take: boolean) => { void decideAi(sug, take); }, aiBusy,
    // A suggestion taken: the word is replaced (Ctrl+Z brings it back), and the field keeps the focus.
    onReplaceWord: (span: [number, number], text: string) => {
      if (!active) return;
      const t = active.text;
      editText(t.slice(0, span[0]) + text + t.slice(span[1]));
      requestAnimationFrame(() => { field.current?.focus({ preventScroll: true }); field.current?.setSelectionRange(span[0], span[0] + text.length); });
    },
  };
  const pageTools = page && (
    <PageTools pending={pending.length} doubt={pendingDoubt} confirm={confirmPage}
               onAsk={() => setConfirmPage(true)} onCancel={() => setConfirmPage(false)}
               onApprove={approvePage} onNextDoubt={nextDoubt} onOrder={() => startOrder(active?.id ?? null)}
               onRealign={manuscript.has_transcription ? () => setRealignAsk(true) : undefined}
               onPaste={() => setPasteOpen(true)}
               layoutChecked={!!page.layout_checked} onLayoutChecked={setLayoutChecked} />
  );
  // The toolbox (a computer): every tool in one column beside the work, and in "the page and
  // the scan" each line faces its own writing. The whole scan comes back for the tools that
  // work on it (drawing, splitting, a line's bounds, ordering) or when asked for.
  const wide = useToolbox();
  // On a computer there is one way to proofread, "the page and the scan", in its two views
  // (page facing page, line facing line); the one-line view stays on a phone (the owner,
  // 15.12.2026: line facing line there is much nicer than the line view, and two were confusing).
  useEffect(() => { if (wide && mode !== "side") setMode("side"); }, [wide, mode]);

  const scanImg = useLoadedImage(scanSrc);
  // "The page and the scan" opens as the whole page beside the whole scan (what its name says).
  // "Line facing line" is a choice beside it, remembered. A new key, so the old default (line
  // facing line, 13.12) does not stay with people who never chose it.
  // On a phone nothing changed: a card for each line stays the first view there (13.12).
  const [sideView, setSideView] = useState<"page" | "lines" | null>(null);
  useEffect(() => { try { const v = localStorage.getItem("maatik-side-view"); if (v === "page" || v === "lines") setSideView(v); } catch { /* no storage */ } }, []);
  const changeFullScan = (on: boolean) => { setSideView(on ? "page" : "lines"); try { localStorage.setItem("maatik-side-view", on ? "page" : "lines"); } catch { /* */ } };
  const scanWork = drawing !== null || tool === "split" || tool === "order" || !!boxEdit;
  const bars = useBars();
  const fullScan = sideView ? sideView === "page" : !bars;
  const facing = (wide || bars) && mode === "side" && !fullScan && !scanWork;
  // The two ways to see "the page and the scan", always in sight (not only in the tools).
  const viewButtons = (
    <div className="flex" role="group" aria-label="תצוגת הדף והסריקה">
      {([[true, "עמוד מול עמוד", "כל הסריקה מול כל התעתוק"], [false, "שורה מול שורה", "כל שורה: החיתוך שלה מהסריקה והטקסט שלה צמודים"]] as const).map(([on, label, hint]) => (
        <button key={label} type="button" title={hint} aria-pressed={fullScan === on} onClick={() => changeFullScan(on)} disabled={scanWork && !on}
                className={`btn min-h-9 px-3 text-[15px] ${fullScan === on ? "border-accent bg-accent-tint font-semibold" : ""} ${on ? "rounded-e-none" : "rounded-s-none border-s-0"}`}>
          {label}
        </button>
      ))}
    </div>
  );
  const sideViewSwitch = (wide || bars) && mode === "side" && viewButtons;
  const T = { size: 18, strokeWidth: 1.5, "aria-hidden": true } as const;
  const aiTools: Tool[] = signedIn ? [
    { id: "ai-review", label: "בדיקת AI לעמוד", short: "בדיקת AI", icon: <ScanSearch {...T} />, onClick: () => setReviewOpen(true),
      hint: "Claude בודק כל שורה מול הסריקה ומביא טבלת תיקונים. תיקון ברור (רווח, גרשיים) נכנס לבד, השאר הצעות לאישור. כ-15 סנט לעמוד." },
    { id: "ai-ask", label: "שאל את העוזר", short: "העוזר", icon: <Sparkles {...T} />, onClick: () => setAssistantOpen(true),
      hint: "Claude מסתכל על העמוד ועל קובץ התעתוק, מסביר מה הבעיה ומציע פעולות שמבצעים בלחיצה." },
  ] : [];
  const toolGroups: ToolGroup[] = [
    { title: "השורה", tools: active ? [
      { id: "draw", label: "צייר שורה", icon: <Plus {...T} />, onClick: startDrawing, on: drawing !== null,
        hint: "שורה שהמנוע לא מצא: לוחצים על הסריקה בתחילת השורה ובסופה, והיא נקראת מיד." },
      { id: "split", label: "פצל שורה", icon: <Scissors {...T} />, onClick: () => (tool === "split" ? setTool(null) : startTool("split")), on: tool === "split",
        hint: "שורה שהן בעצם שתיים: לוחצים על הסריקה במקום שבו השנייה מתחילה." },
      { id: "merge-next", label: "אחד עם הבאה", short: "אחד", icon: <Combine {...T} />, onClick: mergeNext, disabled: idx >= lines.length - 1,
        hint: "מחבר את השורה הזו עם השורה שאחריה לשורה אחת." },
      { id: "merge", label: "אחד עם שורה שאבחר", icon: <Combine {...T} />, onClick: () => (tool === "merge" ? setTool(null) : startTool("merge")), on: tool === "merge",
        hint: "מחבר את השורה הזו עם שורה אחרת: לוחצים על השורה השנייה." },
      { id: "box", label: "גבולות השורה", icon: <Crop {...T} />, onClick: startBox, on: !!boxEdit,
        hint: "המנוע חתך את השורה קצר או ארוך מדי: מזיזים את הקצוות, והמנוע קורא אותה מחדש." },
      { id: "unsure", label: "קריאה מסופקת", icon: <CircleHelp {...T} />, onClick: leaveUnsure,
        hint: "השורה קשה לקריאה: נשארת לא מאושרת, לא נכנסת לאימון, ועוברים הלאה (Alt+2)." },
      { id: "delete", label: "מחק שורה", icon: <Trash2 {...T} />, onClick: remove, danger: true,
        hint: "שורה שאינה שורה (כתם, קישוט). Ctrl+Z מחזיר אותה." },
    ] : [
      { id: "draw", label: "צייר שורה", icon: <Plus {...T} />, onClick: startDrawing, on: drawing !== null,
        hint: "שורה שהמנוע לא מצא: לוחצים על הסריקה בתחילת השורה ובסופה, והיא נקראת מיד." },
    ] },
    { title: "בדיקה", tools: [
      { id: "doubt", label: "למילה המסופקת הבאה", short: "מילה מסופקת", icon: <SkipBack {...T} />, onClick: nextDoubt, disabled: pendingDoubt === 0, badge: pendingDoubt,
        hint: "קופץ לשורה הבאה שיש בה מילה שהמנוע לא בטוח בה (Alt+3)." },
      { id: "model", label: "מה המודל קרא", icon: <Eye {...T} />, onClick: () => changeShowModel(!showModel), on: showModel, badge: modelDiffers,
        hint: "מציג מתחת לכל שורה מה המודל קרא בעצמו, לפני ההגהה והתעתוק." },
    ] },
    { title: "העמוד", tools: [
      { id: "all", label: "אשר את כל העמוד", short: "אשר את העמוד", icon: <CheckCheck {...T} />, onClick: () => setConfirmPage(true), disabled: pending.length === 0, badge: pending.length,
        hint: "מאשר בבת אחת את כל השורות שעוד לא אושרו בעמוד (אחרי אישור נוסף)." },
      { id: "sure", label: "השורות שהמודל בטוח בהן", icon: <ListChecks {...T} />, onClick: () => { startPicking(sureIds); }, disabled: sureIds.length === 0, badge: sureIds.length,
        hint: "בוחר את השורות שהמנוע קרא בלי אף מילה מסופקת (הבדיקה כוללת את המילון), לעיון ולאישור בבת אחת. Ctrl+Z מבטל." },
      { id: "pick", label: "בחר שורות ואשר", icon: <ListChecks {...T} />, onClick: () => { startPicking(likelyIds); }, disabled: pending.length === 0,
        hint: "מסמנים כמה שורות ומאשרים אותן יחד. השורות ש\"כנראה נכונות\" כבר מסומנות." },
      ...(manuscript.has_transcription ? [{ id: "realign", label: "שבץ את התעתוק מחדש", icon: <ListOrdered {...T} />, onClick: () => setRealignAsk(true),
        hint: "מחלק מחדש את קובץ התעתוק בין השורות של העמוד, לפי מה שהמנוע קרא." }] : []),
      { id: "order", label: "סדר את השורות", short: "סדר", icon: <ListOrdered {...T} />, onClick: () => startOrder(active?.id ?? null), on: tool === "order",
        hint: "השורות לא בסדר הקריאה: מהשורה הנוכחית, לוחצים על הבאות לפי הסדר הנכון (את נקודת ההתחלה אפשר לשנות בסרגל)." },
    { id: "writer", label: pageWriter ?? manuscript.writer ? `כותב העמוד: ${pageWriter ?? manuscript.writer}`
        : guessW?.writer ? `כותב משוער: ${guessW.writer}` : "כותב העמוד: לא ידוע", icon: <PenLine {...T} />,
      onClick: () => { setWriterDraft(pageWriter ?? manuscript.writer ?? guessW?.writer ?? ""); setWriterOpen(true); if (!guessW) void askGuess(); },
      hint: "מי כתב את העמוד הזה. כשבכתב היד יש כמה כותבים (אגרות, מסמכים), קובעים לכל עמוד. ממנו המודל לומד לזהות כותבים." },
      { id: "search", label: "חיפוש והחלפה", icon: <Search {...T} />, onClick: openSearch,
        hint: "מחפשים מילה בכל כתב היד ומחליפים אותה (Alt+F)." },
      ...(mode === "side" ? [{ id: "fullscan", label: fullScan ? "שורה מול שורה" : "עמוד מול עמוד", icon: <FileText {...T} />, onClick: () => changeFullScan(!fullScan),
        hint: fullScan ? "כל שורה: החיתוך שלה מהסריקה והטקסט שלה צמודים." : "כל הסריקה מול כל התעתוק. חוזרת לבד כשמציירים, מפצלים או מסדרים." }] : []),
    ] },
  ];
  const moreTools: Tool[] = [
    { id: "paste", label: "הדבק תעתוק לעמוד", icon: <ClipboardPaste {...T} />, onClick: () => setPasteOpen(true), hint: "מדביקים את התעתוק של העמוד הזה, והוא מתחלק בין השורות." },
    { id: "sideways", label: sidewaysBusy ? "קורא כתב לרוחב…" : "קרא כתב לרוחב", icon: <ScanLine {...T} />, onClick: readSidewaysNow, disabled: sidewaysBusy, hint: "כתב בשוליים שנכתב לאורך העמוד ונשאר ככתמים." },
    ...(twoColumns || gutter !== null ? [{ id: "cols", label: "סדר לפי הטורים", icon: <ListOrdered {...T} />, onClick: orderByColumns, hint: "מסדר את השורות: הטור הימני ואחריו השמאלי." }] : []),
    ...(across.length ? [{ id: "across", label: `פצל שורות שחוצות טורים (${across.length})`, icon: <Scissors {...T} />, onClick: splitAcrossGutter, hint: "שורות שנקראו כשורה אחת מעל שני טורים." }] : []),
    ...(active ? [
      { id: "span-start", label: actionProps.span?.start ? "בטל: התעתוק מתחיל כאן" : "התעתוק מתחיל בשורה הזו", icon: <FileText {...T} />, onClick: () => actionProps.span?.mark("start", !actionProps.span.start), hint: "השורות שלפניה לא יקבלו טקסט מהתעתוק." },
      { id: "span-end", label: actionProps.span?.end ? "בטל: התעתוק נגמר כאן" : "התעתוק נגמר בשורה הזו", icon: <FileText {...T} />, onClick: () => actionProps.span?.mark("end", !actionProps.span.end), hint: "השורות שאחריה לא יקבלו טקסט מהתעתוק." },
    ] : []),
    ...(canRunCostly(user?.role) ? [{ id: "doubt-run", label: doubtBusy ? "מסמן מילים מסופקות…" : "סמן מילים מסופקות בעמוד", icon: <CircleHelp {...T} />,
      onClick: () => void askPageDoubt(), disabled: doubtBusy,
      hint: "מנהל בלבד. המנוע מסמן מילים שכנראה נקראו לא נכון (באדום) ומילים שכדאי לבדוק (בצהוב). לא רץ לבד אחרי קריאה; קודם מוצגת העלות." }] : []),
    { id: "marks", label: "סימונים על הסריקה", icon: <Eye {...T} />, onClick: () => changeMarks(!showMarks), on: showMarks, hint: "מסגרות השורות וקווי הספק על הסריקה." },
    { id: "layout", label: page?.layout_checked ? "השורות מזוהות נכון ✓" : "סמן: השורות מזוהות נכון", icon: <Check {...T} />, onClick: () => setLayoutChecked(!page?.layout_checked), hint: "עמודים כאלה מלמדים את מודל זיהוי השורות." },
    { id: "undo", label: "בטל את הפעולה האחרונה", icon: <Undo2 {...T} />, onClick: undo, hint: "Ctrl+Z" },
    { id: "export", label: "ייצוא ל-Word", icon: <Download {...T} />, onClick: () => {}, href: exportUrl(slug, "docx"), hint: "כל כתב היד ל-Word, עם כותרת לכל דף." },
    { id: "keys", label: "קיצורי מקלדת", icon: <Keyboard {...T} />, onClick: () => setKeysOpen(true), hint: "כל הקיצורים במקום אחד (גם המקש ?)." },
  ];
  // The view switch is in sight beside the text, so the strip leaves it out.
  // One row: the AI tools, the line tools of almost every page, the next doubt and approving the
  // page; the rest under "more tools" (the owner, 15.12.2026). The view switch is in the top bar.
  const MAIN = [["draw", "split", "merge-next", "box", "order", "delete"], ["doubt", "all"]];
  const everyTool = toolGroups.flatMap((g) => g.tools).filter((t) => t.id !== "fullscan");
  const stripMain = MAIN.map((ids) => ids.map((id) => everyTool.find((t) => t.id === id)).filter((t): t is Tool => !!t));
  const stripMore = [...everyTool.filter((t) => !MAIN.flat().includes(t.id)), ...moreTools];
  const toolbox = wide && page && <ToolStrip ai={aiTools} main={stripMain} more={stripMore} />;
  // On a phone the same tools in one row above the proofreading bar (in the page view, where
  // there is no such bar, right above the bottom bar).
  const belt = bars && page && <ToolBelt ai={aiTools} groups={toolGroups} more={moreTools} low={mode === "side" || !active} />;

  const toolBanners = (
    <>
      {placementOff && !tool && !realignAsk && (
        <div className="m-0 grid gap-1.5 border-2 border-danger bg-[rgba(155,44,31,0.07)] px-3 py-2.5 text-[15px]" role="alert">
          <strong className="text-[16.5px] text-danger">השיבוץ של התעתוק בעמוד הזה זז</strong>
          <span>
            ב-<span className="num">{suspectIds.length}</span> מתוך <span className="num">{mainCount}</span> שורות התעתוק לא מתאים למה שהמודל קרא
            (שורות <span className="num">{suspectIds.map((id) => lines.findIndex((l) => l.id === id) + 1).join(", ")}</span>).
            זו לא טעות בשורה אחת: כנראה החלוקה של התעתוק לשורות או לעמודים לא מתאימה לעמוד. אל תאשר שורות לפני שזה מסודר.
          </span>
          <span className="flex flex-wrap gap-x-4 gap-y-1">
            {manuscript.has_transcription && <button className="link font-medium" onClick={() => setRealignAsk(true)}>שבץ מחדש את התעתוק</button>}
            <button className="link" onClick={() => pickLine(suspectIds[0])}>לשורה הראשונה</button>
            {signedIn && <button className="link" onClick={() => setAssistantOpen(true)}>שאל את העוזר למה</button>}
          </span>
        </div>
      )}
      {realignAsk && !tool && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="status">
          <span className="min-w-0 flex-[1_1_260px]">
            {realignAsk === "added"
              ? <>נוספה שורה, והתעתוק שהועלה שובץ בעמוד לפני שהיא הייתה, ולכן הטקסט שלה כנראה נמצא בשורות שמסביב. לשבץ אותו מחדש עכשיו? הטקסט בשורות העמוד הזה יוחלף (Ctrl+Z מחזיר).</>
              : <>{placed.length > 0 ? "הסדר נשמר. " : ""}התעתוק שהועלה שובץ בשורות לפי הסדר הקודם שלהן, ולכן כשמשנים את הסדר הטקסטים עוברים יחד עם השורות.
            לשבץ אותו מחדש לפי הסדר של עכשיו? הטקסט בשורות העמוד הזה יוחלף (Ctrl+Z מחזיר).</>}
          </span>
          <button className="btn btn-primary" onClick={realign} disabled={realignBusy}><ListOrdered {...ICON} /> {realignBusy ? "משבץ…" : "שבץ את התעתוק מחדש"}</button>
          <button className="link" onClick={() => setRealignAsk(false)} disabled={realignBusy}>לא צריך</button>
        </div>
      )}
      {tool === "order" && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border border-accent bg-accent-tint px-3 py-2 text-[15px]" role="status">
          <span className="min-w-0 flex-[1_1_260px]">
            <b className="font-semibold">סידור השורות:</b>{" "}
            {placed.length === 0
              ? <>לחץ, בסריקה או ברשימה, על השורה שבאה אחרי שורה{" "}
                  <input type="number" min={0} max={lines.length} aria-label="מתחילים אחרי שורה (סרגל)"
                         title="מאיזו שורה מתחילים: הלחיצה הבאה תהיה השורה שאחריה (0: מתחילת העמוד)"
                         className="num w-14 border border-line bg-surface px-1 py-0.5 text-[14px]"
                         value={lines.findIndex((l) => l.id === orderFrom) + 1}
                         onChange={(e) => { const n = Number(e.target.value); if (Number.isInteger(n) && n >= 0 && n <= lines.length) setOrderFrom(n === 0 ? null : lines[n - 1].id); }}
                         onKeyDown={(e) => e.stopPropagation()} />
                  , ואחריה על הבאה. (0: מתחילת העמוד.)</>
              : <>לחץ, בסריקה או ברשימה, על השורה שבאה אחרי שורה <span className="num">{lines.findIndex((l) => l.id === placed[placed.length - 1]) + 1}</span>, ואחריה על הבאה.</>}
            {placed.length > 0 && <> סודרו <span className="num">{placed.length}</span>.</>}
            {" "}שורות שלא תלחץ עליהן יבואו אחרי, באותו סדר.
          </span>
          <button className="btn btn-primary" onClick={finishOrder}><Check {...ICON} /> סיום</button>
          <button className="link" onClick={undo} disabled={placed.length === 0}>בטל לחיצה</button>
        </div>
      )}
      {tool && tool !== "order" && (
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
            {boxBusy ? (boxEdit.kind === "line" ? "חותך את השורה מחדש וקורא אותה עם המודל של כתב היד…" : "עוטף את המסגרת לפי הכתב וקורא את השורה עם המודל של כתב היד…")
              : boxEdit.kind === "line"
                ? "גרור את קצה קו הכתיבה (העיגול בתחילת השורה או בסופה) עד אחרי המילה שחסרה. כשתשמור, המנוע יחתוך את השורה מחדש סביב הקו, כמו שהוא מוצא שורות, בלי לעלות על השורות שמעל ומתחת."
              : boxEdit.draw === "add"
                ? "צייר עם העכבר (או באצבע) לולאה סביב המילה שחסרה: התחל בתוך השורה, הקף את המילה וחזור. השטח שציירת מתווסף לשורה, וכשתשמור הכל ייעטף לפי הכתב. אפשר לצייר כמה תוספות."
                : boxEdit.draw === "remove"
                ? "צייר לולאה סביב החלק שלא שייך לשורה, למשל מה שנכנס מהשורה שמעל או מתחת. הוא יוצא מהשורה, והשאר נשאר כמו שהוא."
                : "המסגרת נטויה לפי השורה. גרור את הקצוות או הפינות כך שכל השורה בתוכה; כל פינה זזה לבד. כשתשמור, המסגרת תיעטף לפי הכתב שבתוכה. מילה שנשארה בחוץ? \"צייר תוספת\". נכנס חלק משורה אחרת? \"צייר הסרה\". החצים מזיזים קצה שנבחר."}
          </span>
          {boxEdit.kind === "line" ? (
            <button className="btn" onClick={() => setBoxEdit((x) => (x ? { ...x, kind: "frame" } : x))} disabled={boxBusy}><Crop {...ICON} /> עריכה ידנית של המסגרת</button>
          ) : (
            <>
              {boxEdit.blStart && <button className="btn" onClick={() => setBoxEdit((x) => (x ? { ...x, kind: "line", outline: undefined, draw: undefined } : x))} disabled={boxBusy}>הזזת קצה השורה</button>}
              <button className="btn" aria-pressed={boxEdit.draw === "add"} onClick={() => startDrawArea("add")} disabled={boxBusy}><PenLine {...ICON} /> צייר תוספת</button>
              <button className="btn" aria-pressed={boxEdit.draw === "remove"} onClick={() => startDrawArea("remove")} disabled={boxBusy}><Eraser {...ICON} /> צייר הסרה</button>
            </>
          )}
          {boxEdit.kind === "frame" && boxEdit.outline && (
            <button className="btn" onClick={() => setBoxEdit((x) => (x ? { ...x, outline: undefined, draw: undefined } : x))} disabled={boxBusy}>
              <Undo2 {...ICON} /> בטל את הציור
            </button>
          )}
          <button className="btn btn-primary" onClick={saveBox} disabled={boxBusy || (boxEdit.kind === "line" && !boxEdit.ends?.some(Boolean))}>
            <Check {...ICON} /> {boxBusy ? "קורא…" : boxEdit.kind === "line" ? "שמור, חתוך וקרא מחדש" : "שמור, עטוף לפי הכתב וקרא"}
          </button>
          <button className="link" onClick={() => setBoxEdit(null)} disabled={boxBusy}>ביטול</button>
        </div>
      )}
      {drawing && (
        <div className="flex flex-wrap items-center gap-3 border border-accent bg-accent-tint px-3 py-2 text-[15px]">
          <span>{drawing.length === 0 ? "לחץ על תחילת השורה החסרה, על קו הכתיבה." : "עכשיו לחץ על סוף השורה."}</span>
          <button className="link" onClick={() => setDrawing(null)}>ביטול</button>
        </div>
      )}
    </>
  );

  return (
    <DoubtContext.Provider value={doubtMap}>
    <div className={`flex min-h-dvh flex-col max-lg:overflow-x-clip ${mode === "side" ? "lg:h-dvh" : ""}`}>
      <TopBar crumbs={crumbs} user={user} back={`/m/${slug}`}
              title={active ? `שורה ${idx + 1} מתוך ${lines.length}` : `עמוד ${pageNo}`}
              subtitle={`${manuscript.name ?? slug} · עמוד ${pageNo}${page ? ` · אושרו ${approved}` : ""} · ${saveText}`}
              icons={mode === "strip" && page ? <button type="button" className="mhead-btn" aria-label="הדף כולו" onClick={() => setPageSheet(true)}><FileText size={22} strokeWidth={1.5} aria-hidden="true" /></button> : null}
              menu={<>
                {modeSwitch}
                <div className="grid grid-cols-2 gap-2">
                  {prevPage ? <Link href={`/m/${slug}/p/${prevPage}`} className="btn"><ChevronRight {...ICON} /> עמוד <span className="num">{prevPage}</span></Link> : <span className="btn opacity-40" aria-hidden>אין עמוד קודם</span>}
                  {nextPage ? <Link href={`/m/${slug}/p/${nextPage}`} className="btn">עמוד <span className="num">{nextPage}</span> <ChevronLeft {...ICON} /></Link> : <span className="btn opacity-40" aria-hidden>אין עמוד הבא</span>}
                </div>
                <button className="btn" onClick={openSearch}><Search {...ICON} /> חיפוש והחלפה</button>
                <a className="btn" href={exportUrl(slug, "docx")}><Download {...ICON} /> ייצוא ל-Word</a>
                {signedIn && page && <>
                  <button className="btn" data-close onClick={() => setReviewOpen(true)}><ScanSearch {...ICON} /> בדיקת AI לעמוד: טבלת תיקונים</button>
                  <button className="btn" data-close onClick={() => setAssistantOpen(true)}><Sparkles {...ICON} /> שאל את העוזר על העמוד</button>
                </>}
                {trainButton}
              </>}>
        {/* On a computer the two views of the page, from the first paint (no flash of the old
            "line" switch while the page loads); elsewhere the mode switch and the bar's icons. */}
        <span className="wide-only">{viewButtons}</span>
        <span className="wide-hide">{modeSwitch}</span>
        {/* With the toolbox beside the work these are in it; the bar keeps the view and training. */}
        <span className="wide-hide contents">
        <button className="btn btn-icon" onClick={openSearch} title="חיפוש והחלפה (Alt+F)" aria-label="חיפוש והחלפה"><Search {...ICON} /></button>
        <button className="btn btn-icon" onClick={() => setKeysOpen(true)} title="קיצורי מקלדת (?)" aria-label="קיצורי מקלדת"><Keyboard {...ICON} /></button>
        <a className="link inline-flex items-center gap-1" href={exportUrl(slug, "docx")} title="כל כתב היד ל-Word, עם כותרת לכל דף"><Download {...ICON} /> ייצוא</a>
        {signedIn && page && <button className="btn btn-icon" onClick={() => setReviewOpen(true)} title="בדיקת AI לעמוד: טבלת תיקונים" aria-label="בדיקת AI לעמוד: טבלת תיקונים"><ScanSearch {...ICON} /></button>}
        </span>
        {trainButton}
      </TopBar>

      <div className="gutter flex flex-wrap items-center gap-x-5 gap-y-2 pb-1 pt-4 phone:hidden">
        <h1 className="m-0 flex items-baseline gap-2 font-text text-[26px] font-medium leading-8">
          עמוד <span className="num">{pageNo}</span>
          <span className="num font-ui text-[15px] font-normal text-muted">מתוך {pages.length}</span>
        </h1>
        {label && <bdi className="eyebrow">{label}</bdi>}
        {isTest && <span className="chip chip-test" title="עמוד בדיקה: לא נכנס לאימון, משמש למדידה">עמוד בדיקה</span>}
        <span className="inline-flex items-center">
          {prevPage ? <Link href={`/m/${slug}/p/${prevPage}`} className="btn btn-quiet btn-icon" aria-label="לעמוד הקודם" title="לעמוד הקודם"><ChevronRight {...ICON} /></Link>
                    : <span className="btn btn-quiet btn-icon opacity-30" aria-hidden><ChevronRight {...ICON} /></span>}
          {nextPage ? <Link href={`/m/${slug}/p/${nextPage}`} className="btn btn-quiet btn-icon" aria-label="לעמוד הבא" title="לעמוד הבא"><ChevronLeft {...ICON} /></Link>
                    : <span className="btn btn-quiet btn-icon opacity-30" aria-hidden><ChevronLeft {...ICON} /></span>}
        </span>
        <PageStrip slug={slug} pages={pages} current={pageNo} live={page ? { lines: lines.length, approved } : null} />
      </div>

      {toolbox}

      {save.kind === "error" && (
        <div className="gutter flex flex-wrap items-center gap-3 border-y border-danger bg-surface py-3" role="alert">
          <span className="text-danger">{save.message}</span>
          {save.conflict
            ? <button className="btn" onClick={() => { try { localStorage.removeItem(draftKey); } catch { /* */ } location.reload(); }}>טען את הגרסה השמורה (השינויים שלי יימחקו)</button>
            : <button className="btn" onClick={() => void doSave()}>נסה לשמור שוב</button>}
        </div>
      )}

      {loadError && <main className="gutter py-10"><p className="alert alert-danger">לא הצלחתי לטעון את העמוד: נסה לרענן את הדף בעוד דקה. <span className="eyebrow block" dir="auto">{loadError}</span></p></main>}
      {!page && !loadError && <main className="gutter py-10 text-muted">טוען את העמוד…</main>}

      {page && mode === "strip" && (
        <main className={`gutter grid flex-1 items-start gap-6 py-4 phone:gap-3 bars:pb-[160px] phone:pt-3 ${wide ? "grid-cols-[minmax(0,1fr)_380px]" : "lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_400px]"}`}>
          <section className="grid min-w-0 gap-4" aria-label="השורה">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              {active && (
                <span className="num text-[15px] text-muted phone:hidden">
                  שורה <b className="font-semibold text-ink">{idx + 1}</b> מתוך <b className="font-semibold text-ink">{lines.length}</b> · אושרו <b className="font-semibold text-ink">{approved}</b>
                </span>
              )}
              <LineBar lines={lines} activeId={activeId} onPick={pickLine} />
              <span className="flex-1 phone:hidden" />
              <span className="phone:hidden"><ViewSwitch view={view} onChange={changeView} /></span>
            </div>
            {toolBanners}
            {windowsBanner}
            {active ? (
              <>
                <StripScan src={scanSrc} lines={lines} index={idx} onGo={go} marks={showMarks} onMarks={changeMarks}>
                  <LineField {...fieldProps} size={fsize} onSize={changeFsize} />
                </StripScan>
                <LineActions {...actionProps} fixedBar onNext={() => go(idx + 1)} slim={wide || bars}
                             mobileExtra={<ViewSwitch view={view} onChange={changeView} />} />
              </>
            ) : (
              <div className="grid justify-items-start gap-3 border border-line bg-surface p-5">
                <p className="m-0">המנוע לא מצא שורות בעמוד הזה.</p>
                <button className="btn" onClick={startDrawing}><Plus {...ICON} /> הוסף שורה בסריקה</button>
              </div>
            )}
          </section>
          {pageSheet && (
            <Sheet title={`הדף כולו · עמוד ${pageNo}`} onClose={() => setPageSheet(false)}>
              {pageTools}
              <div className="border border-line bg-paper" onClick={(e) => { if ((e.target as HTMLElement).closest("[data-pl]")) setPageSheet(false); }}>
                <PageText lines={lines} activeId={activeId} onPick={pickLine} />
              </div>
            </Sheet>
          )}
          <PagePanel tab={panelTab} onTab={setPanelTab} tools={wide ? (confirmPage ? pageTools : null) : pageTools} approved={approved} total={lines.length}
                     text={<PageText lines={lines} activeId={activeId} onPick={pickLine} />}
                     scan={<div className="flex h-[70dvh] min-h-[420px] flex-col">
                       <ScanView src={scanSrc} width={page.image.width} height={page.image.height} lines={lines}
                                 activeId={activeId} zoom={1} showOrder={showOrder} ordSize={ordSize} marks={showMarks} drawing={null}
                                 onPick={pickLine} onPoint={() => {}} />
                     </div>} />
          {belt}
        </main>
      )}

      {page && mode === "side" && (
        <main className={`gutter grid min-h-0 flex-1 ${facing ? "grid-cols-1" : "grid-cols-[minmax(0,1.85fr)_minmax(400px,1fr)]"} gap-7 py-4 max-lg:grid-cols-1 lg:grid-rows-[minmax(0,1fr)] bars:pb-[150px]`}>
          <section className={`flex min-h-0 min-w-0 flex-col gap-3 max-lg:h-[48dvh] ${facing ? "hidden" : ""}`} aria-label="הסריקה">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <ViewSwitch view={view} onChange={changeView} />
              <span className="flex-1" />
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={showOrder} onChange={(e) => { setShowOrder(e.target.checked); try { localStorage.setItem("maatik-show-order", e.target.checked ? "1" : "0"); } catch { /* no storage */ } }} />
                מספרי שורות
              </label>
              {showOrder && (
                <select className="border border-line bg-surface px-1.5 py-1 text-[14px]" value={ordSize} aria-label="גודל מספרי השורות"
                        onChange={(e) => { const v = e.target.value as "s" | "m" | "l"; setOrdSize(v); try { localStorage.setItem("maatik-ord-size", v); } catch { /* no storage */ } }}>
                  <option value="s">קטנים</option>
                  <option value="m">בינוניים</option>
                  <option value="l">גדולים</option>
                </select>
              )}
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]" title="המסגרות של השורות וסימוני הספק על הסריקה. כבוי: רואים את הכתב כמו שהוא, ורק השורה הנוכחית מסומנת בקו דק.">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={showMarks}
                       onChange={(e) => changeMarks(e.target.checked)} />
                סימונים על הסריקה
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px] max-lg:hidden" title="גלילה בתעתוק מזיזה גם את הסריקה, ולהפך">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={together}
                       onChange={(e) => { setTogether(e.target.checked); try { localStorage.setItem("maatik-scroll-together", e.target.checked ? "1" : "0"); } catch { /* */ } }} />
                גלילה משותפת
              </label>
              <span className="inline-flex items-center">
                <button className="btn btn-icon btn-quiet" onClick={() => setZoom((z) => Math.max(1, z - 0.5))} aria-label="הקטן" disabled={zoom <= 1}><ZoomOut {...ICON} /></button>
                <span className="num eyebrow w-12 text-center">{Math.round(zoom * 100)}%</span>
                <button className="btn btn-icon btn-quiet" onClick={() => setZoom((z) => Math.min(3, z + 0.5))} aria-label="הגדל" disabled={zoom >= 3}><ZoomIn {...ICON} /></button>
              </span>
            </div>
            {toolBanners}
            <ScanView src={scanSrc} width={page.image.width} height={page.image.height} lines={lines}
                      activeId={activeId} zoom={zoom} showOrder={showOrder || tool === "order"} ordSize={ordSize} marks={showMarks} drawing={drawing ?? (tool === "split" ? [] : null)} frameRef={scanBox}
                      follow={false}
                      onPick={pickLine} onPoint={(pt) => (tool === "split" ? splitAt(pt) : addPoint(pt))}
                      box={boxEdit && boxEdit.id === activeId && boxEdit.kind === "frame" && !boxEdit.outline ? boxEdit.box : null}
                      baseline={boxEdit && boxEdit.id === activeId && boxEdit.kind === "line" ? boxEdit.bl ?? null : null}
                      onBaselineEnd={(which, to) => moveBaselineEnd(which, to)}
                      outline={boxEdit && boxEdit.id === activeId ? boxEdit.outline ?? null : null}
                      onLasso={boxEdit?.draw && !boxBusy ? addLoop : null}
                      onBox={(b) => setBoxEdit((x) => (x ? { ...x, box: b } : x))} />
          </section>

          <section className="flex min-h-0 min-w-0 flex-col gap-3" aria-label="התעתוק">
            {/* One bar above the lines (the page's tools in one menu), so the text stays level with the scan. */}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              {/* The scan's look stays where it is in "page facing page" (on the scan's side, the
                  right), so nothing moves when the view changes (the owner, 15.12.2026). */}
              {facing && <ViewSwitch view={view} onChange={changeView} />}
              {(!wide && sideViewSwitch) || (!facing && <span className="subtitle">התעתוק</span>)}
              {realColumns && <span className="eyebrow">שני טורים: ימין לפני שמאל</span>}
              <span className="flex-1" />
              {!wide && <>
              <label className="inline-flex cursor-pointer items-center gap-2 text-[15px]" title="מה המודל קרא בעצמו, לפני ההגהה והתעתוק">
                <input type="checkbox" className="h-[18px] w-[18px] accent-[var(--accent)]" checked={showModel} onChange={(e) => changeShowModel(e.target.checked)} />
                מה המודל קרא <span className="num eyebrow">({modelDiffers})</span>
              </label>
              <MoreMenu title="כלי העמוד" items={[
                { label: pendingDoubt > 0 ? `למילה המסופקת הבאה (${pendingDoubt} שורות)` : "למילה המסופקת הבאה", icon: <SkipBack {...ICON} />, onClick: nextDoubt, disabled: pendingDoubt === 0, hint: "Alt+3" },
                { label: `אשר את כל העמוד (${pending.length} שורות)`, icon: <CheckCheck {...ICON} />, onClick: () => setConfirmPage(true), disabled: pending.length === 0 },
                { label: "בחר שורות ואשר אותן יחד", icon: <ListChecks {...ICON} />, onClick: () => { startPicking([]); }, disabled: pending.length === 0 },
                ...(sureIds.length ? [{ label: `בחר את השורות שהמודל בטוח בהן (${sureIds.length})`, icon: <ListChecks {...ICON} />,
                  onClick: () => { startPicking(sureIds); }, hint: "בלי אף מילה מסופקת. נבחרות לעיון ולאישור יחד" }] : []),
                ...(likelyIds.length ? [{ label: `בחר את השורות ש"כנראה נכונות" (${likelyIds.length})`, icon: <ListChecks {...ICON} />,
                  onClick: () => { startPicking(likelyIds); }, hint: "שורות מהתעתוק שנמצאות בין שתי שורות ודאיות" }] : []),
                "sep",
                ...(signedIn ? [{ label: "בדיקת AI לעמוד: טבלת תיקונים", icon: <ScanSearch {...ICON} />, onClick: () => setReviewOpen(true),
                  hint: "Claude בודק כל שורה מול הסריקה; תיקונים ברורים נכנסים, השאר הצעות לאישור" }] : []),
                ...(signedIn ? [{ label: "שאל את העוזר על העמוד", icon: <Sparkles {...ICON} />, onClick: () => setAssistantOpen(true),
                  hint: "Claude מסתכל על העמוד ועל קובץ התעתוק, מסביר מה הבעיה ומציע פעולות שמבצעים בלחיצה." }, "sep" as const] : []),
                { label: "סדר את השורות", icon: <ListOrdered {...ICON} />, onClick: () => startOrder(active?.id ?? null), hint: "לוחצים על השורות לפי סדר הקריאה הנכון, מהשורה הנוכחית" },
                ...(twoColumns || gutter !== null ? [{ label: "סדר לפי הטורים: ימין ואחריו שמאל", icon: <ListOrdered {...ICON} />, onClick: orderByColumns }] : []),
                ...(across.length ? [{ label: `פצל את השורות שחוצות את הטורים (${across.length})`, icon: <Scissors {...ICON} />, onClick: splitAcrossGutter }] : []),
                ...(manuscript.has_transcription ? [{ label: "שבץ מחדש את התעתוק", icon: <ListOrdered {...ICON} />, onClick: () => setRealignAsk(true) }] : []),
                { label: "הדבק תעתוק לעמוד", icon: <ClipboardPaste {...ICON} />, onClick: () => setPasteOpen(true) },
                { label: sidewaysBusy ? "קורא כתב לרוחב…" : "קרא כתב שכתוב לרוחב (בשוליים)", icon: <ScanLine {...ICON} />, onClick: readSidewaysNow, disabled: sidewaysBusy,
                  hint: "כשהכתב בשוליים נכתב לאורך העמוד ונשאר ככתמים" },
                "sep",
                { label: page.layout_checked ? "✓ השורות בעמוד מזוהות נכון" : "סמן: השורות בעמוד מזוהות נכון", icon: <Check {...ICON} />,
                  onClick: () => setLayoutChecked(!page.layout_checked), hint: "עמודים כאלה ילמדו את מודל זיהוי השורות" },
              ]} />
              </>}
            </div>
            {facing && toolBanners}
            {windows.length > 0 && (
              <p className="m-0 text-[15px] text-muted">
                שורות <span className="num">{windows.map((g) => g.map((id) => lines.findIndex((l) => l.id === id) + 1).join("+")).join(", ")}</span> נחתכו בגלל חלון בכתב.{" "}
                <button className="link" onClick={() => mergeWindows(windows)}>{windows.length === 1 ? "אחד לשורה אחת" : "אחד כל אחת לשורה אחת"}</button>
              </p>
            )}
            {!placementOff && suspectIds.length > 0 && (
              <p className="m-0 border border-[rgba(155,44,31,0.45)] bg-[rgba(155,44,31,0.07)] px-3 py-2 text-[15px]" role="status">
                <strong>שיבוץ חשוד:</strong>{" "}
                {suspectIds.length === 1 ? "בשורה" : "בשורות"}{" "}
                <span className="num">{suspectIds.map((id) => lines.findIndex((l) => l.id === id) + 1).join(", ")}</span>{" "}
                הטקסט רחוק מאוד ממה שהמודל קרא באותה שורה. כנראה נכנס אליה טקסט של שורה אחרת. כדאי לבדוק לפני אישור.{" "}
                <button className="link" onClick={() => pickLine(suspectIds[0])}>לשורה הראשונה</button>
              </p>
            )}
            {across.length > 0 && (
              <p className="m-0 text-[15px] text-muted">
                {across.length === 1 ? "שורה" : "שורות"} <span className="num">{across.map((id) => lines.findIndex((l) => l.id === id) + 1).join(", ")}</span>{" "}
                {across.length === 1 ? "חוצה" : "חוצות"} את הרווח בין שני הטורים (נקראו כשורה אחת).{" "}
                <button className="link" onClick={splitAcrossGutter}>{across.length === 1 ? "פצל אותה" : "פצל את כולן"}</button>
              </p>
            )}
            {confirmPage && pageTools}
            {picking && (
              <div className="sticky top-0 z-[2] flex flex-wrap items-center gap-2 border border-accent bg-accent-tint px-3 py-2" role="region" aria-label="בחירת שורות לאישור">
                <span className="font-medium">נבחרו <span className="num">{picked.size}</span> שורות</span>
                <span className="eyebrow">לחיצה מסמנת שורה. Shift ולחיצה מסמנים את כל השורות שביניהן.</span>
                <span className="flex-1" />
                {sureIds.length > 0 && <button className="btn" onClick={() => setPicked(new Set(sureIds))}>בחר את הבטוחות · <span className="num">{sureIds.length}</span></button>}
                {likelyIds.length > 0 && <button className="btn" onClick={() => setPicked(new Set(likelyIds))}>בחר את "כנראה נכון" · <span className="num">{likelyIds.length}</span></button>}
                <button className="btn" onClick={() => setPicked(new Set(lines.filter((l) => l.status !== "approved" && l.text.trim()).map((l) => l.id)))}>בחר את כל הממתינות</button>
                <button className="btn btn-primary" onClick={approvePicked} disabled={picked.size === 0}><CheckCheck {...ICON} /> אשר <span className="num">{picked.size}</span> שורות</button>
                <button className="btn" onClick={stopPicking}>ביטול</button>
              </div>
            )}
            <LineList lines={lines} kinds={shownKinds} activeId={picking ? null : activeId} showModel={showModel} listRef={listBox}
                      picked={picking ? picked : null} onTogglePick={togglePick}
                      onPick={pickLine} facing={facing ? scanImg : undefined} marks={showMarks}
                      editor={active && (
                        <>
                          <LineField {...fieldProps} size={22} legend={false} />
                          <LineActions {...actionProps} dense slim={wide || bars} />
                        </>
                      )} />
          </section>
          {belt}
        </main>
      )}

      {tool === "order" && (
        <div className="order-bar" role="group" aria-label="סידור השורות">
          <span className="min-w-0 flex-1">
            לחץ על השורה שבאה אחרי שורה{" "}
            {placed.length === 0 ? (
              <input type="number" min={0} max={lines.length} aria-label="מתחילים אחרי שורה"
                     title="מאיזו שורה מתחילים: הלחיצה הבאה תהיה השורה שאחריה (0: מתחילת העמוד)"
                     className="num w-14 border border-line bg-surface px-1 py-0.5 text-[14px]"
                     value={lines.findIndex((l) => l.id === orderFrom) + 1}
                     onChange={(e) => { const n = Number(e.target.value); if (Number.isInteger(n) && n >= 0 && n <= lines.length) setOrderFrom(n === 0 ? null : lines[n - 1].id); }}
                     onKeyDown={(e) => e.stopPropagation()} />
            ) : <span className="num">{lines.findIndex((l) => l.id === placed[placed.length - 1]) + 1}</span>}
            {placed.length > 0 && <> · סודרו <span className="num">{placed.length}</span></>}
          </span>
          <button className="btn" onClick={undo} disabled={placed.length === 0}>בטל לחיצה</button>
          <button className="btn btn-primary" onClick={finishOrder}><Check {...ICON} /> סיום</button>
        </div>
      )}
      {realignAsk && !tool && (
        <div className="order-bar" role="group" aria-label="שיבוץ התעתוק">
          <span className="min-w-0 flex-[1_1_200px]">{realignAsk === "added" ? "נוספה שורה. לשבץ את התעתוק מחדש כדי שהטקסט שלה ייכנס במקומה?" : "לשבץ את התעתוק מחדש לפי הסדר החדש?"}</span>
          <button className="btn" onClick={() => setRealignAsk(false)} disabled={realignBusy}>לא צריך</button>
          <button className="btn btn-primary" onClick={realign} disabled={realignBusy}>{realignBusy ? "משבץ…" : "שבץ מחדש"}</button>
        </div>
      )}
      {searchOpen !== null && (
        <SearchDialog slug={slug} pageNo={pageNo} initial={searchOpen} onClose={() => { setSearchOpen(null); focusField(); }}
                      beforeReplace={flush}
                      afterReplace={async (revs) => { if (String(pageNo) in revs) await reload(); }}
                      onPickHere={(id) => { setSearchOpen(null); setActiveId(id); lastEdited.current = null; focusField(); }} />
      )}
{reviewOpen && (
        <ReviewDialog slug={slug} pageNo={pageNo} lines={lines} img={scanImg} onReview={setAiReview} onClose={() => setReviewOpen(false)}
                      beforeRun={flush} afterChange={reload}
                      onPickLine={(n) => { const l = lines[n - 1]; if (l) pickLine(l.id); }} />
      )}
{assistantOpen && (
        <AssistantDialog slug={slug} pageNo={pageNo} onClose={() => setAssistantOpen(false)}
                         onPickLine={(n) => { const l = lines[n - 1]; if (l) pickLine(l.id); }}
                         onDo={doAssistantAction} beforeFix={flush}
                         afterFix={async (revs) => { if (String(pageNo) in revs) await reload(); }} />
      )}
            {pasteOpen && (
        <Modal title={`תעתוק לעמוד ${pageNo}`} wide onClose={() => { if (!pasteBusy) { setPasteOpen(false); focusField(); } }}>
          <p className="m-0">
            הדבק כאן את התעתוק של העמוד הזה בלבד. אין צורך בשבירת שורות: הטקסט מתחלק לבד בין השורות של העמוד, לפי הסדר שלהן עכשיו.
            שורה שהחלוקה בה ודאית מאושרת, ושורה לא ודאית מחכה לבדיקה.
          </p>
          <p className="eyebrow m-0">
            הטקסט בשורות העמוד יוחלף (Ctrl+Z מחזיר). יורדים ממנו פיסוק, מספרי עמודים, מספור בתחילת פסקה ומה שבסוגריים מרובעים. גרש וגרשיים נשארים.
          </p>
          <textarea className="field min-h-[220px] w-full font-text text-[19px] leading-8" dir="rtl" autoFocus
                    value={pasteText} onChange={(e) => setPasteText(e.target.value)} disabled={pasteBusy}
                    aria-label={`התעתוק של עמוד ${pageNo}`} placeholder="הדבק כאן (Ctrl+V)" />
          <div className="flex flex-wrap items-center gap-3">
            <button className="btn btn-primary" onClick={pastePage} disabled={pasteBusy || !pasteText.trim()}>
              <ClipboardPaste {...ICON} /> {pasteBusy ? "משבץ…" : "שבץ בשורות העמוד"}
            </button>
            <button className="btn btn-quiet" onClick={() => setPasteOpen(false)} disabled={pasteBusy}>ביטול</button>
          </div>
        </Modal>
      )}
      {keysOpen && <KeysDialog onClose={() => { setKeysOpen(false); focusField(); }} />}
      {doubtAsk && (
        <Modal title={`סימון מילים מסופקות בעמוד ${pageNo}`} onClose={() => setDoubtAsk(null)}>
          <div className="grid gap-3">
            <p className="m-0">המנוע יעבור על כל המילים בעמוד ויסמן מילים שכנראה נקראו לא נכון. הטקסט עצמו לא משתנה.</p>
            <p className="m-0 text-muted">{doubtAsk.usd == null ? "אין עדיין הרצות קודמות שאפשר להעריך מהן את העלות." : `העלות המשוערת לעמוד: עד ${doubtAsk.usd < 0.01 ? "סנט" : `${Math.round(doubtAsk.usd * 100)} סנט`} לפי החיוב של Modal.`}</p>
            <div className="flex flex-wrap gap-2">
              <button className="btn btn-primary" autoFocus onClick={() => void runPageDoubt()}>סמן</button>
              <button className="btn" onClick={() => setDoubtAsk(null)}>ביטול</button>
            </div>
          </div>
        </Modal>
      )}
      {writerOpen && (
        <Modal title={`מי כתב את עמוד ${pageNo}?`} onClose={() => setWriterOpen(false)}>
          <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); void saveWriter(writerDraft); }}>
            <input className="field text-[18px]" autoFocus value={writerDraft} maxLength={200} onChange={(e) => setWriterDraft(e.target.value)}
                   placeholder="למשל: ר' יוסף בירדוגו" aria-label="שם הכותב" />
            {guessW && (
              <div className={`alert ${guessW.writer ? "alert-info" : ""} grid gap-1.5`}>
                {guessW.writer ? (
                  <>
                    <span>המודל משער: <b>{guessW.writer}</b> · {guessW.closeness === "very" ? "דומה מאוד" : "דומה"}</span>
                    <span className="flex flex-wrap gap-2">
                      <button type="button" className="btn" onClick={() => void saveWriter(guessW.writer!)}>זה הכותב</button>
                      {guessW.candidates.slice(1, 3).map((c) => (
                        <button key={c.writer} type="button" className="btn btn-quiet" onClick={() => setWriterDraft(c.writer)}>אולי {c.writer}</button>
                      ))}
                    </span>
                  </>
                ) : (
                  <span>{guessW.note ?? (guessW.closeness === "unknown"
                    ? `הכתב לא דומה מספיק לאף אחד מ-${guessW.known_writers ?? "ה"} הכותבים המוכרים: כנראה כותב חדש.` : "אין ניחוש.")}
                    {guessW.candidates[0] && guessW.closeness === "unknown" ? ` הכי קרוב: ${guessW.candidates[0].writer}.` : ""}</span>
                )}
                <span className="eyebrow">הניחוש מהמודל שלנו, לפי צורת הכתב. כל אישור מלמד אותו עוד.</span>
              </div>
            )}
            <p className="eyebrow m-0">
              {manuscript.writer ? `הכותב של כתב היד כולו: ${manuscript.writer}. ` : ""}כותב שונה לעמוד הזה נשמר רק לו. ריק: חל הכותב של כתב היד.
            </p>
            <div className="flex flex-wrap gap-2">
              <button className="btn btn-primary" type="submit">שמור</button>
              {pageWriter && <button className="btn" type="button" onClick={() => void saveWriter("")}>הסר את הכותב של העמוד</button>}
              <button className="btn btn-quiet" type="button" onClick={() => setWriterOpen(false)}>ביטול</button>
            </div>
          </form>
        </Modal>
      )}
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

function LineList({ lines, kinds, activeId, onPick, editor, showModel, listRef, picked = null, onTogglePick, facing, marks = true }: {
  lines: Line[]; kinds: Map<string, "full" | "R" | "L">; activeId: string | null; showModel: boolean;
  /** Line facing line (a computer, the page and the scan): each row is the line cut from the scan,
   *  on the right where the scan always was, with its text beside it (the owner, 13.12.2026).
   *  undefined: the plain list beside the whole scan. null: the scan is still loading. */
  facing?: HTMLImageElement | null; marks?: boolean;
  listRef: React.MutableRefObject<HTMLDivElement | null>;
  onPick: (id: string) => void; editor: React.ReactNode;
  /** While choosing lines to approve together: the chosen ones (a tick on each row). */
  picked?: Set<string> | null; onTogglePick?: (id: string, range: boolean) => void;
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
            {facing !== undefined ? (
              on ? (
                <div className="face-row on">
                  <span className="num pt-1 text-end text-[15px] font-bold text-accent">{i + 1}</span>
                  <span className="face-scan">{facing ? <LineCrop img={facing} line={l} maxHeight={130} marks={marks} label={`שורה ${i + 1} בסריקה`} /> : <span className="block h-16" />}</span>
                  <div className="grid gap-3 pb-1">{editor}</div>
                  <span />
                </div>
              ) : (
                <button onClick={(e) => (picked ? onTogglePick?.(l.id, e.shiftKey) : onPick(l.id))}
                        aria-pressed={picked ? picked.has(l.id) : undefined}
                        className={`face-row w-full cursor-pointer text-start hover:bg-surface ${l.status === "approved" ? "done text-ink" : "text-muted"}`}>
                  <span className="num text-end text-[15px] text-muted">{i + 1}</span>
                  <span className="face-scan">{facing ? <LineCrop img={facing} line={l} maxHeight={60} marks={false} label={`שורה ${i + 1} בסריקה`} /> : <span className="block h-10" />}</span>
                  <span className="font-text text-[19px] leading-[30px] [overflow-wrap:anywhere]">
                    {l.region !== "main" && <span className="chip me-2 align-middle">{REGION_LABEL[l.region]}</span>}
                    {suspectPlacement(l) && <span className="chip me-2 align-middle border-danger text-danger" title="הטקסט רחוק מאוד ממה שהמודל קרא בשורה הזו: כנראה טקסט של שורה אחרת.">{l.unplaced ? "לא נמצא בתעתוק" : "שיבוץ חשוד"}</span>}
                    {l.auto_added && l.status !== "approved" && <span className="chip me-2 align-middle" title="המנוע ראה כאן כתב שאף שורה לא כיסתה, הוסיף שורה וקרא אותה. אם זו לא שורה (כתם, חותמת, כתב מהצד השני של הדף): “מחק שורה”.">נוספה לבד</span>}{l.auto_split && l.status !== "approved" && <span className="chip me-2 align-middle" title="המנוע מצא כאן שורה אחת שחצתה את הרווח בין שני טורים, ופיצל אותה לבד לשני חלקים (כל חלק נקרא מחדש). אם זו בעצם שורה אחת: “אחד עם שורה שאבחר” מחבר אותן בחזרה.">פוצלה לבד</span>}
                    {l.likely && l.status !== "approved" && !suspectPlacement(l) && <span className="chip me-2 align-middle">כנראה נכון</span>}
                    <MarkedText line={l} />
                    {showModel && <ModelReading line={l} compact />}
                  </span>
                  <span className="self-center">
                    {picked ? (
                      <span className={`grid h-6 w-6 place-items-center rounded-[4px] border-[1.5px] ${picked.has(l.id) ? "border-accent bg-accent text-accent-ink" : "border-line-strong bg-white"}`}>
                        {picked.has(l.id) && <Check size={15} strokeWidth={2.5} aria-hidden="true" />}
                      </span>
                    ) : l.status === "approved"
                      ? <span className="grid h-6 w-6 place-items-center rounded-full bg-[var(--approved)] text-accent-ink" title="מאושרת"><Check size={15} strokeWidth={2.5} aria-label="מאושרת" /></span>
                      : <span className="block h-6 w-6 rounded-full border-[1.5px] border-line-strong" title="עוד לא אושרה" aria-label="עוד לא אושרה" />}
                  </span>
                </button>
              )
            ) : on ? (
              <div className="grid grid-cols-[36px_minmax(0,1fr)] gap-3 border-b border-line bg-accent-tint px-2 py-2 phone:grid-cols-[24px_minmax(0,1fr)] phone:gap-2">
                <span className="num pt-1 text-end text-[15px] text-muted">{i + 1}</span>
                <div className="grid gap-3 pb-2">{editor}</div>
              </div>
            ) : (
              <button onClick={(e) => (picked ? onTogglePick?.(l.id, e.shiftKey) : onPick(l.id))}
                      aria-pressed={picked ? picked.has(l.id) : undefined}
                      className={`grid w-full cursor-pointer grid-cols-[36px_minmax(0,1fr)_28px] items-baseline gap-3 border-b border-line px-2 py-1.5 text-start hover:bg-surface phone:grid-cols-[24px_minmax(0,1fr)_24px] phone:gap-2 ${l.status === "approved" ? "bg-[var(--approved-bg)] text-ink" : "text-muted"}`}>
                <span className="num text-end text-[15px] text-muted">{i + 1}</span>
                <span className="font-text text-[19px] leading-[33px] [overflow-wrap:anywhere]">
                  {l.region !== "main" && <span className="chip me-2 align-middle">{REGION_LABEL[l.region]}</span>}
                  {suspectPlacement(l) && (l.unplaced
                    ? <span className="chip me-2 align-middle border-danger text-danger" title="הטקסט שהתעתוק נתן לשורה הזו היה של שורה אחרת, ולכן לא נכנס. מוצג מה שהמודל קרא.">לא נמצא בתעתוק</span>
                    : <span className="chip me-2 align-middle border-danger text-danger" title="הטקסט רחוק מאוד ממה שהמודל קרא בשורה הזו: כנראה טקסט של שורה אחרת.">שיבוץ חשוד</span>)}
                  {l.auto_added && l.status !== "approved" && <span className="chip me-2 align-middle" title="המנוע ראה כאן כתב שאף שורה לא כיסתה, הוסיף שורה וקרא אותה. אם זו לא שורה (כתם, חותמת, כתב מהצד השני של הדף): “מחק שורה”.">נוספה לבד</span>}{l.auto_split && l.status !== "approved" && <span className="chip me-2 align-middle" title="המנוע מצא כאן שורה אחת שחצתה את הרווח בין שני טורים, ופיצל אותה לבד לשני חלקים (כל חלק נקרא מחדש). אם זו בעצם שורה אחת: “אחד עם שורה שאבחר” מחבר אותן בחזרה.">פוצלה לבד</span>}
                  {l.likely && l.status !== "approved" && !suspectPlacement(l) && <span className="chip me-2 align-middle" title="מהתעתוק, בין שתי שורות ודאיות: כנראה נכון. מומלץ להעיף מבט ולאשר.">כנראה נכון</span>}
                  <MarkedText line={l} />
                  {showModel && <ModelReading line={l} compact />}
                </span>
                <span className="self-center">
                  {picked ? (
                    <span className={`grid h-6 w-6 place-items-center rounded-[4px] border-[1.5px] ${picked.has(l.id) ? "border-accent bg-accent text-accent-ink" : "border-line-strong bg-white"}`}
                          aria-label={picked.has(l.id) ? "נבחרה" : "לא נבחרה"}>
                      {picked.has(l.id) && <Check size={15} strokeWidth={2.5} aria-hidden="true" />}
                    </span>
                  ) : l.status === "approved"
                    ? <span className="grid h-6 w-6 place-items-center rounded-full bg-[var(--approved)] text-accent-ink" title="מאושרת"><Check size={15} strokeWidth={2.5} aria-label="מאושרת" /></span>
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

/** The text field of the active line. A text area that wraps and grows, so the whole line is
 *  always in view; behind it, the same text with the words the engine was unsure of marked
 *  (while the line still reads as the engine read it). A line has no line breaks: Enter
 *  approves (see the keyboard handler) and pasted breaks become spaces. */
export function LineField({ line, index, fieldRef, size, onText, onSize, legend = true, reading = false }: {
  line: Line; index: number; fieldRef: React.RefObject<HTMLTextAreaElement | null>; size: number;
  onText: (t: string) => void; onSize?: (delta: number) => void;
  /** The engine is cutting this line to the writing and reading it now. */
  reading?: boolean;
  /** The small key to the doubt marks under the field (left out where space is short). */
  legend?: boolean;
}) {
  useLayoutEffect(() => {
    const el = fieldRef.current;
    if (!el) return;
    // scrollHeight leaves out the border (the 3px underline), so add it back.
    const fit = () => { el.style.height = "auto"; el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`; };
    fit();
    // Measured again once the transcription font has loaded (the fallback font is wider).
    void document.fonts?.ready.then(fit);
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [fieldRef, line.text, size]);
  const marks = wordMarks(line, useContext(DoubtContext));
  const font = { fontSize: size, lineHeight: `${Math.round(size * 1.5)}px` };
  const shown: React.ReactNode[] = [];
  let at = 0;
  marks.forEach((m, i) => {
    if (m.start > at) shown.push(line.text.slice(at, m.start));
    shown.push(<mark key={i} className={fieldMarkClass(m.level)}>{m.text}</mark>);
    at = m.end;
  });
  shown.push(line.text.slice(at) + "​");
  return (
    <div className="grid gap-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <label htmlFor="line-field" className="eyebrow">
          התעתוק של שורה <span className="num">{index + 1}</span>
          {line.source === "manual" ? " · נוספה ידנית" : ""}
          {line.region !== "main" ? ` · ${REGION_LABEL[line.region]}` : ""}
          {reading ? " · המודל קורא את השורה…" : ""}
        </label>
        {line.status === "approved" && <span className="chip chip-ok inline-flex items-center gap-1"><Check size={14} strokeWidth={2} aria-hidden="true" /> מאושרת</span>}
        <span className="flex-1" />
        {onSize && (
          <span className="inline-flex items-center" role="group" aria-label="גודל הטקסט בשדה">
            <button type="button" className="btn btn-quiet min-h-8 px-2 text-[15px]" onClick={() => onSize(-3)} disabled={size <= 22} aria-label="הקטן את הטקסט" title="הקטן את הטקסט">א−</button>
            <button type="button" className="btn btn-quiet min-h-8 px-2 text-[15px]" onClick={() => onSize(3)} disabled={size >= 42} aria-label="הגדל את הטקסט" title="הגדל את הטקסט">א+</button>
          </span>
        )}
      </div>
      <div className="relative bg-surface focus-within:bg-white">
        <div aria-hidden="true" className="field field-wrap pointer-events-none absolute inset-0 !border-b-transparent !bg-transparent text-transparent" style={font}>{shown}</div>
        <textarea id="line-field" ref={fieldRef} className="field field-wrap relative !bg-transparent" dir="rtl" lang="he" autoComplete="off"
                  spellCheck={false} rows={1} style={font}
                  value={line.text} onChange={(e) => onText(e.target.value.replace(/\s*[\r\n]+\s*/g, " "))} />
      </div>
      {legend && marks.length > 0 && (
        <div className="flex flex-wrap gap-x-4 gap-y-1 pt-1 text-[13px] text-muted" aria-hidden="true">
          {marks.some((m) => m.level === "high") && <span className="inline-flex items-center gap-1.5"><span className="doubt-high font-text text-[15px]">מילה</span>כנראה שגוי</span>}
          {marks.some((m) => m.level === "check") && <span className="inline-flex items-center gap-1.5"><span className="doubt-word font-text text-[15px]">מילה</span>כדאי לבדוק</span>}
          {marks.some((m) => m.level === "ai") && <span className="inline-flex items-center gap-1.5"><span className="doubt-ai font-text text-[15px]">מילה</span>בדיקת AI קוראת אחרת</span>}
          <span>מסומנות גם בסריקה, בקו מתחת למילה</span>
        </div>
      )}
    </div>
  );
}

const keep = (e: React.MouseEvent) => e.preventDefault();

/** Under the field: the words to look at, what the model read, and the actions. The primary
 *  action is always first; rare actions (merge, split, the line's box, its kind, delete) wait
 *  under "more actions". */
export function LineActions({ line, index, total, onMoveTo, column, onApprove, onUnsure, onPrev, onNext, onMissing, onDelete, onRegion, onUndo, onMergeNext, onMergePick, onSplit, onBox, onOrder, span, windowHint, onPickWord, onReplaceWord, onAddWord, onAi, aiBusy = false, fixedBar = false, mobileExtra, dense = false, slim = false }: {
  line: Line; index: number; total: number;
  /** Move this line to another number on the page (the others keep their order). */
  onMoveTo?: (n: number) => void;
  /** The line's column: set by hand, or found automatically (shown as "auto: …"). */
  column?: { value: "R" | "L" | "full" | null; auto: "R" | "L" | "full"; set: (c: "R" | "L" | "full" | null) => void };
  onApprove: () => void; onUnsure: () => void; onPrev: () => void;
  onMissing: () => void; onDelete: () => void; onRegion: (r: Region) => void; onUndo: () => void;
  onMergeNext: () => void; onMergePick: () => void; onSplit: () => void; onBox?: () => void; onOrder?: () => void;
  /** Where the transcription starts and ends: is this line marked as either, and the marking. */
  span?: { start: boolean; end: boolean; mark: (which: "start" | "end", on: boolean) => void };
  /** This line is one piece of a line cut by a window in the writing. */
  windowHint?: { numbers: number[]; onMerge: () => void } | null;
  /** Select a word in the field, so typing replaces it. */
  onPickWord: (span: [number, number]) => void;
  /** Put a suggested reading in place of a marked word. */
  onReplaceWord?: (span: [number, number], text: string) => void;
  /** The marked word is correct: into the dictionary, so it is not marked again. */
  onAddWord?: (word: string) => void;
  /** A correction the AI review offers on a word of the line: take it, or turn it down. */
  onAi?: (s: AiSuggestion, take: boolean) => void;
  aiBusy?: boolean;
  /** On a phone: the actions in a bar fixed above the bottom bar (the line view). */
  fixedBar?: boolean; onNext?: () => void; mobileExtra?: React.ReactNode;
  /** Beside the whole scan ("the page and the scan"): little above the line's actions, so each
   *  line stays level with its line on the scan. The window note is in the page's bar, and the
   *  doubtful words open on a click. */
  dense?: boolean;
  /** The toolbox is beside the work (a computer): under the line only approve and back; the
   *  rest of the line's tools are in the toolbox (the owner, 13.12.2026: no menus under the line). */
  slim?: boolean;
}) {
  const allMarks = wordMarks(line, useContext(DoubtContext));
  const marks = dictionaryOnly(allMarks);
  const aiMarks = allMarks.filter((m) => m.ai);
  const next = Math.min(index + 2, total);
  const [showWords, setShowWords] = useState(false);
  return (
    <div className={dense ? "grid gap-2" : "grid gap-3"}>
      {dense && allMarks.length > 0 && (
        <button type="button" className="link justify-self-start text-[15px]" aria-expanded={showWords} onClick={() => setShowWords((v) => !v)}>
          {allMarks.length === 1 ? "מילה אחת מסומנת" : <><span className="num">{allMarks.length}</span> מילים מסומנות</>}
          {showWords ? " · הסתר" : marks.some((m) => m.alt.length) || aiMarks.length ? " · הצג עם הצעות" : " · הצג לבחירה"}
        </button>
      )}
      {!dense && windowHint && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border border-line bg-surface px-3 py-2 text-[15px]">
          <span className="min-w-0 flex-[1_1_240px]">
            שורות <span className="num">{windowHint.numbers.join(" ו-")}</span> נראות כמו שורה אחת עם חלון באמצע (רווח בכתב).
          </span>
          <button className="btn" onClick={windowHint.onMerge}><Combine {...ICON} /> אחד לשורה אחת</button>
        </div>
      )}
      {marks.length > 0 && (!dense || showWords) && (
        <div className="grid gap-2.5 border border-line bg-surface px-4 py-3">
          <p className="m-0">
            {marks.length === 1 ? "המנוע לא בטוח במילה אחת בשורה." : <>המנוע לא בטוח ב-<span className="num">{marks.length}</span> מילים בשורה.</>}
            {" "}מה כתוב שם? <span className="eyebrow">לחיצה על המילה בוחרת אותה בשדה, וההקלדה מחליפה אותה{marks.some((m) => m.alt.length) ? ". לחיצה על הצעה שמה אותה במקום המילה (Ctrl+Z מחזיר)" : ""}{onAddWord ? '. מילה נכונה שסומנה: "הוסף למילון" (Alt+4)' : ""}.</span>
          </p>
          <div className={marks.some((m) => m.alt.length) ? "grid gap-2" : "flex flex-wrap gap-2"}>
            {marks.map((m, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2">
                <button type="button" className="btn min-h-11 gap-2.5 bg-paper px-3.5 hover:!border-accent" onClick={() => onPickWord([m.start, m.end])}>
                  <span className={`font-text text-[21px] ${markClass(m.level)}`}>{m.text}</span>
                  <span className="text-[13px] text-muted">{markLabel(m)}</span>
                </button>
                {/* Readings from the lexicon, to put in its place with one click (never by themselves). */}
                {m.alt.length > 0 && onReplaceWord && (
                  <span className="inline-flex flex-wrap items-center gap-1.5" role="group" aria-label={`הצעות במקום ${m.text}`}>
                    <span className="text-[13px] text-muted">אולי:</span>
                    {m.alt.map((a) => (
                      <button key={a} type="button" className="btn min-h-10 px-3 font-text text-[20px] hover:!border-accent"
                              title={`החלף את "${m.text}" ב"${a}"`} onClick={() => onReplaceWord([m.start, m.end], a)}>{a}</button>
                    ))}
                  </span>
                )}
                {/* The word is right and only the dictionary did not know it. */}
                {onAddWord && (
                  <button type="button" className="btn btn-quiet min-h-10 gap-1.5 px-2.5 text-[14px] text-muted hover:text-ink"
                          title={`"${m.text}" נכונה: להוסיף אותה למילון, כדי שלא תסומן יותר (Alt+4 על המילה)`}
                          onClick={() => onAddWord(m.text)}>
                    <BookPlus {...ICON} /> הוסף למילון
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
      {/* The AI review reads these words otherwise (the owner, 15.12.2026: also words the
          dictionary does not mark). Nothing goes in until it is taken here or in the table. */}
      {aiMarks.length > 0 && onAi && (!dense || showWords) && (
        <div className="grid gap-2.5 border border-line bg-surface px-4 py-3">
          <p className="m-0">
            {aiMarks.length === 1 ? "בדיקת ה-AI קוראת מילה אחת בשורה אחרת." : <>בדיקת ה-AI קוראת <span className="num">{aiMarks.length}</span> מקומות בשורה אחרת.</>}
            {" "}<span className="eyebrow">&quot;החלף&quot; שם את הקריאה שלה במקום (השורה לא מאושרת מזה). לחיצה על המילה בוחרת אותה בשדה.</span>
          </p>
          <div className="grid gap-2">
            {aiMarks.map((m) => (
              <div key={m.ai!.id} className="flex flex-wrap items-center gap-2">
                <button type="button" className="btn min-h-11 gap-2.5 bg-paper px-3.5 hover:!border-accent" onClick={() => onPickWord([m.start, m.end])}>
                  <span className="font-text text-[21px] doubt-ai">{m.text}</span>
                </button>
                <span className="text-muted" aria-hidden="true">←</span>
                <button type="button" className="btn min-h-11 gap-2 px-3.5 hover:!border-accent" disabled={aiBusy}
                        title={`החלף את "${m.text}" ב"${m.ai!.to}"`} onClick={() => onAi(m.ai!, true)}>
                  <span className="font-text text-[21px]">{m.ai!.to}</span>
                  <span className="text-[13px] text-muted">החלף</span>
                </button>
                <button type="button" className="btn btn-quiet min-h-10 px-2.5 text-[14px] text-muted hover:text-ink" disabled={aiBusy}
                        title="המודל קרא נכון: לדחות את ההצעה" onClick={() => onAi(m.ai!, false)}>
                  <X {...ICON} /> דחה
                </button>
                <span className="text-[13px] text-muted">{m.ai!.kind_label}{m.ai!.why ? ` · ${m.ai!.why}` : ""}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      <ModelReading line={line} />
      {/* One style for every secondary button. On a phone: the primary action across, then
          an even grid of two columns; in the line view the actions are a bar above the bottom bar. */}
      <div className={`flex flex-wrap items-center gap-2 phone:grid phone:grid-cols-2 ${fixedBar ? "bars:hidden" : ""}`}>
        <button className="btn btn-primary btn-big phone:col-span-2" onClick={onApprove}>
          <Check {...ICON} /> {index < total - 1 ? <>אשר והמשך לשורה <span className="num">{next}</span></> : "אשר את השורה האחרונה"}
          <kbd className="ms-1 rounded-[2px] border border-current px-1.5 font-ui text-[12px] font-normal leading-5 opacity-75">Enter</kbd>
        </button>
        <button className="btn phone:px-2" onClick={onPrev} disabled={index === 0}><ChevronRight {...ICON} /> חזרה לשורה <span className="num">{Math.max(index, 1)}</span></button>
        <button className="btn phone:px-2" onClick={onUnsure} title="השורה נשארת לא מאושרת ולא תיכנס לאימון (Alt+2)"><CircleHelp {...ICON} /> קריאה מסופקת</button>
        {!slim && <>
        <span className="flex-1 phone:hidden" />
        <button className="btn phone:px-2" onClick={onMissing}><Plus {...ICON} /> חסרה כאן שורה</button>
        <MoreMenu items={[
          { label: "אחד עם השורה הבאה", icon: <Combine {...ICON} />, onClick: onMergeNext, disabled: index >= total - 1 },
          { label: "אחד עם שורה שאבחר", icon: <Combine {...ICON} />, onClick: onMergePick },
          { label: "פצל לשתיים", icon: <Scissors {...ICON} />, onClick: onSplit },
          ...(onBox ? [{ label: "התאם את גבולות השורה", icon: <Crop {...ICON} />, onClick: onBox, hint: "מילה נשארה מחוץ לשורה? המנוע יקרא אותה מחדש" }] : []),
          ...(onOrder ? [{ label: "סדר את השורות מכאן", icon: <ListOrdered {...ICON} />, onClick: onOrder, hint: "השורות לא בסדר? לוחצים עליהן לפי סדר הקריאה" }] : []),
          ...(span ? [
            { label: span.start ? "בטל: התעתוק מתחיל בשורה הזו" : "התעתוק מתחיל בשורה הזו", icon: <FileText {...ICON} />, onClick: () => span.mark("start", !span.start), hint: "השורות שלפניה לא יקבלו טקסט מהתעתוק" },
            { label: span.end ? "בטל: התעתוק נגמר בשורה הזו" : "התעתוק נגמר בשורה הזו", icon: <FileText {...ICON} />, onClick: () => span.mark("end", !span.end), hint: "השורות שאחריה לא יקבלו טקסט מהתעתוק" },
          ] : []),
          "sep",
          { label: "בטל את הפעולה האחרונה", icon: <Undo2 {...ICON} />, onClick: onUndo, hint: "Ctrl+Z" },
          "sep",
          { label: "מחק את השורה", icon: <Trash2 {...ICON} />, onClick: onDelete, danger: true },
        ]} region={line.region} onRegion={onRegion} lineNo={index + 1} />
        </>}
        <span className="ms-auto inline-flex flex-wrap items-center gap-3">
          {onMoveTo && <PositionField index={index} total={total} onMove={onMoveTo} />}
          {column && <ColumnSelect {...column} />}
          {slim && <RegionSelect region={line.region} onRegion={onRegion} />}
        </span>
      </div>
      {slim && fixedBar && <div className="hidden bars:flex"><RegionSelect region={line.region} onRegion={onRegion} /></div>}
      {fixedBar && (
        <div className={`phone-bar ${slim ? "phone-bar-3" : ""}`} role="group" aria-label="הגהה">
          {/* A tap here does not take the focus from the field: if the keyboard is open it stays
              open, and if it is closed it stays closed. */}
          <button className="btn btn-icon" onMouseDown={keep} onClick={onPrev} disabled={index === 0} aria-label="לשורה הקודמת"><ChevronRight {...ICON} /></button>
          <button className="btn btn-primary" onMouseDown={keep} onClick={onApprove}><Check {...ICON} /> {index < total - 1 ? "אשר והמשך" : "אשר"}</button>
          <button className="btn btn-icon" onMouseDown={keep} onClick={onNext} disabled={index >= total - 1} aria-label="לשורה הבאה, בלי לאשר"><ChevronLeft {...ICON} /></button>
          {!slim && <MoreMenu compact items={[
            { label: "קריאה מסופקת", icon: <CircleHelp {...ICON} />, onClick: onUnsure, hint: "השורה נשארת לא מאושרת ולא תיכנס לאימון" },
            { label: "חסרה כאן שורה", icon: <Plus {...ICON} />, onClick: onMissing },
            "sep",
          { label: "אחד עם השורה הבאה", icon: <Combine {...ICON} />, onClick: onMergeNext, disabled: index >= total - 1 },
          { label: "אחד עם שורה שאבחר", icon: <Combine {...ICON} />, onClick: onMergePick },
          { label: "פצל לשתיים", icon: <Scissors {...ICON} />, onClick: onSplit },
          ...(onBox ? [{ label: "התאם את גבולות השורה", icon: <Crop {...ICON} />, onClick: onBox, hint: "מילה נשארה מחוץ לשורה? המנוע יקרא אותה מחדש" }] : []),
          ...(onOrder ? [{ label: "סדר את השורות מכאן", icon: <ListOrdered {...ICON} />, onClick: onOrder, hint: "השורות לא בסדר? לוחצים עליהן לפי סדר הקריאה" }] : []),
          ...(span ? [
            { label: span.start ? "בטל: התעתוק מתחיל בשורה הזו" : "התעתוק מתחיל בשורה הזו", icon: <FileText {...ICON} />, onClick: () => span.mark("start", !span.start), hint: "השורות שלפניה לא יקבלו טקסט מהתעתוק" },
            { label: span.end ? "בטל: התעתוק נגמר בשורה הזו" : "התעתוק נגמר בשורה הזו", icon: <FileText {...ICON} />, onClick: () => span.mark("end", !span.end), hint: "השורות שאחריה לא יקבלו טקסט מהתעתוק" },
          ] : []),
          "sep",
          { label: "בטל את הפעולה האחרונה", icon: <Undo2 {...ICON} />, onClick: onUndo, hint: "Ctrl+Z" },
          "sep",
          { label: "מחק את השורה", icon: <Trash2 {...ICON} />, onClick: onDelete, danger: true },
        ]} region={line.region} onRegion={onRegion} lineNo={index + 1} extra={mobileExtra} />}
        </div>
      )}
    </div>
  );
}

/** The line's number on the page, to type another: the line moves there and the others keep their
 *  order (the owner, 15.12.2026: "change it to another line without ordering the lines"). Enter
 *  or leaving the field moves it; Escape puts the number back. */
function PositionField({ index, total, onMove }: { index: number; total: number; onMove: (n: number) => void }) {
  const [v, setV] = useState(String(index + 1));
  useEffect(() => setV(String(index + 1)), [index]);
  const commit = () => {
    const n = Number(v);
    if (Number.isInteger(n) && n >= 1 && n <= total && n !== index + 1) onMove(n);
    else setV(String(index + 1));
  };
  return (
    <label className="inline-flex items-center gap-2 whitespace-nowrap text-[14px] text-muted" title="כותבים מספר אחר ולוחצים Enter: השורה עוברת למקום הזה, והשאר שומרות על הסדר שלהן. Ctrl+Z מחזיר.">
      מספר השורה
      <input type="number" inputMode="numeric" min={1} max={total} value={v} aria-label="מספר השורה בעמוד"
             className="num w-16 border border-line bg-surface px-1.5 py-1 text-[14px] text-ink"
             onChange={(e) => setV(e.target.value)} onBlur={commit}
             onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); commit(); } if (e.key === "Escape") setV(String(index + 1)); }} />
    </label>
  );
}

/** Which column this line is in, by hand (the owner, 15.12.2026: "per line and not the whole
 *  page"): right, left, across the page, or found automatically from where it stands. */
function ColumnSelect({ value, auto, set }: { value: "R" | "L" | "full" | null; auto: "R" | "L" | "full"; set: (c: "R" | "L" | "full" | null) => void }) {
  const name = { R: "ימין", L: "שמאל", full: "רוחב מלא" } as const;
  return (
    <label className="inline-flex items-center gap-2 whitespace-nowrap text-[14px] text-muted" title="באיזה טור השורה. &quot;לבד&quot;: לפי המקום שלה בעמוד. שורה שאינה בטור (מילים גדולות ליד כתב קטן): רוחב מלא.">
      טור
      <select className="border border-line bg-surface px-1.5 py-1 text-[14px] text-ink" value={value ?? ""} aria-label="הטור של השורה"
              onChange={(e) => set((e.target.value || null) as "R" | "L" | "full" | null)}>
        <option value="">לבד ({auto === "full" ? "בלי טור" : name[auto]})</option>
        <option value="R">ימין</option>
        <option value="L">שמאל</option>
        <option value="full">רוחב מלא (בלי טור)</option>
      </select>
    </label>
  );
}

/** The line's kind (body, margin, heading...), a small choice beside the line's buttons when the
 *  toolbox is shown (it was in the line's menu). */
function RegionSelect({ region, onRegion }: { region: Region; onRegion: (r: Region) => void }) {
  return (
    <label className="ms-auto inline-flex items-center gap-2 whitespace-nowrap text-[14px] text-muted">
      סוג השורה
      <select className="border border-line bg-surface px-1.5 py-1 text-[14px] text-ink" value={region} onChange={(e) => onRegion(e.target.value as Region)}>
        {(Object.keys(REGION_LABEL) as Region[]).map((r) => <option key={r} value={r}>{REGION_LABEL[r]}</option>)}
      </select>
    </label>
  );
}

type MenuItem = "sep" | { label: string; icon: React.ReactNode; onClick: () => void; disabled?: boolean; danger?: boolean; hint?: string };

/** "More actions": on a computer a small menu that opens above the button; on a phone a sheet
 *  across the bottom of the screen, with large rows. Escape, a click outside or "close" closes it. */
function MoreMenu({ items, region, onRegion, lineNo, compact = false, extra, title }: {
  items: MenuItem[]; region?: Region; onRegion?: (r: Region) => void; lineNo?: number; compact?: boolean; extra?: React.ReactNode;
  /** A menu for something other than a line (the page's tools): its button and heading. No line kind then. */
  title?: string;
}) {
  const [open, setOpen] = useState(false);
  const narrow = useNarrow();
  const box = useRef<HTMLDivElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  // On a computer the menu is drawn over the whole page, next to the button (not inside the
  // list of lines, which scrolls and would cut it): above the button if there is room, else below.
  const [pos, setPos] = useState<{ top: number; end: number } | null>(null);
  useLayoutEffect(() => {
    if (!open || narrow) { setPos(null); return; }
    const b = button.current?.getBoundingClientRect(), m = sheet.current;
    if (!b || !m) return;
    const h = m.offsetHeight;
    const top = b.top - h - 6 >= 8 ? b.top - h - 6 : Math.min(b.bottom + 6, innerHeight - h - 8);
    setPos({ top: Math.max(8, top), end: Math.max(8, b.left) });
  }, [open, narrow]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { const t = e.target as Node; if (!box.current?.contains(t) && !sheet.current?.contains(t)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); button.current?.focus(); } };
    // The button moved away from the menu (the page or the list scrolled, the window changed): close.
    const moved = (e: Event) => { if (!narrow && !sheet.current?.contains(e.target as Node)) setOpen(false); };
    addEventListener("mousedown", away);
    addEventListener("keydown", esc, true);
    addEventListener("scroll", moved, true);
    addEventListener("resize", moved);
    (sheet.current ?? box.current)?.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")?.focus({ preventScroll: true });
    return () => { removeEventListener("mousedown", away); removeEventListener("keydown", esc, true); removeEventListener("scroll", moved, true); removeEventListener("resize", moved); };
  }, [open, narrow]);
  return (
    <div ref={box} className="relative phone:contents">
      <button ref={button} className={compact ? "btn btn-icon" : title ? "btn" : "btn w-full phone:px-2"} aria-haspopup="menu" aria-expanded={open} aria-label={compact ? "עוד פעולות" : undefined} onClick={() => setOpen((o) => !o)}>
        <MoreHorizontal {...ICON} />{compact ? null : ` ${title ?? "עוד פעולות"}`}
      </button>
      {open && createPortal(
        <>
          {narrow && <div className="fixed inset-0 z-[55] bg-[rgba(34,29,22,0.32)]" aria-hidden="true" onClick={() => setOpen(false)} />}
          <div ref={sheet} role="menu" aria-label={title ?? `פעולות על שורה ${lineNo}`}
               style={narrow ? undefined : { top: pos?.top ?? -9999, insetInlineEnd: pos?.end ?? 0, visibility: pos ? "visible" : "hidden" }}
               className={narrow
                 ? "fixed inset-x-0 bottom-0 z-[56] grid max-h-[88dvh] overflow-auto border-t border-line bg-surface px-3 pb-[calc(12px+env(safe-area-inset-bottom,0px))] pt-2 shadow-[var(--pop-shadow)]"
                 : "fixed z-[56] grid w-[300px] border border-line bg-surface p-1.5 shadow-[var(--pop-shadow)]"}>
            {narrow && (
              <div className="flex items-center justify-between px-2.5 pb-1">
                <b className="text-[17px]">{title ?? <>פעולות על שורה <span className="num">{lineNo}</span></>}</b>
                <button type="button" className="btn btn-quiet btn-icon" onClick={() => setOpen(false)} aria-label="סגור"><X {...ICON} /></button>
              </div>
            )}
            {items.map((it, i) => it === "sep" ? <hr key={i} className="my-1 border-line" /> : (
              <button key={i} role="menuitem" disabled={it.disabled} title={it.hint}
                      className={`flex min-h-11 items-center gap-3 px-2.5 text-start hover:bg-accent-tint disabled:opacity-40 phone:min-h-12 ${it.danger ? "text-danger" : ""}`}
                      onClick={() => { setOpen(false); it.onClick(); }}>
                {it.icon}<span className="min-w-0 flex-1">{it.label}</span>{it.hint === "Ctrl+Z" && <span className="eyebrow text-[13px] phone:hidden" dir="ltr">Ctrl+Z</span>}
              </button>
            ))}
            {extra && <><hr className="my-1 border-line" /><div className="grid gap-1.5 px-2.5 py-1.5"><span className="text-[13px] text-muted">תצוגת הסריקה</span>{extra}</div></>}
            {region && onRegion && <hr className="my-1 border-line" />}
            {region && onRegion && <label className="flex min-h-11 items-center gap-3 px-2.5 phone:min-h-12" title="כותרת, מספר עמוד ומילת קישור לא נכנסים לתעתוק הרציף">
              <Tag {...ICON} /><span className="whitespace-nowrap">סוג השורה</span>
              <select className="min-w-0 flex-1 border border-line bg-paper px-2 py-1.5 text-[15px] text-ink" value={region}
                      onChange={(e) => { onRegion(e.target.value as Region); setOpen(false); }}>
                {(Object.keys(REGION_LABEL) as Region[]).map((r) => <option key={r} value={r}>{REGION_LABEL[r]}</option>)}
              </select>
            </label>}
          </div>
        </>,
        document.body)}
    </div>
  );
}

/** Every page of the manuscript as one small cell: filled when proofread, outlined with a
 *  tint for this page, half for pages under way. A click opens the page. */
function PageStrip({ slug, pages, current, live }: {
  slug: string; pages: PageSummary[]; current: number; live: { lines: number; approved: number } | null;
}) {
  if (pages.length < 2) return null;
  const many = pages.length > 60;
  return (
    <nav aria-label="העמודים בכתב היד" className={`flex min-w-[180px] max-w-[640px] flex-1 items-center ${many ? "gap-px" : "gap-[3px]"}`}>
      {pages.map((p) => {
        const s = p.page === current && live ? { ...p, ...live } : p;
        const state = s.lines > 0 && s.approved === s.lines ? "הוגה" : s.approved > 0 ? "בהגהה" : "טרם הוגה";
        const cls = p.page === current ? "h-3.5 border-2 border-accent bg-accent-tint"
          : state === "הוגה" ? "h-2.5 border border-[var(--approved)] bg-[var(--approved)]"
          : state === "בהגהה" ? "h-2.5 border border-[var(--approved)] bg-[linear-gradient(to_left,var(--approved)_50%,transparent_50%)]"
          : "h-2.5 border border-line-strong";
        return (
          <Link key={p.page} href={`/m/${slug}/p/${p.page}`} className={`block min-w-[3px] flex-1 rounded-[1px] ${cls}`}
                aria-label={`עמוד ${p.page}: ${state}`} aria-current={p.page === current ? "page" : undefined} title={`עמוד ${p.page}: ${state}${p.test ? " · עמוד בדיקה" : ""}`} />
        );
      })}
    </nav>
  );
}

/** The lines of the page as small cells: approved filled, the active one dark. */
function LineBar({ lines, activeId, onPick }: { lines: Line[]; activeId: string | null; onPick: (id: string) => void }) {
  if (lines.length < 2) return null;
  return (
    <span className="flex w-[200px] max-w-full items-center gap-[2px] phone:w-full" role="group" aria-label="השורות בעמוד">
      {lines.map((l, i) => (
        <button key={l.id} type="button" onClick={() => onPick(l.id)} tabIndex={-1}
                className={`h-1.5 min-w-[2px] flex-1 cursor-pointer rounded-[1px] ${l.id === activeId ? "bg-ink" : l.status === "approved" ? "bg-[var(--approved)]" : "bg-line"}`}
                aria-label={`שורה ${i + 1}`} title={`שורה ${i + 1}${l.status === "approved" ? ": מאושרת" : ""}`} />
      ))}
    </span>
  );
}

/** How the scan is shown: for reading only. Recognition and training always use the scan itself. */
function ViewSwitch({ view, onChange }: { view: ScanFilter; onChange: (v: ScanFilter) => void }) {
  const hint = "לקריאה בלבד. הזיהוי והאימון תמיד על הסריקה עצמה.";
  return (
    <>
      <span className="inline-flex border border-line bg-surface phone:hidden" role="group" aria-label="תצוגת הסריקה" title={hint}>
        {(Object.keys(VIEW_LABEL) as ScanFilter[]).map((v) => (
          <button key={v} type="button" aria-pressed={view === v} onClick={() => onChange(v)}
                  className={`min-h-8 px-2.5 text-[13px] ${view === v ? "bg-accent-tint font-semibold text-ink" : "text-muted hover:text-ink"}`}>
            {VIEW_LABEL[v]}
          </button>
        ))}
      </span>
      <label className="inline-flex items-center gap-2 text-[14px] text-muted desk:hidden" title={hint}>
        <Eye {...ICON} /><span className="sr-only">תצוגת הסריקה</span>
        <select className="min-h-9 border border-line bg-surface px-2 text-[14px] text-ink" value={view} onChange={(e) => onChange(e.target.value as ScanFilter)}>
          {(Object.keys(VIEW_LABEL) as ScanFilter[]).map((v) => <option key={v} value={v}>{VIEW_LABEL[v]}</option>)}
        </select>
      </label>
    </>
  );
}

/** "The whole page" beside the line view: the page as running text, or the whole scan.
 *  On a narrow screen it sits under the line and opens with a tap. */
function PagePanel({ tab, onTab, tools, text, scan, approved, total }: {
  tab: "text" | "scan"; onTab: (t: "text" | "scan") => void; tools: React.ReactNode;
  text: React.ReactNode; scan: React.ReactNode; approved: number; total: number;
}) {
  const [open, setOpen] = useState(false);
  return (
    <aside className="min-w-0 border border-line bg-surface phone:hidden lg:sticky lg:top-[76px]" aria-label="הדף כולו">
      <button type="button" className="flex w-full items-center justify-between px-4 py-3 text-start font-semibold lg:hidden" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        הדף כולו <span className="num text-[14px] font-normal text-muted">אושרו {approved} מתוך {total} <ChevronDown {...ICON} className={`inline ${open ? "rotate-180" : ""}`} /></span>
      </button>
      <div className={open ? "border-t border-line lg:border-0" : "max-lg:hidden"}>
        <div className="flex border-b border-line px-2" role="tablist">
          {(["text", "scan"] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => onTab(t)}
                    className={`-mb-px border-b-2 px-3 py-2.5 text-[15px] ${tab === t ? "border-accent font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
              {t === "text" ? "הדף כטקסט" : "הסריקה המלאה"}
            </button>
          ))}
        </div>
        <div className="border-b border-line px-3 py-2.5">{tools}</div>
        {tab === "text" ? text : <div className="p-2">{scan}</div>}
      </div>
    </aside>
  );
}

/** The page as running text, as in a book: approved lines dark, the active line tinted, the
 *  rest muted. A click on a line opens it. */
function PageText({ lines, activeId, onPick }: { lines: Line[]; activeId: string | null; onPick: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = box.current?.querySelector<HTMLElement>(`[data-pl="${activeId}"]`);
    const b = box.current;
    if (!el || !b) return;
    const r = el.getBoundingClientRect(), br = b.getBoundingClientRect();
    if (r.top < br.top || r.bottom > br.bottom) b.scrollBy({ top: r.top - br.top - br.height / 3, behavior: "smooth" });
  }, [activeId]);
  return (
    <div ref={box} className="max-h-[calc(100dvh-260px)] min-h-[200px] overflow-auto px-4 py-3 font-text text-[19px] leading-[33px] max-lg:max-h-[60dvh]">
      {lines.map((l, i) => {
        const on = l.id === activeId;
        return (
          <span key={l.id}>
            <span data-pl={l.id} role="button" tabIndex={-1} onClick={() => onPick(l.id)}
                  className={`cursor-pointer rounded-[2px] px-0.5 hover:underline hover:decoration-line-strong ${on ? "bg-accent-tint text-ink outline outline-1 outline-accent" : l.status === "approved" ? "text-ink" : "text-muted"}`}>
              <sup className="num me-0.5 font-ui text-[11px] text-muted">{i + 1}</sup>
              {l.text || <span className="font-ui text-[14px]">(שורה ריקה)</span>}
            </span>{" "}
          </span>
        );
      })}
    </div>
  );
}

/** Page-wide actions: jump between the words the engine was unsure of, and approve what is left. */
function PageTools({ pending, doubt, confirm, onAsk, onCancel, onApprove, onNextDoubt, onOrder, onRealign, onPaste, layoutChecked, onLayoutChecked }: {
  pending: number; doubt: number; confirm: boolean; onOrder: () => void; onRealign?: () => void; onPaste: () => void;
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
      <button className="btn" onClick={onOrder} title="לוחצים על השורות לפי סדר הקריאה הנכון, מהראשונה">
        <ListOrdered {...ICON} /> סדר את השורות
      </button>
      {onRealign && (
        <button className="btn" onClick={onRealign} title="הטקסט מהתעתוק שהועלה, מחולק שוב על השורות של העמוד לפי הסדר שלהן עכשיו">
          שבץ מחדש את התעתוק
        </button>
      )}
      <button className="btn" onClick={onPaste} title="מדביקים את התעתוק של העמוד הזה, והוא מתחלק בין השורות">
        <ClipboardPaste {...ICON} /> הדבק תעתוק לעמוד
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
  [[["Alt", "4"]], "המילה המסומנת שתחת הסמן נכונה: הוסף למילון"],
  [[["Alt", "F"]], "חיפוש והחלפה בכל כתב היד"],
  [[["Ctrl", "Z"]], "בטל את הפעולה האחרונה (מחוץ לשדה העריכה)"],
  [[["Esc"]], "בטל כלי פתוח (איחוד, פיצול, גבולות שורה, הוספת שורה, סידור השורות)"],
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
        <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 phone:px-4">
          <h2 id="keys-title" className="title m-0 flex-1">קיצורי מקלדת</h2>
          <button ref={close} className="btn btn-icon" onClick={onClose} aria-label="סגור"><X {...ICON} /></button>
        </header>
        <table className="kbd m-0 w-full border-collapse px-7 text-[16px]">
          <tbody>
            {KEYS.map(([combos, what]) => (
              <tr key={what} className="border-b border-line last:border-0">
                <td className="whitespace-nowrap py-2.5 pe-4 ps-7 align-top phone:ps-4">
                  {combos.map((keys, i) => (
                    <span key={i}>{i > 0 && " / "}<span dir="ltr">{keys.map((k, j) => <span key={j}>{j > 0 && "+"}<kbd>{k}</kbd></span>)}</span></span>
                  ))}
                </td>
                <td className="py-2.5 pe-7 phone:pe-4">{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
