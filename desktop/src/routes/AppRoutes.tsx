import type { ActiveRouteId } from '@/constants/app';
import type { BackendDiagnostics } from '@/hooks/useBackendStatus';
import { Approvals } from '@/pages/Approvals/Approvals';
import { Assistant } from '@/pages/Assistant/Assistant';
import { Automations } from '@/pages/Automations/Automations';
import { Browser } from '@/pages/Browser/Browser';
import { Dashboard } from '@/pages/Dashboard/Dashboard';
import { Integrations } from '@/pages/Integrations/Integrations';
import { Memory } from '@/pages/Memory/Memory';
import { Scheduler } from '@/pages/Scheduler/Scheduler';
import { Settings } from '@/pages/Settings/Settings';
import { Tools } from '@/pages/Tools/Tools';
import { WorkflowIntelligence } from '@/pages/WorkflowIntelligence/WorkflowIntelligence';

interface AppRoutesProps {
  activeRoute: ActiveRouteId;
  diagnostics: BackendDiagnostics;
}

export function AppRoutes({ activeRoute, diagnostics }: AppRoutesProps) {
  switch (activeRoute) {
    case 'assistant':
      return <Assistant />;
    case 'automations':
      return <Automations />;
    case 'browser':
      return <Browser />;
    case 'scheduler':
      return <Scheduler />;
    case 'integrations':
      return <Integrations />;
    case 'memory':
      return <Memory />;
    case 'workflow-intelligence':
      return <WorkflowIntelligence />;
    case 'approvals':
      return <Approvals />;
    case 'tools':
      return <Tools />;
    case 'settings':
      return <Settings />;
    case 'dashboard':
    default:
      return <Dashboard diagnostics={diagnostics} />;
  }
}
