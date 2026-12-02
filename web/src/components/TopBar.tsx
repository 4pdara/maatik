import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { MobileMenu } from "./MobileMenu";

export interface BarUser { display_name: string; role: string }

/** The header line every screen shares. On a computer: back, where you are, and the screen's
 *  actions (the account is under "עוד" in the side rail). On a phone: one row with back, the screen's title, a few
 *  icon buttons (`icons`), and ⋮ with the rest (`menu`); the account links live under "עוד"
 *  in the bottom bar. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function TopBar({ crumbs, children, user: _user, title, subtitle, back, icons, menu }: {
  crumbs?: React.ReactNode; children?: React.ReactNode; user?: BarUser | null;
  /** Phone only. */
  title?: React.ReactNode; subtitle?: React.ReactNode; back?: string; icons?: React.ReactNode; menu?: React.ReactNode;
}) {
  // With the side rail, a screen with nothing to put in the header has none.
  const empty = !crumbs && !title && !children && !back;
  return (
    <>
      <header className={`gutter sticky top-0 z-20 flex min-h-[64px] flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-paper py-2.5 phone:hidden${empty ? " nobars:hidden" : ""}`}>
        {/* The rail carries the name on a computer; an upright tablet (bottom bar) shows it here. */}
        <Link href="/" className="font-text text-[24px] font-bold leading-8 text-ink no-underline nobars:hidden">מעתיק</Link>
        {back && !crumbs && <Link href={back} className="btn btn-quiet btn-icon -ms-2" aria-label="חזרה" title="חזרה"><ArrowRight size={20} strokeWidth={1.6} aria-hidden="true" /></Link>}
        {crumbs ? <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 text-[15px] text-muted">{crumbs}</div>
          : title ? <div className="min-w-0"><b className="block text-[17px] font-semibold leading-6">{title}</b>{subtitle ? <small className="block text-[13px] text-muted">{subtitle}</small> : null}</div> : null}
        <span className="flex-1" />
        <div className="flex flex-wrap items-center gap-3">{children}</div>
      </header>
      <header className="mhead desk:hidden">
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
