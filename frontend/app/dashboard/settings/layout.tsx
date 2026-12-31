import Link from "next/link";

export default function SettingsLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="dashboard-settings-layout">
      <nav className="dashboard-section-nav" aria-label="Settings sections">
        <Link href="/dashboard/settings">Workspace</Link>
        <Link href="/dashboard/settings/team">Team</Link>
        <Link href="/dashboard/settings/integrations">Integrations</Link>
        <Link href="/dashboard/settings/account">Account</Link>
      </nav>
      <div className="min-w-0">{children}</div>
    </div>
  );
}
