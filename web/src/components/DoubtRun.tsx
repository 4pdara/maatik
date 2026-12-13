"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

/** "Mark doubtful words": the engine scores every word it read on every page (about 50 seconds
 *  a page, four pages to a worker, the workers in parallel: modal_app.doubt_all). New pages are
 *  marked by themselves when they are recognised. */
export function DoubtRun({ slug, pages }: { slug: string; pages: number }) {
  const [state, setState] = useState<{ busy: boolean; msg: string | null; error?: boolean }>({ busy: false, msg: null });
  const router = useRouter();
  async function run() {
    setState({ busy: true, msg: `מסמן מילים מסופקות ב-${pages} עמודים. זה לוקח בערך ${pages > 4 ? 5 : 2} דקות.` });
    try {
      const r = await fetch(`/api/engine/v1/manuscripts/${slug}/doubt`, { method: "POST" });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : `שגיאה ${r.status}`);
      for (let i = 0; i < 240; i++) {
        await new Promise((ok) => setTimeout(ok, 10000));
        const s = await (await fetch(`/api/engine/v1/jobs/${data.job_id}`)).json().catch(() => ({ status: "running" }));
        if (s.status === "done") { setState({ busy: false, msg: "הסימון הסתיים. המילים מסומנות בעורך." }); router.refresh(); return; }
        if (s.status === "failed") throw new Error(s.error ?? "הסימון נכשל");
      }
      throw new Error("זה לוקח יותר מהרגיל. רענן בעוד כמה דקות.");
    } catch (e) {
      setState({ busy: false, msg: (e as Error).message, error: true });
    }
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-3">
      <button className="link" onClick={run} disabled={state.busy}
              title="מסמן באדום מילים שכנראה שגויות, ובצהוב מילים שכדאי לבדוק">סמן מילים מסופקות</button>
      {state.msg && <span className={state.error ? "text-danger" : "eyebrow"} role="status">{state.msg}</span>}
    </span>
  );
}
