import { fireEvent, screen, within } from '@testing-library/react';

/** Picks an option from a ChoiceSelect the way a user does: open the control named `label`, then
 *  press the option. Tests use this instead of fireEvent.change, which only works on a native select. */
export function chooseOption(label: string | RegExp, optionLabel: string | RegExp): void {
  const control = screen.getByRole('button', { name: label });
  fireEvent.click(control);
  const list = screen.getByRole('listbox', { name: label });
  fireEvent.mouseDown(within(list).getByRole('option', { name: optionLabel }));
}

/** Reads the visible text of every option, in order, then closes the control again. */
export function optionLabels(label: string | RegExp): string[] {
  fireEvent.click(screen.getByRole('button', { name: label }));
  const list = screen.getByRole('listbox', { name: label });
  const labels = within(list).getAllByRole('option').map((option) => option.textContent ?? '');
  fireEvent.click(screen.getByRole('button', { name: label }));
  return labels;
}
