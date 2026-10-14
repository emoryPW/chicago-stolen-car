import type { FC } from 'react';
import { useMemo } from 'react';
import { Calendar, ChevronLeft, ChevronRight } from 'lucide-react';
import type { Filters } from '../lib/filters';
import { applyDateBounds, applyRecentWindow } from '../lib/filters';
import type { PeriodCode, RecentDays } from '../lib/dates';
import {
  RECENT_WINDOW_DAYS,
  SEASON_MONTH_OPTIONS,
  availableYearsList,
  derivePeriodSelection,
  parseRecentOptionValue,
  periodBounds,
  recentOptionValue,
  stepYearPeriod,
} from '../lib/dates';

interface PeriodNavigatorProps {
  filters: Filters;
  onChange: (next: Filters) => void;
  dateRangeFrom?: string | null;
  dateRangeTo?: string | null;
  referenceYear?: number;
  /** Explicit active rolling window (CPD only), owned by the app; null/undefined when none. */
  recentDays?: RecentDays | null;
  /** Select a rolling window; the app also keeps the heatmap-style map mode. */
  onRecentWindow?: (days: RecentDays) => void;
  /** Chicago "today", used only by the fallback when no `onRecentWindow` handler is given. */
  today?: Date | string;
}

export const PeriodNavigator: FC<PeriodNavigatorProps> = ({
  filters,
  onChange,
  dateRangeFrom,
  dateRangeTo,
  referenceYear = 2026,
  recentDays = null,
  onRecentWindow,
  today,
}) => {
  const derived = useMemo(
    () => derivePeriodSelection(filters.from, filters.to, filters.dated),
    [filters.from, filters.to, filters.dated],
  );

  const activeYear = derived.year;
  const activePeriod = derived.period;
  const canStep = derived.canStepYear;
  const canStepPrev = canStep && stepYearPeriod(activeYear, activePeriod, -1) !== null;
  const canStepNext = canStep && stepYearPeriod(activeYear, activePeriod, 1) !== null;

  const availableYears = useMemo(
    () => availableYearsList(dateRangeFrom, dateRangeTo, referenceYear, activeYear),
    [dateRangeFrom, dateRangeTo, referenceYear, activeYear],
  );

  const handleYearChange = (nextYearValue: string) => {
    if (nextYearValue === 'all') {
      onChange(applyDateBounds(filters, { from: null, to: null }, true));
      return;
    }
    if (nextYearValue === 'custom') {
      return;
    }
    const targetYear = Number(nextYearValue);
    if (!Number.isInteger(targetYear)) return;

    const subPeriod: PeriodCode =
      activePeriod !== 'all' && activePeriod !== 'custom' ? activePeriod : 'year';
    const bounds = periodBounds(targetYear, subPeriod);
    if (bounds) {
      onChange(applyDateBounds(filters, bounds));
    }
  };

  const handlePeriodChange = (nextPeriodValue: string) => {
    const recent = parseRecentOptionValue(nextPeriodValue);
    if (recent !== null) {
      if (onRecentWindow) onRecentWindow(recent);
      else onChange(applyRecentWindow(filters, recent, today ?? new Date()));
      return;
    }
    if (nextPeriodValue === 'all') {
      onChange(applyDateBounds(filters, { from: null, to: null }, true));
      return;
    }
    if (nextPeriodValue === 'custom') {
      return;
    }

    const periodCode = nextPeriodValue as PeriodCode;
    const targetYear =
      activeYear !== 'all' && activeYear !== 'custom' && Number.isInteger(Number(activeYear))
        ? Number(activeYear)
        : Number(availableYears[0] ?? referenceYear);

    const bounds = periodBounds(targetYear, periodCode);
    if (bounds) {
      onChange(applyDateBounds(filters, bounds));
    }
  };

  const handleStepYear = (delta: number) => {
    if (!canStep) return;
    const stepped = stepYearPeriod(activeYear, activePeriod, delta);
    if (stepped) {
      onChange(applyDateBounds(filters, stepped));
    }
  };

  return (
    <div
      className="period-nav"
      role="region"
      aria-label="Period navigator: filter by year and season or month"
    >
      <div className="period-nav__track">
        <div className="period-nav__lead">
          <Calendar size={14} aria-hidden="true" className="period-nav__icon" />
          <span className="period-nav__title">Period:</span>
        </div>

        <div className="period-nav__controls">
          <label className="field field--inline period-nav__field">
            <span className="field__label visually-hidden">Year</span>
            <select
              aria-label="Year"
              value={recentDays ? 'recent' : activeYear}
              onChange={(e) => handleYearChange(e.target.value)}
            >
              <option value="all">All years</option>
              {availableYears.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
              {recentDays ? <option value="recent">Rolling window</option> : null}
              {!recentDays && activeYear === 'custom' ? <option value="custom">Custom year</option> : null}
            </select>
          </label>

          <label className="field field--inline period-nav__field">
            <span className="field__label visually-hidden">Season or month</span>
            <select
              aria-label="Season or month"
              value={recentDays ? recentOptionValue(recentDays) : activePeriod}
              onChange={(e) => handlePeriodChange(e.target.value)}
            >
              {SEASON_MONTH_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
              <optgroup label="Recent police search (rolling)">
                {RECENT_WINDOW_DAYS.map((days) => (
                  <option key={days} value={recentOptionValue(days)}>
                    Last {days} days (Find My Car)
                  </option>
                ))}
              </optgroup>
            </select>
          </label>

          <div
            className="period-nav__steppers"
            role="group"
            aria-label="Year stepping controls"
          >
            <button
              type="button"
              className="button button--quiet button--icon period-nav__step"
              disabled={!canStepPrev}
              onClick={() => handleStepYear(-1)}
              title={
                canStepPrev
                  ? `Previous year (${Number(activeYear) - 1})`
                  : 'Previous year (disabled for custom range or all dates)'
              }
              aria-label="Previous year"
            >
              <ChevronLeft size={14} aria-hidden="true" />
            </button>
            <button
              type="button"
              className="button button--quiet button--icon period-nav__step"
              disabled={!canStepNext}
              onClick={() => handleStepYear(1)}
              title={
                canStepNext
                  ? `Next year (${Number(activeYear) + 1})`
                  : 'Next year (disabled for custom range or all dates)'
              }
              aria-label="Next year"
            >
              <ChevronRight size={14} aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="period-nav__badge-slot">
          <span
            className={`period-nav__badge ${
              recentDays
                ? 'period-nav__badge--active period-nav__badge--recent'
                : activePeriod !== 'all' && activePeriod !== 'custom'
                  ? 'period-nav__badge--active'
                  : ''
            }`}
            title={
              recentDays
                ? `Rolling ${recentDays}-day window including today (Chicago time), Find My Car records only.`
                : undefined
            }
          >
            {recentDays ? `Last ${recentDays} days · Find My Car only` : derived.label}
          </span>
        </div>
      </div>
    </div>
  );
};

export default PeriodNavigator;
