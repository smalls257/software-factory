import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { WebLink, isWebUrl } from '../WebLink';

describe('isWebUrl', () => {
  it.each(['https://github.com/o/r/pull/1', 'http://localhost:3002/trace/x'])('accepts %s', (url) => {
    expect(isWebUrl(url)).toBe(true);
  });

  it.each(['javascript:alert(1)', 'JaVaScRiPt:alert(1)', ' javascript:alert(1)', 'data:text/html,x', 'vbscript:x', 'file:///etc/passwd', '/relative', '', null, undefined])(
    'rejects %s',
    (url) => {
      expect(isWebUrl(url)).toBe(false);
    },
  );
});

describe('WebLink', () => {
  it('renders an https URL as a new-tab link', () => {
    render(<WebLink href="https://github.com/o/r/pull/1">PR</WebLink>);
    const link = screen.getByRole('link', { name: 'PR' });
    expect(link.getAttribute('href')).toBe('https://github.com/o/r/pull/1');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noreferrer');
  });

  it('renders a javascript: URL as text, not a link', () => {
    render(<WebLink href="javascript:alert(1)" className="mono">PR</WebLink>);
    expect(screen.queryByRole('link')).toBeNull();
    expect(screen.getByText('PR').className).toBe('mono');
  });
});
