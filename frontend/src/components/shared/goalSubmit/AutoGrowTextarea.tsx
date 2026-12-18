import React, { useLayoutEffect, useRef } from 'react';

type Props = Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, 'rows'>;

// A fixed-height box forces scrolling inside it; growing with the content keeps the whole
// description visible while the dialog body does the scrolling.
export const AutoGrowTextarea: React.FC<Props> = ({ value, ...rest }) => {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  return <textarea ref={ref} value={value} {...rest} />;
};
