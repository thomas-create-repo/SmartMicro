import type { WorkbenchEvent } from '@/core/contracts';
import type { CourseSummary, Session } from '@/core/types';

export type WorkbenchEventContext = {
  activeSessionId: () => string | undefined;
  watermark: { current: number };
  sessionRef: { current: Session | undefined };
  acceptSession: (value: Session) => void;
  refresh: () => Promise<void>;
  updateCourse: (id: string) => Promise<void>;
  courses: CourseSummary[];
  newCourses: Set<string>;
  setWorkbench: (text: string) => void;
  setError: (text: string) => void;
};

export function applyWorkbenchEvent(event: WorkbenchEvent, ctx: WorkbenchEventContext) {
  const d = event.data as Record<string, any>;
  if (event.sessionId !== ctx.activeSessionId()) return;
  ctx.watermark.current = Math.max(ctx.watermark.current, event.seq);
  if (event.kind === 'run_started' && ctx.sessionRef.current)
    ctx.acceptSession({
      ...ctx.sessionRef.current,
      state: 'running',
      runId: d.runId,
      operation: { kind: 'agent', id: d.runId },
    });
  if (event.kind === 'question' && ctx.sessionRef.current)
    ctx.acceptSession({ ...ctx.sessionRef.current, state: 'waiting_for_user', pendingQuestion: d as any });
  if (event.kind === 'question_answered' && ctx.sessionRef.current)
    ctx.acceptSession({ ...ctx.sessionRef.current, pendingQuestion: null });
  if (event.source === 'pi' && event.kind === 'tool_execution_end' && d.toolName === 'check_scene')
    void ctx.refresh().catch((e) => ctx.setError(String(e)));
  if (event.source === 'workbench') {
    if (event.kind === 'run_started') ctx.setWorkbench('制作运行已启动');
    if (event.kind === 'course_created') {
      ctx.newCourses.add(d.stageId);
      ctx.setWorkbench(`已建立 ${d.title} · 等待页面保存`);
    }
    if (event.kind === 'course_updated')
      ctx.setWorkbench(`${d.title || d.stageId} · 已保存 ${d.sceneCount ?? 0} 页 · 版本 ${d.revision}`);
    if (event.kind === 'user_operation')
      ctx.setWorkbench(
        `${ctx.courses.find((c) => c.id === d.stageId)?.title || d.stageId || ''} · ${d.label || '手动操作'} · ${d.status}${d.segments ? ` · ${d.segments.filter((s: any) => s.status === 'ready' || s.status === 'reused').length}/${d.segments.length} 段已保存` : ''}`,
      );
    if (event.kind === 'message_submitted') ctx.setWorkbench('消息已接收，等待 SDK 开始处理');
    if (event.kind === 'run_settled')
      ctx.setWorkbench(
        d.state === 'waiting_for_user'
          ? '等待你的决定'
          : d.courses?.length
            ? `本轮执行结束 · ${d.courses.map((c: any) => `${c.title}：${(c.taskReady ?? c.ready) ? '任务完成' : `${c.outstanding.length} 项待处理`}${c.courseReady === false ? ` · 整课仍有 ${c.courseOutstandingCount ?? '其他'} 项待完善` : ''}`).join('；')}`
            : `本轮执行结束${d.outstanding?.length ? ` · ${d.outstanding.length} 项待完善` : ''}`,
      );
    if (['run_failed', 'run_cancelled', 'interrupted'].includes(event.kind))
      ctx.setWorkbench(d.error || d.message || '制作已停止，已保存成果保留');
  }
  if (['course_created', 'course_updated'].includes(event.kind) && d.stageId)
    void ctx.updateCourse(d.stageId).catch((e) => ctx.setError(String(e)));
  else if (
    ['question', 'run_settled', 'run_failed', 'run_cancelled', 'interrupted', 'user_operation'].includes(event.kind)
  )
    void ctx.refresh().catch((e) => ctx.setError(String(e)));
}
