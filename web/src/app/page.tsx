import Link from "next/link";
import { FreshOnReturn } from "@/components/FreshOnReturn";
import { SignInAgain } from "@/components/SignInAgain";
import { NewManuscript } from "@/components/NewManuscript";
import { TrainAll } from "@/components/TrainAll";
import { ContinueCard } from "@/components/ContinueCard";
import { TopBar } from "@/components/TopBar";
import { ManuscriptMenu } from "@/components/ManuscriptMenu";
import { MsViewSwitch, MS_VIEW_COOKIE, type MsView } from "@/components/MsViewSwitch";
import { cookies } from "next/headers";
import type { PageSummary } from "@/lib/types";
import { thumbUrl } from "@/lib/api";
import { engineFetch, engineJson } from "@/lib/engine-server";
import { currentUser } from "@/lib/auth-server";
import { SCRIPT_TYPES } from "@/lib/labels";

export const dynamic = "force-dynamic";

interface Row { slug: string; name: string | null; active_model: string | null; reads_with?: string; pages: number; numbering?: number }

/** What a card shows besides the name: the first page (its scan), and the lines approved. */
interface Progress { first: number | null; lines: number; approved: number; recognized: number; offPages: number[] }
async function progress(slug: string): Promise<Progress | null> {
  try {
    const r = await engineFetch(`/v1/manuscripts/${slug}/pages`);
    if (!r.ok) return null;
    const pages = (await r.json()) as PageSummary[];
    return {
      first: pages.length ? Math.min(...pages.map((p) => p.page)) : null,
      lines: pages.reduce((a, p) => a + p.lines, 0), approved: pages.reduce((a, p) => a + p.approved, 0),
      recognized: pages.filter((p) => p.recognized).length,
      // Pages where the split of the transcription has slipped (several lines with another line's text).
      offPages: pages.filter((p) => p.placement?.off).map((p) => p.page),
    };
  } catch { return null; }
}
function stateOf(p: Progress | null): { text: string; cls: string } {
  if (!p || p.recognized === 0) return { text: "לא זוהה", cls: "mscard-chip idle" };
  if (p.lines > 0 && p.approved === p.lines) return { text: "הוגה", cls: "mscard-chip done" };
  return p.approved > 0 ? { text: "בהגהה", cls: "mscard-chip" } : { text: "טרם הוגה", cls: "mscard-chip idle" };
}

/** Which model reads the manuscript: its own calibrated one, else the script type's, else the general one, else the base. */
function modelLabel(r: Row): string {
  if (r.active_model) return `מודל מכויל ${r.active_model}`;
  const [layer, version] = (r.reads_with ?? "").split(":");
  if (layer === "general") return `המודל הכללי ${version}`;
  if (layer.startsWith("script-")) return `מודל ${SCRIPT_TYPES[layer.slice(7)] ?? "סוג הכתב"} ${version}`;
  return "מודל הבסיס";
}

export default async function Home({ searchParams }: { searchParams: Promise<{ deleted?: string }> }) {
  const { deleted } = await searchParams;
  const user = await currentUser();
  if (!user) return <SignInAgain />;
  const saved = (await cookies()).get(MS_VIEW_COOKIE)?.value;
  const view: MsView = saved === "rows" || saved === "list" ? saved : "cards";
  let rows: Row[] = [];
  let error: string | null = null;
  try {
    rows = (await engineJson<Row[]>("/v1/manuscripts")).filter((r) => !r.slug.startsWith("synthetic-"));
  } catch (e) {
    error = (e as Error).message;
  }
  // One small request per manuscript, all at once (the engine answers in about 0.1 s each).
  const prog = await Promise.all(rows.map((r) => progress(r.slug)));
  return (
    <>
      <TopBar user={user} />
      <FreshOnReturn id="home" />
      <main className="gutter mx-auto max-w-[1180px] py-8 phone:py-5">
        <ContinueCard />
        <div className="mb-6 flex flex-wrap items-center gap-4">
          <h1 className="title m-0 flex-1">כתבי היד</h1>
          <Link href="/quick" className="btn btn-primary phone:hidden">תעתוק מהיר</Link>
          {user.role === "admin" && <TrainAll />}
          <NewManuscript />
        </div>
        {deleted && (
          <p className="mb-4 border border-line bg-surface px-4 py-3" role="status">
            כתב היד <bdi className="font-medium">{deleted.slice(0, 120)}</bdi> נמחק מהשרת.
          </p>
        )}
        {error && (
          <p className="border border-line bg-surface p-4">
            לא הצלחתי לקרוא את רשימת כתבי היד מהמנוע. {error}
          </p>
        )}
        {!error && rows.length === 0 && (
          <p className="text-muted">אין עדיין כתבי יד. מעלים סריקות עם engine/scripts/engine_client.py upload.</p>
        )}
        {rows.length > 0 && (
          <div className="mb-2.5 flex items-center gap-3">
            <span className="flex-1 text-[13px] font-semibold text-muted">כל כתבי היד · <span className="num">{rows.length}</span></span>
            <MsViewSwitch initial={view} listId="mslist" />
          </div>
        )}
        <ul className="mscards" id="mslist" data-view={view}>
          {rows.map((r, i) => {
            const p = prog[i];
            const st = stateOf(p);
            const share = p && p.lines ? Math.round((100 * p.approved) / p.lines) : 0;
            return (
              <li key={r.slug} className="mscard">
                <div className="mscard-scan" aria-hidden="true">
                  {p?.first != null && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={thumbUrl(r.slug, p.first, r.numbering)} alt="" loading="lazy" />
                  )}
                </div>
                <div className="mscard-body">
                  <div className="mscard-head flex items-start gap-1">
                    {/* The whole card opens the manuscript; the ⋮ sits above that link. */}
                    <Link href={`/m/${r.slug}`} className="mscard-link font-text text-[20px] font-medium leading-7 text-ink no-underline">{r.name ?? r.slug}</Link>
                    <ManuscriptMenu slug={r.slug} name={r.name ?? r.slug} pages={r.pages} isAdmin={user.role === "admin"} />
                  </div>
                  <span className="mscard-meta eyebrow num text-[13.5px]">{r.pages === 1 ? "עמוד אחד" : `${r.pages} עמודים`} · {modelLabel(r)}</span>
                  {p && p.offPages.length > 0 && (
                    <Link href={`/m/${r.slug}`} className="mscard-alert relative z-[1] text-[13.5px] font-medium text-danger no-underline"
                          title="בעמודים האלה כמה שורות קיבלו טקסט של שורה אחרת: השיבוץ של התעתוק כנראה זז">
                      שיבוץ התעתוק חשוד {p.offPages.length === 1 ? `בעמוד ${p.offPages[0]}` : `ב-${p.offPages.length} עמודים`}
                    </Link>
                  )}
                  {p && p.lines > 0 && (
                    <span className="mscard-bar block h-[5px] overflow-hidden rounded-full bg-line" aria-hidden="true"><span className="block h-full bg-accent" style={{ width: `${share}%` }} /></span>
                  )}
                  <span className="mscard-foot flex items-center justify-between gap-2 text-[13px] text-muted">
                    <span className="num">{p && p.lines > 0 ? `${p.approved} / ${p.lines} שורות` : ""}</span>
                    <span className={st.cls}>{st.text}</span>
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      </main>
    </>
  );
}
