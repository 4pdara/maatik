import { SignInAgain } from "@/components/SignInAgain";
import { SharedModels, type SharedSummary } from "@/components/SharedModels";
import { TopBar } from "@/components/TopBar";
import { currentUser } from "@/lib/auth-server";
import { engineJson } from "@/lib/engine-server";

export const dynamic = "force-dynamic";

export default async function Models() {
  const user = await currentUser();
  if (!user) return <SignInAgain />;
  if (user.role !== "admin") {
    return (<><TopBar user={user} back="/more" title="המודלים" /><main className="gutter py-10"><p>רק מנהל יכול לראות ולאמן את המודלים המשותפים.</p></main></>);
  }
  let data: SharedSummary | null = null;
  let error: string | null = null;
  try { data = await engineJson<SharedSummary>("/v1/shared-models", user.username); } catch (e) { error = (e as Error).message; }
  return (
    <>
      <TopBar user={user} back="/more" title="המודלים" />
      <main className="gutter mx-auto max-w-[1100px] py-8">
        <h1 className="title max-sm:hidden mb-2">המודלים של מעתיק</h1>
        <p className="mb-6 max-w-[75ch] text-muted">
          המודל הכללי לומד מכל כתבי היד שיש להם הרשאת אימון, ומודל של סוג כתב לומד רק מכתבי יד מאותו סוג. כל גרסה
          נמדדת על כתב יד שלם שלא נכנס לאימון, ונכנסת לשימוש רק אם היא קוראת אותו טוב יותר. כתב יד בלי מודל משלו
          נקרא במודל של סוג הכתב שלו, ואם אין, במודל הכללי.
        </p>
        {error ? <p className="border border-line bg-surface p-4">לא הצלחתי לקרוא את המודלים. {error}</p>
               : data && <SharedModels data={data} />}
      </main>
    </>
  );
}
