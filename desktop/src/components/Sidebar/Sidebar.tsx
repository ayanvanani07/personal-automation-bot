import { APP_SUBTITLE, APP_TITLE, NAVIGATION_ITEMS } from '@/constants/app';

import './Sidebar.css';

interface SidebarProps {
  activeRoute: string;
  onNavigate: (routeId: string) => void;
  badges?: Record<string, number>;
  collapsed?: boolean;
}

export function Sidebar({ activeRoute, onNavigate, badges, collapsed = false }: SidebarProps) {
  if (collapsed) {
    return null;
  }

  return (
    <aside className="sidebar" aria-label="Primary navigation">
      <div className="sidebar__brand">
        <div className="sidebar__logo" aria-hidden="true">
          PA
        </div>
        <div className="sidebar__brand-text">
          <span className="sidebar__title">{APP_TITLE}</span>
          <span className="sidebar__subtitle">{APP_SUBTITLE}</span>
        </div>
      </div>

      <nav className="sidebar__nav">
        <p className="sidebar__section-label">Workspaces</p>
        <ul className="sidebar__list">
          {NAVIGATION_ITEMS.map((item) => {
            const isCurrent = item.id === activeRoute;
            const badgeCount = badges?.[item.id];
            return (
              <li key={item.id} className="sidebar__item">
                <button
                  type="button"
                  disabled={!item.active}
                  aria-current={isCurrent ? 'page' : undefined}
                  className={`sidebar__link ${isCurrent ? 'sidebar__link--active' : ''}`}
                  onClick={() => {
                    if (item.active) {
                      onNavigate(item.id);
                    }
                  }}
                  title={
                    item.shortcut
                      ? `${item.label} (${item.shortcut})`
                      : item.label
                  }
                >
                  <span>{item.label}</span>
                  {badgeCount && badgeCount > 0 ? (
                    <span className="sidebar__badge sidebar__badge--count">{badgeCount}</span>
                  ) : item.shortcut ? (
                    <span className="sidebar__badge">{item.shortcut}</span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="sidebar__footer">
        <span className="sidebar__footer-label">Local-First Desktop Bot</span>
        <span className="sidebar__footer-meta mono">v0.12.0</span>
      </div>
    </aside>
  );
}
