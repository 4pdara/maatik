/** Decoding rate ("אחוז פענוח"): how much of the text the model read right, 100% being a full
 *  reading. It is 100 minus the error rate that the engine measures (CER for letters, WER for
 *  words), on test lines the model never learned from. The owner, 18.12.2026: he wants to see how
 *  far the reading got, in letters and in words, and the error rates alone did not say that.
 *  An error rate above 100% (more edits than letters) shows as 0%. */
export function decode(err: number | null | undefined): string {
  if (err == null) return "—";
  const v = Math.max(0, 100 - err * 100);
  return `${v.toFixed(1)}%`;
}

/** "91.7% ← 96.8%": the reading before and after, in the order they happened (right to left). */
export function decodeChange(before: number | null | undefined, after: number | null | undefined): string {
  return `${decode(before)} ← ${decode(after)}`;
}

/** One line under the numbers, the same everywhere. */
export const DECODE_NOTE = "פענוח: כמה מהאותיות (או מהמילים) המודל קרא נכון בעמודי הבדיקה, שהוא לא למד מהם. 100% הוא פענוח מלא.";
