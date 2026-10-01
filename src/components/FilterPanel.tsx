import { useEffect, useRef, useState } from 'react';
import { CalendarRange, Search, X } from 'lucide-react';
import type { MetaSource, ViewMode } from '../types/api';
import type { Filters } from '../lib/filters';
import {
  DEFAULT_FILTERS,
  TYPE_PRESETS,
  activePresetId,
  isEmptyTypeSelection,
  isTypeSelected,
  toggleType,
} from '../lib/filters';
import { DATE_PRESETS, activeDatePresetId, presetWindow } from '../lib/dates';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import { typeStyle } from '../lib/palette';
import { formatCount } from '../lib/format';
import { statusPresentation } from '../lib/sources';
import {
  DATED_TYPES_NOTE,
  UNDATED_TAIL_COUNT_NOTE,
  UNDATED_TAIL_MARKER,
  UNDATED_TAIL_TYPE_NOTE,
  undatedTailTypes,
  unreadUndatedTail,
} from '../lib/undated';

interface FilterPanelProps {
  filters: Filters;
  onChange: (next: Filters) => void;
  catalog: TypeCatalogEntry[];
  sources: MetaSource[];
  today: Date;
  open: boolean;
  onClose: () => void;
  undatedTotal: number;
  rangeError: string | null;
}

const VIEW_OPTIONS: { value: ViewMode; label: string; hint: string }[] = [
  {
    value: 'analytics',
    label: 'Analytics',
    hint: 'Excludes Find My Car stolen-vehicle rows whose case number exactly matches a loaded official theft report.',
  },
  {
    value: 'records',
    label: 'All source rows',
    hint: 'Keeps every distinct source row, including rows that overlap an official theft report.',
  },
];

export default function FilterPanel({
  filters,
  onChange,
  catalog,
  sources,
  today,
  open,
  onClose,
  undatedTotal,
  rangeError,
}: FilterPanelProps) {
  const knownCodes = catalog.map((entry) => entry.code);
  const preset = activePresetId(filters.types);
  const datePreset = activeDatePresetId(filters.from, filters.to, today);
  const emptySelection = isEmptyTypeSelection(filters.types);
  const dateFilterActive = Boolean(filters.from || filters.to);
  // Find My Car's undated end is read last; until it is, the types that live there read as
  // rare when they are only unread (lib/undated.ts).
  const tailTypes = new Set(
    undatedTailTypes(knownCodes, unreadUndatedTail(sources, filters.source), filters.source),
  );
  const undatedTailUnread = unreadUndatedTail(sources, null) !== null;

  const [query, setQuery] = useState(filters.q);
  const commit = useRef(onChange);
  const latestFilters = useRef(filters);
  commit.current = onChange;
  latestFilters.current = filters;

  // External resets (e.g. "Clear all") flow back into the text box.
  useEffect(() => setQuery(filters.q), [filters.q]);

  // Debounce typing so each keystroke does not fire a request.
  useEffect(() => {
    if (query === filters.q) return;
    const timer = setTimeout(() => {
      commit.current({ ...latestFilters.current, q: query });
    }, 350);
    return () => clearTimeout(timer);
  }, [query, filters.q]);

  const update = (patch: Partial<Filters>) => onChange({ ...filters, ...patch });

  return (
    <aside
      id="filter-panel"
      className="panel sidebar"
      data-open={open ? 'true' : 'false'}
      aria-label="Filters"
    >
      <div className="sidebar__head">
        <h2 className="sidebar__title">Filters</h2>
        <div className="sidebar__head-actions">
          <button
            type="button"
            className="button button--quiet"
            onClick={() => onChange({ ...DEFAULT_FILTERS })}
          >
            Clear all
          </button>
          <button type="button" className="button button--icon sidebar__close" onClick={onClose}>
            <X size={16} aria-hidden="true" />
            <span className="visually-hidden">Close filters</span>
          </button>
        </div>
      </div>

      <section className="field-group" aria-labelledby="filter-types">
        <h3 className="field-group__title" id="filter-types">
          Record types
        </h3>
        <div className="preset-row" role="group" aria-label="Record type presets">
          {TYPE_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={preset === item.id}
              title={item.description}
              onClick={() => update({ types: item.types === null ? null : [...item.types] })}
            >
              {item.label}
            </button>
          ))}
          <button
            type="button"
            className="chip"
            aria-pressed={emptySelection}
            title="Select no record types. The query stays valid and returns nothing."
            onClick={() => update({ types: [] })}
          >
            None
          </button>
        </div>

        <ul className="type-list">
          {catalog.map((entry) => {
            const style = typeStyle(entry.code);
            const checked = isTypeSelected(filters.types, entry.code);
            return (
              <li key={entry.code}>
                <label className="type-option">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => update({ types: toggleType(filters.types, entry.code, knownCodes) })}
                  />
                  <span
                    className="swatch"
                    style={{ background: `var(--series-${style.primary ? entry.code.toLowerCase() : 'other'})` }}
                    aria-hidden="true"
                  />
                  <span className="type-option__text">
                    <span className="type-option__label">{entry.label}</span>
                    <span className="type-option__code">
                      {entry.code}
                      {entry.unknown ? ' · unrecognised code, preserved' : ''}
                      {tailTypes.has(entry.code) ? ` · ${UNDATED_TAIL_MARKER}` : ''}
                    </span>
                  </span>
                  <span className="type-option__count" aria-hidden={entry.selectedCount === null}>
                    {entry.selectedCount === null ? '—' : formatCount(entry.selectedCount)}
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
        <p className="field-note">
          Counts apply your date, source and search filters but ignore this selection, so an
          unchecked type shows what ticking it would add.{' '}
          {emptySelection ? 'No types are selected, so no records match.' : null}
          {tailTypes.size > 0 ? ` ${UNDATED_TAIL_TYPE_NOTE}` : null}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-dates">
        <h3 className="field-group__title" id="filter-dates">
          <CalendarRange size={15} aria-hidden="true" /> Event date
        </h3>
        <div className="preset-row" role="group" aria-label="Date range presets">
          {DATE_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={datePreset === item.id}
              title={item.hint}
              onClick={() => update(presetWindow(item.years, today))}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div className="date-row">
          <label className="field">
            <span className="field__label">From</span>
            <input
              type="date"
              value={filters.from ?? ''}
              max={filters.to ?? undefined}
              onChange={(event) => update({ from: event.target.value || null })}
            />
          </label>
          <label className="field">
            <span className="field__label">To</span>
            <input
              type="date"
              value={filters.to ?? ''}
              min={filters.from ?? undefined}
              onChange={(event) => update({ to: event.target.value || null })}
            />
          </label>
        </div>
        {rangeError ? (
          <p className="field-error" role="alert">
            {rangeError}
          </p>
        ) : null}
        <p className="field-note">
          {dateFilterActive
            ? `A date filter excludes every record with no known event date${
                undatedTotal > 0 ? ` — ${formatCount(undatedTotal)} loaded ${undatedTotal === 1 ? 'record has' : 'records have'} none` : ''
              }. ${DATED_TYPES_NOTE}${undatedTailUnread ? ` ${UNDATED_TAIL_COUNT_NOTE}` : ''}`
            : 'No date bounds: records without an event date stay visible. This is the default so undated rows are never hidden.'}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-source">
        <h3 className="field-group__title" id="filter-source">
          Source
        </h3>
        <label className="field">
          <span className="visually-hidden">Source</span>
          <select
            value={filters.source ?? ''}
            onChange={(event) => update({ source: event.target.value || null })}
          >
            <option value="">All sources</option>
            {sources.map((source) => (
              <option key={source.id} value={source.id}>
                {source.name} · {statusPresentation(source.status).label}
              </option>
            ))}
          </select>
        </label>
        {sources.length === 0 ? (
          <p className="field-note">No sources reported by the API yet.</p>
        ) : null}
      </section>

      <section className="field-group" aria-labelledby="filter-block">
        <h3 className="field-group__title" id="filter-block">
          Block search
        </h3>
        <form
          className="search-row"
          onSubmit={(event) => {
            event.preventDefault();
            onChange({ ...filters, q: query });
          }}
        >
          <Search size={15} aria-hidden="true" className="search-row__icon" />
          <input
            type="search"
            value={query}
            placeholder="e.g. 001XX W MADISON"
            aria-label="Search normalised occurrence block text"
            onChange={(event) => setQuery(event.target.value)}
          />
        </form>
        <p className="field-note">
          Matches the normalised hundred-block occurrence text. Exact street numbers are never
          stored publicly or searched.
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-view">
        <h3 className="field-group__title" id="filter-view">
          Counting view
        </h3>
        <div className="segmented segmented--stack" role="group" aria-label="Counting view">
          {VIEW_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              className="segmented__option"
              aria-pressed={filters.view === option.value}
              onClick={() => update({ view: option.value })}
            >
              {option.label}
            </button>
          ))}
        </div>
        <p className="field-note">
          {VIEW_OPTIONS.find((option) => option.value === filters.view)?.hint}
        </p>
      </section>
    </aside>
  );
}
