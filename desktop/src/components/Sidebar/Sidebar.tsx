import { APP_SUBTITLE, APP_TITLE, NAVIGATION_ITEMS } from '@/constants/app';

import './Sidebar.css';

interface SidebarProps {
  activeRoute: string;
}

export function Sidebar({ activeRoute }: SidebarProps) {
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
        <p className="sidebar__section-label">Workspace</p>
        <ul className="sidebar__list">
          {NAVIGATION_ITEMS.map((item) => {
            const isCurrent = item.id === activeRoute;
            return (
              <li key={item.id} className="sidebar__item">
                <button
                  type="button"
                  disabled={!item.active}
                  aria-current={isCurrent ? 'page' : undefined}
                  className={`sidebar__link ${isCurrent ? 'sidebar__link--active' : ''}`}
                  title={
                    item.active
                      ? item.label
                      : `${item.label} is scheduled for ${item.phaseBadge ?? 'a future phase'}`
                  }
                >
                  <span>{item.label}</span>
                  {item.phaseBadge && (
                    <span className="sidebar__badge">{item.phaseBadge}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="sidebar__footer">
        <span className="sidebar__footer-label">Local-First Desktop Bot</span>
        <span className="sidebar__footer-meta mono">v0.1.0</span>
      </div>
    </aside>
  );
}
