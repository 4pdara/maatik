"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { Trash2, X } from "lucide-react";
import type { PageSummary } from "@/lib/types";

const ICON = { size: 18, strokeWidth: 1.5 } as const;

function pageState(p: PageSummary): { text: string; cls: string } {
  if (!p.recognized) return { text: "לא זוהה", cls: "chip" };
  if (p.lines > 0 && p.approved === p.lines) return { text: "הוגה", cls: "chip chip-ok" };
  if (p.approved > 0) return { text: "בהגהה", cls: "chip" };
  return { text: "טרם הוגה", cls: "chip" };
}

/** The pages of a manuscript. An admin can tick pages (Shift+click for a range) and delete
 *  them together; they disappear at once, and the engine moves them aside in one request. */
export function PageGrid({ slug, pages, isAdmin }: { slug: string; pages: PageSummary[]; isAdmin: boolean }) {
  const router = useRouter();
  const [, startTransition] = useTransition();
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [gone, setGone] = useState<Set<number>>(new Set());
  const [ask, setAsk] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const lastClicked = useRef<number | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const shown = pages.filter((p) => !gone.has(p.page));

  // Pages the server no longer lists are really gone: forget them.
  useEffect(() => {
    const listed = new Set(pages.map((p) => p.page));
    setGone((g) => new Set([...g].filter((n) => listed.has(n))));
  }, [pages]);

  useEffect(() => {
    if (!ask) return;
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setAsk(false); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [ask]);

  function toggle(n: number, shift: boolean) {
    const anchor = lastClicked.current; // read now: the updater below runs later
    lastClicked.current = n;
    setPicked((cur) => {
      const next = new Set(cur);
      const on = !cur.has(n);
      if (shift && anchor !== null) {
        const [a, b] = [anchor, n].sort((x, y) => x - y);
        shown.forEach((p) => { if (p.page >= a && p.page <= b) { if (on) next.add(p.page); else next.delete(p.page); } });
      } else if (on) next.add(n); else next.delete(n);
      return next;
    });
  }

  const chosen = shown.filter((p) => picked.has(p.page));
  const approvedIn = chosen.reduce((a, p) => a + p.approved, 0);
  const testIn = chosen.filter((p) => p.test).length;

  async function remove() {
    const nums = chosen.map((p) => p.page);
    setAsk(false);
    setGone((g) => new Set([...g, ...nums]));
    setPicked(new Set());
    setMsg({ ok: true, text: nums.length === 1 ? `עמוד ${nums[0]} נמחק. אפשר להחזיר אותו מ"עמודים שנמחקו" למטה.` : `${nums.length} עמודים נמחקו. אפשר להחזיר אותם מ"עמודים שנמחקו" למטה.` });
    try {
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/pages/delete`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pages: nums }),
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(typeof d.detail === "string" ? d.detail : `שגיאה ${r.status}`);
      }
      startTransition(() => router.refresh());
    } catch (e) {
      setGone((g) => new Set([...g].filter((n) => !nums.includes(n))));
      setMsg({ ok: false, text: `המחיקה נכשלה, והעמודים חזרו לרשימה: ${(e as Error).message}` });
    }
  }

  return (
    <>
      {isAdmin && (chosen.length > 0 || msg) && (
        <div className="sticky top-0 z-10 mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 border border-line bg-accent-tint px-4 py-2" role="status">
          {chosen.length > 0 ? (
            <>
              <b>נבחרו <span className="num">{chosen.length}</span> עמודים</b>
              <span className="eyebrow num">{chosen.map((p) => p.page).join(", ")}</span>
              <span className="flex-1" />
              <button className="btn btn-danger border-danger bg-paper" onClick={() => setAsk(true)}>
                <Trash2 {...ICON} /> {chosen.length === 1 ? "מחק את העמוד" : `מחק ${chosen.length} עמודים`}
              </button>
              <button className="btn btn-quiet" onClick={() => setPicked(new Set())}>בטל בחירה</button>
            </>
          ) : (
            <>
              <span className={msg!.ok ? "" : "text-danger"}>{msg!.text}</span>
              <span className="flex-1" />
              <button className="btn btn-quiet btn-icon" onClick={() => setMsg(null)} aria-label="סגור את ההודעה"><X {...ICON} /></button>
            </>
          )}
        </div>
      )}
      {isAdmin && shown.length > 1 && chosen.length === 0 && (
        <p className="eyebrow mb-3 mt-0">לבחירת כמה עמודים: סמן את התיבה שעל העמוד. Shift+לחיצה בוחר טווח.</p>
      )}
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(180px,1fr))] gap-5 max-sm:grid-cols-2 max-sm:gap-3">
        {shown.map((p) => {
          const st = pageState(p);
          const on = picked.has(p.page);
          const inner = (
            <>
              <div className={`aspect-[2/3] overflow-hidden border bg-scan ${on ? "border-accent outline outline-2 outline-accent" : "border-line"}`}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`/api/engine/v1/manuscripts/${slug}/pages/${p.page}/thumb`} alt={`סריקת עמוד ${p.page}`}
                     loading="lazy" className="h-full w-full object-cover" />
              </div>
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-text text-[19px] font-medium">עמוד {p.page}</span>
                {p.label && <bdi className="eyebrow">{p.label}</bdi>}
              </div>
              <div className="flex flex-wrap gap-2">
                <span className={st.cls}>{st.text}</span>
                {p.test && <span className="chip chip-test" title="לא נכנס לאימון. משמש למדידה.">עמוד בדיקה</span>}
              </div>
              {p.recognized && <span className="eyebrow num">אושרו {p.approved} מתוך {p.lines}</span>}
            </>
          );
          return (
            <li key={p.page} className="relative">
              {p.recognized ? (
                <Link href={`/m/${slug}/p/${p.page}`} className="grid gap-2 text-ink no-underline hover:[&_div:first-child]:border-accent">{inner}</Link>
              ) : (
                <div className="grid gap-2 opacity-70">{inner}</div>
              )}
              {isAdmin && (
                <label className="absolute top-0 start-0 grid h-11 w-11 cursor-pointer place-items-center">
                  <input type="checkbox" className="h-5 w-5 accent-[var(--accent)]" checked={on}
                         onChange={() => {}} onClick={(e) => toggle(p.page, e.shiftKey)}
                         aria-label={`בחר את עמוד ${p.page}`} />
                </label>
              )}
            </li>
          );
        })}
      </ul>
      {ask && (
        <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) setAsk(false); }}>
          <div className="dialog max-w-[520px]" role="dialog" aria-modal="true" aria-labelledby="del-title">
            <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 max-sm:px-4">
              <h2 id="del-title" className="title m-0 flex-1">
                {chosen.length === 1 ? <>למחוק את עמוד <span className="num">{chosen[0].page}</span>?</> : <>למחוק <span className="num">{chosen.length}</span> עמודים?</>}
              </h2>
              <button className="btn btn-icon" onClick={() => setAsk(false)} aria-label="סגור"><X {...ICON} /></button>
            </header>
            <div className="grid gap-4 px-7 pb-7 pt-5 max-sm:px-4">
              <p className="m-0">
                העמודים <span className="num">{chosen.map((p) => p.page).join(", ")}</span> יוצאים מכתב היד: מהרשימה, מהייצוא, מהאימון ומהמדידה.
                הסריקות וכל מה שנעשה בהן נשמרים בצד, ואפשר להחזיר כל עמוד מ"עמודים שנמחקו" שבתחתית הדף.
              </p>
              {approvedIn > 0 && <p className="m-0"><b className="num">{approvedIn}</b> שורות מאושרות לא ישמשו לאימון כל עוד העמודים מחוקים.</p>}
              {testIn > 0 && <p className="m-0">{testIn === 1 ? "אחד מהם עמוד בדיקה" : `${testIn} מהם עמודי בדיקה`}: המדידה של המודל תהיה על פחות שורות.</p>}
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-danger border-danger max-sm:basis-full" onClick={remove}>
                  <Trash2 {...ICON} /> {chosen.length === 1 ? `מחק את עמוד ${chosen[0].page}` : `מחק ${chosen.length} עמודים`}
                </button>
                <button ref={cancelRef} className="btn max-sm:basis-full" onClick={() => setAsk(false)}>השאר אותם</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
