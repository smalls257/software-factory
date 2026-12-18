import { describe, expect, it } from 'vitest';
import type { FactoryTask } from '../../../core/executionTypes';
import { findUnstartedFailedTasks } from '../UnstartedFailedTasksCard';

const task = (over: Partial<FactoryTask>): FactoryTask => ({
  id: 't1', title: 'task', description: '', repo: 'me/app', priority: 'Normal', status: 'Failed',
  createdAt: '', updatedAt: '', createdBy: 'me', projectId: 'p1', ...over,
} as FactoryTask);

// Requeue-after-a-fix is the common case: the task has an older run AND a fresh start failure.
describe('findUnstartedFailedTasks', () => {
  it('lists a Failed task with a reason even when it has an older run', () => {
    const requeued = task({ failureReason: 'PinUnresolved: declares no model' });
    expect(findUnstartedFailedTasks([requeued], 'p1')).toEqual([requeued]);
  });

  it('omits a Failed task with no reason: its run explains it', () => {
    expect(findUnstartedFailedTasks([task({ failureReason: null })], 'p1')).toEqual([]);
  });

  it('omits non-Failed tasks and other projects', () => {
    const queued = task({ status: 'Queued', failureReason: 'stale' });
    const elsewhere = task({ id: 't2', projectId: 'p2', failureReason: 'x' });
    expect(findUnstartedFailedTasks([queued, elsewhere], 'p1')).toEqual([]);
  });
});
