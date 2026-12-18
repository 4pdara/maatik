"use client";

import { useEffect, useState } from "react";

/** A part of the app (code from a newer version of the site) that failed to load: the page
 *  in the browser is from before an update. Reloading once brings the new version. */
const isStaleCode = (e: Error) =>
  /ChunkLoadError|Loading chunk|Loading CSS chunk|Failed to fetch dynamically imported module|Importing a module script failed/i.test(`${e.name} ${e.message}`);

/** The connection dropped while the page fetched something (often right after the phone app
 *  comes back from the background): not a fault of the page, so it is loaded again quietly. */
const isNetwork = (e: Error) =>
  /network ?error|Failed to fetch|Load failed|ERR_NETWORK|ERR_CONNECTION|ERR_INTERNET_DISCONNECTED|ERR_NAME_NOT_RESOLVED/i.test(`${e.name} ${e.message}`);

/** At most this many quiet reloads in a row (two minutes apart resets the count); then the screen. */
const NET_RELOADS = 3;
const NET_KEY = "maatik-reloaded-after-network";

/** The number of this quiet reload (1..NET_RELOADS), or 0 when they are used up. */
function nextQuietReload(): number {
  try {
    const raw = JSON.parse(sessionStorage.getItem(NET_KEY) || "{}") as { n?: number; at?: number };
    const recent = raw.at && Date.now() - raw.at < 120_000;
    const n = recent ? raw.n ?? 0 : 0;
    if (n >= NET_RELOADS) return 0;
    sessionStorage.setItem(NET_KEY, JSON.stringify({ n: n + 1, at: Date.now() }));
    return n + 1;
  } catch { return 0; }
}

const NET_WAIT_S = 3;
const box = { maxWidth: 560, margin: "15vh auto 0", padding: "0 20px", fontFamily: "system-ui, sans-serif", lineHeight: 1.6 } as const;

/** Instead of a blank "Application error": what failed, in words, and a way back. After an
 *  update of the site the page is reloaded once by itself. */
export function CrashScreen({ error, reset }: { error: Error & { digest?: string }; reset?: () => void }) {
  const network = isNetwork(error);
  // While reloading by itself: which try (of NET_RELOADS) and seconds left; null = show the screen.
  const [retry, setRetry] = useState<{ n: number; left: number } | null>(null);
  useEffect(() => {
    console.error(error);
    if (network) {
      const n = nextQuietReload();
      if (!n) return;
      // A few seconds for the network to come back, counted down on screen; in the phone app a
      // failed reload goes to the app's own "connecting again" page, which keeps trying.
      let left = NET_WAIT_S;
      setRetry({ n, left });
      const t = setInterval(() => {
        left -= 1;
        if (left <= 0) { clearInterval(t); setRetry({ n, left: 0 }); location.reload(); return; }
        setRetry({ n, left });
      }, 1000);
      return () => clearInterval(t);
    }
    if (!isStaleCode(error)) return;
    try {
      const key = "maatik-reloaded-after-update";
      const last = Number(sessionStorage.getItem(key) || 0);
      if (Date.now() - last < 30_000) return; // already tried: show the screen
      sessionStorage.setItem(key, String(Date.now()));
    } catch { /* no storage */ }
    location.reload();
  }, [error]);
  if (network && retry) {
    return (
      <main dir="rtl" style={box}>
        <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>החיבור לאתר נפל לרגע</h1>
        <p style={{ margin: "0 0 4px" }} role="status">
          {retry.left > 0 ? `טוען את העמוד שוב בעוד ${retry.left === 1 ? "שנייה" : `${retry.left} שניות`}.` : "טוען את העמוד שוב…"}
        </p>
        <p style={{ margin: "0 0 16px", color: "#6b6257", fontSize: 15 }}>ניסיון {retry.n} מתוך {NET_RELOADS}. העבודה שנשמרה לא נפגעה.</p>
        <button type="button" onClick={() => location.reload()}
                style={{ padding: "10px 18px", background: "#1f3354", color: "#fff", border: 0, fontSize: 16, cursor: "pointer" }}>טען עכשיו</button>
      </main>
    );
  }
  return (
    <main dir="rtl" style={box}>
      <h1 style={{ fontSize: 22, margin: "0 0 8px" }}>{network ? "אין חיבור לאתר כרגע" : "משהו השתבש בעמוד"}</h1>
      <p style={{ margin: "0 0 16px" }}>{network
        ? `ניסיתי לטעון את העמוד ${NET_RELOADS} פעמים בלי הצלחה. בדוק שהטלפון מחובר לאינטרנט ונסה שוב. העבודה שנשמרה לא נפגעה.`
        : "העבודה שנשמרה לא נפגעה. אפשר לנסות שוב, או לחזור לרשימת כתבי היד."}</p>
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button type="button" onClick={() => location.reload()}
                style={{ padding: "10px 18px", background: "#1f3354", color: "#fff", border: 0, fontSize: 16, cursor: "pointer" }}>טען מחדש</button>
        {reset && <button type="button" onClick={() => reset()}
                style={{ padding: "10px 18px", background: "transparent", border: "1px solid #999", fontSize: 16, cursor: "pointer" }}>נסה שוב</button>}
        <a href="/" style={{ padding: "10px 18px", border: "1px solid #999", fontSize: 16, color: "inherit", textDecoration: "none" }}>לכתבי היד</a>
      </div>
      {/* The error itself, for whoever fixes it (the owner sends a picture of this screen). */}
      <pre dir="ltr" style={{ marginTop: 24, padding: 12, background: "rgba(0,0,0,.05)", fontSize: 12, whiteSpace: "pre-wrap", wordBreak: "break-word", textAlign: "left" }}>
        {`${error.name}: ${error.message}${error.digest ? `\ndigest ${error.digest}` : ""}\n${(error.stack ?? "").split("\n").slice(1, 6).join("\n")}`}
      </pre>
    </main>
  );
}
