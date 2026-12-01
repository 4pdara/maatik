"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { RotateCcw, Trash2, X } from "lucide-react";
import type { DeletedPage } from "@/lib/types";

const ICON = { size: 18, strokeWidth: 1.5 } as const;

async function call(url: string, method: string): Promise<string | null> {
  const r = await fetch(url, { method });
  if (r.ok) return null;
  const data = await r.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : `שגיאה ${r.status}`;
}

/** "Delete page" under a page card, with a confirmation. The page is moved aside, not erased. */
export function PageDelete({ slug, page, label, approved, test }: {
  slug: string; page: number; label: string | null; approved: number; test: boolean;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    cancelRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) setOpen(false); };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [open, busy]);

  async function remove() {
    setBusy(true); setError(null);
    const err = await call(`/api/engine/v1/manuscripts/${slug}/pages/${page}`, "DELETE");
    setBusy(false);
    if (err) { setError(err); return; }
    setOpen(false);
    router.refresh();
  }

  return (
    <>
      <button className="btn btn-quiet justify-self-start px-0" onClick={() => { setError(null); setOpen(true); }}
              aria-label={`מחק את עמוד ${page}`}>
        <Trash2 {...ICON} /> מחק עמוד
      </button>
      {open && (
        <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) setOpen(false); }}>
          <div className="dialog max-w-[520px]" role="dialog" aria-modal="true" aria-labelledby={`del-${page}`}>
            <header className="flex items-center gap-3 border-b border-line px-7 pb-3 pt-5 max-sm:px-4">
              <h2 id={`del-${page}`} className="title m-0 flex-1">
                למחוק את עמוד <span className="num">{page}</span>{label ? <> (<bdi>{label}</bdi>)</> : ""}?
              </h2>
              <button className="btn btn-icon" onClick={() => setOpen(false)} disabled={busy} aria-label="סגור"><X {...ICON} /></button>
            </header>
            <div className="grid gap-4 px-7 pb-7 pt-5 max-sm:px-4">
              <p className="m-0">
                העמוד יוצא מכתב היד: מהרשימה, מהייצוא, מהאימון ומהמדידה. הסריקה וכל מה שנעשה בו נשמרים בצד,
                ואפשר להחזיר אותו מ"עמודים שנמחקו" שבתחתית הדף.
              </p>
              {approved > 0 && <p className="m-0"><b className="num">{approved}</b> שורות מאושרות בעמוד הזה לא ישמשו לאימון כל עוד הוא מחוק.</p>}
              {test && <p className="m-0">זה עמוד בדיקה: המדידה של המודל תהיה על פחות שורות.</p>}
              {error && <p className="m-0 text-danger" role="alert">{error}</p>}
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-danger border-danger max-sm:basis-full" onClick={remove} disabled={busy}>
                  <Trash2 {...ICON} /> {busy ? "מוחק…" : `מחק את עמוד ${page}`}
                </button>
                <button ref={cancelRef} className="btn max-sm:basis-full" onClick={() => setOpen(false)} disabled={busy}>השאר את העמוד</button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/** The pages that were deleted, each with "restore". */
export function DeletedPages({ slug, pages }: { slug: string; pages: DeletedPage[] }) {
  const router = useRouter();
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (pages.length === 0) return null;

  async function restore(n: number) {
    setBusy(n); setError(null);
    const err = await call(`/api/engine/v1/manuscripts/${slug}/pages/${n}/restore`, "POST");
    setBusy(null);
    if (err) { setError(err); return; }
    router.refresh();
  }

  return (
    <details className="mt-10 border-t border-line pt-4">
      <summary className="cursor-pointer">
        <span className="font-medium">עמודים שנמחקו</span> <span className="eyebrow num">· {pages.length}</span>
      </summary>
      <ul className="m-0 mt-3 grid list-none gap-2 p-0">
        {[...pages].sort((a, b) => a.page - b.page).map((d) => (
          <li key={`${d.page}-${d.deleted_at}`} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-text text-[19px] font-medium">עמוד <span className="num">{d.page}</span></span>
            {d.label && <bdi className="eyebrow">{d.label}</bdi>}
            <span className="eyebrow num">
              נמחק {new Date(d.deleted_at).toLocaleString("he-IL", { timeZone: "Asia/Jerusalem", dateStyle: "short", timeStyle: "short" })}
              {d.approved > 0 ? ` · ${d.approved} שורות מאושרות` : ""}
            </span>
            <button className="btn btn-quiet" onClick={() => restore(d.page)} disabled={busy !== null}>
              <RotateCcw {...ICON} /> {busy === d.page ? "מחזיר…" : "החזר את העמוד"}
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="m-0 mt-2 text-danger" role="alert">{error}</p>}
    </details>
  );
}
