import './UI.css';

interface PaginationProps {
  total: number;
  limit: number;
  offset: number;
  onPageChange: (nextOffset: number) => void;
}

export function Pagination({ total, limit, offset, onPageChange }: PaginationProps) {
  if (total <= limit) {
    return null;
  }
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const hasPrev = offset > 0;
  const hasNext = offset + limit < total;

  return (
    <div className="ui-pagination" role="navigation" aria-label="Pagination">
      <span className="mono">
        Showing {offset + 1}-{Math.min(offset + limit, total)} of {total}
      </span>
      <div className="ui-pagination__controls">
        <button
          type="button"
          className="ui-btn"
          disabled={!hasPrev}
          onClick={() => onPageChange(Math.max(0, offset - limit))}
        >
          Previous
        </button>
        <span className="mono">
          Page {currentPage} / {totalPages}
        </span>
        <button
          type="button"
          className="ui-btn"
          disabled={!hasNext}
          onClick={() => onPageChange(offset + limit)}
        >
          Next
        </button>
      </div>
    </div>
  );
}
