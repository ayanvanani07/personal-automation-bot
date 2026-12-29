import { useBackendStatus } from '@/hooks/useBackendStatus';
import { MainLayout } from '@/layouts/MainLayout/MainLayout';
import { Dashboard } from '@/pages/Dashboard/Dashboard';

export function App() {
  const diagnostics = useBackendStatus();

  return (
    <MainLayout
      activeRoute="dashboard"
      pageTitle="System Dashboard"
      pageSubtitle="Local runtime diagnostics, API connectivity, and database readiness"
      connectionState={diagnostics.connectionState}
      isElectronRuntime={diagnostics.isElectronRuntime}
      isRefreshing={diagnostics.isRefreshing}
      onRefresh={() => {
        void diagnostics.refresh();
      }}
    >
      <Dashboard diagnostics={diagnostics} />
    </MainLayout>
  );
}

export default App;
