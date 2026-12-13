import { SignInAgain } from "@/components/SignInAgain";
import { TopBar } from "@/components/TopBar";
import { DictionaryList, type DictionaryData } from "@/components/DictionaryList";
import { currentUser } from "@/lib/auth-server";
import { engineJson } from "@/lib/engine-server";

export const dynamic = "force-dynamic";

/** The dictionary: words that were added because they are correct, and where the rest of the lexicon comes from. */
export default async function Dictionary() {
  const user = await currentUser();
  if (!user) return <SignInAgain />;
  let data: DictionaryData = { words: [], sources: {} };
  let error: string | null = null;
  try { data = await engineJson<DictionaryData>("/v1/dictionary", user.username); } catch (e) { error = (e as Error).message; }
  return (
    <>
      <TopBar user={user} back="/more" title="המילון" />
      <main className="gutter mx-auto grid max-w-[720px] gap-6 py-8">
        <h1 className="title phone:hidden m-0">המילון</h1>
        {error ? <p className="border border-line bg-surface p-4">לא הצלחתי לקרוא את המילון. {error}</p>
               : <DictionaryList initial={data} />}
      </main>
    </>
  );
}
