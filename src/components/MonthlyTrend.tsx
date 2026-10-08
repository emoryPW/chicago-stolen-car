import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { BarChart3, Table2 } from 'lucide-react';
import type { MetaSource, MonthlyBucket } from '../types/api';
import { useElementWidth } from '../hooks/useElementWidth';
import type { TypeSelection } from '../lib/backfill';
import { typeLabelList, uncollectedMonths } from '../lib/backfill';
import {
  clampMonthIndex,
  columnLayout,
  frontierLabelSide,
  monthTickPlan,
  niceTicks,
  roundedTopBarPath,
  stepMonthIndex,
} from '../lib/chart';
import { formatCompact, formatCount, formatEventDate, formatMonthLabel } from '../lib/format';
import StateBlock from './StateBlock';

interface MonthlyTrendProps {
  monthly: MonthlyBucket[];
  undated: number;
  loading: boolean;
  stale: boolean;
  error: string | null;
  /** Only for the backfill front; every count still comes from /api/summary. */
  sources: MetaSource[];
  filters: TypeSelection;
}

const HEIGHT = 230;
/** Left gutter holds the value labels; the month labels are pinned inside the plot. */
const MARGIN = { top: 16, right: 10, bottom: 30, left: 52 };
/** Narrow screens get a tighter gutter and compact value labels ("12K") to match. */
const NARROW = 360;
const NARROW_LEFT = 42;
const HATCH_ID = 'cva-uncollected-hatch';

export default function MonthlyTrend({
  monthly,
  undated,
  loading,
  stale,
  error,
  sources,
  filters,
}: MonthlyTrendProps) {
  const [asTable, setAsTable] = useState(false);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [inputMode, setInputMode] = useState<'keyboard' | 'pointer' | null>(null);
  const [plotFocused, setPlotFocused] = useState(false);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const { ref: wrapRef, width, measured } = useElementWidth(640);

  // Clamp or reset active index when monthly data changes.
  useEffect(() => {
    setActiveIndex((current) => clampMonthIndex(current, monthly.length));
    if (monthly.length === 0) setInputMode(null);
  }, [monthly]);

  const narrow = width < NARROW;
  const left = narrow ? NARROW_LEFT : MARGIN.left;
  const innerWidth = Math.max(80, width - left - MARGIN.right);
  const innerHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const max = monthly.reduce((peak, bucket) => Math.max(peak, bucket.count), 0);
  const ticks = niceTicks(max);
  const scaleMax = Math.max(ticks[ticks.length - 1], 1);
  const monthTicks = monthTickPlan(
    monthly.map((bucket) => bucket.month),
    innerWidth,
  );
  const clampedIndex = clampMonthIndex(activeIndex, monthly.length);
  const active = clampedIndex !== null ? monthly[clampedIndex] : undefined;

  const uncollected = useMemo(
    () =>
      uncollectedMonths(
        monthly.map((bucket) => bucket.month),
        sources,
        filters,
      ),
    [monthly, sources, filters],
  );
  const bandX = uncollected
    ? columnLayout(uncollected.fromIndex, monthly.length, innerWidth).bandX
    : 0;
  const labelSide = uncollected ? frontierLabelSide(bandX, innerWidth) : null;
  const frontierLabel = uncollected
    ? `Collected to ${formatMonthLabel(uncollected.frontierMonth)}`
    : '';

  const handlePlotFocus = () => {
    setPlotFocused(true);
    setInputMode('keyboard');
    setActiveIndex((current) => clampMonthIndex(current, monthly.length) ?? Math.max(0, monthly.length - 1));
  };

  const handlePlotBlur = () => {
    setPlotFocused(false);
    if (inputMode === 'keyboard') {
      setActiveIndex(null);
      setInputMode(null);
    }
  };

  const handlePlotKeyDown = (event: ReactKeyboardEvent<SVGSVGElement>) => {
    const next = stepMonthIndex(clampedIndex, event.key, monthly.length);
    if (next === null) return;
    event.preventDefault();
    setInputMode('keyboard');
    setActiveIndex(next);
  };

  const activeDescription =
    active && clampedIndex !== null
      ? describeMonthBucket(
          active,
          uncollected !== null && clampedIndex >= uncollected.fromIndex,
          uncollected,
        )
      : null;

  return (
    <section className="panel chart-panel" aria-labelledby="trend-title">
      <div className="panel__head">
        <div>
          <h2 className="panel__title" id="trend-title">
            Records per month
          </h2>
          <p className="panel__sub">
            Every dated record matching the filters, mapped or not.
            {undated > 0
              ? ` ${formatCount(undated)} matching ${
                  undated === 1 ? 'record has' : 'records have'
                } no event date and appear in no month.`
              : ''}
          </p>
        </div>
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

      {error ? (
        <StateBlock kind="error" title="Trend could not be loaded" detail={error} />
      ) : loading && monthly.length === 0 ? (
        <StateBlock kind="loading" title="Loading monthly counts…" />
      ) : monthly.length === 0 ? (
        <StateBlock
          kind="empty"
          title="No monthly buckets for this selection"
          detail="Monthly buckets need dated records. Records without an event date are counted in the summary instead."
        />
      ) : asTable ? (
        <>
          <div className="table-scroll">
            <table className="data-table">
              <caption className="visually-hidden">
                Matching source records per month.
                {uncollected
                  ? ` The collection column marks the months after ${formatMonthLabel(
                      uncollected.frontierMonth,
                    )} that the Find My Car backfill has not reached yet; ${
                      uncollected.pastDated
                        ? 'nothing has been collected for them'
                        : 'their counts are still rising'
                    }.`
                  : ''}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Month</th>
                  <th scope="col" className="num">
                    Records
                  </th>
                  {uncollected ? <th scope="col">Collection</th> : null}
                </tr>
              </thead>
              <tbody>
                {monthly.map((bucket, index) => (
                  <tr key={bucket.month}>
                    <th scope="row">{formatMonthLabel(bucket.month)}</th>
                    <td className="num">
                      {pendingCount(
                        bucket.count,
                        uncollected !== null && index >= uncollected.fromIndex,
                        uncollected,
                      )}
                    </td>
                    {uncollected ? (
                      <td>
                        {index >= uncollected.fromIndex
                          ? uncollected.pastDated
                            ? 'Not collected'
                            : 'Not yet collected'
                          : 'Collected'}
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {uncollected ? <UncollectedNote uncollected={uncollected} /> : null}
        </>
      ) : (
        <div className={`chart-wrap${stale ? ' is-stale' : ''}`} ref={wrapRef}>
          {!measured ? (
            <div className="chart-placeholder" style={{ height: HEIGHT }} aria-hidden="true" />
          ) : (
            <svg
              ref={svgRef}
              className="chart-svg"
              width={width}
              height={HEIGHT}
              viewBox={`0 0 ${width} ${HEIGHT}`}
              preserveAspectRatio="xMidYMid meet"
              tabIndex={0}
              role="group"
              aria-label={`Monthly records chart, ${formatMonthLabel(
                monthly[0].month,
              )} to ${formatMonthLabel(monthly[monthly.length - 1].month)}, peak ${formatCount(
                max,
              )} records.${
                uncollected
                  ? ` Months after ${formatMonthLabel(
                      uncollected.frontierMonth,
                    )} are shaded as not yet collected: the Find My Car backfill has not reached them, ${
                      uncollected.pastDated
                        ? 'so nothing has been collected for them and an empty column means no data, not no records'
                        : 'so those counts are still rising'
                    }.`
                  : ''
              }${
                activeDescription ? ` Active month: ${activeDescription}.` : ''
              } Use Left and Right arrow keys to inspect months, Home and End for first and last month, or switch to the table view.`}
              onFocus={handlePlotFocus}
              onBlur={handlePlotBlur}
              onKeyDown={handlePlotKeyDown}
              onMouseLeave={() => {
                if (!plotFocused) {
                  setActiveIndex(null);
                  setInputMode(null);
                }
              }}
            >
              {uncollected ? (
                <defs>
                  <pattern
                    id={HATCH_ID}
                    width={8}
                    height={8}
                    patternUnits="userSpaceOnUse"
                    patternTransform="rotate(45)"
                  >
                    <rect className="chart-uncollected__wash" width={8} height={8} />
                    <line className="chart-uncollected__line" x1={0} y1={0} x2={0} y2={8} />
                  </pattern>
                </defs>
              ) : null}

              <g transform={`translate(${left},${MARGIN.top})`}>
                {ticks.map((tick) => {
                  const y = innerHeight - (tick / scaleMax) * innerHeight;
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

                {uncollected ? (
                  <g aria-hidden="true">
                    <rect
                      x={bandX}
                      y={0}
                      width={Math.max(0, innerWidth - bandX)}
                      height={innerHeight}
                      fill={`url(#${HATCH_ID})`}
                    />
                    <line
                      className="chart-uncollected__edge"
                      x1={bandX}
                      x2={bandX}
                      y1={0}
                      y2={innerHeight}
                    />
                    {labelSide ? (
                      <text
                        className="chart-frontier-label"
                        x={labelSide === 'left' ? bandX - 6 : bandX + 6}
                        y={-5}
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
                  y1={innerHeight}
                  y2={innerHeight}
                />

                {monthly.map((bucket, index) => {
                  const layout = columnLayout(index, monthly.length, innerWidth);
                  const height = scaleMax === 0 ? 0 : (bucket.count / scaleMax) * innerHeight;
                  const y = innerHeight - height;
                  const isActive = clampedIndex === index;
                  return (
                    <g
                      key={bucket.month}
                      data-month={bucket.month}
                      className={`chart-column${isActive ? ' is-active' : ''}`}
                      onMouseEnter={() => {
                        setInputMode('pointer');
                        setActiveIndex(index);
                      }}
                    >
                      <rect
                        className="chart-hit"
                        x={layout.bandX}
                        y={0}
                        width={Math.max(1, layout.bandWidth)}
                        height={innerHeight}
                      />
                      {isActive ? (
                        <line
                          className="chart-cursor"
                          x1={layout.bandX + layout.bandWidth / 2}
                          x2={layout.bandX + layout.bandWidth / 2}
                          y1={0}
                          y2={innerHeight}
                          aria-hidden="true"
                        />
                      ) : null}
                      {bucket.count > 0 ? (
                        <path
                          className="chart-bar"
                          d={roundedTopBarPath(layout.x, y, layout.width, height)}
                        />
                      ) : null}
                    </g>
                  );
                })}

                {monthTicks.map(({ index, label, anchor }) => {
                  const layout = columnLayout(index, monthly.length, innerWidth);
                  const center = layout.bandX + layout.bandWidth / 2;
                  const x = anchor === 'start' ? 0 : anchor === 'end' ? innerWidth : center;
                  return (
                    <text
                      key={`tick-${monthly[index].month}`}
                      className="chart-tick"
                      x={x}
                      y={innerHeight + 19}
                      textAnchor={anchor}
                    >
                      {label}
                    </text>
                  );
                })}
              </g>
            </svg>
          )}

          {/* Pointer movement never sets a live region, avoiding screen-reader announcement floods. */}
          <p
            className="chart-readout"
            aria-live={inputMode === 'keyboard' ? 'polite' : 'off'}
            aria-atomic="true"
          >
            {active && clampedIndex !== null ? (
              uncollected &&
              clampedIndex >= uncollected.fromIndex &&
              uncollected.pastDated &&
              active.count === 0 ? (
                <>
                  <strong>Not collected</strong> · {formatMonthLabel(active.month)}
                </>
              ) : (
                <>
                  <strong>{formatCount(active.count)}</strong> records ·{' '}
                  {formatMonthLabel(active.month)}
                  {uncollected && clampedIndex >= uncollected.fromIndex
                    ? uncollected.pastDated
                      ? ' · not collected by the backfill'
                      : ' · not yet fully collected'
                    : ''}
                </>
              )
            ) : (
              <span className="chart-readout__idle">
                Hover or focus the chart and use Left/Right arrow keys (Home/End for ends) for
                monthly values, or switch to the table view.
              </span>
            )}
          </p>

          {uncollected ? <UncollectedNote uncollected={uncollected} /> : null}
        </div>
      )}
    </section>
  );
}

type Uncollected = NonNullable<ReturnType<typeof uncollectedMonths>>;

export function describeMonthBucket(
  bucket: MonthlyBucket,
  pending: boolean,
  uncollected: Uncollected | null,
): string {
  if (!pending || !uncollected) {
    return `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records`;
  }
  if (uncollected.pastDated) {
    return bucket.count === 0
      ? `${formatMonthLabel(bucket.month)}: not collected`
      : `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records, not collected by the backfill`;
  }
  return `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records, not yet fully collected`;
}

export function pendingCount(
  count: number,
  pending: boolean,
  uncollected: Uncollected | null,
): string {
  if (pending && uncollected?.pastDated && count === 0) return 'Not collected';
  return formatCount(count);
}

export function UncollectedNote({ uncollected }: { uncollected: Uncollected }) {
  if (uncollected.pastDated) {
    return (
      <p className="chart-note">
        <span className="chart-note__swatch" aria-hidden="true" />
        <span>
          <strong>Not collected.</strong> Find My Car records collected so far end at{' '}
          {formatEventDate(uncollected.frontierDate)}. Months after{' '}
          {formatMonthLabel(uncollected.frontierMonth)} hold no collected{' '}
          {typeLabelList(uncollected.types)} records, so an empty column there means nothing was
          collected, not that nothing happened.
        </span>
      </p>
    );
  }
  return (
    <p className="chart-note">
      <span className="chart-note__swatch" aria-hidden="true" />
      <span>
        <strong>Not yet collected.</strong> The Find My Car backfill reads the source oldest
        record first and has reached {formatEventDate(uncollected.frontierDate)}. Months after{' '}
        {formatMonthLabel(uncollected.frontierMonth)} hold only what earlier samples caught, so{' '}
        {typeLabelList(uncollected.types)} counts there will rise as the traversal continues.
      </span>
    </p>
  );
}
