import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const axisTick = { fill: "var(--subtle)", fontSize: 11 };

function ChartTooltip({ active, payload, label, unit, labelFormatter }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border bg-surface px-2.5 py-1.5 text-sm shadow-md">
      <div className="text-muted">{labelFormatter ? labelFormatter(label) : label}</div>
      <div className="font-medium tabular text-fg">{Number(payload[0].value).toLocaleString()}{unit ? ` ${unit}` : ""}</div>
    </div>
  );
}

/** Single-series bar chart (magnitude). One hue, thin bars, rounded data-ends, per-bar tooltip. */
export function Bars({ data, x, y, height = 180, unit, tickFormatter, labelFormatter }: {
  data: Record<string, any>[]; x: string; y: string; height?: number; unit?: string;
  tickFormatter?: (v: any) => string; labelFormatter?: (v: any) => string;
}) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -16 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey={x} tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--border)" }} tickFormatter={tickFormatter} interval="preserveStartEnd" />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} allowDecimals={false} width={44} />
          <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<ChartTooltip unit={unit} labelFormatter={labelFormatter ?? tickFormatter} />} />
          <Bar dataKey={y} fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Single-series trend line with crosshair tooltip. */
export function Trend({ data, x, y, height = 160, domain, unit, tickFormatter }: {
  data: Record<string, any>[]; x: string; y: string; height?: number; domain?: [number, number]; unit?: string; tickFormatter?: (v: any) => string;
}) {
  return (
    <div style={{ height }} className="w-full">
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: -16 }}>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey={x} tick={axisTick} tickLine={false} axisLine={{ stroke: "var(--border)" }} tickFormatter={tickFormatter} interval="preserveStartEnd" />
          <YAxis tick={axisTick} tickLine={false} axisLine={false} domain={domain ?? ["auto", "auto"]} width={44} />
          <Tooltip cursor={{ stroke: "var(--subtle)", strokeDasharray: "3 3" }} content={<ChartTooltip unit={unit} labelFormatter={tickFormatter} />} />
          <Line type="monotone" dataKey={y} stroke="var(--series-1)" strokeWidth={2} dot={data.length < 20 ? { r: 4, strokeWidth: 2, fill: "var(--surface)" } : false} activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Horizontal labelled bars in HTML (used for languages and value scores) — labels in text ink, values direct-labelled. */
export function BarList({ items, format = (v) => v.toLocaleString(), max }: { items: { label: string; value: number; hint?: string }[]; format?: (v: number) => string; max?: number }) {
  const m = max ?? Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="space-y-2">
      {items.map((i) => (
        <div key={i.label} title={i.hint} className="grid grid-cols-[minmax(0,8rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate text-muted">{i.label}</span>
          <div className="h-2 rounded-full bg-surface-2 overflow-hidden">
            <div className="h-full rounded-full" style={{ width: `${Math.max(1.5, (i.value / m) * 100)}%`, background: "var(--series-1)" }} />
          </div>
          <span className="tabular text-right text-sm font-medium w-12">{format(i.value)}</span>
        </div>
      ))}
    </div>
  );
}

const SEQ = ["var(--seq-0)", "var(--seq-1)", "var(--seq-2)", "var(--seq-3)", "var(--seq-4)"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** GitHub-style contribution calendar: sequential single hue, quantile bins, per-cell tooltip, table fallback. */
export function ContributionHeatmap({ days, year }: { days: { date: string; count: number }[]; year: number }) {
  const [hover, setHover] = useState<{ x: number; y: number; d: { date: string; count: number } } | null>(null);
  const { weeks, bins, monthLabels } = useMemo(() => {
    const map = new Map(days.map((d) => [d.date, d.count]));
    const start = new Date(Date.UTC(year, 0, 1));
    const end = new Date(Date.UTC(year, 11, 31));
    const offset = start.getUTCDay(); // Sunday-first rows, like GitHub
    const cells: { date: string; count: number; col: number; row: number }[] = [];
    for (let d = new Date(start), i = 0; d <= end; d.setUTCDate(d.getUTCDate() + 1), i++) {
      const iso = d.toISOString().slice(0, 10);
      cells.push({ date: iso, count: map.get(iso) ?? 0, col: Math.floor((i + offset) / 7), row: (i + offset) % 7 });
    }
    const nonzero = cells.map((c) => c.count).filter((c) => c > 0).sort((a, b) => a - b);
    const q = (p: number) => nonzero[Math.min(nonzero.length - 1, Math.floor(p * nonzero.length))] ?? 1;
    const bins = nonzero.length ? [q(0.25), q(0.5), q(0.75)] : [1, 2, 3];
    const monthLabels = MONTHS.map((m, i) => {
      const first = cells.find((c) => c.date === `${year}-${String(i + 1).padStart(2, "0")}-01`);
      return { m, col: first?.col ?? 0 };
    });
    return { weeks: cells, bins, monthLabels };
  }, [days, year]);

  const level = (c: number) => (c === 0 ? 0 : c <= bins[0] ? 1 : c <= bins[1] ? 2 : c <= bins[2] ? 3 : 4);
  const cell = 11, gap = 3, left = 28, top = 16;
  const cols = Math.max(...weeks.map((w) => w.col)) + 1;
  const width = left + cols * (cell + gap);
  const height = top + 7 * (cell + gap);

  return (
    <div className="relative">
      <div className="overflow-x-auto">
        <svg width={width} height={height} role="img" aria-label={`Contribution calendar for ${year}`} className="block">
          {monthLabels.map((m) => (
            <text key={m.m} x={left + m.col * (cell + gap)} y={10} fontSize={10} fill="var(--subtle)">{m.m}</text>
          ))}
          {["Mon", "Wed", "Fri"].map((d, i) => (
            <text key={d} x={0} y={top + (i * 2 + 1) * (cell + gap) + 9} fontSize={10} fill="var(--subtle)">{d}</text>
          ))}
          {weeks.map((w) => (
            <rect
              key={w.date}
              x={left + w.col * (cell + gap)}
              y={top + w.row * (cell + gap)}
              width={cell}
              height={cell}
              rx={2}
              fill={SEQ[level(w.count)]}
              onMouseEnter={(e) => setHover({ x: (e.target as SVGRectElement).getBoundingClientRect().left, y: (e.target as SVGRectElement).getBoundingClientRect().top, d: w })}
              onMouseLeave={() => setHover(null)}
            />
          ))}
        </svg>
      </div>
      {hover && (
        <div className="fixed z-50 pointer-events-none -translate-x-1/2 -translate-y-full rounded-md border bg-surface px-2 py-1 text-sm shadow-md" style={{ left: hover.x + 5, top: hover.y - 4 }}>
          <span className="font-medium tabular">{hover.d.count} contribution{hover.d.count === 1 ? "" : "s"}</span>
          <span className="text-muted"> · {new Date(hover.d.date + "T00:00:00Z").toLocaleDateString(undefined, { timeZone: "UTC", weekday: "short", month: "short", day: "numeric" })}</span>
        </div>
      )}
      <div className="mt-2 flex items-center justify-end gap-1.5 text-sm text-subtle">
        Less
        {SEQ.map((c, i) => <span key={i} className="inline-block size-2.5 rounded-sm" style={{ background: c }} />)}
        More
      </div>
      {/* Tables ignore the 1px clip of .sr-only, so the wrapper does the clipping. */}
      <div className="sr-only">
        <table>
          <caption>Daily contributions in {year}</caption>
          <tbody>{days.filter((d) => d.count > 0).map((d) => <tr key={d.date}><td>{d.date}</td><td>{d.count}</td></tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}
