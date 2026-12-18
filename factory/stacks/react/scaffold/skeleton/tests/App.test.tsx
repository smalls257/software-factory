import { render, screen } from '@testing-library/react';
import { App } from '../src/App';

test('shows a page heading', () => {
  render(<App />);

  expect(screen.getByRole('heading', { level: 1 })).toBeInTheDocument();
});
