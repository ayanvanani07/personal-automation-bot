import './UI.css';

interface SearchBarProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  ariaLabel: string;
  onClear?: () => void;
}

export function SearchBar({ value, onChange, placeholder, ariaLabel, onClear }: SearchBarProps) {
  return (
    <div className="ui-searchbar">
      <input
        type="search"
        className="ui-searchbar__input"
        aria-label={ariaLabel}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {value && (
        <button
          type="button"
          className="ui-btn"
          onClick={() => {
            onChange('');
            if (onClear) {
              onClear();
            }
          }}
        >
          Clear
        </button>
      )}
    </div>
  );
}
