"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { exportUrl, recognizeAll } from "@/lib/api";
import { TrainingDialog } from "./TrainingDialog";
import { TranscriptionImport } from "./TranscriptionImport";
import { Toast, useToast } from "./Toast";

export function ManuscriptActions({ slug, unrecognized }: { slug: string; unrecognized: number }) {
  const [train, setTrain] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const router = useRouter();

  async function recognize() {
    setBusy(true);
    try {
      const r = await recognizeAll(slug);
      toast.show(r.pages.length
        ? `מזהה ${r.pages.length} עמודים ברקע. רענן בעוד כמה דקות.`
        : "אין עמודים לזהות: כל העמודים כבר זוהו ויש בהם עבודה.");
      setTimeout(() => router.refresh(), 90000);
    } catch (e) {
      toast.show((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <a className="link" href={`/m/${slug}/errors`}>איפה המודל טועה</a>
      <a className="link" href={exportUrl(slug, "docx")} title="כל כתב היד, עם כותרת לכל דף">ייצוא ל-Word</a>
      <a className="link" href={exportUrl(slug, "txt")} target="_blank" rel="noreferrer">ייצוא לטקסט</a>
      <a className="btn" href={`/m/${slug}/capture`}>הוסף עמודים</a>
      <TranscriptionImport slug={slug} />
      <button className="btn" onClick={recognize} disabled={busy}
              title="מזהה עם המודל הפעיל את כל העמודים שאין בהם עדיין עבודה שלך">
        {unrecognized ? `זהה ${unrecognized} עמודים שלא זוהו` : "זהה עמודים שלא הוגהו"}
      </button>
      <button className="btn btn-primary" onClick={() => setTrain(true)}>שפר את המודל</button>
      {train && <TrainingDialog slug={slug} onClose={() => { setTrain(false); router.refresh(); }} />}
      <Toast state={toast} />
    </>
  );
}
