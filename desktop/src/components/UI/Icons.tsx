import type { SVGProps } from 'react';

import type { ActiveRouteId } from '@/constants/app';

type IconProps = SVGProps<SVGSVGElement>;

function BaseIcon({ children, ...rest }: IconProps) {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...rest}
    >
      {children}
    </svg>
  );
}

export function PanelToggleIcon(props: IconProps) {
  return (
    <BaseIcon {...props}>
      <rect x="2" y="2.5" width="12" height="11" rx="1.5" />
      <line x1="6" y1="2.5" x2="6" y2="13.5" />
    </BaseIcon>
  );
}

export function SearchIcon(props: IconProps) {
  return (
    <BaseIcon {...props}>
      <circle cx="7" cy="7" r="4.5" />
      <line x1="10.4" y1="10.4" x2="13.5" y2="13.5" />
    </BaseIcon>
  );
}

export function BellIcon(props: IconProps) {
  return (
    <BaseIcon {...props}>
      <path d="M4.2 6.5a3.8 3.8 0 0 1 7.6 0c0 3.2 1.2 4.3 1.7 4.8H2.5c.5-.5 1.7-1.6 1.7-4.8Z" />
      <path d="M6.6 13.3a1.5 1.5 0 0 0 2.8 0" />
    </BaseIcon>
  );
}

export function RefreshIcon(props: IconProps) {
  return (
    <BaseIcon {...props}>
      <path d="M13.2 8a5.2 5.2 0 1 1-1.4-3.6" />
      <polyline points="13.5 2.4 13.5 5.4 10.5 5.4" />
    </BaseIcon>
  );
}

export function CloseIcon(props: IconProps) {
  return (
    <BaseIcon {...props}>
      <line x1="3.5" y1="3.5" x2="12.5" y2="12.5" />
      <line x1="12.5" y1="3.5" x2="3.5" y2="12.5" />
    </BaseIcon>
  );
}

export function WorkspaceIcon({ routeId, ...props }: { routeId: ActiveRouteId } & IconProps) {
  switch (routeId) {
    case 'dashboard':
      return (
        <BaseIcon {...props}>
          <rect x="2.2" y="2.2" width="4.8" height="4.8" rx="1" />
          <rect x="9" y="2.2" width="4.8" height="4.8" rx="1" />
          <rect x="2.2" y="9" width="4.8" height="4.8" rx="1" />
          <rect x="9" y="9" width="4.8" height="4.8" rx="1" />
        </BaseIcon>
      );
    case 'assistant':
      return (
        <BaseIcon {...props}>
          <path d="M2.5 3.5h11a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H6.5l-3 2.5v-2.5h-1a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1Z" />
        </BaseIcon>
      );
    case 'automations':
      return (
        <BaseIcon {...props}>
          <rect x="2" y="3" width="12" height="10" rx="1.5" />
          <line x1="2" y1="6.2" x2="14" y2="6.2" />
          <polyline points="5 9 6.8 10.5 5 12" />
          <line x1="8.5" y1="12" x2="11" y2="12" />
        </BaseIcon>
      );
    case 'browser':
      return (
        <BaseIcon {...props}>
          <circle cx="8" cy="8" r="5.5" />
          <ellipse cx="8" cy="8" rx="2.4" ry="5.5" />
          <line x1="2.5" y1="8" x2="13.5" y2="8" />
        </BaseIcon>
      );
    case 'scheduler':
      return (
        <BaseIcon {...props}>
          <circle cx="8" cy="8" r="5.5" />
          <polyline points="8 4.8 8 8.2 10.5 9.6" />
        </BaseIcon>
      );
    case 'integrations':
      return (
        <BaseIcon {...props}>
          <path d="M6.4 9.6 9.6 6.4" />
          <path d="M9.4 4.5 11 2.9a2.1 2.1 0 0 1 3 3L12.4 7.5" />
          <path d="M6.6 11.5 5 13.1a2.1 2.1 0 0 1-3-3l1.6-1.6" />
        </BaseIcon>
      );
    case 'memory':
      return (
        <BaseIcon {...props}>
          <ellipse cx="8" cy="4.2" rx="5" ry="2" />
          <path d="M3 4.2v3.6c0 1.1 2.2 2 5 2s5-.9 5-2V4.2" />
          <path d="M3 7.8v4c0 1.1 2.2 2 5 2s5-.9 5-2v-4" />
        </BaseIcon>
      );
    case 'workflow-intelligence':
      return (
        <BaseIcon {...props}>
          <circle cx="3.5" cy="4" r="1.5" />
          <circle cx="12.5" cy="4" r="1.5" />
          <circle cx="8" cy="12" r="1.5" />
          <line x1="4.7" y1="5" x2="7" y2="10.7" />
          <line x1="11.3" y1="5" x2="9" y2="10.7" />
          <line x1="5" y1="4" x2="11" y2="4" />
        </BaseIcon>
      );
    case 'approvals':
      return (
        <BaseIcon {...props}>
          <path d="M8 2.2 13 4.2v3.6c0 3-2 5.2-5 6-3-.8-5-3-5-6V4.2l5-2Z" />
          <polyline points="5.8 8.2 7.3 9.7 10.4 6.6" />
        </BaseIcon>
      );
    case 'tools':
      return (
        <BaseIcon {...props}>
          <path d="m9.8 3.2 3 3-6.6 6.6-3.2.2.2-3.2 6.6-6.6Z" />
          <line x1="8.2" y1="4.8" x2="11.2" y2="7.8" />
        </BaseIcon>
      );
    case 'history':
      return (
        <BaseIcon {...props}>
          <line x1="3" y1="4.2" x2="13" y2="4.2" />
          <line x1="3" y1="8" x2="13" y2="8" />
          <line x1="3" y1="11.8" x2="9.5" y2="11.8" />
        </BaseIcon>
      );
    case 'settings':
      return (
        <BaseIcon {...props}>
          <line x1="2.5" y1="4.5" x2="13.5" y2="4.5" />
          <circle cx="6" cy="4.5" r="1.5" />
          <line x1="2.5" y1="8" x2="13.5" y2="8" />
          <circle cx="10.5" cy="8" r="1.5" />
          <line x1="2.5" y1="11.5" x2="13.5" y2="11.5" />
          <circle cx="5" cy="11.5" r="1.5" />
        </BaseIcon>
      );
  }
}
