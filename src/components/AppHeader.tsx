import type { RefObject } from 'react';
import { Monitor, Moon, SlidersHorizontal, Sun } from 'lucide-react';
import type { ThemeMode } from '../hooks/useTheme';

interface AppHeaderProps {
  themeMode: ThemeMode;
  onThemeModeChange: (mode: ThemeMode) => void;
  filtersOpen: boolean;
  onToggleFilters: () => void;
  activeFilterCount: number;
  filterTriggerRef?: RefObject<HTMLButtonElement>;
}

const THEME_OPTIONS: { mode: ThemeMode; label: string; Icon: typeof Sun }[] = [
  { mode: 'light', label: 'Light', Icon: Sun },
  { mode: 'dark', label: 'Dark', Icon: Moon },
  { mode: 'system', label: 'System', Icon: Monitor },
];

export default function AppHeader({
  themeMode,
  onThemeModeChange,
  filtersOpen,
  onToggleFilters,
  activeFilterCount,
  filterTriggerRef,
}: AppHeaderProps) {
  return (
    <header className="masthead">
      <div className="masthead__brand">
        <span className="wordmark__grid-mark" aria-hidden="true">
          <span className="wordmark__grid-line wordmark__grid-line--blue" />
          <span className="wordmark__grid-line wordmark__grid-line--red" />
        </span>
        <div className="wordmark">
          <h1 className="wordmark__name">Chicago Vehicle Atlas</h1>
          <p className="wordmark__tag">
            Independent Chicago occurrence-map of tow &amp; stolen-vehicle source records
          </p>
        </div>
      </div>

      <div className="masthead__actions">
        <button
          ref={filterTriggerRef}
          type="button"
          className="button button--ghost masthead__filters"
          onClick={onToggleFilters}
          aria-expanded={filtersOpen}
          aria-haspopup="dialog"
          aria-controls="filter-panel"
        >
          <SlidersHorizontal size={15} aria-hidden="true" />
          <span>Filters</span>
          {activeFilterCount > 0 ? (
            <span className="pill pill--count" aria-label={`${activeFilterCount} active`}>
              {activeFilterCount}
            </span>
          ) : null}
        </button>

        <div
          className="segmented segmented--icons"
          role="group"
          aria-label="Colour theme"
        >
          {THEME_OPTIONS.map(({ mode, label, Icon }) => (
            <button
              key={mode}
              type="button"
              className="segmented__option"
              aria-pressed={themeMode === mode}
              onClick={() => onThemeModeChange(mode)}
              title={`${label} theme`}
            >
              <Icon size={14} aria-hidden="true" />
              <span className="visually-hidden">{label} theme</span>
            </button>
          ))}
        </div>
      </div>
    </header>
  );
}
