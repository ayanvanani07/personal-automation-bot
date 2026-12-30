export type ActiveRouteId =
  | 'dashboard'
  | 'assistant'
  | 'automations'
  | 'browser'
  | 'scheduler'
  | 'integrations'
  | 'memory'
  | 'workflow-intelligence'
  | 'approvals'
  | 'tools'
  | 'settings';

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
  { id: 'assistant', label: 'Assistant', active: true },
  { id: 'automations', label: 'Desktop & Files', active: true },
  { id: 'browser', label: 'Browser', active: true },
  { id: 'scheduler', label: 'Scheduler', active: true },
  { id: 'approvals', label: 'Approvals', active: true },
  { id: 'tools', label: 'Tools', active: true },
  { id: 'integrations', label: 'Integrations', active: true },
  { id: 'memory', label: 'Memory', active: true },
  { id: 'workflow-intelligence', label: 'Intelligence', active: true },
  { id: 'history', label: 'History', active: false, phaseBadge: 'Future' },
  { id: 'settings', label: 'Settings', active: true },
];
