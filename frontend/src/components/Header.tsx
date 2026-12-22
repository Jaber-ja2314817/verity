import { Link, NavLink } from "react-router-dom";
import { useSite } from "../lib/site";

const nav = ({ isActive }: { isActive: boolean }) =>
  `transition-colors ${isActive ? "text-accent" : "text-muted hover:text-ink"}`;

const Slash = () => <span aria-hidden>/</span>;

/** Right end of the line under the masthead: account links, or a motto on a site without
 * accounts. Empty until it is known which, so the wrong one never shows. */
function Aside() {
  const { status, accounts, me, meStatus } = useSite();
  if (status === "loading" || (accounts && meStatus === "loading")) return null;
  if (!accounts) return <p className="hidden sm:block">Evidence desk · Two-model jury</p>;
  // When the member can't be loaded, the account page is right for both: it tries again.
  const signedOut = meStatus === "ready" && !me;
  return (
    <nav aria-label="Account" className="flex shrink-0 gap-2 whitespace-nowrap">
      <NavLink to="/pricing" className={nav}>
        Pricing
      </NavLink>
      <Slash />
      <NavLink to={signedOut ? "/login" : "/account"} className={nav}>
        {signedOut ? "Sign in" : "Account"}
      </NavLink>
    </nav>
  );
}

export default function Header() {
  const { status, accounts } = useSite();
  // On a phone the motto gives way to the account links; until it is known which, neither shows.
  const motto = status === "loading" ? "max-sm:invisible" : accounts ? "max-sm:hidden" : "";
  return (
    <header className="mx-auto w-full max-w-[60rem] px-4 pt-8 sm:px-12">
      <div className="flex flex-col gap-4 border-b border-rule/80 pb-5 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
        <Link to="/" className="flex items-center gap-6 self-start sm:self-auto">
          <span className="font-serif text-[2.3rem] font-light leading-none tracking-[-0.02em]">verity.</span>
          <span aria-hidden className="hidden h-10 w-px bg-line sm:block" />
          <span className="hidden text-[13px] leading-snug text-muted sm:block">
            An evidence
            <br />
            investigation desk
          </span>
        </Link>
        <nav aria-label="Main" className="eyebrow flex shrink-0 gap-2 whitespace-nowrap text-muted">
          <NavLink to="/how-it-works" className={nav}>
            How it works
          </NavLink>
          <Slash />
          <NavLink to="/benchmark" className={nav}>
            Benchmark
          </NavLink>
          <Slash />
          <NavLink to="/developers" className={nav}>
            API
          </NavLink>
        </nav>
      </div>
      <div className="eyebrow flex min-h-7 justify-between gap-4 pt-3 text-muted">
        <p className={motto}>Question carefully. Follow the evidence.</p>
        <Aside />
      </div>
    </header>
  );
}
