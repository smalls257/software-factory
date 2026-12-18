import React from 'react';

/** Server-supplied URLs are data, not code: only http(s) may become a link target. */
export function isWebUrl(value: string | null | undefined): value is string {
  if (!value) return false;
  try {
    const { protocol } = new URL(value);
    return protocol === 'http:' || protocol === 'https:';
  } catch {
    return false;
  }
}

type WebLinkProps = Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href' | 'target' | 'rel'> & {
  href?: string | null;
};

/** Opens http(s) URLs in a new tab; any other value (javascript:, data:, a bare path) renders as plain text. */
export const WebLink: React.FC<WebLinkProps> = ({ href, children, ...anchorProps }) => {
  if (isWebUrl(href)) {
    return <a {...anchorProps} href={href} target="_blank" rel="noreferrer">{children}</a>;
  }
  const { className, style } = anchorProps;
  return <span className={className} style={style}>{children}</span>;
};
