"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { PenLine } from "lucide-react";
import { readLastPlace, type LastPlace } from "./MobileNav";

/** On a phone, at the top of the manuscripts: where the person stopped proofreading. */
export function ContinueCard() {
  const [last, setLast] = useState<LastPlace | null>(null);
  useEffect(() => { setLast(readLastPlace()); }, []);
  if (!last) return null;
  return (
    <div className="mb-5 grid gap-2.5 border border-line bg-surface px-4 py-3.5 sm:hidden">
      <span className="text-[13px] text-muted">המשך מאיפה שעצרת</span>
      <b className="font-text text-[21px] font-medium leading-7">{last.name} · עמוד <span className="num">{last.page}</span>{last.line ? <>, שורה <span className="num">{last.line}</span></> : null}</b>
      <Link href={`/m/${last.slug}/p/${last.page}`} className="btn btn-primary w-full"><PenLine size={18} strokeWidth={1.6} aria-hidden="true" /> המשך הגהה</Link>
    </div>
  );
}
