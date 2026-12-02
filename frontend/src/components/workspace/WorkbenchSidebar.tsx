import type { Capability, CourseSummary, SessionSummary } from '@/core/types';

import { SessionSidebar } from './SessionSidebar';

type Props = {
  sessions: SessionSummary[];
  courses: CourseSummary[];
  capabilities: Record<string, Capability>;
  current?: string;
  activeCourse?: string | null;
  linked: string[];
  onNew: () => void;
  onSession: (id: string) => void;
  onCourse: (id: string) => void;
  onCollapse: () => void;
};

export function WorkbenchSidebar({
  sessions,
  courses,
  capabilities,
  current,
  activeCourse,
  linked,
  onNew,
  onSession,
  onCourse,
  onCollapse,
}: Props) {
  return (
    <SessionSidebar
      sessions={sessions}
      courses={courses}
      capabilities={capabilities}
      current={current}
      activeCourse={activeCourse}
      linked={linked}
      onNew={onNew}
      onSession={onSession}
      onCourse={onCourse}
      onCollapse={onCollapse}
    />
  );
}
