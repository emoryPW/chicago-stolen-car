import type { ResolvedTheme } from '../hooks/useTheme';
import type { ClusterSizeStop } from '../lib/geo';
import { formatCount } from '../lib/format';
import type { ColorScaleMode } from '../lib/palette';
import {
  continuousRampGradient,
  empiricalMidRankPercentile,
  formatPercentileRank,
  heatBuckets,
  heatRamp,
  zeroAreaFill,
} from '../lib/palette';

export interface CountLegendProps {
  maxCount: number;
  theme: ResolvedTheme;
  steps?: number;
  caption?: string;
  sizeStops?: readonly ClusterSizeStop[];
  showZero?: boolean;
  showUncollected?: boolean;
  className?: string;
  ariaLabel?: string;
  /** When set ('log' | 'percentile'), renders a continuous single-hue blue ramp instead of discrete range bins. */
  continuousScale?: ColorScaleMode;
  /** Positive count values in the current selection for computing min/median/max on continuous scale. */
  positiveCounts?: readonly number[];
  /** Number of zero-count items in the current selection (for administrative areas). */
  zeroCount?: number;
}

/**
 * Reusable sequential quantitative count legend for official areas, heatmaps, grid bubbles, and calendar matrix.
 * Uses validated lake-blue palette across light and dark modes. Always says "records", never "risk".
 */
export default function CountLegend({
  maxCount,
  theme,
  steps = 6,
  caption = 'Records',
  sizeStops,
  showZero = false,
  showUncollected = false,
  className = '',
  ariaLabel,
  continuousScale,
  positiveCounts,
  zeroCount,
}: CountLegendProps) {
  if (continuousScale) {
    const positives = (positiveCounts ?? (maxCount > 0 ? [maxCount] : []))
      .filter((v) => Number.isFinite(v) && v > 0)
      .sort((a, b) => a - b);
    const minPos = positives[0] ?? 1;
    const maxPos = positives[positives.length - 1] ?? Math.max(1, maxCount);
    const midPos =
      positives.length > 0
        ? positives[Math.floor((positives.length - 1) / 2)]
        : Math.max(1, Math.round(Math.sqrt(minPos * maxPos)));
    const allEqual = positives.length <= 1 || minPos === maxPos;
    const logMidTick = Math.round(Math.expm1(0.5 * Math.log1p(maxPos)));
    const scaleName =
      continuousScale === 'percentile' ? 'Percentile rank' : 'Logarithmic count';

    return (
      <div className={`count-legend count-legend--continuous ${className}`.trim()}>
        <div
          className="legend legend--continuous"
          aria-label={ariaLabel ?? `${caption} (${scaleName})`}
        >
          <span className="legend__caption">
            {caption} · <strong>{scaleName}</strong>
          </span>

          {showZero || zeroCount !== undefined ? (
            <span className="legend__item legend__item--zero">
              <span
                className="swatch swatch--block swatch--zero-area"
                style={{ background: zeroAreaFill(theme) }}
                aria-hidden="true"
              />
              <span className="legend__label">
                0 (no records{zeroCount !== undefined ? `: ${formatCount(zeroCount)}` : ''})
              </span>
            </span>
          ) : null}

          {positives.length > 0 ? (
            <div className="continuous-ramp">
              <span className="continuous-ramp__end">
                {continuousScale === 'percentile' ? '0th %ile' : '0'}
              </span>
              <span
                className="continuous-ramp__bar"
                style={{ background: continuousRampGradient(theme) }}
                aria-hidden="true"
              />
              <span
                className="continuous-ramp__mid"
                style={{
                  left: `${continuousScale === 'percentile' ? 50 : (Math.log1p(logMidTick) / Math.log1p(maxPos)) * 100}%`,
                }}
              >
                {continuousScale === 'percentile'
                  ? '50th %ile'
                  : logMidTick > 0 && logMidTick < maxPos
                    ? formatCount(logMidTick)
                    : ''}
              </span>
              <span className="continuous-ramp__end">
                {continuousScale === 'percentile'
                  ? '100th %ile'
                  : `${formatCount(maxPos)} records`}
              </span>
            </div>
          ) : (
            <div className="continuous-ramp-empty" role="status">
              <span className="continuous-ramp__empty">No positive record counts in selection</span>
            </div>
          )}

          {continuousScale === 'percentile' ? (
            <div className="continuous-ramp__observed" role="status">
              {positives.length === 0 ? (
                <span>No positive counts in current selection</span>
              ) : positives.length === 1 ? (
                <span>
                  Observed: <strong>{formatCount(minPos)}</strong> records → 50th %ile (singleton domain)
                </span>
              ) : allEqual ? (
                <span>
                  Observed: all {formatCount(positives.length)} positive areas tied at{' '}
                  <strong>{formatCount(minPos)}</strong> records → 50th %ile (tied domain)
                </span>
              ) : midPos !== minPos && midPos !== maxPos ? (
                <span>
                  Observed: min <strong>{formatCount(minPos)}</strong> ({formatPercentileRank(empiricalMidRankPercentile(minPos, positives))})
                  {' · '}median <strong>{formatCount(midPos)}</strong> ({formatPercentileRank(empiricalMidRankPercentile(midPos, positives))})
                  {' · '}max <strong>{formatCount(maxPos)}</strong> ({formatPercentileRank(empiricalMidRankPercentile(maxPos, positives))})
                </span>
              ) : (
                <span>
                  Observed: min <strong>{formatCount(minPos)}</strong> ({formatPercentileRank(empiricalMidRankPercentile(minPos, positives))})
                  {' · '}max <strong>{formatCount(maxPos)}</strong> ({formatPercentileRank(empiricalMidRankPercentile(maxPos, positives))})
                </span>
              )}
            </div>
          ) : (
            <div className="continuous-ramp__observed" role="status">
              {positives.length === 0 ? (
                <span>No positive counts in current selection</span>
              ) : positives.length === 1 ? (
                <span>
                  Observed: <strong>{formatCount(minPos)}</strong> records (singleton domain)
                </span>
              ) : allEqual ? (
                <span>
                  Observed: all {formatCount(positives.length)} positive areas tied at{' '}
                  <strong>{formatCount(minPos)}</strong> records
                </span>
              ) : (
                <span>
                  Observed range: min <strong>{formatCount(minPos)}</strong>
                  {midPos !== minPos && midPos !== maxPos ? (
                    <> · median <strong>{formatCount(midPos)}</strong></>
                  ) : null}
                  {' · '}max <strong>{formatCount(maxPos)}</strong> records
                </span>
              )}
            </div>
          )}
        </div>

        <p className="count-legend__note">
          {continuousScale === 'percentile'
            ? 'Empirical mid-rank percentile of positive counts (rank order, not share of total).'
            : 'Logarithmic count (log1p(count) / log1p(max)) in the active selection.'}{' '}
          Colors rescale with filters or years—not cross-year levels, population/parking rates,
          unique incidents, or current locations.
        </p>
      </div>
    );
  }

  const buckets = heatBuckets(maxCount, steps);
  const colors = heatRamp(buckets.length, theme);

  const stops = buckets.map((upper, index) => {
    const lower = index === 0 ? 1 : buckets[index - 1] + 1;
    return {
      color: colors[index] ?? colors[colors.length - 1],
      from: lower,
      to: upper,
      label: lower === upper ? formatCount(lower) : `${formatCount(lower)}–${formatCount(upper)}`,
    };
  });

  return (
    <div className={`count-legend ${className}`.trim()}>
      <div
        className="legend legend--ramp"
        aria-label={ariaLabel ?? `${caption} scale`}
      >
        <span className="legend__caption">{caption}</span>
        {showZero ? (
          <span className="legend__item">
            <span className="matrix-legend-swatch matrix-legend-swatch--zero" aria-hidden="true" />
            <span className="legend__label">0</span>
          </span>
        ) : null}
        {stops.map((stop) => (
          <span className="legend__item" key={stop.label}>
            <span
              className="swatch swatch--block"
              style={{ background: stop.color }}
              aria-hidden="true"
            />
            <span className="legend__label">{stop.label}</span>
          </span>
        ))}
        {showUncollected ? (
          <span className="legend__item">
            <span
              className="matrix-legend-swatch matrix-legend-swatch--uncollected"
              aria-hidden="true"
            />
            <span className="legend__label">Not collected</span>
          </span>
        ) : null}
      </div>

      {sizeStops && sizeStops.length > 0 ? (
        <div className="legend legend--sizes" aria-label="Area bubble size scale">
          <span className="legend__caption">Records per area (bubble area scale)</span>
          {sizeStops.map((stop) => {
            const d = Math.max(4, Math.round(stop.radius * 2));
            return (
              <span className="legend__item legend__item--size" key={stop.count}>
                <svg
                  width={d + 4}
                  height={d + 4}
                  viewBox={`0 0 ${d + 4} ${d + 4}`}
                  aria-hidden="true"
                  className="legend__bubble-svg"
                >
                  <circle
                    cx={(d + 4) / 2}
                    cy={(d + 4) / 2}
                    r={stop.radius}
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                  />
                </svg>
                <span className="legend__label">{stop.label}</span>
              </span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
