import { memo } from 'react';

import { WorkspaceIcon } from '@/components/UI/Icons';
import { APP_SUBTITLE, APP_TITLE, NAVIGATION_ITEMS } from '@/constants/app';

import './Sidebar.css';

interface SidebarProps {
  activeRoute: string;
  onNavigate: (routeId: string) => void;
  badges?: Record<string, number>;
  collapsed?: boolean;
}

export const Sidebar = memo(function Sidebar({
  activeRoute,
  onNavigate,
  badges,
  collapsed = false,
}: SidebarProps) {
  return (
    <aside
      className={`sidebar ${collapsed ? 'sidebar--collapsed' : ''}`}
      aria-label="Primary navigation"
    >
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
            const shortcutText = item.shortcut ? ` (${item.shortcut})` : '';
            return (
              <li key={item.id} className="sidebar__item">
                <button
                  type="button"
                  disabled={!item.active}
                  aria-label={item.label}
                  aria-current={isCurrent ? 'page' : undefined}
                  data-tooltip={collapsed ? `${item.label}${shortcutText}` : undefined}
                  title={collapsed ? `${item.label}${shortcutText}` : undefined}
                  className={`sidebar__link ${isCurrent ? 'sidebar__link--active' : ''}`}
                  onClick={() => {
                    if (item.active && !isCurrent) {
                      onNavigate(item.id);
                    }
                  }}
                >
                  <span className="sidebar__link-main">
                    <span className="sidebar__icon">
                      <WorkspaceIcon routeId={item.id} />
                    </span>
                    <span className="sidebar__label">{item.label}</span>
                  </span>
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
        <span className="sidebar__footer-label">Local Automation</span>
        <span className="sidebar__footer-meta mono">v0.14.0-rc.1</span>
      </div>
    </aside>
  );
});
