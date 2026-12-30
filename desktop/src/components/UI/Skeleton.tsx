import './UI.css';

interface SkeletonLineProps {
  width?: string;
  height?: number;
}

export function SkeletonBlock({ width = '100%', height = 14 }: SkeletonLineProps) {
  return (
    <span
      className="ui-skeleton"
      style={{ width, height: `${height}px` }}
      aria-hidden="true"
    />
  );
}

export function DashboardSkeleton() {
  return (
    <div className="ui-skeleton-page" role="status" aria-label="Loading dashboard">
      <div className="ui-stat-strip">
        {Array.from({ length: 6 }).map((_, idx) => (
          <div key={idx} className="ui-stat-cell">
            <SkeletonBlock width="58%" height={10} />
            <SkeletonBlock width="42%" height={24} />
            <SkeletonBlock width="76%" height={10} />
          </div>
        ))}
      </div>
      <div className="ui-skeleton-card">
        <SkeletonBlock width="24%" height={16} />
        <SkeletonBlock width="100%" height={36} />
      </div>
      <div className="ui-skeleton-grid-two">
        <div className="ui-skeleton-card">
          <SkeletonBlock width="35%" height={16} />
          {Array.from({ length: 5 }).map((_, i) => (
            <SkeletonBlock key={i} width="100%" height={34} />
          ))}
        </div>
        <div className="ui-skeleton-card">
          <SkeletonBlock width="38%" height={16} />
          {Array.from({ length: 5 }).map((_, i) => (
            <SkeletonBlock key={i} width="100%" height={34} />
          ))}
        </div>
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="ui-skeleton-card" role="status" aria-label="Loading table">
      <SkeletonBlock width="100%" height={28} />
      {Array.from({ length: rows }).map((_, i) => (
        <SkeletonBlock key={i} width="100%" height={36} />
      ))}
    </div>
  );
}

export function PageSkeleton({ split = false }: { split?: boolean }) {
  return (
    <div className="ui-skeleton-page" role="status" aria-label="Loading workspace">
      <div className="ui-skeleton-card">
        <SkeletonBlock width="45%" height={18} />
        <SkeletonBlock width="70%" height={12} />
      </div>
      {split ? (
        <div className="ui-skeleton-grid-two">
          <TableSkeleton rows={5} />
          <DetailPanelSkeleton />
        </div>
      ) : (
        <TableSkeleton rows={6} />
      )}
    </div>
  );
}

export function DetailPanelSkeleton() {
  return (
    <div className="ui-skeleton-card" role="status" aria-label="Loading details">
      <SkeletonBlock width="48%" height={16} />
      <SkeletonBlock width="80%" height={12} />
      <SkeletonBlock width="100%" height={84} />
      <SkeletonBlock width="60%" height={12} />
    </div>
  );
}

export function ConversationSkeleton() {
  return (
    <div className="ui-skeleton-card" role="status" aria-label="Loading conversation">
      <SkeletonBlock width="52%" height={42} />
      <SkeletonBlock width="76%" height={68} />
      <SkeletonBlock width="48%" height={42} />
    </div>
  );
}
