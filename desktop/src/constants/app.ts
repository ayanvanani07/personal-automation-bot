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
  | 'history'
  | 'settings';

export interface NavItem {
  id: ActiveRouteId;
  label: string;
  active: boolean;
  shortcut?: string;
  section: string;
  phaseBadge?: string;
}

export const APP_TITLE = 'Personal Automation Bot';
export const APP_SUBTITLE = 'Desktop Control Center';

export const NAVIGATION_ITEMS: NavItem[] = [
  { id: 'dashboard', label: 'Dashboard', active: true, shortcut: 'Alt+1', section: 'Core' },
  { id: 'assistant', label: 'Assistant', active: true, shortcut: 'Alt+2', section: 'Core' },
  { id: 'automations', label: 'Desktop & Files', active: true, shortcut: 'Alt+3', section: 'Automation' },
  { id: 'browser', label: 'Browser', active: true, shortcut: 'Alt+4', section: 'Automation' },
  { id: 'scheduler', label: 'Scheduler', active: true, shortcut: 'Alt+5', section: 'Automation' },
  { id: 'integrations', label: 'Integrations', active: true, shortcut: 'Alt+6', section: 'Connected' },
  { id: 'memory', label: 'Memory', active: true, shortcut: 'Alt+7', section: 'Intelligence' },
  {
    id: 'workflow-intelligence',
    label: 'Intelligence',
    active: true,
    shortcut: 'Alt+8',
    section: 'Intelligence',
  },
  { id: 'approvals', label: 'Approvals', active: true, shortcut: 'Alt+9', section: 'Governance' },
  { id: 'tools', label: 'Tools', active: true, section: 'Governance' },
  { id: 'history', label: 'History', active: true, section: 'Governance' },
  { id: 'settings', label: 'Settings', active: true, shortcut: 'Alt+0', section: 'System' },
];
