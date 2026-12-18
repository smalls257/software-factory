import React, { useState } from 'react';
import { TerminalPane, type TerminalPaneProps } from '../../components/shared/TerminalPane';

// Opening the tab must not spawn a sandbox process; the user opts in, because a session costs resources.
export const AssistantTerminalTab: React.FC<TerminalPaneProps> = (props) => {
  const [started, setStarted] = useState(false);
  if (started) return <div className="drawer-body assistant-terminal"><TerminalPane {...props} /></div>;
  return (
    <div className="drawer-body assistant-terminal assistant-terminal--idle">
      <p>The terminal opens an interactive shell inside the project's sandbox. It starts a session and uses resources while open.</p>
      <button type="button" className="btn btn-primary" disabled={!props.projectId} onClick={() => setStarted(true)}>Start terminal session</button>
      {!props.projectId && <p className="assistant-terminal__note">Select a project to start a terminal session.</p>}
    </div>
  );
};
