import { forwardRef } from 'react';

import type { Stage } from '@/core/contracts';
import type { Session } from '@/core/types';

import { CoursePane, type CoursePaneHandle } from './CoursePane';

type Props = {
  stage?: Stage;
  session?: Session;
  selected: string | null;
  onSelect: (id: string) => void;
  onSaved: (stage: Stage) => void;
  onRefresh: () => Promise<Stage>;
  onError: (message: string) => void;
};

export const WorkbenchCourse = forwardRef<CoursePaneHandle, Props>(function WorkbenchCourse(
  { stage, session, selected, onSelect, onSaved, onRefresh, onError },
  ref,
) {
  return (
    <CoursePane
      key={stage?.id || 'empty'}
      ref={ref}
      stage={stage}
      session={session}
      selected={selected}
      onSelect={onSelect}
      onSaved={onSaved}
      onRefresh={onRefresh}
      onError={onError}
    />
  );
});
