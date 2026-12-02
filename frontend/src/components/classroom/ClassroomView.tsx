import type { MutableRefObject, RefObject } from 'react';

import type { ClassroomEvent, ClassroomSession, PlaybackCursor, Stage } from '@/core/contracts';

import type { Grade, PlayerHandle } from '@/core/classroom/playerTypes';

import { DialogueHistory } from './DialogueHistory';
import { Player } from './Player';

const STATES: Record<string, string> = {
  paused: '等待开始',
  lecture: '正在讲课',
  discussion_prompt: '等待参与讨论',
  running: '角色正在回答',
  waiting_user: '等待你的追问',
  waiting_lesson: '话题已结束 · 等待继续讲课',
  waiting_tool: '等待演示反馈',
  waiting_audio: '正在准备或播放语音',
  audio_error: '语音需要处理',
  interrupted: '课堂已暂停',
  version_conflict: '课件已更新',
};

export type ExitPrompt = {
  label: string;
  dialogueId: string | null;
  generation: number;
  resolve: (answer: boolean) => void;
};

type PlaybackControl = { label: string; disabled?: boolean; onClick: () => void };

type Props = {
  tab: 'course' | 'chat';
  setTab: (tab: 'course' | 'chat') => void;
  session?: ClassroomSession;
  stage: Stage;
  player: RefObject<PlayerHandle | null>;
  playerEpoch: number;
  sceneId?: string;
  navigate: (sceneId: string, autoplay?: boolean) => boolean;
  grade?: Grade;
  busy: boolean;
  playbackControl?: PlaybackControl;
  progress: (cursor: PlaybackCursor, markerId?: string, origin?: ClassroomSession) => Promise<void>;
  start: (replay?: boolean) => Promise<void>;
  pause: () => Promise<void>;
  currentRole?: string | null;
  events: ClassroomEvent[];
  view: RefObject<HTMLDivElement | null>;
  following: MutableRefObject<boolean>;
  onEndDialogue: (dialogueId: string) => Promise<void>;
  participate: () => Promise<void>;
  skipDiscussion: () => Promise<void>;
  audioChoice: (kind: 'retry_audio' | 'text_only') => Promise<void>;
  controlReady: MutableRefObject<boolean>;
  executed: MutableRefObject<Set<string>>;
  command: (kind: string, extra?: Record<string, unknown>) => Promise<unknown>;
  reportError: (message: string) => void;
  input: string;
  setInput: (value: string) => void;
  ask: () => Promise<void>;
  error: string;
  close: () => Promise<void>;
  exitPrompt?: ExitPrompt;
};

export function ClassroomView({
  tab,
  setTab,
  session,
  stage,
  player,
  playerEpoch,
  sceneId,
  navigate,
  grade,
  busy,
  playbackControl,
  progress,
  start,
  pause,
  currentRole,
  events,
  view,
  following,
  onEndDialogue,
  participate,
  skipDiscussion,
  audioChoice,
  controlReady,
  executed,
  command,
  reportError,
  input,
  setInput,
  ask,
  error,
  close,
  exitPrompt,
}: Props) {
  return (
    <section className={`classroom-overlay tab-${tab}`} role="dialog" aria-modal="true" aria-label="互动课堂">
      <header className="classroom-header">
        <div>
          <small>互动课堂 · {STATES[session?.state || 'paused']}</small>
          <h2>{session?.stage.title || stage.title}</h2>
        </div>
        <div className="classroom-header-actions">
          <button className="classroom-mobile-tab" aria-pressed={tab === 'course'} onClick={() => setTab('course')}>
            课件
          </button>
          <button className="classroom-mobile-tab" aria-pressed={tab === 'chat'} onClick={() => setTab('chat')}>
            对话
          </button>
          <button onClick={() => void close()}>返回制作</button>
        </div>
      </header>
      <div className="classroom-body">
        <main className="classroom-course">
          {session && (
            <Player
              ref={player}
              key={`${session.id}:${playerEpoch}`}
              stage={session.stage}
              selectedSceneId={sceneId || stage.scenes[0]?.id || ''}
              onSelect={navigate}
              learning={{
                id: session.id,
                consumed: session.consumedDiscussions,
                grade,
                busy,
                control: playbackControl,
                onProgress: (cursor, markerId) => progress(cursor, markerId, session),
                onPlay: (replay) => void start(replay),
                onPause: () => void pause(),
              }}
            />
          )}
        </main>
        <aside className="classroom-chat">
          <div className="classroom-chat-heading">
            <strong>对话</strong>
            <small>老师和同学 · 课堂互动</small>
          </div>
          <div className="classroom-roles">
            {session?.roles.map((r, i) => (
              <div
                key={r.id}
                title={r.description}
                className={`classroom-role ${r.id === currentRole && session.state === 'running' ? 'speaking' : ''}`}
              >
                <span>{['师', '问', '记', '思'][i]}</span>
                <strong>{r.name}</strong>
              </div>
            ))}
          </div>
          <div
            className="classroom-transcript"
            tabIndex={0}
            aria-label="课堂对话记录"
            ref={view}
            onScroll={() => {
              const v = view.current;
              if (v) following.current = v.scrollHeight - v.scrollTop - v.clientHeight < 90;
            }}
          >
            <DialogueHistory
              stageId={stage.id}
              activeId={session?.activeDialogueId || null}
              events={events}
              busy={busy}
              onEnd={(did) => void onEndDialogue(did)}
            />
          </div>
          {(error || session?.error) && (
            <p className="error" role="alert">
              {error || session?.error}
            </p>
          )}
          {session?.state === 'discussion_prompt' && (
            <section className="classroom-decision">
              <strong>{String((session.pending?.marker as any)?.topic || '一起讨论')}</strong>
              <div>
                <button className="primary" disabled={busy} onClick={() => void participate()}>
                  参与讨论
                </button>
                <button disabled={busy} onClick={() => void skipDiscussion()}>
                  跳过
                </button>
              </div>
            </section>
          )}
          {session?.state === 'audio_error' && (
            <div className="classroom-decision">
              <button disabled={busy} onClick={() => void audioChoice('retry_audio')}>
                重试语音
              </button>
              <button disabled={busy} onClick={() => void audioChoice('text_only')}>
                仅文字继续本段
              </button>
            </div>
          )}
          {(session?.state === 'interrupted' ||
            (!controlReady.current &&
              ['waiting_tool', 'waiting_audio', 'audio_error', 'waiting_user'].includes(session?.state || ''))) && (
            <button
              disabled={busy}
              onClick={() => {
                executed.current.clear();
                void player.current
                  ?.capture(true)
                  .then((cursor) => command('resume_interaction', { cursor }))
                  .catch((e) => reportError(String(e)));
              }}
            >
              恢复互动（不重复已完成操作）
            </button>
          )}
          <form
            className="classroom-input"
            onSubmit={(e) => {
              e.preventDefault();
              void ask();
            }}
          >
            <textarea
              aria-label="课堂提问"
              placeholder="向老师提问，或参与讨论…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void ask();
                }
              }}
            />
            <button className="primary" disabled={busy || !session || !input.trim()} type="submit">
              发送
            </button>
          </form>
        </aside>
      </div>
      {exitPrompt && (
        <div className="classroom-confirm-backdrop">
          <section
            className="classroom-confirm"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="classroom-confirm-title"
          >
            <h3 id="classroom-confirm-title">结束当前互动后{exitPrompt.label}？</h3>
            <p>当前问答或待参与讨论将结束，已发生的对话保留。取消会留在当前页，互动继续。</p>
            <div>
              <button autoFocus onClick={() => exitPrompt.resolve(false)}>
                取消
              </button>
              <button className="primary" onClick={() => exitPrompt.resolve(true)}>
                结束互动后{exitPrompt.label}
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
