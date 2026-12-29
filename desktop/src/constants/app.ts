export type ActiveRouteId = 'dashboard' | 'approvals' | 'tools' | 'settings';

export interface NavItem {
  id: string;
  label: string;
  active: boolean;
  phaseBadge?: string;
}

export const APP_TITLE = 'Personal Automation Bot';
export const APP_SUBTITLE = 'Desktop Control Center';

export const NAVIGATION_ITEMS: NavItem[] = [
  { id: 'dashboard', label: 'Dashboard', active: true },
  { id: 'assistant', label: 'Assistant', active: false, phaseBadge: 'Phase 4' },
  { id: 'automations', label: 'Automations', active: false, phaseBadge: 'Phase 4' },
  { id: 'approvals', label: 'Approvals', active: true },
  { id: 'tools', label: 'Tools', active: true },
  { id: 'integrations', label: 'Integrations', active: false, phaseBadge: 'Phase 5' },
  { id: 'history', label: 'History', active: false, phaseBadge: 'Phase 4' },
  { id: 'settings', label: 'Settings', active: true },
];
