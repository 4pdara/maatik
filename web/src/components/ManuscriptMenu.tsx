"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Download, EllipsisVertical, FilePen, FileUp, RotateCcw, Tag, Trash2 } from "lucide-react";
import type { Manuscript } from "@/lib/types";
import { exportUrl } from "@/lib/api";
import { Modal } from "./Modal";
import { Sheet } from "./MobileMenu";
import { useNarrow } from "./StripView";
import { RenameForm, ScriptForm } from "./ManuscriptSettings";
import { DeletedPages } from "./PageDelete";
import { ManuscriptDelete } from "./ManuscriptDelete";
import { TranscriptionImport } from "./TranscriptionImport";

const ICON = { size: 20, strokeWidth: 1.6, "aria-hidden": true } as const;
type Panel = "rename" | "script" | "deleted" | "delete" | "import" | null;

/** The ⋮ on a manuscript in the list: rename, script type and permission, deleted pages,
 *  export, upload a transcription, delete. On a computer a small menu under the button; on a
 *  phone a sheet. Each item opens its own window. */
export function ManuscriptMenu({ slug, name, pages, isAdmin }: { slug: string; name: string; pages: number; isAdmin: boolean }) {
  const phone = useNarrow();
  const [open, setOpen] = useState(false);
  const [panel, setPanel] = useState<Panel>(null);
  const [ms, setMs] = useState<Manuscript | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ top: number; right: number } | null>(null);

  // What the windows need (script type, permission, deleted pages), read when the menu opens.
  useEffect(() => {
    if (!open || ms) return;
    fetch(`/api/engine/v1/manuscripts/${slug}`).then(async (r) => {
      if (!r.ok) throw new Error(`שגיאה ${r.status}`);
      setMs((await r.json()) as Manuscript);
    }).catch((e) => setLoadError((e as Error).message));
  }, [open, ms, slug]);

  useEffect(() => {
    if (!open || phone) return;
    const b = button.current?.getBoundingClientRect();
    if (b) setAt({ top: b.bottom + 4 + scrollY, right: innerWidth - b.right });
    const away = (e: MouseEvent) => { const t = e.target as Node; if (!pop.current?.contains(t) && !button.current?.contains(t)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    addEventListener("mousedown", away); addEventListener("keydown", esc);
    return () => { removeEventListener("mousedown", away); removeEventListener("keydown", esc); };
  }, [open, phone]);

  const choose = (p: Panel) => { setOpen(false); setPanel(p); };
  const deleted = ms?.deleted_pages ?? [];
  const items = (
    <>
      <button role="menuitem" className="msmenu-item" onClick={() => choose("rename")}><FilePen {...ICON} /> שנה שם</button>
      <button role="menuitem" className="msmenu-item" onClick={() => choose("script")}><Tag {...ICON} /> סוג כתב והרשאת אימון</button>
      {isAdmin && <button role="menuitem" className="msmenu-item" onClick={() => choose("deleted")}><RotateCcw {...ICON} /> עמודים שנמחקו <small className="ms-auto text-[13px] text-muted num">{ms ? (deleted.length || "אין") : ""}</small></button>}
      <hr className="my-1 border-line" />
      <a role="menuitem" className="msmenu-item" href={exportUrl(slug, "docx")} onClick={() => setOpen(false)}><Download {...ICON} /> ייצוא ל-Word</a>
      <a role="menuitem" className="msmenu-item" href={exportUrl(slug, "txt")} target="_blank" rel="noreferrer" onClick={() => setOpen(false)}><Download {...ICON} /> ייצוא לטקסט</a>
      <button role="menuitem" className="msmenu-item" onClick={() => choose("import")}><FileUp {...ICON} /> העלה תעתוק</button>
      {isAdmin && <><hr className="my-1 border-line" /><button role="menuitem" className="msmenu-item text-danger" onClick={() => choose("delete")}><Trash2 {...ICON} /> מחק את כתב היד</button></>}
    </>
  );

  return (
    <>
      <button ref={button} type="button" className="mscard-kebab" aria-label={`פעולות על ${name}`} aria-haspopup="menu" aria-expanded={open}
              onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen((o) => !o); }}>
        <EllipsisVertical size={20} strokeWidth={1.6} aria-hidden="true" />
      </button>
      {open && phone && <Sheet title={name} onClose={() => setOpen(false)}><div className="grid" role="menu">{items}</div></Sheet>}
      {open && !phone && at && createPortal(
        <div ref={pop} role="menu" className="absolute z-50 grid min-w-[280px] border border-line bg-surface p-1.5 shadow-[var(--pop-shadow)]"
             style={{ top: at.top, insetInlineStart: at.right }}>{items}</div>, document.body)}

      {panel === "rename" && <Modal title="שינוי שם" onClose={() => setPanel(null)}><RenameForm slug={slug} name={name} onDone={() => setPanel(null)} /></Modal>}
      {panel === "script" && (
        <Modal title="סוג כתב והרשאת אימון" onClose={() => setPanel(null)}>
          {ms ? <ScriptForm slug={slug} scriptType={ms.script_type ?? null} permission={ms.training_permission ?? "none"} isAdmin={isAdmin} />
              : <p className="m-0 text-muted">{loadError ? `לא הצלחתי לקרוא את ההגדרות: ${loadError}` : "טוען…"}</p>}
        </Modal>
      )}
      {panel === "deleted" && (
        <Modal title="עמודים שנמחקו" onClose={() => setPanel(null)}>
          {ms ? <DeletedPages slug={slug} pages={deleted} inline onDone={() => setMs(null)} />
              : <p className="m-0 text-muted">{loadError ? `לא הצלחתי לקרוא: ${loadError}` : "טוען…"}</p>}
        </Modal>
      )}
      {panel === "delete" && <Modal title="מחיקת כתב היד" onClose={() => setPanel(null)}><ManuscriptDelete slug={slug} name={name} pages={pages} inline /></Modal>}
      {panel === "import" && <TranscriptionImport slug={slug} startOpen onClose={() => setPanel(null)} />}
    </>
  );
}
