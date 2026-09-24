// T049 telemetry tests: the metric catalog is closed (unknown names, label
// keys, and label values throw), rendering is Prometheus text, and labels can
// only carry declared static vocabularies — never tenant ids, prompts, or keys.
import { describe, expect, it } from 'vitest';
import { createMetricsRegistry, METRIC_CATALOG } from '../src/platform/metrics.js';

describe('metrics registry', () => {
  it('rejects unknown metrics, labels, and out-of-vocabulary values', () => {
    const metrics = createMetricsRegistry();
    expect(() => metrics.increment('heimdall_tenant_id')).toThrow(/not in the catalog/);
    expect(() =>
      metrics.increment('heimdall_http_requests_total', {
        route: '/v1/routes',
        method: 'POST',
        status_class: '2xx',
        tenant: 'ten_secret000001',
      }),
    ).toThrow(/does not allow label "tenant"/);
    expect(() =>
      metrics.increment('heimdall_http_requests_total', {
        route: '/v1/routes',
        method: 'POST',
        status_class: 'teapot',
      }),
    ).toThrow(/outside the allowed set/);
    expect(() =>
      metrics.observeMs('heimdall_http_requests_total', 5, { route: '/v1/routes' }),
    ).toThrow(/not a histogram/);
    expect(() => metrics.increment('heimdall_http_request_duration_ms')).toThrow(/not a counter/);
  });

  it('renders Prometheus text with cumulative histogram buckets', () => {
    const metrics = createMetricsRegistry();
    metrics.setGauge('heimdall_build_info', 1, { version: '1' });
    metrics.increment('heimdall_http_requests_total', {
      route: '/v1/routes',
      method: 'POST',
      status_class: '2xx',
    });
    metrics.increment('heimdall_http_requests_total', {
      route: '/v1/routes',
      method: 'POST',
      status_class: '4xx',
    });
    metrics.observeMs('heimdall_http_request_duration_ms', 7, { route: '/v1/routes' });
    metrics.observeMs('heimdall_http_request_duration_ms', 300, { route: '/v1/routes' });

    const text = metrics.render();
    expect(text).toContain('# TYPE heimdall_http_requests_total counter');
    expect(text).toContain(
      'heimdall_http_requests_total{method="POST",route="/v1/routes",status_class="2xx"} 1',
    );
    expect(text).toContain('# TYPE heimdall_http_request_duration_ms histogram');
    // Cumulative buckets: 7 ms lands in le="10", 300 ms in le="500".
    expect(text).toContain(
      'heimdall_http_request_duration_ms_bucket{route="/v1/routes",le="10"} 1',
    );
    expect(text).toContain(
      'heimdall_http_request_duration_ms_bucket{route="/v1/routes",le="500"} 2',
    );
    expect(text).toContain('heimdall_http_request_duration_ms_count{route="/v1/routes"} 2');
    expect(text).toContain('heimdall_http_request_duration_ms_sum{route="/v1/routes"} 307');
    expect(text).toContain('heimdall_process_uptime_seconds');
    expect(text).toContain('heimdall_process_heap_used_bytes');
  });

  it('keeps every catalog label key static and small', () => {
    for (const spec of METRIC_CATALOG) {
      expect(spec.help.length).toBeGreaterThan(0);
      for (const key of spec.labelKeys) {
        // Label keys are fixed identifiers; values are constrained by the
        // catalog (route values come from registered templates only).
        expect(key).toMatch(/^[a-z_]+$/);
      }
    }
    expect(createMetricsRegistry().value('heimdall_http_requests_total')).toBe(0);
  });
});
