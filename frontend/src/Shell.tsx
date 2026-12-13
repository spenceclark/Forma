/**
 * The frame around every screen: brand, an app switcher built from /api/apps (plain links, so it
 * never competes with controls inside a generated app), New app in builder mode, and the
 * light/dark toggle. Nothing here knows about any particular app.
 */
import { useThemeModePreference } from "@openuidev/react-ui";
import type { CSSProperties, ReactNode } from "react";
import type { AppSummary } from "./api";
import { appHue } from "./theme";

export function FormaMark({ size = 26 }: { size?: number }) {
  return (
    <svg className="forma-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <linearGradient id="forma-mark-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="oklch(0.55 0.22 277)" />
          <stop offset="1" stopColor="oklch(0.68 0.17 320)" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#forma-mark-g)" />
      <rect x="8" y="8" width="16" height="4" rx="2" fill="#fff" />
      <rect x="8" y="14" width="11" height="4" rx="2" fill="#fff" opacity="0.85" />
      <rect x="8" y="20" width="6" height="4" rx="2" fill="#fff" opacity="0.7" />
    </svg>
  );
}

export const hueStyle = (appId: string) => ({ "--app-hue": appHue(appId) }) as CSSProperties;

function ModeToggle({ mode, onChange }: { mode: "light" | "dark"; onChange: (next: "light" | "dark") => void }) {
  const next = mode === "dark" ? "light" : "dark";
  const label = `Switch to ${next} mode`;
  return (
    <button type="button" className="forma-icon-button" aria-label={label} title={label} onClick={() => onChange(next)}>
      {next === "dark" ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
        </svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      )}
    </button>
  );
}

/** Light/dark: the user's choice (saved in localStorage by OpenUI), else the system setting. */
export function useColorMode() {
  const { mode, setPreference } = useThemeModePreference();
  return { mode, setMode: setPreference };
}

export function Shell({
  apps,
  currentApp,
  onLibrary,
  canCreate,
  mode,
  onMode,
  children,
}: {
  apps: AppSummary[] | null;
  currentApp: string | null;
  onLibrary: boolean;
  canCreate: boolean;
  mode: "light" | "dark";
  onMode: (next: "light" | "dark") => void;
  children: ReactNode;
}) {
  return (
    <>
      <header className="forma-topbar">
        <div className="forma-topbar-inner">
          <a className="forma-brand" href="?">
            <FormaMark />
            <span>Forma</span>
          </a>
          <nav className="forma-nav" aria-label="Saved apps">
            <a href="?" aria-current={onLibrary ? "page" : undefined}>
              <span>Library</span>
            </a>
            {apps?.map((a) => (
              <a
                key={a.app_id}
                href={`?app=${encodeURIComponent(a.app_id)}`}
                title={a.title}
                style={hueStyle(a.app_id)}
                aria-current={a.app_id === currentApp ? "page" : undefined}
              >
                <i className="forma-dot" aria-hidden="true" />
                <span>{a.title}</span>
              </a>
            ))}
          </nav>
          <div className="forma-topbar-actions">
            {canCreate && (
              <a className="forma-link-button" href="?new" data-testid="new-app">
                + New app
              </a>
            )}
            <ModeToggle mode={mode} onChange={onMode} />
          </div>
        </div>
      </header>
      <main className="forma-page">{children}</main>
    </>
  );
}
