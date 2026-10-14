import type { KeyboardEvent as ReactKeyboardEvent, RefObject } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Building2, CalendarRange, Crosshair, MapPin, Search, X } from 'lucide-react';
import type { GeographyFeature, GeographyScheme, MetaSource, ViewMode } from '../types/api';
import { ISO_WEEKDAYS, LOCATION_METHODS } from '../types/api';
import type { Filters } from '../lib/filters';
import {
  DATED_OPTIONS,
  DEFAULT_FILTERS,
  LOCATION_PRESETS,
  SOURCE_TYPE_PRESETS,
  TYPE_PRESETS,
  WEEKDAY_LONG_NAMES,
  WEEKDAY_PRESETS,
  WEEKDAY_SHORT_NAMES,
  activeLocationPresetId,
  activePresetId,
  activeSourceTypePresetId,
  activeWeekdayPresetId,
  applyAreaScheme,
  applyDateBounds,
  applyDatedFilter,
  applySourceTypePreset,
  applyWeekdaysFilter,
  effectiveSources,
  isAreaSelected,
  isEmptyAreaSelection,
  isEmptyLocationSelection,
  isEmptySourceSelection,
  isEmptyTypeSelection,
  isEmptyWeekdaySelection,
  isLocationSelected,
  isSourceSelected,
  isTypeSelected,
  isWeekdaySelected,
  toggleAreaId,
  toggleLocation,
  toggleSource,
  toggleType,
  toggleWeekday,
} from '../lib/filters';
import { DATE_PRESETS, activeDatePresetId, presetWindow } from '../lib/dates';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import { typeStyle } from '../lib/palette';
import { formatCount } from '../lib/format';
import { formatAdministrativeAreaName, locationMethodLabel } from '../lib/geo';
import type { SourceCatalogEntry } from '../lib/sources';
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
  sourceCatalog?: SourceCatalogEntry[];
  today: Date | string;
  open: boolean;
  onClose: () => void;
  undatedTotal: number;
  rangeError: string | null;
  triggerRef?: RefObject<HTMLButtonElement>;
  geographyFeatures?: readonly GeographyFeature[];
  boundaryScheme?: GeographyScheme;
  onBoundarySchemeChange?: (scheme: GeographyScheme) => void;
}

const COMPACT_QUERY = '(max-width: 1023px)';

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

function readCompactMatch(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia(COMPACT_QUERY).matches;
}

export default function FilterPanel({
  filters,
  onChange,
  catalog,
  sources,
  sourceCatalog,
  today,
  open,
  onClose,
  undatedTotal,
  rangeError,
  triggerRef,
  geographyFeatures = [],
  boundaryScheme = 'police',
  onBoundarySchemeChange,
}: FilterPanelProps) {
  const [compact, setCompact] = useState<boolean>(readCompactMatch);
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const restoreFocusRef = useRef<HTMLElement | null>(null);
  const wasModalOpenRef = useRef(false);

  const resolvedSourceCatalog: SourceCatalogEntry[] =
    sourceCatalog ?? sources.map((source) => ({ source, selectedCount: null }));
  const knownCodes = catalog.map((entry) => entry.code);
  const knownSourceIds = sources.map((source) => source.id);
  const knownAreaIds = geographyFeatures.map((f) => f.id);
  const activeScheme = filters.areaScheme ?? boundaryScheme;
  const emptyAreas = isEmptyAreaSelection(filters.areas);
  const allAreasSelected = filters.areas === null || filters.areas === undefined;
  const preset = activePresetId(filters.types);
  const sourceTypePreset = activeSourceTypePresetId(filters);
  const locationPreset = activeLocationPresetId(filters.locations);
  const weekdayPreset = activeWeekdayPresetId(filters.weekdays);
  const datedMode = filters.dated ?? 'all';
  const datePreset = activeDatePresetId(filters.from, filters.to, today, datedMode);
  const emptyTypes = isEmptyTypeSelection(filters.types);
  const emptySources = isEmptySourceSelection(filters);
  const emptyLocations = isEmptyLocationSelection(filters.locations);
  const emptyWeekdays = isEmptyWeekdaySelection(filters.weekdays);
  const allSourcesSelected = effectiveSources(filters) === null;
  const dateFilterActive = Boolean(filters.from || filters.to || datedMode === 'known');
  const tailTypes = new Set(
    undatedTailTypes(knownCodes, unreadUndatedTail(sources, filters), filters),
  );
  const undatedTailUnread = unreadUndatedTail(sources, filters) !== null;

  const [query, setQuery] = useState(filters.q);
  const commit = useRef(onChange);
  const latestFilters = useRef(filters);
  const onCloseRef = useRef(onClose);
  commit.current = onChange;
  latestFilters.current = filters;
  onCloseRef.current = onClose;

  useEffect(() => setQuery(filters.q), [filters.q]);

  useEffect(() => {
    if (query === filters.q) return;
    const timer = setTimeout(() => {
      commit.current({ ...latestFilters.current, q: query });
    }, 350);
    return () => clearTimeout(timer);
  }, [query, filters.q]);

  // Track viewport breakpoint and clean up mobile modal state when crossing to desktop.
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const media = window.matchMedia(COMPACT_QUERY);
    const handleChange = () => {
      const nextCompact = media.matches;
      setCompact(nextCompact);
      if (!nextCompact) {
        onCloseRef.current();
      }
    };
    handleChange();
    media.addEventListener('change', handleChange);
    return () => media.removeEventListener('change', handleChange);
  }, []);

  // Manage native modal dialog lifecycle, initial focus, scroll lock/restoration, and focus restoration.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!compact || !dialog) {
      if (wasModalOpenRef.current) {
        document.body.style.overflow = '';
        wasModalOpenRef.current = false;
      }
      return;
    }

    if (open) {
      const savedScrollY = window.scrollY;
      const previousOverflow = document.body.style.overflow;
      restoreFocusRef.current =
        triggerRef?.current ??
        (document.activeElement instanceof HTMLElement ? document.activeElement : null);

      document.body.style.overflow = 'hidden';
      wasModalOpenRef.current = true;

      if (!dialog.open) {
        try {
          dialog.showModal();
        } catch {
          dialog.setAttribute('open', '');
        }
      }

      requestAnimationFrame(() => {
        if (closeButtonRef.current) {
          closeButtonRef.current.focus({ preventScroll: true });
        }
      });

      return () => {
        if (dialog.open) {
          try {
            dialog.close();
          } catch {
            dialog.removeAttribute('open');
          }
        }
        document.body.style.overflow = previousOverflow;
        window.scrollTo(0, savedScrollY);
        if (wasModalOpenRef.current && readCompactMatch()) {
          const target = triggerRef?.current ?? restoreFocusRef.current;
          target?.focus({ preventScroll: true });
        }
        wasModalOpenRef.current = false;
      };
    } else if (dialog.open) {
      try {
        dialog.close();
      } catch {
        dialog.removeAttribute('open');
      }
    }
  }, [compact, open, triggerRef]);

  const handleDialogKeyDown = (event: ReactKeyboardEvent<HTMLDialogElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key !== 'Tab') return;
    const dialog = dialogRef.current;
    if (!dialog) return;
    const focusables = Array.from(
      dialog.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((el) => el.offsetParent !== null || el === document.activeElement);
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement as HTMLElement | null;

    if (event.shiftKey) {
      if (!active || active === first || !dialog.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (!active || active === last || !dialog.contains(active)) {
      event.preventDefault();
      first.focus();
    }
  };

  const update = (patch: Partial<Filters>) => onChange({ ...filters, ...patch });

  const formContent = (
    <form
      className="filter-form"
      onSubmit={(event) => {
        event.preventDefault();
        onChange({ ...filters, q: query });
      }}
    >
      <div className="sidebar__head">
        <h2 className="sidebar__title" id="filter-panel-title">
          Filters
        </h2>
        <div className="sidebar__head-actions">
          <button
            type="button"
            className="button button--quiet"
            onClick={() => onChange({ ...DEFAULT_FILTERS })}
          >
            Clear all
          </button>
          {compact ? (
            <button
              ref={closeButtonRef}
              type="button"
              className="button button--icon sidebar__close"
              onClick={onClose}
            >
              <X size={16} aria-hidden="true" />
              <span className="visually-hidden">Close filters</span>
            </button>
          ) : null}
        </div>
      </div>

      <section className="field-group" aria-labelledby="filter-source">
        <h3 className="field-group__title" id="filter-source">
          Sources
        </h3>
        <div className="preset-row" role="group" aria-label="Source presets">
          <button
            type="button"
            className="chip"
            aria-pressed={allSourcesSelected}
            title="Include records from every registered source."
            onClick={() => update({ source: null, sources: null })}
          >
            All sources
          </button>
          <button
            type="button"
            className="chip"
            aria-pressed={emptySources}
            title="Select no sources. The query stays valid and returns nothing."
            onClick={() => update({ source: null, sources: [] })}
          >
            No sources
          </button>
          {SOURCE_TYPE_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={sourceTypePreset === item.id}
              title={item.description}
              onClick={() => onChange(applySourceTypePreset(filters, item.id))}
            >
              {item.label}
            </button>
          ))}
        </div>

        {resolvedSourceCatalog.length === 0 ? (
          <p className="field-note">No sources reported by the API yet.</p>
        ) : (
          <ul className="type-list">
            {resolvedSourceCatalog.map(({ source, selectedCount }) => {
              const checked = isSourceSelected(filters, source.id);
              const pres = statusPresentation(source.status);
              return (
                <li key={source.id}>
                  <label className="type-option type-option--source">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() =>
                        update({
                          source: null,
                          sources: toggleSource(
                            filters.sources,
                            source.id,
                            knownSourceIds,
                            filters.source,
                          ),
                        })
                      }
                    />
                    <span className="type-option__text">
                      <span className="type-option__label">{source.name}</span>
                      <span className="type-option__code">
                        {source.id} · {pres.label}
                      </span>
                    </span>
                    <span className="type-option__count" aria-hidden={selectedCount === null}>
                      {selectedCount === null ? '—' : formatCount(selectedCount)}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
        <p className="field-note">
          Counts apply your type, date, geography and search filters but ignore source selection, so
          an unchecked source shows what ticking it would add. Crime reports (STLVEH) and Find My
          Car tows (TOW, PVTTOW) presets change only source and record type.
          {emptySources ? ' No sources are selected, so no records match.' : ''}
        </p>
      </section>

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
            aria-pressed={emptyTypes}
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
                    onChange={() =>
                      update({ types: toggleType(filters.types, entry.code, knownCodes) })
                    }
                  />
                  <span
                    className="swatch"
                    style={{
                      background: `var(--series-${style.primary ? entry.code.toLowerCase() : 'other'})`,
                    }}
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
          Counts apply your date, source, geography and search filters but ignore this selection, so
          an unchecked type shows what ticking it would add.{' '}
          {emptyTypes ? 'No types are selected, so no records match.' : null}
          {tailTypes.size > 0 ? ` ${UNDATED_TAIL_TYPE_NOTE}` : null}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-locations">
        <h3 className="field-group__title" id="filter-locations">
          <MapPin size={14} aria-hidden="true" /> Geography provenance
        </h3>
        <div className="preset-row" role="group" aria-label="Geography presets">
          {LOCATION_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={locationPreset === item.id}
              title={item.description}
              onClick={() =>
                update({
                  locations: item.locations === null ? null : [...item.locations],
                })
              }
            >
              {item.label}
            </button>
          ))}
        </div>

        <ul className="type-list">
          {LOCATION_METHODS.map((method) => {
            const checked = isLocationSelected(filters.locations, method);
            return (
              <li key={method}>
                <label className="type-option type-option--location">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      update({ locations: toggleLocation(filters.locations, method) })
                    }
                  />
                  <span className="type-option__text">
                    <span className="type-option__label">{locationMethodLabel(method)}</span>
                    <span className="type-option__code">{method}</span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
        <p className="field-note">
          Describes public coordinate provenance (publisher block coordinates, local hundred-block
          centroid, or not mapped), not location accuracy or current vehicle status.
          {emptyLocations ? ' No location methods are selected, so no records match.' : ''}
        </p>
        {filters.bbox ? (
          <div className="bbox-filter-box" role="region" aria-label="Active area bounds">
            <span className="bbox-filter-box__label">
              <Crosshair size={13} aria-hidden="true" /> Area bounds:{' '}
              <code>
                {filters.bbox[0].toFixed(3)}, {filters.bbox[1].toFixed(3)} to{' '}
                {filters.bbox[2].toFixed(3)}, {filters.bbox[3].toFixed(3)}
              </code>
            </span>
            <button
              type="button"
              className="button button--quiet"
              onClick={() => update({ bbox: null })}
            >
              Clear area bounds
            </button>
          </div>
        ) : null}
      </section>

      <section className="field-group" aria-labelledby="filter-areas">
        <h3 className="field-group__title" id="filter-areas">
          <Building2 size={14} aria-hidden="true" /> Official administrative areas
        </h3>

        <label className="field">
          <span className="field__label">Boundary scheme</span>
          <select
            aria-label="Filter boundary scheme"
            value={activeScheme}
            onChange={(event) => {
              const nextScheme = event.target.value as GeographyScheme;
              onBoundarySchemeChange?.(nextScheme);
              onChange(applyAreaScheme(filters, nextScheme));
            }}
          >
            <option value="police">Police boundary areas (22 districts + Source area 31)</option>
            <option value="community">Community areas (77 areas)</option>
          </select>
        </label>

        <div className="preset-row" role="group" aria-label="Administrative area presets">
          <button
            type="button"
            className="chip"
            aria-pressed={allAreasSelected}
            title="Include records across all official areas, plus outside and unmapped records."
            onClick={() => update({ areas: null, areaScheme: activeScheme })}
          >
            All areas
          </button>
          <button
            type="button"
            className="chip"
            aria-pressed={emptyAreas}
            title="Select no administrative areas. The query stays valid and returns nothing."
            onClick={() => update({ areas: [], areaScheme: activeScheme })}
          >
            None
          </button>
        </div>

        {geographyFeatures.length > 0 ? (
          <details className="areas-sidebar-disclosure">
            <summary className="areas-sidebar-disclosure__summary">
              Select specific{' '}
              {activeScheme === 'community' ? 'community areas' : 'police boundary areas'} (
              {allAreasSelected
                ? 'All'
                : emptyAreas
                  ? '0'
                  : `${filters.areas?.length ?? 0} of ${geographyFeatures.length}`}
              )
            </summary>
            <ul className="type-list type-list--areas-scroll">
              {geographyFeatures.map((feat) => {
                const checked = isAreaSelected(filters.areas, feat.id);
                return (
                  <li key={feat.id}>
                    <label className="type-option type-option--location">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          update({
                            areaScheme: activeScheme,
                            areas: toggleAreaId(filters.areas, feat.id, knownAreaIds),
                          })
                        }
                      />
                      <span className="type-option__text">
                        <span className="type-option__label">
                          {formatAdministrativeAreaName(feat.id, feat.name, activeScheme)}
                        </span>
                        <span className="type-option__code">ID {feat.id}</span>
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </details>
        ) : null}

        <p className="field-note">
          True polygon membership filter (OR across selected area IDs). Selecting specific areas
          excludes unmapped records and coordinates outside the boundary polygon.
          {emptyAreas ? ' No administrative areas are selected, so no records match.' : ''}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-weekdays">
        <h3 className="field-group__title" id="filter-weekdays">
          <CalendarRange size={14} aria-hidden="true" /> Recorded weekdays
        </h3>
        <div className="preset-row" role="group" aria-label="Weekday presets">
          {WEEKDAY_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={weekdayPreset === item.id}
              title={item.description}
              onClick={() =>
                onChange(
                  applyWeekdaysFilter(
                    filters,
                    item.weekdays === null ? null : [...item.weekdays],
                  ),
                )
              }
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="preset-row weekday-row" role="group" aria-label="Calendar weekdays">
          {ISO_WEEKDAYS.map((day) => {
            const selected = isWeekdaySelected(filters.weekdays, day);
            return (
              <button
                key={day}
                type="button"
                className="chip chip--day"
                aria-pressed={selected}
                aria-label={WEEKDAY_LONG_NAMES[day]}
                title={WEEKDAY_LONG_NAMES[day]}
                onClick={() =>
                  onChange(applyWeekdaysFilter(filters, toggleWeekday(filters.weekdays, day)))
                }
              >
                {WEEKDAY_SHORT_NAMES[day]}
              </button>
            );
          })}
        </div>
        <p className="field-note">
          Recorded calendar weekdays (Monday–Sunday). Selecting weekdays switches to Known date
          only; selecting No event date only clears weekday selection.
          {emptyWeekdays ? ' No calendar weekdays are selected, so no records match.' : ''}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-dates">
        <h3 className="field-group__title" id="filter-dates">
          <CalendarRange size={14} aria-hidden="true" /> Event date
        </h3>
        <div className="preset-row" role="group" aria-label="Event date presence">
          {DATED_OPTIONS.map((option) => (
            <button
              key={option.value}
              type="button"
              className="chip"
              aria-pressed={datedMode === option.value}
              title={option.hint}
              onClick={() => onChange(applyDatedFilter(filters, option.value))}
            >
              {option.label}
            </button>
          ))}
        </div>

        <div className="preset-row" role="group" aria-label="Date range presets">
          {DATE_PRESETS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="chip"
              aria-pressed={datePreset === item.id}
              title={item.hint}
              onClick={() =>
                onChange(
                  applyDateBounds(filters, presetWindow(item.years, today), item.years === null),
                )
              }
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
              onChange={(event) =>
                onChange(applyDateBounds(filters, { from: event.target.value || null }))
              }
            />
          </label>
          <label className="field">
            <span className="field__label">To</span>
            <input
              type="date"
              value={filters.to ?? ''}
              min={filters.from ?? undefined}
              onChange={(event) =>
                onChange(applyDateBounds(filters, { to: event.target.value || null }))
              }
            />
          </label>
        </div>
        {rangeError ? (
          <p className="field-error" role="alert">
            {rangeError}
          </p>
        ) : null}
        <p className="field-note">
          {datedMode === 'unknown'
            ? 'Showing only records with no recorded event date. Entering a start or end date switches to Known date only.'
            : dateFilterActive
              ? `A date filter excludes every record with no known event date${
                  undatedTotal > 0
                    ? ` — ${formatCount(undatedTotal)} loaded ${
                        undatedTotal === 1 ? 'record has' : 'records have'
                      } none`
                    : ''
                }. ${DATED_TYPES_NOTE}${undatedTailUnread ? ` ${UNDATED_TAIL_COUNT_NOTE}` : ''}`
              : 'No date bounds: records without an event date stay visible. This is the default so undated rows are never hidden.'}
        </p>
      </section>

      <section className="field-group" aria-labelledby="filter-block">
        <h3 className="field-group__title" id="filter-block">
          Block search
        </h3>
        <div className="search-row">
          <Search size={14} aria-hidden="true" className="search-row__icon" />
          <input
            type="search"
            value={query}
            placeholder="e.g. 001XX W MADISON"
            aria-label="Search normalised occurrence block text"
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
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
    </form>
  );

  if (compact) {
    return (
      <dialog
        ref={dialogRef}
        id="filter-panel"
        className="filter-dialog"
        aria-labelledby="filter-panel-title"
        onCancel={(event) => {
          event.preventDefault();
          onClose();
        }}
        onKeyDown={handleDialogKeyDown}
        onClick={(event) => {
          if (event.target === dialogRef.current) {
            onClose();
          }
        }}
      >
        <div className="filter-dialog__sheet">{formContent}</div>
      </dialog>
    );
  }

  return (
    <aside id="filter-panel" className="panel sidebar" aria-label="Filters">
      {formContent}
    </aside>
  );
}
