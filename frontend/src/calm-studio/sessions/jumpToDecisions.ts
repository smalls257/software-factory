const DECISION_GROUP_ID = 'session-group-attention';

/**
 * Scrolls to the "Needs Your Decision" group. The Sessions page may not be mounted yet when
 * the caller switches shells, so wait one frame; a missing group is reported, not ignored.
 */
export function jumpToDecisions(scrollTo: (el: Element) => void = (el) => el.scrollIntoView({ block: 'start' })): void {
  requestAnimationFrame(() => {
    const group = document.getElementById(DECISION_GROUP_ID);
    if (group) scrollTo(group);
    else console.warn(`jumpToDecisions: #${DECISION_GROUP_ID} is not on the page`);
  });
}
