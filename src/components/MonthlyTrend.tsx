import { useMemo, useState } from 'react';
import { BarChart3, Table2 } from 'lucide-react';
import type { MetaSource, MonthlyBucket } from '../types/api';
import { useElementWidth } from '../hooks/useElementWidth';
import type { TypeSelection } from '../lib/backfill';
import { typeLabelList, uncollectedMonths } from '../lib/backfill';
import {
  columnLayout,
  frontierLabelSide,
  monthTickPlan,
  niceTicks,
  roundedTopBarPath,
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

const HEIGHT = 240;
/** Left gutter holds the value labels; the month labels are pinned inside the plot. */
const MARGIN = { top: 16, right: 10, bottom: 32, left: 52 };
/** Narrow screens get a tighter gutter and compact value labels ("12K") to match. */
const NARROW = 360;
const NARROW_LEFT = 42;
const HATCH_ID = 'cva-uncollected-hatch';

/**
 * Monthly record counts. One series, so one hue (a neutral — the column totals every
 * selected type and is not a category) and no legend box; the heading says what is
 * plotted. Every value in the chart is also reachable from the table view and from each
 * column's focusable label.
 *
 * Months the oldest-first backfill has not reached are shaded behind the columns. Their
 * counts are untouched and real; the shading says only that they are still rising, which
 * is otherwise invisible — the chart's own shape ("tows collapse after 2023") is an
 * artefact of where the traversal has got to, not of Chicago.
 *
 * Once the traversal has passed the source's last dated record the months after it are no
 * longer "still rising", they are not collected at all, and an empty column there would read
 * as "nothing happened". They stay shaded, past the later of the frontier and the loaded
 * range, and say "not collected" instead of a zero (see `pendingCount`).
 *
 * The chart is drawn at the measured width of its own container (never at a fixed or
 * minimum pixel width), and the SVG additionally carries a viewBox with
 * `max-width: 100%`, so a stale measurement can only scale the drawing down — it can
 * never widen the document.
 */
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
        <>
          <div className="table-scroll">
            <table className="data-table">
              <caption className="visually-hidden">
                Matching source records per month.
                {uncollected
                  ? ` The collection column marks the months after ${formatMonthLabel(
                      uncollected.frontierMonth,
                    )} that the Find My Car backfill has not reached yet; ${
                      uncollected.pastDated ? 'nothing has been collected for them' : 'their counts are still rising'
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
                      {pendingCount(bucket.count, uncollected !== null && index >= uncollected.fromIndex, uncollected)}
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
              } The same numbers are available in the table view.`}
            >
              {uncollected ? (
                <defs>
                  {/* 45° via patternTransform; the pattern itself draws upright lines. */}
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
                      <text className="chart-tick" x={-8} y={y} textAnchor="end" dominantBaseline="middle">
                        {narrow ? formatCompact(tick) : formatCount(tick)}
                      </text>
                    </g>
                  );
                })}

                {/* Behind the columns: annotation, never a value. */}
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

                <line className="chart-axis" x1={0} x2={innerWidth} y1={innerHeight} y2={innerHeight} />

                {monthly.map((bucket, index) => {
                  const layout = columnLayout(index, monthly.length, innerWidth);
                  const height = scaleMax === 0 ? 0 : (bucket.count / scaleMax) * innerHeight;
                  const y = innerHeight - height;
                  const pending = uncollected !== null && index >= uncollected.fromIndex;
                  const label = !pending
                    ? `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records`
                    : uncollected.pastDated
                      ? bucket.count === 0
                        ? `${formatMonthLabel(bucket.month)}: not collected`
                        : `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records, not collected by the backfill`
                      : `${formatMonthLabel(bucket.month)}: ${formatCount(bucket.count)} records, not yet fully collected`;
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
              uncollected && hovered !== null && hovered >= uncollected.fromIndex && uncollected.pastDated && active.count === 0 ? (
                <>
                  <strong>Not collected</strong> · {formatMonthLabel(active.month)}
                </>
              ) : (
                <>
                  <strong>{formatCount(active.count)}</strong> records ·{' '}
                  {formatMonthLabel(active.month)}
                  {uncollected && hovered !== null && hovered >= uncollected.fromIndex
                    ? uncollected.pastDated
                      ? ' · not collected by the backfill'
                      : ' · not yet fully collected'
                    : ''}
                </>
              )
            ) : (
              <span className="chart-readout__idle">
                Hover or tab through the columns for monthly values, or switch to the table view.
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

/**
 * What a month's count column shows. A month after a traversal that has passed the dated
 * records and has no collected record is "Not collected", never a zero: zero is a claim.
 */
export function pendingCount(count: number, pending: boolean, uncollected: Uncollected | null): string {
  if (pending && uncollected?.pastDated && count === 0) return 'Not collected';
  return formatCount(count);
}

/**
 * The shading's text equivalent, shown in both the chart and the table view. It names the
 * front as a date rather than leaving the reader to infer it from a hatch, and names the
 * types it applies to, because the same shaded months are already covered for the types a
 * separate scoped pass has already read across every date. Once the traversal is past the
 * dated records it does not promise the counts will rise, only that nothing is collected.
 */
export function UncollectedNote({ uncollected }: { uncollected: Uncollected }) {
  if (uncollected.pastDated) {
    return (
      <p className="chart-note">
        <span className="chart-note__swatch" aria-hidden="true" />
        <span>
          <strong>Not collected.</strong> Find My Car records collected so far end at{' '}
          {formatEventDate(uncollected.frontierDate)}. Months after {formatMonthLabel(uncollected.frontierMonth)}{' '}
          hold no collected {typeLabelList(uncollected.types)} records, so an empty column there means nothing was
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
