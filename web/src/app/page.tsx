import { ChevronLeft } from "lucide-react";
import Link from "next/link";
import { FreshOnReturn } from "@/components/FreshOnReturn";
import { SignInAgain } from "@/components/SignInAgain";
import { NewManuscript } from "@/components/NewManuscript";
import { ContinueCard } from "@/components/ContinueCard";
import { TopBar } from "@/components/TopBar";
import { engineJson } from "@/lib/engine-server";
import { currentUser } from "@/lib/auth-server";
import { SCRIPT_TYPES } from "@/lib/labels";

export const dynamic = "force-dynamic";

interface Row { slug: string; name: string | null; active_model: string | null; reads_with?: string; pages: number }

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
  let rows: Row[] = [];
  let error: string | null = null;
  try {
    rows = (await engineJson<Row[]>("/v1/manuscripts")).filter((r) => !r.slug.startsWith("synthetic-"));
  } catch (e) {
    error = (e as Error).message;
  }
  return (
    <>
      <TopBar user={user} />
      <FreshOnReturn id="home" />
      <main className="gutter mx-auto max-w-[900px] py-8 phone:py-5">
        <ContinueCard />
        <div className="mb-6 flex flex-wrap items-center gap-4">
          <h1 className="title m-0 flex-1">כתבי היד</h1>
          <Link href="/quick" className="btn btn-primary phone:hidden">תעתוק מהיר</Link>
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
        {rows.length > 0 && <div className="mb-2 text-[13px] font-semibold text-muted">כל כתבי היד</div>}
        <ul className="m-0 grid list-none border border-line bg-surface p-0">
          {rows.map((r) => (
            <li key={r.slug} className="border-b border-line last:border-b-0">
              <Link href={`/m/${r.slug}`} className="flex items-center gap-4 px-4 py-3.5 text-ink no-underline hover:bg-paper active:bg-accent-tint">
                <span className="grid min-w-0 flex-1 gap-0.5">
                  <span className="font-text text-[20px] font-medium leading-7">{r.name ?? r.slug}</span>
                  <span className="eyebrow num text-[13.5px]">{r.pages === 1 ? "עמוד אחד" : `${r.pages} עמודים`} · {modelLabel(r)}</span>
                </span>
                <ChevronLeft size={20} strokeWidth={1.6} className="flex-none text-muted" aria-hidden="true" />
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </>
  );
}
