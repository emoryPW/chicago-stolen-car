import { Monitor, Moon, Navigation, SlidersHorizontal, Sun } from 'lucide-react';
import type { ThemeMode } from '../hooks/useTheme';

interface AppHeaderProps {
  themeMode: ThemeMode;
  onThemeModeChange: (mode: ThemeMode) => void;
  filtersOpen: boolean;
  onToggleFilters: () => void;
  activeFilterCount: number;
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
}: AppHeaderProps) {
  return (
    <header className="masthead">
      <div className="masthead__brand">
        <span className="wordmark__glyph" aria-hidden="true">
          <Navigation size={18} />
        </span>
        <span className="wordmark">
          <span className="wordmark__name">
            Chicago <strong>Vehicle Atlas</strong>
          </span>
          <span className="wordmark__tag">
            Independent map of tow &amp; stolen-vehicle source records
          </span>
        </span>
      </div>

      <div className="masthead__actions">
        <button
          type="button"
          className="button button--ghost masthead__filters"
          onClick={onToggleFilters}
          aria-expanded={filtersOpen}
          aria-controls="filter-panel"
        >
          <SlidersHorizontal size={16} aria-hidden="true" />
          Filters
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
              <Icon size={15} aria-hidden="true" />
              <span className="visually-hidden">{label} theme</span>
            </button>
          ))}
        </div>
      </div>
    </header>
  );
}
