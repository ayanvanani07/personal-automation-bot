import type { ReactNode } from 'react';

interface PageTransitionProps {
  routeKey: string;
  children: ReactNode;
}

export function PageTransition({ routeKey, children }: PageTransitionProps) {
  return (
    <div key={routeKey} className="motion-route" data-route-view={routeKey}>
      {children}
    </div>
  );
}
