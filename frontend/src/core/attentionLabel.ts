/** Plain-English label for an attention event; the event name and stage id stay available as raw detail. */
const EVENT_LABELS: Readonly<Record<string, string>> = {
  attention_raised: 'Agent asked for help',
};

export function describeAttention(eventType: string, node: string | null | undefined): string {
  const label = EVENT_LABELS[eventType];
  if (!label) return `Unrecognized event: ${eventType}`;
  const stage = node && node !== 'ask_for_help' ? node : null;
  return stage ? `${label} at stage "${stage}"` : label;
}
