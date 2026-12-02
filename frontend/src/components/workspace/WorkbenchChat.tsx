import type { TimelineNode } from '@/core/contracts';
import type { PendingMessage } from '@/core/workbench/pendingMessage';
import type { CourseSummary, Session } from '@/core/types';

import { ChatTimeline } from './ChatTimeline';

type Props = {
  courses: CourseSummary[];
  session?: Session;
  pending: PendingMessage | null;
  busy: boolean;
  input: string;
  error: string;
  timeline: {
    nodes: TimelineNode[];
    before: number | null;
    loading: boolean;
    older: () => Promise<void>;
  };
  followToken: number;
  workbench: string;
  onSelectCourse: (id: string) => void;
  onRetry: () => void;
  onDiscard: () => void;
  onInput: (text: string) => void;
  onSend: (approve?: boolean, text?: string) => void;
  onStop: () => void;
};

export function WorkbenchChat({
  courses,
  session,
  pending,
  busy,
  input,
  error,
  timeline,
  followToken,
  workbench,
  onSelectCourse,
  onRetry,
  onDiscard,
  onInput,
  onSend,
  onStop,
}: Props) {
  return (
    <>
      <div className="course-context-bar">
        <label>
          当前预览{' '}
          <select
            aria-label="当前预览课程"
            value={session?.activeStageId || ''}
            onChange={(e) => onSelectCourse(e.target.value)}
          >
            <option value="" disabled>
              尚未选择课程
            </option>
            {courses
              .filter((c) => session?.linkedStageIds.includes(c.id))
              .map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title}
                </option>
              ))}
          </select>
        </label>
        <span>直接说出课程名称与修改要求</span>
      </div>
      {pending && !busy && (
        <div className="pending-message" role="status">
          <div>
            <strong>上一条消息待确认</strong>
            <p>{pending.text || '确认课程方案'}</p>
            <small>重试会发送原消息，保留发送时的课程提示。放弃仅停止本地重试，已接收的任务仍可继续运行。</small>
          </div>
          <div>
            <button disabled={busy} onClick={onRetry}>
              重试原消息
            </button>
            <button disabled={busy} onClick={onDiscard}>
              放弃重试
            </button>
          </div>
        </div>
      )}
      <ChatTimeline
        nodes={timeline.nodes}
        session={session}
        input={input}
        onInput={onInput}
        onSend={onSend}
        onStop={onStop}
        busy={busy || !!pending}
        error={error}
        before={timeline.before}
        loading={timeline.loading}
        older={timeline.older}
        followToken={followToken}
        workbench={workbench}
      />
    </>
  );
}
