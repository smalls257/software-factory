import React from 'react';
import { X } from 'lucide-react';
import { HowSection } from './goalSubmit/HowSection';
import { WhatSection } from './goalSubmit/WhatSection';
import { WhereSection } from './goalSubmit/WhereSection';
import { useGoalSubmitForm } from './goalSubmit/useGoalSubmitForm';

export const GoalSubmitModal: React.FC = () => {
  const form = useGoalSubmitForm();
  const { values, setters } = form;
  if (!form.open) return null;

  return (
    <div className="fc-modal-backdrop fc-modal-backdrop--roomy" role="dialog" aria-modal="true" aria-label="Submit run">
      <form className="fc-modal fc-modal--wide" autoComplete="off" onSubmit={(e) => { e.preventDefault(); void form.submit(); }}>
        <div className="fc-modal__head">
          <h3>Submit Run {form.project ? `— ${form.project.name}` : ''}</h3>
          <button type="button" className="fc-icon-btn" aria-label="Close modal" onClick={form.close}><X size={15} /></button>
        </div>
        <div className="fc-modal__body">
          {form.shownError && <div className="fc-form-error">{form.shownError}</div>}
          <WhatSection
            issues={form.issues} selectedIssue={form.selectedIssue} taskText={values.taskText}
            onSelectIssue={form.selectIssue} onChangeTaskText={setters.setTaskText}
          />
          <WhereSection
            projects={form.projects} project={form.project} repo={values.repo} repoChoices={form.repoChoices}
            observerMode={values.observerMode} onChangeProject={setters.changeProject}
            onChangeRepo={setters.setRepo} onChangeObserverMode={setters.setObserverMode}
          />
          <HowSection
            loopRef={values.loopRef} loopOptions={form.loopOptions} sandboxMode={values.sandboxMode} engine={values.engine} engineOptions={form.engineOptions} paramsJson={values.paramsJson} keepSandboxOnFailure={values.keepSandboxOnFailure}
            onChangeLoopRef={setters.setLoopRef} onChangeSandboxMode={setters.setSandboxMode} onChangeEngine={setters.setEngine} onChangeParamsJson={setters.setParamsJson} onChangeKeepSandboxOnFailure={setters.setKeepSandboxOnFailure}
          />
        </div>
        <div className="fc-modal__footer">
          <button type="button" className="fc-btn" onClick={form.close}>Cancel</button>
          <button type="submit" className="fc-btn fc-btn--primary">Submit Run</button>
        </div>
      </form>
    </div>
  );
};
