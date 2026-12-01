import Link from "next/link";
import { FreshOnReturn } from "@/components/FreshOnReturn";
import { SignInAgain } from "@/components/SignInAgain";
import { TopBar } from "@/components/TopBar";
import { ManuscriptActions } from "@/components/ManuscriptActions";
import { ManuscriptSettings } from "@/components/ManuscriptSettings";
import { DoubtRun } from "@/components/DoubtRun";
import { DeletedPages, PageDelete } from "@/components/PageDelete";
import { currentUser } from "@/lib/auth-server";
import { engineFetch, engineJson } from "@/lib/engine-server";
import type { Manuscript, Models, PageSummary } from "@/lib/types";
import type { ImportReport } from "@/components/TranscriptionImport";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(1)}%`);

async function optional<T>(path: string): Promise<T | null> {
  try { const r = await engineFetch(path, {}); return r.ok ? ((await r.json()) as T) : null; } catch { return null; }
}

export const dynamic = "force-dynamic";

function pageState(p: PageSummary): { text: string; cls: string } {
  if (!p.recognized) return { text: "לא זוהה", cls: "chip" };
  if (p.lines > 0 && p.approved === p.lines) return { text: "הוגה", cls: "chip chip-ok" };
  if (p.approved > 0) return { text: "בהגהה", cls: "chip" };
  return { text: "טרם הוגה", cls: "chip" };
}

export default async function ManuscriptPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const user = await currentUser();
  if (!user) return <SignInAgain />;
  let ms: Manuscript, pages: PageSummary[];
  try {
    [ms, pages] = await Promise.all([
      engineJson<Manuscript>(`/v1/manuscripts/${slug}`),
      engineJson<PageSummary[]>(`/v1/manuscripts/${slug}/pages`),
    ]);
  } catch (e) {
    return (
      <>
        <TopBar />
        <main className="gutter py-10"><p className="border border-line bg-surface p-4">לא הצלחתי לטעון את כתב היד. {(e as Error).message}</p></main>
      </>
    );
  }
  const [imported, models, doubtStats] = await Promise.all([
    optional<ImportReport>(`/v1/manuscripts/${slug}/transcription`),
    optional<Models>(`/v1/manuscripts/${slug}/models`),
    optional<{ words: number; wrong: number; wrong_marked: number; marked: number; high: number; high_wrong: number; pages_with_marks: number }>(`/v1/manuscripts/${slug}/doubt-stats`),
  ]);
  const active = models?.versions.find((v) => v.version === models.active_model) ?? null;
  const total = pages.reduce((a, p) => a + p.lines, 0);
  const approved = pages.reduce((a, p) => a + p.approved, 0);
  const unrecognized = pages.filter((p) => !p.recognized).length;

  return (
    <>
      <TopBar user={user} crumbs={<b className="text-[17px] font-medium text-ink">{ms.name ?? slug}</b>}>
        <ManuscriptActions slug={slug} unrecognized={unrecognized} />
      </TopBar>
      <FreshOnReturn id={`ms:${slug}`} />
      <main className="gutter py-8">
        <div className="mb-6 flex flex-wrap items-baseline gap-x-6 gap-y-1">
          <h1 className="title m-0">עמודים</h1>
          <span className="eyebrow num">{pages.length} עמודים · אושרו {approved} מתוך {total} שורות</span>
          <span className="eyebrow">{ms.active_model ? `מזהה עם המודל המכויל של כתב היד (${ms.active_model})` : "מזהה עם המודל המשותף הטוב ביותר לסוג הכתב"}</span>
        </div>
        <section className="mb-6 grid gap-1 border-b border-line pb-3" aria-label="סימון ספק">
          <p className="m-0">
            <b>סימון ספק:</b>{" "}
            {doubtStats && doubtStats.pages_with_marks > 0
              ? <>סומנו {doubtStats.pages_with_marks} מתוך {pages.filter((p) => p.recognized).length} עמודים.{" "}</>
              : <>עוד לא סומנו מילים מסופקות בכתב היד הזה.{" "}</>}
            <DoubtRun slug={slug} pages={pages.filter((p) => p.recognized).length} />
          </p>
          {doubtStats && doubtStats.wrong > 0 && (
            <p className="num m-0">
              בשורות שאישרת, המנוע טעה ב-{doubtStats.wrong} מילים, ו-{doubtStats.wrong_marked} מהן ({Math.round((100 * doubtStats.wrong_marked) / doubtStats.wrong)}%) היו מסומנות.
              <span className="eyebrow"> · סומנו {Math.round((100 * doubtStats.marked) / Math.max(1, doubtStats.words))}% מהמילים · מהמילים באדום {Math.round((100 * doubtStats.high_wrong) / Math.max(1, doubtStats.high))}% אכן שגויות</span>
            </p>
          )}
        </section>
        {(imported?.model_alone || active) && (
          <section className="mb-6 grid gap-1 border-y border-line py-3" aria-label="כמה המודל טועה">
            {imported?.model_alone && (
              <p className="num m-0">
                <b>המודל לבד, לפני התעתוק שהעלית:</b> {pct(imported.model_alone.cer)} שגיאות באותיות, {pct(imported.model_alone.wer)} במילים
                <span className="eyebrow"> · {imported.model_alone.lines} שורות · {imported.model_alone.models.join(", ")}</span>
              </p>
            )}
            {active?.after && (
              <p className="num m-0">
                <b>אחרי האימון ({active.version}):</b> {pct(active.after.cer)} שגיאות באותיות, {pct(active.after.wer)} במילים
                <span className="eyebrow"> · בעמודי הבדיקה, שהמודל לא ראה באימון · לפני האימון באותם עמודים: {pct(active.before.cer)}</span>
              </p>
            )}
            <p className="m-0"><a className="link" href={`/m/${slug}/errors`}>איפה המודל טועה, אות אחרי אות</a></p>
          </section>
        )}
        <ManuscriptSettings slug={slug} scriptType={ms.script_type ?? null} permission={ms.training_permission ?? "none"}
                            isAdmin={user.role === "admin"} />
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(180px,1fr))] gap-5 max-sm:grid-cols-2 max-sm:gap-3">
          {pages.map((p) => {
            const st = pageState(p);
            const inner = (
              <>
                <div className="aspect-[2/3] overflow-hidden border border-line bg-scan">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`/api/engine/v1/manuscripts/${slug}/pages/${p.page}/thumb`} alt={`סריקת עמוד ${p.page}`}
                       loading="lazy" className="h-full w-full object-cover" />
                </div>
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-text text-[19px] font-medium">עמוד {p.page}</span>
                  {p.label && <span className="eyebrow">{p.label}</span>}
                </div>
                <div className="flex flex-wrap gap-2">
                  <span className={st.cls}>{st.text}</span>
                  {p.test && <span className="chip chip-test" title="לא נכנס לאימון. משמש למדידה.">עמוד בדיקה</span>}
                </div>
                {p.recognized && <span className="eyebrow num">אושרו {p.approved} מתוך {p.lines}</span>}
              </>
            );
            return (
              <li key={p.page} className="grid content-start gap-1">
                {p.recognized ? (
                  <Link href={`/m/${slug}/p/${p.page}`} className="grid gap-2 text-ink no-underline hover:[&_div:first-child]:border-accent">{inner}</Link>
                ) : (
                  <div className="grid gap-2 opacity-70">{inner}</div>
                )}
                {user.role === "admin" && <PageDelete slug={slug} page={p.page} label={p.label} approved={p.approved} test={p.test} />}
              </li>
            );
          })}
        </ul>
        {user.role === "admin" && <DeletedPages slug={slug} pages={ms.deleted_pages ?? []} />}
      </main>
    </>
  );
}
