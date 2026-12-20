// Redacted telemetry (T049). Metrics are a closed catalog: names, types, and
// label keys are declared up front, and anything else throws. Label *values*
// are limited to fixed vocabularies supplied by call sites (route templates,
// status classes, outcomes) — never tenant ids, model ids, prompts, keys, or
// free-form text — so a metric cannot leak request content by construction.
// Rendering is Prometheus text format; process gauges are read at render time.
import { performance } from 'node:perf_hooks';

export type MetricType = 'counter' | 'histogram' | 'gauge';

export interface MetricSpec {
  readonly name: string;
  readonly type: MetricType;
  readonly help: string;
  readonly labelKeys: readonly string[];
  /** Allowed values per label key; values outside the set are rejected. */
  readonly labelValues: Readonly<Record<string, readonly string[]>>;
  /** Histogram bucket upper bounds in milliseconds. */
  readonly bucketsMs?: readonly number[];
}

export const METRIC_CATALOG: readonly MetricSpec[] = [
  {
    name: 'heimdall_build_info',
    type: 'gauge',
    help: 'Build information; the value is always 1.',
    labelKeys: ['version'],
    labelValues: { version: ['1'] },
  },
  {
    name: 'heimdall_providers_configured',
    type: 'gauge',
    help: 'Number of completion providers wired at startup (no labels: ids stay out of telemetry).',
    labelKeys: [],
    labelValues: {},
  },
  {
    name: 'heimdall_http_requests_total',
    type: 'counter',
    help: 'HTTP requests by route template, method, and status class.',
    labelKeys: ['route', 'method', 'status_class'],
    labelValues: {
      method: ['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS', 'HEAD'],
      status_class: ['2xx', '3xx', '4xx', '5xx'],
      // Route templates are declared by the server; values are validated at
      // the call site against the registered route list.
      route: [],
    },
  },
  {
    name: 'heimdall_http_request_duration_ms',
    type: 'histogram',
    help: 'HTTP request duration in milliseconds by route template.',
    labelKeys: ['route'],
    labelValues: { route: [] },
    bucketsMs: [5, 10, 25, 50, 100, 250, 500, 1000, 2500],
  },
  {
    name: 'heimdall_readiness_checks_total',
    type: 'counter',
    help: 'Readiness probes by result.',
    labelKeys: ['result'],
    labelValues: { result: ['ready', 'not_ready'] },
  },
  {
    name: 'heimdall_shutdown_total',
    type: 'counter',
    help: 'Shutdown attempts by outcome.',
    labelKeys: ['outcome'],
    labelValues: { outcome: ['drained', 'forced', 'signal'] },
  },
  {
    name: 'heimdall_catalog_lease_total',
    type: 'counter',
    help: 'Catalog maintenance lease operations by result.',
    labelKeys: ['operation', 'result'],
    labelValues: {
      operation: ['acquire', 'release'],
      result: ['ok', 'held', 'failed'],
    },
  },
  {
    name: 'heimdall_candidates_unresolved_total',
    type: 'counter',
    help: 'Catalog records without resolvable cost/quality inputs (never guessed).',
    labelKeys: [],
    labelValues: {},
  },
  {
    name: 'heimdall_candidates_resolved_total',
    type: 'counter',
    help: 'Catalog records resolved for ranking, by the kind of evidence behind the numbers.',
    labelKeys: ['evidence'],
    labelValues: { evidence: ['measured', 'prior', 'mixed', 'fixture'] },
  },
];

interface HistogramState {
  readonly counts: number[];
  sum: number;
  count: number;
}

interface Series {
  readonly labels: Readonly<Record<string, string>>;
  value: number;
  histogram?: HistogramState;
}

export interface MetricsRegistry {
  /** Increment a counter by name with validated labels. */
  increment(name: string, labels?: Record<string, string>, amount?: number): void;
  /** Observe a millisecond duration into a histogram. */
  observeMs(name: string, valueMs: number, labels?: Record<string, string>): void;
  /** Set a gauge (build info uses this once at startup). */
  setGauge(name: string, value: number, labels?: Record<string, string>): void;
  /** Render Prometheus text format, including process gauges. */
  render(): string;
  /** Test helper: current counter value for exact series. */
  value(name: string, labels?: Record<string, string>): number;
}

function specFor(name: string): MetricSpec {
  const spec = METRIC_CATALOG.find((entry) => entry.name === name);
  if (!spec) throw new Error(`metric ${JSON.stringify(name)} is not in the catalog`);
  return spec;
}

function labelKey(labels: Readonly<Record<string, string>>): string {
  return Object.entries(labels)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([key, value]) => `${key}=${JSON.stringify(value)}`)
    .join(',');
}

function validateLabels(spec: MetricSpec, labels: Readonly<Record<string, string>>): void {
  for (const key of Object.keys(labels)) {
    if (!spec.labelKeys.includes(key)) {
      throw new Error(`metric ${spec.name} does not allow label ${JSON.stringify(key)}`);
    }
  }
  for (const key of spec.labelKeys) {
    const value = labels[key];
    if (value === undefined)
      throw new Error(`metric ${spec.name} requires label ${JSON.stringify(key)}`);
    const allowed = spec.labelValues[key] ?? [];
    if (allowed.length > 0 && !allowed.includes(value)) {
      throw new Error(
        `metric ${spec.name} label ${key}=${JSON.stringify(value)} is outside the allowed set`,
      );
    }
  }
}

/** Create an isolated registry. */
export function createMetricsRegistry(): MetricsRegistry {
  const series = new Map<string, Map<string, Series>>();

  function bucketFor(name: string, labels: Record<string, string>): Series {
    const spec = specFor(name);
    validateLabels(spec, labels);
    const byLabels = series.get(name) ?? new Map<string, Series>();
    series.set(name, byLabels);
    const key = labelKey(labels);
    let entry = byLabels.get(key);
    if (!entry) {
      entry = {
        labels: { ...labels },
        value: 0,
        ...(spec.type === 'histogram'
          ? {
              histogram: {
                counts: new Array((spec.bucketsMs ?? []).length + 1).fill(0) as number[],
                sum: 0,
                count: 0,
              },
            }
          : {}),
      };
      byLabels.set(key, entry);
    }
    return entry;
  }

  return {
    increment(name, labels = {}, amount = 1) {
      const spec = specFor(name);
      if (spec.type !== 'counter') throw new Error(`metric ${name} is not a counter`);
      bucketFor(name, labels).value += amount;
    },
    observeMs(name, valueMs, labels = {}) {
      const spec = specFor(name);
      if (spec.type !== 'histogram') throw new Error(`metric ${name} is not a histogram`);
      const entry = bucketFor(name, labels);
      const buckets = spec.bucketsMs ?? [];
      const histogram = entry.histogram;
      if (!histogram) throw new Error(`metric ${name} is missing histogram state`);
      let index = buckets.findIndex((bound) => valueMs <= bound);
      if (index === -1) index = buckets.length;
      histogram.counts[index] = (histogram.counts[index] ?? 0) + 1;
      histogram.sum += valueMs;
      histogram.count += 1;
    },
    setGauge(name, value, labels = {}) {
      const spec = specFor(name);
      if (spec.type !== 'gauge') throw new Error(`metric ${name} is not a gauge`);
      bucketFor(name, labels).value = value;
    },
    value(name, labels = {}) {
      const entry = series.get(name)?.get(labelKey(labels));
      return entry?.value ?? 0;
    },
    render() {
      const lines: string[] = [];
      for (const spec of METRIC_CATALOG) {
        const byLabels = series.get(spec.name);
        if (!byLabels || byLabels.size === 0) continue;
        lines.push(`# HELP ${spec.name} ${spec.help}`);
        lines.push(`# TYPE ${spec.name} ${spec.type}`);
        for (const entry of byLabels.values()) {
          const labels = Object.entries(entry.labels)
            .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
            .map(([key, value]) => `${key}="${value}"`)
            .join(',');
          const suffix = labels === '' ? '' : `{${labels}}`;
          if (spec.type === 'histogram' && entry.histogram) {
            const buckets = spec.bucketsMs ?? [];
            let cumulative = 0;
            buckets.forEach((bound, index) => {
              cumulative += entry.histogram?.counts[index] ?? 0;
              const bucketLabels = labels === '' ? `le="${bound}"` : `${labels},le="${bound}"`;
              lines.push(`${spec.name}_bucket{${bucketLabels}} ${cumulative}`);
            });
            cumulative += entry.histogram.counts[buckets.length] ?? 0;
            const infLabels = labels === '' ? 'le="+Inf"' : `${labels},le="+Inf"`;
            lines.push(`${spec.name}_bucket{${infLabels}} ${cumulative}`);
            lines.push(`${spec.name}_sum${suffix} ${entry.histogram.sum}`);
            lines.push(`${spec.name}_count${suffix} ${entry.histogram.count}`);
          } else {
            lines.push(`${spec.name}${suffix} ${entry.value}`);
          }
        }
      }
      // Process gauges are read at render time and carry no request data.
      lines.push('# HELP heimdall_process_uptime_seconds Process uptime in seconds.');
      lines.push('# TYPE heimdall_process_uptime_seconds gauge');
      lines.push(`heimdall_process_uptime_seconds ${performance.now() / 1000}`);
      lines.push('# HELP heimdall_process_heap_used_bytes Process heap used in bytes.');
      lines.push('# TYPE heimdall_process_heap_used_bytes gauge');
      lines.push(`heimdall_process_heap_used_bytes ${process.memoryUsage().heapUsed}`);
      return `${lines.join('\n')}\n`;
    },
  };
}
