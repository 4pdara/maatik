import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { MobileMenu } from "./MobileMenu";

export interface BarUser { display_name: string; role: string }

/** The header line every screen shares. On a computer: product name, where you are, screen
 *  actions, and who is logged in. On a phone: one row with back, the screen's title, a few
 *  icon buttons (`icons`), and ⋮ with the rest (`menu`); the account links live under "עוד"
 *  in the bottom bar. */
export function TopBar({ crumbs, children, user, title, subtitle, back, icons, menu }: {
  crumbs?: React.ReactNode; children?: React.ReactNode; user?: BarUser | null;
  /** Phone only. */
  title?: React.ReactNode; subtitle?: React.ReactNode; back?: string; icons?: React.ReactNode; menu?: React.ReactNode;
}) {
  return (
    <>
      <header className="gutter sticky top-0 z-20 flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-paper py-3 max-sm:hidden">
        <Link href="/" className="font-text text-[26px] font-bold leading-8 text-ink no-underline">
          מעתיק
        </Link>
        {crumbs && <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 text-[15px] text-muted">{crumbs}</div>}
        <span className="flex-1" />
        <div className="flex flex-wrap items-center gap-4">{children}</div>
        {user && (
          <nav className="flex flex-wrap items-center gap-x-4 gap-y-1 border-s border-line ps-4 text-[15px]" aria-label="חשבון">
            <Link href="/account" className="text-ink" title="החשבון שלי">{user.display_name}</Link>
            <Link href="/stats" className="link">סטטיסטיקה</Link>
            {user.role === "admin" && <Link href="/models" className="link">מודלים</Link>}
            {user.role === "admin" && <Link href="/users" className="link">משתמשים</Link>}
            <form method="post" action="/api/logout"><button className="link" type="submit">יציאה</button></form>
          </nav>
        )}
      </header>
      <header className="mhead sm:hidden">
        {back
          ? <Link href={back} className="mhead-btn" aria-label="חזרה"><ArrowRight size={22} strokeWidth={1.6} aria-hidden="true" /></Link>
          : <Link href="/" className="mhead-brand" aria-label="מעתיק, לכתבי היד">מעתיק</Link>}
        <div className="mhead-title">
          {title ? <b>{title}</b> : null}
          {subtitle ? <small>{subtitle}</small> : null}
        </div>
        {icons}
        {menu && <MobileMenu title={typeof title === "string" ? title : "פעולות"}>{menu}</MobileMenu>}
      </header>
    </>
  );
}
