import { PageTransition } from '@/components/UI/PageTransition';
import type { ActiveRouteId } from '@/constants/app';
import type { BackendDiagnostics } from '@/hooks/useBackendStatus';
import { Approvals } from '@/pages/Approvals/Approvals';
import { Assistant } from '@/pages/Assistant/Assistant';
import { Automations } from '@/pages/Automations/Automations';
import { Browser } from '@/pages/Browser/Browser';
import { Dashboard } from '@/pages/Dashboard/Dashboard';
import { History } from '@/pages/History/History';
import { Integrations } from '@/pages/Integrations/Integrations';
import { Memory } from '@/pages/Memory/Memory';
import { Scheduler } from '@/pages/Scheduler/Scheduler';
import { Settings } from '@/pages/Settings/Settings';
import { Tools } from '@/pages/Tools/Tools';
import { WorkflowIntelligence } from '@/pages/WorkflowIntelligence/WorkflowIntelligence';

interface AppRoutesProps {
  activeRoute: ActiveRouteId;
  diagnostics: BackendDiagnostics;
  onNavigate: (route: ActiveRouteId) => void;
}

export function AppRoutes({ activeRoute, diagnostics, onNavigate }: AppRoutesProps) {
  const renderPage = () => {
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
      case 'history':
        return <History />;
      case 'settings':
        return <Settings diagnostics={diagnostics} />;
      case 'dashboard':
      default:
        return <Dashboard diagnostics={diagnostics} onNavigate={onNavigate} />;
    }
  };

  return <PageTransition routeKey={activeRoute}>{renderPage()}</PageTransition>;
}
