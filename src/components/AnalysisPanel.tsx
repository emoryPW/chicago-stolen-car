import type {
  KeyboardEvent as ReactKeyboardEvent,
  MouseEvent as ReactMouseEvent,
} from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BarChart3, Grid3X3, Table2 } from 'lucide-react';
import type { AnalysisResponse, AnalysisTab, MetaSource } from '../types/api';
import type { ResolvedTheme } from '../hooks/useTheme';
import { useElementWidth } from '../hooks/useElementWidth';
import {
  ANALYSIS_TABS,
  CALENDAR_MONTH_SHORTS,
  analysisSourceIds,
  buildCompositionView,
  buildMappingView,
  buildMonthlyView,
  buildWeekdayView,
  formatShare,
} from '../lib/analysis';
import {
  clampMonthIndex,
  columnLayout,
  frontierLabelSide,
  monthTickPlan,
  niceTicks,
  roundedTopBarPath,
  stepMonthIndex,
} from '../lib/chart';
import type { Filters } from '../lib/filters';
import { describeEmptySelection } from '../lib/filters';
import { formatCompact, formatCount, formatMonthLabel } from '../lib/format';
import { heatBucketIndex, heatBuckets, heatRamp, typeStyle } from '../lib/palette';
import type { TypeCatalogEntry } from '../lib/typeCatalog';
import { UNDATED_TAIL_MARKER } from '../lib/undated';
import CountLegend from './CountLegend';
import { UncollectedNote, describeMonthBucket, pendingCount } from './MonthlyTrend';
import StateBlock from './StateBlock';

interface AnalysisPanelProps {
  data: AnalysisResponse | null;
  loading: boolean;
  stale: boolean;
  error: string | null;
  responseUrl?: string | null;
  onRetry: () => void;
  sources: MetaSource[];
  sourceNames: Record<string, string>;
  catalog: TypeCatalogEntry[];
  filters: Filters;
  theme?: ResolvedTheme;
}

const FACET_HEADER_HEIGHT = 28;
const FACET_PLOT_HEIGHT = 150;
const FACET_GAP = 24;
const MARGIN = { top: 14, right: 12, bottom: 32, left: 54 };
const NARROW = 360;
const NARROW_LEFT = 42;
const HATCH_PREFIX = 'cva-analysis-uncollected';

/**
 * True when a hover event is the browser re-dispatching mouseenter for a pointer that has not
 * moved since the keyboard took over (within one device pixel on both axes).
 */
export function isStationaryReentry(
  modality: 'keyboard' | 'pointer' | null,
  anchor: { x: number; y: number } | null,
  point: { x: number; y: number },
): boolean {
  return (
    modality === 'keyboard' &&
    anchor !== null &&
    Math.abs(point.x - anchor.x) <= 1 &&
    Math.abs(point.y - anchor.y) <= 1
  );
}

export default function AnalysisPanel({
  data,
  loading,
  stale,
  error,
  responseUrl,
  onRetry,
  sources,
  sourceNames,
  catalog,
  filters,
  theme = 'light',
}: AnalysisPanelProps) {
  const [tab, setTab] = useState<AnalysisTab>('monthly');
  const [asTable, setAsTable] = useState(false);
  const [monthlyPresentationChoice, setMonthlyPresentationChoice] = useState<
    'columns' | 'matrix' | null
  >(null);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [inputMode, setInputModeState] = useState<'keyboard' | 'pointer' | null>(null);
  const [plotFocused, setPlotFocused] = useState(false);
  const { ref: wrapRef, width, measured } = useElementWidth(640);

  // Input modality is mirrored in a ref so same-frame callbacks never read a stale closure.
  const modalityRef = useRef<'keyboard' | 'pointer' | null>(null);
  const lastPointerRef = useRef<{ x: number; y: number } | null>(null);
  // Where the pointer sat when the keyboard took over; null when it was never seen moving.
  const keyboardAnchorRef = useRef<{ x: number; y: number } | null>(null);

  const changeInputMode = useCallback((mode: 'keyboard' | 'pointer' | null) => {
    modalityRef.current = mode;
    if (mode !== 'keyboard') keyboardAnchorRef.current = null;
    setInputModeState(mode);
  }, []);

  const takeKeyboard = useCallback(() => {
    const last = lastPointerRef.current;
    keyboardAnchorRef.current = last ? { x: last.x, y: last.y } : null;
    modalityRef.current = 'keyboard';
    setInputModeState('keyboard');
  }, []);

  useEffect(() => {
    const track = (event: MouseEvent) => {
      lastPointerRef.current = { x: event.clientX, y: event.clientY };
    };
    window.addEventListener('mousemove', track, { passive: true });
    return () => window.removeEventListener('mousemove', track);
  }, []);

  // A pointer entering a mark moves the selection, except a stationary re-entry (the browser
  // re-dispatching mouseenter after layout or scroll at the same client position) while the
  // keyboard owns the selection. Any real movement to another position hands control back.
  const handleHoverIndex = (idx: number, event: ReactMouseEvent<Element>) => {
    if (stale) return;
    const point = { x: event.clientX, y: event.clientY };
    lastPointerRef.current = point;
    if (isStationaryReentry(modalityRef.current, keyboardAnchorRef.current, point)) return;
    changeInputMode('pointer');
    setActiveIndex(idx);
  };

  const tabMeta = ANALYSIS_TABS.find((entry) => entry.id === tab) ?? ANALYSIS_TABS[0];

  const sourceIds = useMemo(
    () => analysisSourceIds(data, sources, filters),
    [data, sources, filters],
  );

  const monthlyView = useMemo(
    () => (data ? buildMonthlyView(data, sourceIds, sourceNames, sources, filters) : null),
    [data, sourceIds, sourceNames, sources, filters],
  );

  const monthlyPresentation: 'columns' | 'matrix' =
    monthlyPresentationChoice ?? ((monthlyView?.months.length ?? 0) > 24 ? 'matrix' : 'columns');

  const compositionView = useMemo(
    () =>
      data
        ? buildCompositionView(data, sourceIds, catalog, sourceNames, sources, filters)
        : null,
    [data, sourceIds, catalog, sourceNames, sources, filters],
  );

  const weekdayView = useMemo(
    () => (data ? buildWeekdayView(data, sourceIds, sourceNames) : null),
    [data, sourceIds, sourceNames],
  );

  const mappingView = useMemo(
    () => (data ? buildMappingView(data, sourceIds, sourceNames) : null),
    [data, sourceIds, sourceNames],
  );

  const itemCount = useMemo(() => {
    if (!data) return 0;
    if (tab === 'monthly') return monthlyView?.months.length ?? 0;
    if (tab === 'weekday') return weekdayView?.weekdays.length ?? 0;
    if (tab === 'composition') {
      return (compositionView?.facets ?? []).reduce((sum, facet) => sum + facet.rows.length, 0);
    }
    return (mappingView?.facets ?? []).reduce((sum, facet) => sum + facet.rows.length, 0);
  }, [data, tab, monthlyView, weekdayView, compositionView, mappingView]);

  // Clear or clamp active index when tab, data, or stale status changes.
  useEffect(() => {
    if (stale) {
      setActiveIndex(null);
      changeInputMode(null);
      return;
    }
    setActiveIndex((current) => clampMonthIndex(current, itemCount));
    if (itemCount === 0) changeInputMode(null);
  }, [tab, itemCount, stale, responseUrl]);

  const clampedIndex = stale ? null : clampMonthIndex(activeIndex, itemCount);
  const emptyReason = describeEmptySelection(filters);

  const handlePlotFocus = () => {
    if (stale || itemCount <= 0) return;
    setPlotFocused(true);
    takeKeyboard();
    setActiveIndex((current) => {
      const clamped = clampMonthIndex(current, itemCount);
      if (clamped !== null) return clamped;
      return tab === 'monthly' ? Math.max(0, itemCount - 1) : 0;
    });
  };

  const handlePlotBlur = () => {
    setPlotFocused(false);
    if (inputMode === 'keyboard') {
      setActiveIndex(null);
      changeInputMode(null);
    }
  };

  const handlePlotKeyDown = (event: ReactKeyboardEvent<HTMLElement | SVGSVGElement>) => {
    if (stale || itemCount <= 0) return;
    if (tab === 'monthly' && !asTable && monthlyPresentation === 'matrix') {
      if (event.key === 'ArrowUp') {
        event.preventDefault();
        takeKeyboard();
        const base = clampedIndex ?? Math.max(0, itemCount - 1);
        setActiveIndex(Math.min(itemCount - 1, base + 12));
        return;
      }
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        takeKeyboard();
        const base = clampedIndex ?? Math.max(0, itemCount - 1);
        setActiveIndex(Math.max(0, base - 12));
        return;
      }
    }
    const normalizedKey =
      event.key === 'ArrowUp'
        ? 'ArrowLeft'
        : event.key === 'ArrowDown'
          ? 'ArrowRight'
          : event.key;
    const next = stepMonthIndex(clampedIndex, normalizedKey, itemCount);
    if (next === null) return;
    event.preventDefault();
    takeKeyboard();
    setActiveIndex(next);
  };

  const denominatorLine = useMemo(() => {
    if (!data) return null;
    if (tab === 'monthly' && monthlyView) return monthlyView.denominatorSummary;
    if (tab === 'weekday' && weekdayView) return weekdayView.denominatorSummary;
    if (tab === 'mapping' && mappingView) return mappingView.denominatorSummary;
    if (tab === 'composition') {
      return `${formatCount(data.total)} selected source records (${formatCount(
        data.dated,
      )} dated, ${formatCount(data.undated)} without an event date).`;
    }
    return null;
  }, [data, tab, monthlyView, weekdayView, mappingView]);

  return (
    <section
      className={`panel chart-panel analysis-panel${stale ? ' is-stale' : ''}`}
      aria-labelledby="analysis-title"
      aria-busy={loading || stale}
      data-response-key={responseUrl ?? ''}
    >
      <div className="panel__head analysis-panel__head">
        <div>
          <div className="analysis-panel__title-row">
            <h2 className="panel__title" id="analysis-title">
              {tabMeta.title}
            </h2>
            {stale ? (
              <span className="updating-pill" role="status">
                Updating for current filters…
              </span>
            ) : null}
          </div>
          <p className="panel__sub">{tabMeta.subtitle}</p>
        </div>

        <div className="analysis-panel__controls">
          <div className="segmented" role="group" aria-label="Analysis view">
            {ANALYSIS_TABS.map((item) => (
              <button
                key={item.id}
                type="button"
                className="segmented__option"
                aria-pressed={tab === item.id}
                onClick={() => {
                  setTab(item.id);
                  setActiveIndex(null);
                  changeInputMode(null);
                }}
              >
                {item.label}
              </button>
            ))}
          </div>

          {tab === 'monthly' && !asTable ? (
            <div className="segmented" role="group" aria-label="Monthly presentation">
              <button
                type="button"
                className="segmented__option"
                aria-pressed={monthlyPresentation === 'columns'}
                onClick={() => {
                  setMonthlyPresentationChoice('columns');
                  changeInputMode(null);
                }}
              >
                <BarChart3 size={14} aria-hidden="true" /> Columns
              </button>
              <button
                type="button"
                className="segmented__option"
                aria-pressed={monthlyPresentation === 'matrix'}
                onClick={() => {
                  setMonthlyPresentationChoice('matrix');
                  changeInputMode(null);
                }}
              >
                <Grid3X3 size={14} aria-hidden="true" /> Calendar matrix
              </button>
            </div>
          ) : null}

          <div className="segmented" role="group" aria-label="Trend display">
            <button
              type="button"
              className="segmented__option"
              aria-pressed={!asTable}
              onClick={() => setAsTable(false)}
            >
              <BarChart3 size={15} aria-hidden="true" /> Chart
            </button>
            <button
              type="button"
              className="segmented__option"
              aria-pressed={asTable}
              onClick={() => setAsTable(true)}
            >
              <Table2 size={15} aria-hidden="true" /> Table
            </button>
          </div>
        </div>
      </div>

      {denominatorLine ? (
        <p className="analysis-panel__denominators">{denominatorLine}</p>
      ) : null}

      {error ? (
        <StateBlock
          kind="error"
          title="Analysis could not be loaded"
          detail={error}
          action={
            <button type="button" className="button" onClick={onRetry}>
              Try again
            </button>
          }
        />
      ) : loading && !data ? (
        <StateBlock kind="loading" title="Loading selected-record analysis…" />
      ) : !data ? (
        <StateBlock kind="empty" title="No analysis available" />
      ) : data.total === 0 || sourceIds.length === 0 ? (
        <>
          <StateBlock
            kind="empty"
            title="No matching records for this selection"
            detail={
              emptyReason
                ? `${emptyReason} Choose at least one option in each filter dimension to compare selected records.`
                : 'No retained source records match these filters. Zeros mean no matching records are held in this database copy, not that no events occurred.'
            }
          />
          {asTable && tab === 'composition' && compositionView && compositionView.facets.length > 0 ? (
            <CompositionTable view={compositionView} />
          ) : null}
          {asTable && tab === 'weekday' && weekdayView && weekdayView.facets.length > 0 ? (
            <WeekdayTable view={weekdayView} />
          ) : null}
          {asTable && tab === 'mapping' && mappingView && mappingView.facets.length > 0 ? (
            <MappingTable view={mappingView} />
          ) : null}
        </>
      ) : tab === 'monthly' && monthlyView ? (
        monthlyView.months.length === 0 ? (
          <StateBlock
            kind="empty"
            title="No monthly buckets for this selection"
            detail={
              data.undated > 0
                ? `All ${formatCount(data.undated)} matching ${
                    data.undated === 1 ? 'record has' : 'records have'
                  } no event date and appear in no month. Switch to Composition or Mapping quality to inspect them.`
                : 'Monthly buckets require records with a known event date.'
            }
          />
        ) : asTable ? (
          <MonthlyTable view={monthlyView} />
        ) : monthlyPresentation === 'matrix' ? (
          <div className={`chart-wrap${stale ? ' is-stale' : ''}`} ref={wrapRef}>
            <MonthlyMatrixView
              view={monthlyView}
              clampedIndex={clampedIndex}
              stale={stale}
              theme={theme}
              onHoverIndex={handleHoverIndex}
              onFocusIndex={(idx) => {
                if (stale) return;
                setPlotFocused(true);
                takeKeyboard();
                setActiveIndex(idx);
              }}
              onKeyStep={(idx) => {
                if (stale) return;
                takeKeyboard();
                setActiveIndex(idx);
              }}
              onBlur={() => {
                setPlotFocused(false);
                if (inputMode === 'keyboard') {
                  setActiveIndex(null);
                  changeInputMode(null);
                }
              }}
            />

            <MonthlyReadout
              view={monthlyView}
              clampedIndex={clampedIndex}
              inputMode={inputMode}
              stale={stale}
            />

            {monthlyView.facets.map((facet) =>
              facet.uncollected ? (
                <UncollectedNote key={facet.sourceId} uncollected={facet.uncollected} />
              ) : null,
            )}
          </div>
        ) : (
          <div className={`chart-wrap${stale ? ' is-stale' : ''}`} ref={wrapRef}>
            {!measured ? (
              <div
                className="chart-placeholder"
                style={{
                  height:
                    monthlyView.facets.length * (FACET_HEADER_HEIGHT + FACET_PLOT_HEIGHT) +
                    Math.max(0, monthlyView.facets.length - 1) * FACET_GAP +
                    MARGIN.top +
                    MARGIN.bottom,
                }}
                aria-hidden="true"
              />
            ) : (
              <MonthlyFacetedSvg
                view={monthlyView}
                width={width}
                clampedIndex={clampedIndex}
                stale={stale}
                plotFocused={plotFocused}
                onFocus={handlePlotFocus}
                onBlur={handlePlotBlur}
                onKeyDown={handlePlotKeyDown}
                onHoverIndex={handleHoverIndex}
                onMouseLeave={() => {
                  if (!plotFocused) {
                    setActiveIndex(null);
                    changeInputMode(null);
                  }
                }}
              />
            )}

            <MonthlyReadout
              view={monthlyView}
              clampedIndex={clampedIndex}
              inputMode={inputMode}
              stale={stale}
            />

            {monthlyView.facets.map((facet) =>
              facet.uncollected ? (
                <UncollectedNote key={facet.sourceId} uncollected={facet.uncollected} />
              ) : null,
            )}
          </div>
        )
      ) : tab === 'composition' && compositionView ? (
        asTable ? (
          <CompositionTable view={compositionView} />
        ) : (
          <CompositionChart
            view={compositionView}
            clampedIndex={clampedIndex}
            inputMode={inputMode}
            stale={stale}
            plotFocused={plotFocused}
            onFocus={handlePlotFocus}
            onBlur={handlePlotBlur}
            onKeyDown={handlePlotKeyDown}
            onHoverIndex={handleHoverIndex}
            onMouseLeave={() => {
              if (!plotFocused) {
                setActiveIndex(null);
                changeInputMode(null);
              }
            }}
          />
        )
      ) : tab === 'weekday' && weekdayView ? (
        weekdayView.included === 0 ? (
          <StateBlock
            kind="empty"
            title="No dated records for weekday breakdown"
            detail={`All ${formatCount(data.undated)} matching ${
              data.undated === 1 ? 'record has' : 'records have'
            } no event date, so no calendar weekday can be derived.`}
          />
        ) : asTable ? (
          <WeekdayTable view={weekdayView} />
        ) : (
          <div className={`chart-wrap${stale ? ' is-stale' : ''}`} ref={wrapRef}>
            {!measured ? (
              <div
                className="chart-placeholder"
                style={{
                  height:
                    weekdayView.facets.length * (FACET_HEADER_HEIGHT + FACET_PLOT_HEIGHT) +
                    Math.max(0, weekdayView.facets.length - 1) * FACET_GAP +
                    MARGIN.top +
                    MARGIN.bottom,
                }}
                aria-hidden="true"
              />
            ) : (
              <WeekdayFacetedSvg
                view={weekdayView}
                width={width}
                clampedIndex={clampedIndex}
                stale={stale}
                plotFocused={plotFocused}
                onFocus={handlePlotFocus}
                onBlur={handlePlotBlur}
                onKeyDown={handlePlotKeyDown}
                onHoverIndex={handleHoverIndex}
                onMouseLeave={() => {
                  if (!plotFocused) {
                    setActiveIndex(null);
                    changeInputMode(null);
                  }
                }}
              />
            )}

            <WeekdayReadout
              view={weekdayView}
              clampedIndex={clampedIndex}
              inputMode={inputMode}
              stale={stale}
            />
          </div>
        )
      ) : tab === 'mapping' && mappingView ? (
        asTable ? (
          <MappingTable view={mappingView} />
        ) : (
          <MappingChart
            view={mappingView}
            clampedIndex={clampedIndex}
            inputMode={inputMode}
            stale={stale}
            plotFocused={plotFocused}
            onFocus={handlePlotFocus}
            onBlur={handlePlotBlur}
            onKeyDown={handlePlotKeyDown}
            onHoverIndex={handleHoverIndex}
            onMouseLeave={() => {
              if (!plotFocused) {
                setActiveIndex(null);
                changeInputMode(null);
              }
            }}
          />
        )
      ) : null}

      <p className="footnote analysis-panel__caveat">
        Sources describe different populations and collection histories; zeros mean no matching
        source records are retained in this database copy, not that no incidents occurred. Counts
        are never population-adjusted rates or risk scores.
      </p>
    </section>
  );
}

/* ============================================================================
   Monthly small multiples (shared time & zero-based count axes)
   ========================================================================== */

interface MonthlySvgProps {
  view: NonNullable<ReturnType<typeof buildMonthlyView>>;
  width: number;
  clampedIndex: number | null;
  stale: boolean;
  plotFocused: boolean;
  onFocus: () => void;
  onBlur: () => void;
  onKeyDown: (event: ReactKeyboardEvent<SVGSVGElement>) => void;
  onHoverIndex: (index: number, event: ReactMouseEvent<Element>) => void;
  onMouseLeave: () => void;
}

function MonthlyFacetedSvg({
  view,
  width,
  clampedIndex,
  stale,
  onFocus,
  onBlur,
  onKeyDown,
  onHoverIndex,
  onMouseLeave,
}: MonthlySvgProps) {
  const narrow = width < NARROW;
  const left = narrow ? NARROW_LEFT : MARGIN.left;
  const innerWidth = Math.max(80, width - left - MARGIN.right);
  const ticks = niceTicks(view.maxCount, 3);
  const scaleMax = Math.max(ticks[ticks.length - 1], 1);
  const monthTicks = monthTickPlan(view.months, innerWidth);
  const facetCount = Math.max(1, view.facets.length);
  const facetBlockHeight = FACET_HEADER_HEIGHT + FACET_PLOT_HEIGHT;
  const totalHeight =
    MARGIN.top +
    facetCount * facetBlockHeight +
    Math.max(0, facetCount - 1) * FACET_GAP +
    MARGIN.bottom;

  const activeMonth = clampedIndex !== null ? view.months[clampedIndex] : null;
  const activeSummary =
    clampedIndex !== null && activeMonth
      ? view.facets
          .map((facet) => {
            const pt = facet.points[clampedIndex];
            const isPending =
              facet.uncollected !== null && clampedIndex >= facet.uncollected.fromIndex;
            return `${facet.sourceName} ${ describeMonthBucket(pt, isPending, facet.uncollected)}`;
          })
          .join('; ')
      : null;

  return (
    <svg
      className="chart-svg"
      width={width}
      height={totalHeight}
      viewBox={`0 0 ${width} ${totalHeight}`}
      preserveAspectRatio="xMidYMid meet"
      tabIndex={stale ? -1 : 0}
      role="group"
      aria-label={`Monthly records chart faceted by source, ${formatMonthLabel(
        view.months[0],
      )} to ${formatMonthLabel(view.months[view.months.length - 1])}, shared peak ${formatCount(
        view.maxCount,
      )} records.${
        activeSummary ? ` Active month: ${activeSummary}.` : ''
      } Use Left and Right arrow keys to inspect months, Home and End for first and last month, or switch to the table view.`}
      onFocus={onFocus}
      onBlur={onBlur}
      onKeyDown={onKeyDown}
      onMouseLeave={onMouseLeave}
    >
      <defs>
        {view.facets.map((facet) =>
          facet.uncollected ? (
            <pattern
              key={facet.sourceId}
              id={`${HATCH_PREFIX}-${facet.sourceId}`}
              width={8}
              height={8}
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <rect className="chart-uncollected__wash" width={8} height={8} />
              <line className="chart-uncollected__line" x1={0} y1={0} x2={0} y2={8} />
            </pattern>
          ) : null,
        )}
      </defs>

      {view.facets.map((facet, facetIndex) => {
        const offsetY = MARGIN.top + facetIndex * (facetBlockHeight + FACET_GAP);
        const plotTop = offsetY + FACET_HEADER_HEIGHT;
        const uncollected = facet.uncollected;
        const bandX = uncollected
          ? columnLayout(uncollected.fromIndex, view.months.length, innerWidth).bandX
          : 0;
        const labelSide = uncollected ? frontierLabelSide(bandX, innerWidth) : null;
        const frontierLabel = uncollected
          ? `Collected to ${formatMonthLabel(uncollected.frontierMonth)}`
          : '';
        const isLastFacet = facetIndex === view.facets.length - 1;

        return (
          <g
            key={facet.sourceId}
            className="chart-facet"
            data-source={facet.sourceId}
          >
            <text
              className="chart-facet__title"
              x={0}
              y={offsetY + 14}
            >
              {narrow
                ? `${facet.sourceName} (${formatCount(facet.sourceTotal)})`
                : `${facet.sourceName} (${formatCount(facet.sourceTotal)} dated in range)`}
            </text>

            <g transform={`translate(${left},${plotTop})`}>
              {ticks.map((tick) => {
                const y = FACET_PLOT_HEIGHT - (tick / scaleMax) * FACET_PLOT_HEIGHT;
                return (
                  <g key={tick}>
                    <line
                      className="chart-grid"
                      x1={0}
                      x2={innerWidth}
                      y1={y}
                      y2={y}
                    />
                    <text
                      className="chart-tick"
                      x={-8}
                      y={y}
                      textAnchor="end"
                      dominantBaseline="middle"
                    >
                      {narrow ? formatCompact(tick) : formatCount(tick)}
                    </text>
                  </g>
                );
              })}

              {uncollected ? (
                <g aria-hidden="true">
                  <rect
                    x={bandX}
                    y={0}
                    width={Math.max(0, innerWidth - bandX)}
                    height={FACET_PLOT_HEIGHT}
                    fill={`url(#${HATCH_PREFIX}-${facet.sourceId})`}
                  />
                  <line
                    className="chart-uncollected__edge"
                    x1={bandX}
                    x2={bandX}
                    y1={0}
                    y2={FACET_PLOT_HEIGHT}
                  />
                  {labelSide ? (
                    <text
                      className="chart-frontier-label"
                      x={labelSide === 'left' ? bandX - 6 : bandX + 6}
                      y={12}
                      textAnchor={labelSide === 'left' ? 'end' : 'start'}
                    >
                      {frontierLabel}
                    </text>
                  ) : null}
                </g>
              ) : null}

              <line
                className="chart-axis"
                x1={0}
                x2={innerWidth}
                y1={FACET_PLOT_HEIGHT}
                y2={FACET_PLOT_HEIGHT}
              />

              {facet.points.map((point, index) => {
                const layout = columnLayout(index, view.months.length, innerWidth);
                const rawHeight =
                  scaleMax === 0 ? 0 : (point.count / scaleMax) * FACET_PLOT_HEIGHT;
                const height = point.count > 0 ? rawHeight : 0;
                const y = FACET_PLOT_HEIGHT - height;
                const isActive = clampedIndex === index;
                return (
                  <g
                    key={point.month}
                    data-month={point.month}
                    className={`chart-column${isActive ? ' is-active' : ''}`}
                    onMouseEnter={(event) => onHoverIndex(index, event)}
                  >
                    <rect
                      className="chart-hit"
                      x={layout.bandX}
                      y={0}
                      width={Math.max(1, layout.bandWidth)}
                      height={FACET_PLOT_HEIGHT}
                    />
                    {isActive ? (
                      <line
                        className="chart-cursor"
                        x1={layout.bandX + layout.bandWidth / 2}
                        x2={layout.bandX + layout.bandWidth / 2}
                        y1={0}
                        y2={FACET_PLOT_HEIGHT}
                        aria-hidden="true"
                      />
                    ) : null}
                    {point.count > 0 ? (
                      <path
                        className="chart-bar"
                        d={roundedTopBarPath(layout.x, y, layout.width, height)}
                      />
                    ) : null}
                  </g>
                );
              })}

              {isLastFacet
                ? monthTicks.map(({ index, label, anchor }) => {
                    const layout = columnLayout(index, view.months.length, innerWidth);
                    const center = layout.bandX + layout.bandWidth / 2;
                    const x = anchor === 'start' ? 0 : anchor === 'end' ? innerWidth : center;
                    return (
                      <text
                        key={`tick-${view.months[index]}`}
                        className="chart-tick"
                        x={x}
                        y={FACET_PLOT_HEIGHT + 19}
                        textAnchor={anchor}
                      >
                        {label}
                      </text>
                    );
                  })
                : null}
            </g>
          </g>
        );
      })}
    </svg>
  );
}

function MonthlyMatrixView({
  view,
  clampedIndex,
  stale,
  theme,
  onHoverIndex,
  onFocusIndex,
  onKeyStep,
  onBlur,
}: {
  view: NonNullable<ReturnType<typeof buildMonthlyView>>;
  clampedIndex: number | null;
  stale: boolean;
  theme: ResolvedTheme;
  onHoverIndex: (index: number, event: ReactMouseEvent<Element>) => void;
  onFocusIndex: (index: number) => void;
  onKeyStep: (index: number) => void;
  onBlur: () => void;
}) {
  const buckets = heatBuckets(view.maxCount, 6);
  const colors = heatRamp(buckets.length, theme);
  const rovingIndex = clampedIndex ?? Math.max(0, view.months.length - 1);

  const handleCellKeyDown = (
    event: ReactKeyboardEvent<HTMLTableCellElement>,
    currentMonthIndex: number,
  ) => {
    if (stale || view.months.length === 0) return;
    let nextIndex: number | null = null;
    if (event.key === 'ArrowLeft') {
      nextIndex = Math.max(0, currentMonthIndex - 1);
    } else if (event.key === 'ArrowRight') {
      nextIndex = Math.min(view.months.length - 1, currentMonthIndex + 1);
    } else if (event.key === 'ArrowUp') {
      // Rendered rows are newest-year first, so visual Up moves to a newer year (+12 months)
      nextIndex = Math.min(view.months.length - 1, currentMonthIndex + 12);
    } else if (event.key === 'ArrowDown') {
      // Visual Down moves to an older year (-12 months)
      nextIndex = Math.max(0, currentMonthIndex - 12);
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = view.months.length - 1;
    }
    if (nextIndex === null) return;
    event.preventDefault();
    onKeyStep(nextIndex);
    const table = event.currentTarget.closest('table');
    const targetCell = table?.querySelector<HTMLElement>(
      `[data-month-index="${nextIndex}"]`,
    );
    targetCell?.focus();
  };

  return (
    <div className="matrix-workspace">
      <CountLegend
        maxCount={view.maxCount}
        theme={theme}
        steps={6}
        caption="Records per month"
        ariaLabel="Monthly matrix magnitude scale"
        showZero
        showUncollected
        className="legend--matrix"
      />

      <div className="matrix-facets-list">
        {view.facets.map((facet) => (
          <div key={facet.sourceId} className="matrix-facet-card" data-source={facet.sourceId}>
            <div className="facet-card__head">
              <h3 className="facet-card__title">{facet.sourceName}</h3>
              <span className="facet-card__meta">
                {formatCount(facet.sourceTotal)} dated in range
              </span>
            </div>

            <div
              className="table-scroll matrix-scroll"
              role="region"
              aria-label={`${facet.sourceName} calendar matrix, years by month`}
            >
              <table className="matrix-grid-table">
                <caption className="visually-hidden">
                  {facet.sourceName} monthly records calendar matrix, {facet.matrixRows.length} years by 12 months.
                </caption>
                <thead>
                  <tr>
                    <th scope="col" className="matrix-th-year">
                      Year
                    </th>
                    {CALENDAR_MONTH_SHORTS.map((short) => (
                      <th scope="col" key={short} className="matrix-th-month">
                        {short}
                      </th>
                    ))}
                    <th scope="col" className="matrix-th-total">
                      Total
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {facet.matrixRows.map((row) => (
                    <tr key={row.year}>
                      <th scope="row" className="matrix-td-year">
                        {row.year}
                      </th>
                      {row.cells.map((cell) => {
                        const isInteractive = cell.monthIndex !== null && !stale;
                        const isActive = cell.monthIndex !== null && clampedIndex === cell.monthIndex;
                        const isRoving = isInteractive && cell.monthIndex === rovingIndex;
                        let cellStyle: Record<string, string> = {};
                        const mShort = CALENDAR_MONTH_SHORTS[cell.monthNumber - 1];
                        let cellTitle = `${mShort} ${cell.year}: outside range`;

                        if (cell.count !== null && cell.count > 0) {
                          const bucketIdx = heatBucketIndex(cell.count, buckets);
                          const bg = colors[bucketIdx] ?? colors[colors.length - 1];
                          cellStyle = { backgroundColor: bg };
                        } else if (cell.status === 'partial' && cell.count === 0) {
                          cellStyle = { backgroundColor: 'var(--surface-sunken)' };
                        }

                        if (cell.status === 'collected' && cell.count !== null) {
                          cellTitle = `${mShort} ${cell.year}: ${formatCount(cell.count)} records`;
                        } else if (cell.status === 'zero') {
                          cellTitle = `${mShort} ${cell.year}: 0 records`;
                        } else if (cell.status === 'uncollected') {
                          cellTitle = `${mShort} ${cell.year}: Not collected by backfill`;
                        } else if (cell.status === 'pending') {
                          cellTitle = `${mShort} ${cell.year}: ${formatCount(cell.count ?? 0)} records (not yet fully collected)`;
                        } else if (cell.status === 'partial') {
                          cellTitle = `${mShort} ${cell.year}: ${formatCount(cell.count ?? 0)} records (frontier month, partly collected)`;
                        }

                        return (
                          <td
                            key={cell.month}
                            data-month={cell.month}
                            data-month-index={cell.monthIndex !== null ? cell.monthIndex : undefined}
                            className={`matrix-cell matrix-cell--${cell.status}${isActive ? ' is-active' : ''}`}
                            style={cellStyle}
                            title={cellTitle}
                            tabIndex={isRoving ? 0 : -1}
                            role="gridcell"
                            aria-label={cellTitle}
                            onMouseEnter={(event) => {
                              if (cell.monthIndex !== null) onHoverIndex(cell.monthIndex, event);
                            }}
                            onFocus={() => {
                              if (cell.monthIndex !== null) onFocusIndex(cell.monthIndex);
                            }}
                            onBlur={(event) => {
                              const nextTarget = event.relatedTarget as Node | null;
                              if (!event.currentTarget.closest('table')?.contains(nextTarget)) {
                                onBlur();
                              }
                            }}
                            onKeyDown={(event) => {
                              if (cell.monthIndex !== null) handleCellKeyDown(event, cell.monthIndex);
                            }}
                          >
                            {cell.status === 'partial' ? (
                              <span className="matrix-cell__partial-dot" aria-hidden="true" />
                            ) : null}
                          </td>
                        );
                      })}
                      <td className="matrix-td-total">
                        {formatCount(row.yearTotal)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function MonthlyReadout({
  view,
  clampedIndex,
  inputMode,
  stale,
}: {
  view: NonNullable<ReturnType<typeof buildMonthlyView>>;
  clampedIndex: number | null;
  inputMode: 'keyboard' | 'pointer' | null;
  stale: boolean;
}) {
  if (stale) {
    return (
      <p className="chart-readout" aria-live="off">
        <span className="chart-readout__idle">
          Updating analysis for the newly selected filters…
        </span>
      </p>
    );
  }

  if (clampedIndex === null || !view.months[clampedIndex]) {
    return (
      <p className="chart-readout" aria-live="off">
        <span className="chart-readout__idle">
          Hover or focus the chart and use Left/Right arrow keys (Home/End for ends) for monthly
          values by source, or switch to the table view.
        </span>
      </p>
    );
  }

  const month = view.months[clampedIndex];
  let monthTotal = 0;
  let anyNotCollected = false;

  const sourceParts = view.facets.map((facet) => {
    const pt = facet.points[clampedIndex];
    monthTotal += pt.count;
    const isPending =
      facet.uncollected !== null && clampedIndex >= facet.uncollected.fromIndex;
    if (isPending && facet.uncollected?.pastDated && pt.count === 0) {
      anyNotCollected = true;
    }
    const countLabel = pendingCount(pt.count, isPending, facet.uncollected);
    return `${facet.sourceName}: ${countLabel}${
      isPending && !facet.uncollected?.pastDated ? ' (not yet fully collected)' : ''
    }`;
  });

  return (
    <p
      className="chart-readout"
      aria-live={inputMode === 'keyboard' ? 'polite' : 'off'}
      aria-atomic="true"
    >
      {anyNotCollected && monthTotal === 0 ? (
        <>
          <strong>Not collected</strong> · {formatMonthLabel(month)} · {sourceParts.join(' · ')}
        </>
      ) : (
        <>
          <strong>{formatCount(monthTotal)}</strong> records · {formatMonthLabel(month)} (
          {sourceParts.join(' · ')})
          {anyNotCollected ? ' · includes Not collected source month' : ''}
        </>
      )}
    </p>
  );
}

function MonthlyTable({ view }: { view: NonNullable<ReturnType<typeof buildMonthlyView>> }) {
  const anyUncollected = view.facets.some((facet) => facet.uncollected !== null);

  return (
    <>
      <div className="table-scroll">
        <table className="data-table">
          <caption className="visually-hidden">
            Selected records per month by source. {view.denominatorSummary}
          </caption>
          <thead>
            <tr>
              <th scope="col">Month</th>
              {view.facets.map((facet) => (
                <th key={facet.sourceId} scope="col" className="num">
                  {facet.sourceName}
                </th>
              ))}
              <th scope="col" className="num">
                Selected total
              </th>
              {anyUncollected ? <th scope="col">Collection</th> : null}
            </tr>
          </thead>
          <tbody>
            {view.months.map((month, index) => {
              let rowTotal = 0;
              const statuses: string[] = [];
              return (
                <tr key={month}>
                  <th scope="row">{formatMonthLabel(month)}</th>
                  {view.facets.map((facet) => {
                    const count = facet.points[index]?.count ?? 0;
                    rowTotal += count;
                    const isPending =
                      facet.uncollected !== null && index >= facet.uncollected.fromIndex;
                    if (isPending && facet.uncollected) {
                      statuses.push(
                        `${facet.sourceName}: ${
                          facet.uncollected.pastDated ? 'Not collected' : 'Not yet collected'
                        }`,
                      );
                    }
                    return (
                      <td key={facet.sourceId} className="num">
                        {pendingCount(count, isPending, facet.uncollected)}
                      </td>
                    );
                  })}
                  <td className="num">{formatCount(rowTotal)}</td>
                  {anyUncollected ? (
                    <td>{statuses.length > 0 ? statuses.join('; ') : 'Collected'}</td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {view.facets.map((facet) =>
        facet.uncollected ? (
          <UncollectedNote key={facet.sourceId} uncollected={facet.uncollected} />
        ) : null,
      )}
    </>
  );
}

/* ============================================================================
   Composition (record types faceted by source)
   ========================================================================== */

interface BarChartInteractionProps {
  clampedIndex: number | null;
  inputMode: 'keyboard' | 'pointer' | null;
  stale: boolean;
  plotFocused: boolean;
  onFocus: () => void;
  onBlur: () => void;
  onKeyDown: (event: ReactKeyboardEvent<HTMLElement>) => void;
  onHoverIndex: (index: number, event: ReactMouseEvent<Element>) => void;
  onMouseLeave: () => void;
}

function CompositionChart({
  view,
  clampedIndex,
  inputMode,
  stale,
  onFocus,
  onBlur,
  onKeyDown,
  onHoverIndex,
  onMouseLeave,
}: {
  view: NonNullable<ReturnType<typeof buildCompositionView>>;
} & BarChartInteractionProps) {
  const flatItems = useMemo(() => {
    const out: {
      facetName: string;
      sourceTotal: number;
      row: (typeof view.facets)[number]['rows'][number];
    }[] = [];
    for (const facet of view.facets) {
      for (const row of facet.rows) {
        out.push({ facetName: facet.sourceName, sourceTotal: facet.sourceTotal, row });
      }
    }
    return out;
  }, [view]);

  const activeItem = clampedIndex !== null ? flatItems[clampedIndex] : null;
  const scaleMax = Math.max(1, view.maxCount);
  let runningIndex = 0;

  return (
    <div className={`chart-wrap${stale ? ' is-stale' : ''}`}>
      <div
        className="facet-bar-grid"
        tabIndex={stale ? -1 : 0}
        role="group"
        aria-label="Selected record-type composition faceted by source. Use Up/Down or Left/Right arrow keys to inspect exact counts and shares."
        onFocus={onFocus}
        onBlur={onBlur}
        onKeyDown={onKeyDown}
        onMouseLeave={onMouseLeave}
      >
        {view.facets.map((facet) => (
          <div key={facet.sourceId} className="facet-card" data-source={facet.sourceId}>
            <div className="facet-card__head">
              <h3 className="facet-card__title">{facet.sourceName}</h3>
              <span className="facet-card__meta">
                {formatCount(facet.sourceTotal)} records ({facet.sourceShareOfTotal} of selected)
              </span>
            </div>
            <ul className="hbar-list">
              {facet.rows.map((row) => {
                const idx = runningIndex;
                runningIndex += 1;
                const isActive = clampedIndex === idx;
                const style = typeStyle(row.code);
                const pctWidth =
                  row.count === 0 ? 0 : (row.count / scaleMax) * 100;
                return (
                  <li
                    key={`${facet.sourceId}-${row.code}`}
                    className={`hbar-row${isActive ? ' is-active' : ''}`}
                    onMouseEnter={(event) => onHoverIndex(idx, event)}
                  >
                    <div className="hbar-row__label">
                      <span
                        className="swatch"
                        style={{
                          background: `var(--series-${
                            style.primary ? row.code.toLowerCase() : 'other'
                          })`,
                        }}
                        aria-hidden="true"
                      />
                      <span className="hbar-row__name">{row.label}</span>
                      <span className="hbar-row__code">
                        {row.code}
                        {row.unknown ? ' · unrecognised code, preserved' : ''}
                        {row.undatedTail ? ` · ${UNDATED_TAIL_MARKER}` : ''}
                      </span>
                    </div>
                    <div className="hbar-row__track" aria-hidden="true">
                      <div
                        className="hbar-row__fill"
                        style={{
                          width: `${pctWidth}%`,
                          background: `var(--series-${
                            style.primary ? row.code.toLowerCase() : 'other'
                          })`,
                        }}
                      />
                    </div>
                    <div className="hbar-row__value">
                      <strong>{formatCount(row.count)}</strong>
                      <span className="hbar-row__share">
                        {row.sourceShare} of source · {row.totalShare} of selected
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>

      <p
        className="chart-readout"
        aria-live={inputMode === 'keyboard' ? 'polite' : 'off'}
        aria-atomic="true"
      >
        {stale ? (
          <span className="chart-readout__idle">
            Updating composition for the newly selected filters…
          </span>
        ) : activeItem ? (
          <>
            <strong>{formatCount(activeItem.row.count)}</strong> records ·{' '}
            {activeItem.facetName} · {activeItem.row.label} ({activeItem.row.code}) ·{' '}
            {activeItem.row.sourceShare} of source · {activeItem.row.totalShare} of selected total
          </>
        ) : (
          <span className="chart-readout__idle">
            Hover or focus the bars and use arrow keys to inspect exact record-type counts and
            shares, or switch to the table view.
          </span>
        )}
      </p>
    </div>
  );
}

function CompositionTable({
  view,
}: {
  view: NonNullable<ReturnType<typeof buildCompositionView>>;
}) {
  return (
    <div className="table-scroll">
      <table className="data-table">
        <caption className="visually-hidden">
          Selected record-type composition by source ({formatCount(view.total)} selected records)
        </caption>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Record type</th>
            <th scope="col">Code</th>
            <th scope="col" className="num">
              Records
            </th>
            <th scope="col" className="num">
              Share of source
            </th>
            <th scope="col" className="num">
              Share of selected
            </th>
            <th scope="col">Notes</th>
          </tr>
        </thead>
        <tbody>
          {view.facets.flatMap((facet) =>
            facet.rows.map((row) => {
              const notes: string[] = [];
              if (row.unknown) notes.push('Unrecognised code, preserved');
              if (row.undatedTail) notes.push('Undated Find My Car tail not yet fully collected');
              return (
                <tr key={`${facet.sourceId}-${row.code}`}>
                  <th scope="row">{facet.sourceName}</th>
                  <td>{row.label}</td>
                  <td>
                    <code>{row.code}</code>
                  </td>
                  <td className="num">{formatCount(row.count)}</td>
                  <td className="num">{row.sourceShare}</td>
                  <td className="num">{row.totalShare}</td>
                  <td>{notes.length > 0 ? notes.join('; ') : '—'}</td>
                </tr>
              );
            }),
          )}
        </tbody>
      </table>
    </div>
  );
}

/* ============================================================================
   Weekday small multiples (Monday–Sunday on shared zero-based axis)
   ========================================================================== */

interface WeekdaySvgProps {
  view: NonNullable<ReturnType<typeof buildWeekdayView>>;
  width: number;
  clampedIndex: number | null;
  stale: boolean;
  plotFocused: boolean;
  onFocus: () => void;
  onBlur: () => void;
  onKeyDown: (event: ReactKeyboardEvent<SVGSVGElement>) => void;
  onHoverIndex: (index: number, event: ReactMouseEvent<Element>) => void;
  onMouseLeave: () => void;
}

function WeekdayFacetedSvg({
  view,
  width,
  clampedIndex,
  stale,
  onFocus,
  onBlur,
  onKeyDown,
  onHoverIndex,
  onMouseLeave,
}: WeekdaySvgProps) {
  const narrow = width < NARROW;
  const left = narrow ? NARROW_LEFT : MARGIN.left;
  const innerWidth = Math.max(80, width - left - MARGIN.right);
  const ticks = niceTicks(view.maxCount, 3);
  const scaleMax = Math.max(ticks[ticks.length - 1], 1);
  const facetCount = Math.max(1, view.facets.length);
  const facetBlockHeight = FACET_HEADER_HEIGHT + FACET_PLOT_HEIGHT;
  const totalHeight =
    MARGIN.top +
    facetCount * facetBlockHeight +
    Math.max(0, facetCount - 1) * FACET_GAP +
    MARGIN.bottom;

  return (
    <svg
      className="chart-svg"
      width={width}
      height={totalHeight}
      viewBox={`0 0 ${width} ${totalHeight}`}
      preserveAspectRatio="xMidYMid meet"
      tabIndex={stale ? -1 : 0}
      role="group"
      aria-label={`Recorded calendar weekday chart faceted by source, Monday through Sunday, shared peak ${formatCount(
        view.maxCount,
      )} records. Use Left and Right arrow keys to inspect weekdays, or switch to the table view.`}
      onFocus={onFocus}
      onBlur={onBlur}
      onKeyDown={onKeyDown}
      onMouseLeave={onMouseLeave}
    >
      {view.facets.map((facet, facetIndex) => {
        const offsetY = MARGIN.top + facetIndex * (facetBlockHeight + FACET_GAP);
        const plotTop = offsetY + FACET_HEADER_HEIGHT;
        const isLastFacet = facetIndex === view.facets.length - 1;

        return (
          <g key={facet.sourceId} className="chart-facet" data-source={facet.sourceId}>
            <text className="chart-facet__title" x={0} y={offsetY + 14}>
              {narrow
                ? `${facet.sourceName} (${formatCount(facet.sourceTotal)})`
                : `${facet.sourceName} (${formatCount(facet.sourceTotal)} dated)`}
            </text>

            <g transform={`translate(${left},${plotTop})`}>
              {ticks.map((tick) => {
                const y = FACET_PLOT_HEIGHT - (tick / scaleMax) * FACET_PLOT_HEIGHT;
                return (
                  <g key={tick}>
                    <line className="chart-grid" x1={0} x2={innerWidth} y1={y} y2={y} />
                    <text
                      className="chart-tick"
                      x={-8}
                      y={y}
                      textAnchor="end"
                      dominantBaseline="middle"
                    >
                      {narrow ? formatCompact(tick) : formatCount(tick)}
                    </text>
                  </g>
                );
              })}

              <line
                className="chart-axis"
                x1={0}
                x2={innerWidth}
                y1={FACET_PLOT_HEIGHT}
                y2={FACET_PLOT_HEIGHT}
              />

              {facet.points.map((point, index) => {
                const layout = columnLayout(index, 7, innerWidth, 36, 6);
                const rawHeight =
                  scaleMax === 0 ? 0 : (point.count / scaleMax) * FACET_PLOT_HEIGHT;
                const height = point.count > 0 ? rawHeight : 0;
                const y = FACET_PLOT_HEIGHT - height;
                const isActive = clampedIndex === index;
                return (
                  <g
                    key={point.weekday}
                    data-weekday={point.weekday}
                    className={`chart-column${isActive ? ' is-active' : ''}`}
                    onMouseEnter={(event) => onHoverIndex(index, event)}
                  >
                    <rect
                      className="chart-hit"
                      x={layout.bandX}
                      y={0}
                      width={Math.max(1, layout.bandWidth)}
                      height={FACET_PLOT_HEIGHT}
                    />
                    {isActive ? (
                      <line
                        className="chart-cursor"
                        x1={layout.bandX + layout.bandWidth / 2}
                        x2={layout.bandX + layout.bandWidth / 2}
                        y1={0}
                        y2={FACET_PLOT_HEIGHT}
                        aria-hidden="true"
                      />
                    ) : null}
                    {point.count > 0 ? (
                      <path
                        className="chart-bar"
                        d={roundedTopBarPath(layout.x, y, layout.width, height)}
                      />
                    ) : null}
                    {isLastFacet ? (
                      <text
                        className="chart-tick"
                        x={layout.bandX + layout.bandWidth / 2}
                        y={FACET_PLOT_HEIGHT + 19}
                        textAnchor="middle"
                      >
                        {point.shortLabel}
                      </text>
                    ) : null}
                  </g>
                );
              })}
            </g>
          </g>
        );
      })}
    </svg>
  );
}

function WeekdayReadout({
  view,
  clampedIndex,
  inputMode,
  stale,
}: {
  view: NonNullable<ReturnType<typeof buildWeekdayView>>;
  clampedIndex: number | null;
  inputMode: 'keyboard' | 'pointer' | null;
  stale: boolean;
}) {
  if (stale) {
    return (
      <p className="chart-readout" aria-live="off">
        <span className="chart-readout__idle">
          Updating weekday counts for the newly selected filters…
        </span>
      </p>
    );
  }

  if (clampedIndex === null || !view.facets[0]?.points[clampedIndex]) {
    return (
      <p className="chart-readout" aria-live="off">
        <span className="chart-readout__idle">
          Hover or focus the chart and use Left/Right arrow keys (Home/End for Monday/Sunday) to
          inspect weekday counts by source.
        </span>
      </p>
    );
  }

  const dayMeta = view.facets[0].points[clampedIndex];
  let dayTotal = 0;
  const parts = view.facets.map((facet) => {
    const pt = facet.points[clampedIndex];
    dayTotal += pt.count;
    return `${facet.sourceName}: ${formatCount(pt.count)} (${pt.sourceShare} of source dated)`;
  });

  return (
    <p
      className="chart-readout"
      aria-live={inputMode === 'keyboard' ? 'polite' : 'off'}
      aria-atomic="true"
    >
      <strong>{formatCount(dayTotal)}</strong> dated records · {dayMeta.longLabel} (
      {formatShare(dayTotal, view.included)} of dated selection · {parts.join(' · ')})
    </p>
  );
}

function WeekdayTable({ view }: { view: NonNullable<ReturnType<typeof buildWeekdayView>> }) {
  return (
    <div className="table-scroll">
      <table className="data-table">
        <caption className="visually-hidden">
          Selected dated records by calendar weekday and source. {view.denominatorSummary}
        </caption>
        <thead>
          <tr>
            <th scope="col">Weekday</th>
            {view.facets.map((facet) => (
              <th key={facet.sourceId} scope="col" className="num">
                {facet.sourceName}
              </th>
            ))}
            <th scope="col" className="num">
              Dated total
            </th>
            <th scope="col" className="num">
              Share of dated
            </th>
          </tr>
        </thead>
        <tbody>
          {view.weekdays.map((day, index) => {
            let dayTotal = 0;
            const dayName = view.facets[0]?.points[index]?.longLabel ?? `Day ${day}`;
            return (
              <tr key={day}>
                <th scope="row">{dayName}</th>
                {view.facets.map((facet) => {
                  const count = facet.points[index]?.count ?? 0;
                  dayTotal += count;
                  return (
                    <td key={facet.sourceId} className="num">
                      {formatCount(count)}
                    </td>
                  );
                })}
                <td className="num">{formatCount(dayTotal)}</td>
                <td className="num">{formatShare(dayTotal, view.included)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ============================================================================
   Mapping quality (geography provenance faceted by source)
   ========================================================================== */

function MappingChart({
  view,
  clampedIndex,
  inputMode,
  stale,
  onFocus,
  onBlur,
  onKeyDown,
  onHoverIndex,
  onMouseLeave,
}: {
  view: NonNullable<ReturnType<typeof buildMappingView>>;
} & BarChartInteractionProps) {
  const flatItems = useMemo(() => {
    const out: {
      facetName: string;
      row: (typeof view.facets)[number]['rows'][number];
    }[] = [];
    for (const facet of view.facets) {
      for (const row of facet.rows) {
        out.push({ facetName: facet.sourceName, row });
      }
    }
    return out;
  }, [view]);

  const activeItem = clampedIndex !== null ? flatItems[clampedIndex] : null;
  const scaleMax = Math.max(1, view.maxCount);
  let runningIndex = 0;

  return (
    <div className={`chart-wrap${stale ? ' is-stale' : ''}`}>
      <div
        className="facet-bar-grid"
        tabIndex={stale ? -1 : 0}
        role="group"
        aria-label="Geography provenance by source. Use Up/Down or Left/Right arrow keys to inspect exact counts and shares."
        onFocus={onFocus}
        onBlur={onBlur}
        onKeyDown={onKeyDown}
        onMouseLeave={onMouseLeave}
      >
        {view.facets.map((facet) => (
          <div key={facet.sourceId} className="facet-card" data-source={facet.sourceId}>
            <div className="facet-card__head">
              <h3 className="facet-card__title">{facet.sourceName}</h3>
              <span className="facet-card__meta">
                {formatCount(facet.mappedCount)} mapped · {formatCount(facet.unmappedCount)} unmapped
              </span>
            </div>
            <ul className="hbar-list">
              {facet.rows.map((row) => {
                const idx = runningIndex;
                runningIndex += 1;
                const isActive = clampedIndex === idx;
                const pctWidth =
                  row.count === 0 ? 0 : (row.count / scaleMax) * 100;
                return (
                  <li
                    key={`${facet.sourceId}-${row.method}`}
                    className={`hbar-row${isActive ? ' is-active' : ''}`}
                    onMouseEnter={(event) => onHoverIndex(idx, event)}
                  >
                    <div className="hbar-row__label">
                      <span className="hbar-row__name">{row.label}</span>
                      <span className="hbar-row__code">{row.method}</span>
                    </div>
                    <div className="hbar-row__track" aria-hidden="true">
                      <div
                        className="hbar-row__fill hbar-row__fill--mono"
                        style={{ width: `${pctWidth}%` }}
                      />
                    </div>
                    <div className="hbar-row__value">
                      <strong>{formatCount(row.count)}</strong>
                      <span className="hbar-row__share">
                        {row.sourceShare} of source · {row.totalShare} of selected
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>

      <p
        className="chart-readout"
        aria-live={inputMode === 'keyboard' ? 'polite' : 'off'}
        aria-atomic="true"
      >
        {stale ? (
          <span className="chart-readout__idle">
            Updating mapping quality for the newly selected filters…
          </span>
        ) : activeItem ? (
          <>
            <strong>{formatCount(activeItem.row.count)}</strong> records ·{' '}
            {activeItem.facetName} · {activeItem.row.label} ({activeItem.row.method}) ·{' '}
            {activeItem.row.sourceShare} of source · {activeItem.row.totalShare} of selected total
          </>
        ) : (
          <span className="chart-readout__idle">
            Hover or focus the bars and use arrow keys to inspect coordinate provenance counts and
            shares, or switch to the table view.
          </span>
        )}
      </p>
    </div>
  );
}

function MappingTable({ view }: { view: NonNullable<ReturnType<typeof buildMappingView>> }) {
  return (
    <div className="table-scroll">
      <table className="data-table">
        <caption className="visually-hidden">
          Selected geography provenance by source ({view.denominatorSummary})
        </caption>
        <thead>
          <tr>
            <th scope="col">Source</th>
            <th scope="col">Location method</th>
            <th scope="col">Code</th>
            <th scope="col" className="num">
              Records
            </th>
            <th scope="col" className="num">
              Share of source
            </th>
            <th scope="col" className="num">
              Share of selected
            </th>
          </tr>
        </thead>
        <tbody>
          {view.facets.flatMap((facet) =>
            facet.rows.map((row) => (
              <tr key={`${facet.sourceId}-${row.method}`}>
                <th scope="row">{facet.sourceName}</th>
                <td>{row.label}</td>
                <td>
                  <code>{row.method}</code>
                </td>
                <td className="num">{formatCount(row.count)}</td>
                <td className="num">{row.sourceShare}</td>
                <td className="num">{row.totalShare}</td>
              </tr>
            )),
          )}
        </tbody>
      </table>
    </div>
  );
}
