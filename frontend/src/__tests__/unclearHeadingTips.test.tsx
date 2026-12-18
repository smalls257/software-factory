import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { HowSection } from '../components/shared/goalSubmit/HowSection';
import { WhereSection } from '../components/shared/goalSubmit/WhereSection';
import { OutputContractFields } from '../calm-studio/studio/AgentRunFields';
import { SessionPriorityGroup } from '../calm-studio/sessions/SessionPriorityGroup';

const noop = () => undefined;

describe('info tips on unclear headings', () => {
  it('explains the output contract heading to screen readers', () => {
    render(<OutputContractFields form={{ name: 'a' } as never} onPatch={noop} />);
    const tip = screen.getByRole('button', { name: 'About output contract' });
    expect(tip).toHaveAccessibleDescription(/submit tool, an output file or a JSON schema/);
  });

  it('explains the how-to-run section of the Submit Run dialog', () => {
    render(<HowSection loopRef="" loopOptions={[]} sandboxMode="Docker" engine="" engineOptions={[]} paramsJson="" keepSandboxOnFailure={false} onChangeLoopRef={noop} onChangeSandboxMode={noop} onChangeEngine={noop} onChangeParamsJson={noop} onChangeKeepSandboxOnFailure={noop} />);
    expect(screen.getByRole('button', { name: 'About how to run' })).toHaveAccessibleDescription(/sandbox mode/);
  });

  it('explains where a run happens and what an observer run is', () => {
    render(<WhereSection projects={[]} project={null} repo="" repoChoices={[]} observerMode={false} onChangeProject={noop} onChangeRepo={noop} onChangeObserverMode={noop} />);
    expect(screen.getByRole('button', { name: 'About where' })).toHaveAccessibleDescription(/read-only/);
  });

  it('explains the Needs Your Decision group', () => {
    const item = { id: 'x', runId: null, attentionId: 'a', group: 'attention' } as never;
    render(<SessionPriorityGroup groupId="attention" label="Needs Your Decision" dotClass="dot--warn" items={[item]} collapsed
      onToggleCollapse={noop} onSelectRun={noop} onApproveGate={noop} onRejectGate={noop} onAcknowledgeAttention={noop} />);
    expect(screen.getByRole('button', { name: 'About Needs Your Decision' })).toHaveAccessibleDescription(/waiting on you/);
  });
});
