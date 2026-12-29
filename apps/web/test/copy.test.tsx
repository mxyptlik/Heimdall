import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { CopyButton } from '../src/components/copy-button';
import { CodeBlock } from '../src/components/code-block';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
describe('copying', () => {
  it('copies code verbatim, including leading digits', async () => {
    const write = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText: write } });
    render(<CodeBlock code="123 + value" language="python" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy python example' }));
    await screen.findByText('Code copied to clipboard.');
    expect(write).toHaveBeenCalledWith('123 + value');
  });
  it('shows a manual-copy recovery when clipboard access fails', async () => {
    vi.stubGlobal('navigator', {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error('Denied')) },
    });
    render(<CopyButton text="test-only-secret" label="Copy secret" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy secret' }));
    expect((await screen.findByRole('status')).textContent).toContain('Select the value');
  });
});
