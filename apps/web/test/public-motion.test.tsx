import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ScrollSculpture } from '../src/components/scroll-sculpture';
import { RoutingStory } from '../src/components/routing-story';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('public motion enhancement', () => {
  it('retains the still image without motion and leaves controls available', () => {
    vi.stubGlobal('CSS', { supports: () => false });
    vi.stubGlobal('matchMedia', () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    const frame = vi.fn();
    vi.stubGlobal('requestAnimationFrame', frame);
    const { container } = render(
      <>
        <ScrollSculpture className="plate" />
        <RoutingStory compact />
      </>,
    );
    expect(container.querySelector('img')?.getAttribute('src')).toContain('routing-plate.png');
    expect(frame).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Request' }));
    expect(screen.getByRole('button', { name: 'Request' }).getAttribute('aria-pressed')).toBe(
      'true',
    );
    // These address the SVG parts by a semantic hook rather than by a styling class.
    // The classes they used to name were styling, and the styling moved to utilities.
    expect(container.querySelector('[data-part="selection"]')?.getAttribute('data-visible')).toBe(
      'false',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Response' }));
    expect(container.querySelector('[data-part="response"]')?.getAttribute('data-visible')).toBe(
      'true',
    );
    fireEvent.click(screen.getByRole('button', { name: 'All stages' }));
    expect(container.querySelector('[data-stage]')?.getAttribute('data-stage')).toBe('overview');
    expect(screen.getByText(/Illustrative sequence/)).toBeTruthy();
  });

  it('batches fallback scroll events, resets a changed motion preference and cancels on unmount', () => {
    vi.stubGlobal('CSS', { supports: () => false });
    const media = { matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() };
    vi.stubGlobal('matchMedia', () => media);
    let callback: FrameRequestCallback | undefined;
    const request = vi.fn((fn: FrameRequestCallback) => {
      callback = fn;
      return 1;
    });
    const cancel = vi.fn();
    vi.stubGlobal('requestAnimationFrame', request);
    vi.stubGlobal('cancelAnimationFrame', cancel);
    const { container, unmount } = render(
      <section>
        <ScrollSculpture className="plate" />
      </section>,
    );
    fireEvent.scroll(window);
    fireEvent.scroll(window);
    expect(request).toHaveBeenCalledTimes(1);
    callback?.(0);
    expect(container.querySelector('img')?.style.transform).toContain('scale(');
    media.matches = false;
    media.addEventListener.mock.calls[0]?.[1]();
    expect(container.querySelector('img')?.style.transform).toBe('');
    media.matches = true;
    fireEvent.scroll(window);
    unmount();
    expect(cancel).toHaveBeenCalled();
    expect(media.removeEventListener).toHaveBeenCalled();
  });

  it('does not attach a JavaScript loop where the native CSS timeline is supported', () => {
    vi.stubGlobal('CSS', { supports: () => true });
    const media = vi.fn();
    vi.stubGlobal('matchMedia', media);
    render(<ScrollSculpture className="plate" />);
    expect(media).not.toHaveBeenCalled();
  });
});
