import { useState } from 'react';
import { BarChart3, Table2 } from 'lucide-react';
import type { MonthlyBucket } from '../types/api';
import { useElementWidth } from '../hooks/useElementWidth';
import { columnLayout, monthTickPlan, niceTicks, roundedTopBarPath } from '../lib/chart';
import { formatCompact, formatCount, formatMonthLabel } from '../lib/format';
import StateBlock from './StateBlock';

interface MonthlyTrendProps {
  monthly: MonthlyBucket[];
  undated: number;
  loading: boolean;
  stale: boolean;
  error: string | null;
}

const HEIGHT = 240;
/** Left gutter holds the value labels; the month labels are pinned inside the plot. */
const MARGIN = { top: 16, right: 10, bottom: 32, left: 52 };
/** Narrow screens get a tighter gutter and compact value labels ("12K") to match. */
const NARROW = 360;
const NARROW_LEFT = 42;

/**
 * Monthly record counts. One series, so one hue (categorical slot 1) and no legend
 * box — the heading says what is plotted. Every value in the chart is also reachable
 * from the table view and from each column's focusable label.
 *
 * The chart is drawn at the measured width of its own container (never at a fixed or
 * minimum pixel width), and the SVG additionally carries a viewBox with
 * `max-width: 100%`, so a stale measurement can only scale the drawing down — it can
 * never widen the document.
 */
export default function MonthlyTrend({ monthly, undated, loading, stale, error }: MonthlyTrendProps) {
  const [asTable, setAsTable] = useState(false);
  const [hovered, setHovered] = useState<number | null>(null);
  const { ref: wrapRef, width, measured } = useElementWidth(640);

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
  const active = hovered !== null ? monthly[hovered] : undefined;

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
              ? ` ${formatCount(undated)} matching ${undated === 1 ? 'record has' : 'records have'} no event date and appear in no month.`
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
        <div className="table-scroll">
          <table className="data-table">
            <caption className="visually-hidden">Matching source records per month</caption>
            <thead>
              <tr>
                <th scope="col">Month</th>
                <th scope="col" className="num">
                  Records
                </th>
              </tr>
            </thead>
            <tbody>
              {monthly.map((bucket) => (
                <tr key={bucket.month}>
                  <th scope="row">{formatMonthLabel(bucket.month)}</th>
                  <td className="num">{formatCount(bucket.count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className={`chart-wrap${stale ? ' is-stale' : ''}`} ref={wrapRef}>
          {!measured ? (
            // First paint only: the container is measured before the browser paints.
            <div className="chart-placeholder" style={{ height: HEIGHT }} aria-hidden="true" />
          ) : (
            <svg
              className="chart-svg"
              width={width}
              height={HEIGHT}
              viewBox={`0 0 ${width} ${HEIGHT}`}
              preserveAspectRatio="xMidYMid meet"
              role="img"
              aria-label={`Column chart of matching records per month, from ${formatMonthLabel(
                monthly[0].month,
              )} to ${formatMonthLabel(monthly[monthly.length - 1].month)}. Peak month ${formatCount(
                max,
              )} records. The same numbers are available in the table view.`}
            >
              <g transform={`translate(${left},${MARGIN.top})`}>
                {ticks.map((tick) => {
                  const y = innerHeight - (tick / scaleMax) * innerHeight;
                  return (
                    <g key={tick}>
                      <line className="chart-grid" x1={0} x2={innerWidth} y1={y} y2={y} />
                      <text className="chart-tick" x={-8} y={y} textAnchor="end" dominantBaseline="middle">
                        {narrow ? formatCompact(tick) : formatCount(tick)}
                      </text>
                    </g>
                  );
                })}
                <line className="chart-axis" x1={0} x2={innerWidth} y1={innerHeight} y2={innerHeight} />

                {monthly.map((bucket, index) => {
                  const layout = columnLayout(index, monthly.length, innerWidth);
                  const height = scaleMax === 0 ? 0 : (bucket.count / scaleMax) * innerHeight;
                  const y = innerHeight - height;
                  const label = `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records`;
                  return (
                    <g
                      key={bucket.month}
                      tabIndex={0}
                      role="button"
                      aria-label={label}
                      className={`chart-column${hovered === index ? ' is-active' : ''}`}
                      onMouseEnter={() => setHovered(index)}
                      onMouseLeave={() => setHovered((current) => (current === index ? null : current))}
                      onFocus={() => setHovered(index)}
                      onBlur={() => setHovered((current) => (current === index ? null : current))}
                    >
                      <rect
                        className="chart-hit"
                        x={layout.bandX}
                        y={0}
                        width={Math.max(1, layout.bandWidth)}
                        height={innerHeight}
                      />
                      {bucket.count > 0 ? (
                        <path className="chart-bar" d={roundedTopBarPath(layout.x, y, layout.width, height)} />
                      ) : null}
                    </g>
                  );
                })}

                {/* Sparse ticks on a multi-year axis always carry their year. */}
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

          <p className="chart-readout" role="status">
            {active ? (
              <>
                <strong>{formatCount(active.count)}</strong> records ·{' '}
                {formatMonthLabel(active.month)}
              </>
            ) : (
              <span className="chart-readout__idle">
                Hover or tab through the columns for monthly values, or switch to the table view.
              </span>
            )}
          </p>
        </div>
      )}
    </section>
  );
}
