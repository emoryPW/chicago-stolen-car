import type { ResolvedTheme } from '../hooks/useTheme';
import type { ClusterSizeStop } from '../lib/geo';
import { formatCount } from '../lib/format';
import { heatBuckets, heatRamp } from '../lib/palette';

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
}

/**
 * Reusable sequential quantitative count legend for map areas, count grids, and calendar matrix.
 * Uses validated lake-blue palette steps across light and dark modes. Always says "records", never "risk".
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
}: CountLegendProps) {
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
