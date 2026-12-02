import { useEffect, useRef, useState } from 'react';
import type { Stage, WorkbenchEvent } from '@/core/contracts';
import { api } from '@/core/api';
import { useTimeline } from '@/core/workbench/useTimeline';
import { WorkbenchSidebar } from '@/components/workspace/WorkbenchSidebar';
import { WorkspaceShell } from '@/components/workspace/WorkspaceShell';
import { WorkbenchChat } from '@/components/workspace/WorkbenchChat';
import type { CoursePaneHandle } from '@/components/workspace/CoursePane';
import { readPane, writePane } from '@/core/workbench/coursePaneState';
import { WorkbenchCourse } from '@/components/workspace/WorkbenchCourse';
import { audioController } from '@/core/audio';
import { applyWorkbenchEvent } from '@/core/workbench/events';
import { readPendingMessage, type PendingMessage } from '@/core/workbench/pendingMessage';
import type { Capability, CourseSummary, Session, SessionSummary } from '@/core/types';
export function App() {
  const [capabilities, setCapabilities] = useState<Record<string, Capability>>({}),
    [courses, setCourses] = useState<CourseSummary[]>([]),
    [sessions, setSessions] = useState<SessionSummary[]>([]),
    [session, setSession] = useState<Session>(),
    [stage, setStage] = useState<Stage>(),
    [selected, setSelected] = useState<string | null>(null),
    [showCourse, setShowCourse] = useState(false),
    [showSidebar, setShowSidebar] = useState(() => localStorage.getItem('showSidebar') !== 'false'),
    [input, setInput] = useState(''),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [followToken, setFollowToken] = useState(0),
    [workbench, setWorkbench] = useState(''),
    [pending, setPending] = useState<PendingMessage | null>(null);
  const active = useRef<string | undefined>(undefined),
    switchVersion = useRef(0),
    coursePane = useRef<CoursePaneHandle>(null),
    stageRef = useRef<Stage | undefined>(undefined),
    sessionRef = useRef<Session | undefined>(undefined),
    draftRef = useRef(input),
    sending = useRef(false),
    watermark = useRef(0),
    manualPreview = useRef(false),
    newCourses = useRef(new Set<string>()),
    refreshVersion = useRef(0),
    courseFetchVersion = useRef(0),
    updateVersions = useRef<Record<string, number>>({}),
    navigationTail = useRef<Promise<void>>(Promise.resolve());
  draftRef.current = input;
  function acceptSession(value: Session) {
    sessionRef.current = value;
    setSession(value);
  }
  function acceptStage(value: Stage, explicit = false, auto = false) {
    if (stageRef.current?.id === value.id && stageRef.current.revision > value.revision) return;
    const pane = readPane(value.id);
    if (auto && value.scenes.length && !pane.consumed) {
      pane.consumed = true;
      pane.visible = true;
      pane.selectedSceneId = value.scenes[0].id;
    }
    if (explicit && value.scenes.length) {
      pane.visible = true;
      pane.consumed = true;
    }
    if (!value.scenes.some((s) => s.id === pane.selectedSceneId)) pane.selectedSceneId = value.scenes[0]?.id || null;
    writePane(value.id, pane);
    stageRef.current = value;
    setStage(value);
    setSelected(pane.selectedSceneId);
    setShowCourse(pane.visible && value.scenes.length > 0);
  }
  async function lists() {
    const [c, s] = await Promise.all([api<CourseSummary[]>('/api/courses'), api<SessionSummary[]>('/api/sessions')]);
    setCourses(c);
    setSessions(s);
  }
  async function load(id: string, explicit = false) {
    const version = ++switchVersion.current;
    ++refreshVersion.current;
    ++courseFetchVersion.current;
    if (active.current) localStorage.setItem('chatDraft:' + active.current, draftRef.current);
    audioController.stop();
    const value = await api<Session>(`/api/sessions/${id}`);
    const course = value.activeStageId ? await api<Stage>(`/api/courses/${value.activeStageId}`) : undefined;
    if (version !== switchVersion.current) return;
    active.current = id;
    manualPreview.current = false;
    newCourses.current.clear();
    setWorkbench(
      value.state === 'failed'
        ? '上次运行中断，已保存成果保留'
        : value.state === 'cancelled'
          ? '上次运行已停止'
          : value.state === 'waiting_for_user'
            ? '等待你回答当前问题'
            : '',
    );
    watermark.current = value.snapshotSeq || 0;
    acceptSession(value);
    setInput(localStorage.getItem('chatDraft:' + id) || '');
    localStorage.removeItem('courseReferences:' + id);
    setPending(readPendingMessage(id));
    localStorage.setItem('openmaicSession', id);
    setError('');
    if (course) acceptStage(course, explicit);
    else {
      stageRef.current = undefined;
      setStage(undefined);
      setSelected(null);
      setShowCourse(false);
    }
  }
  async function refresh() {
    const sid = active.current,
      version = switchVersion.current,
      request = ++refreshVersion.current;
    if (!sid) return;
    const value = await api<Session>(`/api/sessions/${sid}`);
    if (active.current !== sid || version !== switchVersion.current || request !== refreshVersion.current) return;
    if ((value.snapshotSeq || 0) >= watermark.current) acceptSession(value);
    if (value.activeStageId) {
      const fetch = ++courseFetchVersion.current;
      const course = await api<Stage>(`/api/courses/${value.activeStageId}`);
      if (
        active.current === sid &&
        version === switchVersion.current &&
        fetch === courseFetchVersion.current &&
        sessionRef.current?.activeStageId === course.id
      )
        acceptStage(course, false, !manualPreview.current && newCourses.current.has(course.id));
    }
    void lists().catch((e) => setError(String(e)));
  }
  async function refreshCourse(targetId?: string) {
    const sid = active.current,
      id = targetId || stageRef.current?.id,
      version = switchVersion.current;
    if (!id || !sid) throw Error('当前没有课程');
    const course = await api<Stage>(`/api/courses/${id}`);
    if (active.current === sid && version === switchVersion.current && sessionRef.current?.activeStageId === id)
      acceptStage(course);
    void lists().catch((e) => setError(String(e)));
    return course;
  }
  async function selectCourse(id: string, manual = true) {
    const sid = active.current;
    if (!sid) {
      await open(id);
      return;
    }
    const version = ++switchVersion.current;
    ++refreshVersion.current;
    ++courseFetchVersion.current;
    if (manual) manualPreview.current = true;
    audioController.stop();
    const request = navigationTail.current
      .catch(() => {})
      .then(() =>
        api<Session>(`/api/sessions/${sid}/active-course`, { method: 'PATCH', body: JSON.stringify({ stageId: id }) }),
      );
    navigationTail.current = request.then(() => {});
    const value = await request;
    const course = await api<Stage>(`/api/courses/${id}`);
    if (active.current !== sid || version !== switchVersion.current) return;
    acceptSession(value);
    acceptStage(course, manual, !manual);
    void lists().catch((e) => setError(String(e)));
  }
  async function updateCourse(id: string) {
    const sid = active.current,
      version = switchVersion.current,
      fetch = (updateVersions.current[id] || 0) + 1;
    updateVersions.current[id] = fetch;
    if (!sid) return;
    const course = await api<Stage>(`/api/courses/${id}`);
    if (sid !== active.current || version !== switchVersion.current || fetch !== updateVersions.current[id]) return;
    if (!manualPreview.current && newCourses.current.has(id) && course.scenes.length && !readPane(id).consumed) {
      requestNavigation(() => {
        if (!manualPreview.current) void selectCourse(id, false).catch((e) => setError(String(e)));
      });
    } else if (sessionRef.current?.activeStageId === id)
      acceptStage(course, false, !manualPreview.current && newCourses.current.has(id));
    void refresh().catch((e) => setError(String(e)));
  }
  function event(value: WorkbenchEvent) {
    applyWorkbenchEvent(value, {
      activeSessionId: () => active.current,
      watermark,
      sessionRef,
      acceptSession,
      refresh,
      updateCourse,
      courses,
      newCourses: newCourses.current,
      setWorkbench,
      setError,
    });
  }
  const timeline = useTimeline(session?.id, event, setError);
  useEffect(() => {
    void api<Record<string, Capability>>('/api/capabilities')
      .then(setCapabilities)
      .catch((e) => setError(String(e)));
    void lists().catch((e) => setError(String(e)));
    const id = localStorage.getItem('openmaicSession');
    if (id)
      void load(id).catch((e) => {
        localStorage.removeItem('openmaicSession');
        setError(String(e));
      });
    return () => audioController.stop();
  }, []);
  function requestNavigation(action: () => void) {
    if (coursePane.current) coursePane.current.requestNavigation(action);
    else action();
  }
  function changeInput(text: string) {
    setInput(text);
    if (active.current) localStorage.setItem('chatDraft:' + active.current, text);
  }
  async function open(stageId?: string) {
    try {
      const value = await api<Session>('/api/sessions', { method: 'POST', body: JSON.stringify({ stageId }) });
      await load(value.id, !!stageId);
      await lists();
    } catch (e) {
      setError(String(e));
    }
  }
  async function send(approve = false, option?: string, retry?: PendingMessage) {
    const text = retry?.text ?? option ?? input;
    if ((!text.trim() && !approve && !retry?.approve) || sending.current) return;
    if (!retry && active.current && readPendingMessage(active.current)) {
      setError('上一条消息的发送状态尚未确认，请先重试原消息或放弃重试。');
      return;
    }
    sending.current = true;
    setBusy(true);
    setError('');
    const preview = stageRef.current?.id || null;
    manualPreview.current = false;
    newCourses.current.clear();
    try {
      let sid = active.current;
      if (!sid) {
        const value = await api<Session>('/api/sessions', { method: 'POST', body: '{}' });
        sid = value.id;
        await load(sid);
      }
      const question = sessionRef.current?.pendingQuestion,
        storageKey = 'pendingMessage:' + sid;
      const message: PendingMessage = retry ?? {
        messageId: crypto.randomUUID(),
        text,
        questionId: question?.id,
        planVersion: question?.planVersion,
        approve,
        stageId: preview,
      };
      localStorage.setItem(storageKey, JSON.stringify(message));
      if (active.current === sid) setPending(message);
      await api(`/api/sessions/${sid}/messages`, { method: 'POST', body: JSON.stringify(message) });
      localStorage.removeItem(storageKey);
      if (active.current === sid) {
        setPending(null);
        if (!retry || draftRef.current === text) changeInput('');
        setFollowToken((t) => t + 1);
        await refresh();
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
      sending.current = false;
    }
  }
  function discardPending() {
    if (!active.current) return;
    localStorage.removeItem('pendingMessage:' + active.current);
    setPending(null);
    setError('');
  }
  function choose(id: string) {
    if (!stageRef.current) return;
    manualPreview.current = true;
    const pane = readPane(stageRef.current.id);
    pane.selectedSceneId = id;
    writePane(stageRef.current.id, pane);
    setSelected(id);
  }
  function toggleCourse() {
    manualPreview.current = true;
    if (!stage?.scenes.length) {
      setError('第一张有效页面保存后才会显示课件。');
      return;
    }
    const pane = readPane(stage.id);
    pane.visible = !showCourse;
    pane.consumed = true;
    writePane(stage.id, pane);
    setShowCourse(pane.visible);
    if (!pane.visible) audioController.stop();
  }
  function saved(value: Stage) {
    if (value.id === sessionRef.current?.activeStageId) acceptStage(value);
    void lists().catch((e) => setError(String(e)));
  }
  return (
    <WorkspaceShell
      showCourse={showCourse}
      showSidebar={showSidebar}
      onToggleCourse={toggleCourse}
      onToggleSidebar={() => {
        setShowSidebar(!showSidebar);
        localStorage.setItem('showSidebar', String(!showSidebar));
      }}
      sidebar={
        <WorkbenchSidebar
          sessions={sessions}
          courses={courses}
          capabilities={capabilities}
          current={session?.id}
          activeCourse={session?.activeStageId}
          linked={session?.linkedStageIds || []}
          onNew={() => requestNavigation(() => void open())}
          onSession={(id) => requestNavigation(() => void load(id))}
          onCourse={(id) => requestNavigation(() => void selectCourse(id).catch((e) => setError(String(e))))}
          onCollapse={() => {
            setShowSidebar(false);
            localStorage.setItem('showSidebar', 'false');
          }}
        />
      }
      chat={
        <WorkbenchChat
          courses={courses}
          session={session}
          pending={pending}
          busy={busy}
          input={input}
          error={error}
          timeline={timeline}
          followToken={followToken}
          workbench={workbench}
          onSelectCourse={(value) =>
            requestNavigation(() => void selectCourse(value).catch((e) => setError(String(e))))
          }
          onRetry={() => void send(false, undefined, pending ?? undefined)}
          onDiscard={discardPending}
          onInput={changeInput}
          onSend={(approve, text) => void send(approve, text)}
          onStop={() =>
            session?.runId &&
            void api(`/api/runs/${session.runId}/cancel`, { method: 'POST', body: '{}' }).catch((e) =>
              setError(String(e)),
            )
          }
        />
      }
      course={
        <WorkbenchCourse
          ref={coursePane}
          stage={stage}
          session={session}
          selected={selected}
          onSelect={choose}
          onSaved={saved}
          onRefresh={() => refreshCourse(stage?.id)}
          onError={setError}
        />
      }
    />
  );
}
