import { useLayoutEffect, useRef, useState } from 'react';
import { Streamdown } from 'streamdown';
import { createMathPlugin } from '@streamdown/math';
const math = createMathPlugin({ singleDollarTextMath: true });
import { useStickToBottom } from 'use-stick-to-bottom';
import type { TimelineNode } from '@/core/contracts';
import type { Session } from '@/core/types';
import { statusNames } from '@/core/types';
import { Icon } from '@/components/ui/Icon';
import { ToolCard } from '@/components/ui/ToolCard';
import { QuestionCard } from '@/components/workspace/QuestionCard';
import { ReasoningCard } from '@/components/workspace/ReasoningCard';
import { ToolGroup } from '@/components/workspace/ToolGroup';
import { SkillComposer } from '@/components/workspace/SkillComposer';
export function ChatTimeline({
  nodes,
  session,
  input,
  onInput,
  onSend,
  onStop,
  busy,
  error,
  before,
  loading,
  older,
  followToken,
  workbench,
}: {
  workbench?: string;
  nodes: TimelineNode[];
  session?: Session;
  input: string;
  onInput: (text: string) => void;
  onSend: (approve?: boolean, text?: string) => void;
  onStop: () => void;
  busy: boolean;
  error: string;
  before: number | null;
  loading: boolean;
  older: () => Promise<void>;
  followToken: number;
}) {
  const { scrollRef, contentRef, isAtBottom, scrollToBottom } = useStickToBottom({
    initial: 'instant',
    resize: 'smooth',
  });
  const anchor = useRef<{ id: string; offset: number } | null>(null);

  const canSend = !!input.trim() && !busy && session?.state !== 'running' && !session?.operation;
  useLayoutEffect(() => {
    if (anchor.current && scrollRef.current) {
      const node = scrollRef.current.querySelector(`[data-timeline-id="${CSS.escape(anchor.current.id)}"]`);
      if (node) scrollRef.current.scrollTop += node.getBoundingClientRect().top - anchor.current.offset;
      anchor.current = null;
    }
  }, [nodes[0]?.id]);
  useLayoutEffect(() => {
    if (followToken) void scrollToBottom();
  }, [followToken]);
  const groups: TimelineNode[][] = [];
  for (const n of nodes) {
    const last = groups.at(-1);
    if (n.kind === 'tool' && last?.[0].kind === 'tool') last.push(n);
    else groups.push([n]);
  }
  const current = [...nodes]
    .reverse()
    .find((n) => n.runId === session?.runId && (n.status === 'running' || n.status === 'streaming'));
  const activity =
    current?.data.phase === 'compaction'
      ? '正在整理上下文…'
      : current?.kind === 'tool'
        ? current.status === 'running'
          ? '正在执行工具…'
          : current.data.phase === 'ready'
            ? '工具参数已就绪，等待执行…'
            : '正在生成工具调用参数…'
        : current?.kind === 'reasoning'
          ? '正在思考…'
          : current?.kind === 'assistant'
            ? '正在输出回复…'
            : '正在生成回复…';
  async function load() {
    if (scrollRef.current) {
      const top = scrollRef.current.getBoundingClientRect().top;
      const first = [...scrollRef.current.querySelectorAll<HTMLElement>('[data-timeline-id]')].find(
        (n) => n.getBoundingClientRect().bottom > top,
      );
      if (first) anchor.current = { id: first.dataset.timelineId!, offset: first.getBoundingClientRect().top };
    }
    await older();
  }
  return (
    <section className="chat">
      {workbench && (
        <div className="workbench-status" role="status" aria-label="工作台状态">
          <Icon name="panel" size={13} />
          <strong>工作台</strong>
          <span>{workbench}</span>
        </div>
      )}
      <div ref={scrollRef} className="chat-scroll">
        <div ref={contentRef} className="timeline-content">
          {before !== null && (
            <button className="load-history" disabled={loading} onClick={() => void load()}>
              {loading ? '加载中…' : '加载更早的过程'}
            </button>
          )}
          {!nodes.length && (
            <div className="intro">
              <span className="intro-mark">✦</span>
              <h2>你想教什么？</h2>
              <p>一起确认方案，再制作课件、实验与老师讲解。</p>
              <button onClick={() => onInput('为初中生讲解光的折射，包含可操作的角度实验和基础测验，约10分钟。')}>
                光的折射 · 互动小课堂 ↗
              </button>
            </div>
          )}
          {groups.map((group) => {
            const n = group[0],
              d = n.data as Record<string, any>;
            if (n.kind === 'tool')
              return group.length > 1 ? <ToolGroup key={n.id} nodes={group} /> : <ToolCard key={n.id} node={n} />;
            if (n.kind === 'reasoning') return <ReasoningCard key={n.id} node={n} />;
            if (n.kind === 'question')
              return (
                <QuestionCard key={n.id} node={n} active={session?.pendingQuestion} busy={busy} onAnswer={onSend} />
              );
            if (n.kind === 'user' || n.kind === 'assistant')
              return (
                <article key={n.id} data-timeline-id={n.id} className={`message ${n.kind}`}>
                  <small className="message-label">
                    {n.kind === 'assistant' && <Icon name="sparkles" size={13} />}
                    <span>{n.kind === 'user' ? '你' : '制作助手'}</span>
                    {n.status === 'streaming' && <span className="message-streaming">正在回复</span>}
                  </small>
                  <div className="markdown">
                    <Streamdown plugins={{ math }} controls={false} isAnimating={n.status === 'streaming'}>
                      {String(d.text || '')}
                    </Streamdown>
                  </div>
                  {d.legacy && <small>旧版对话记录，段落边界详情不可用。</small>}
                </article>
              );
            if (n.kind === 'course')
              return (
                <article key={n.id} data-timeline-id={n.id} className="artifact-card">
                  <span>
                    <Icon name="file" size={22} />
                  </span>
                  <div>
                    <strong>{d.title || '课程成果'}</strong>
                    <small>
                      {d.sceneCount === 0
                        ? '课程已建立 · 尚无保存页面'
                        : `${d.sceneCount ?? '已有'} 页已保存 · 版本 ${d.revision}`}
                    </small>
                  </div>
                </article>
              );
            if (n.kind === 'operation')
              return (
                <article key={n.id} data-timeline-id={n.id} className="operation-card">
                  <strong>
                    {d.label || '用户操作'} · {statusNames[n.status] || n.status}
                  </strong>
                  {d.target && <small>{d.target}</small>}
                  {d.segments?.map((s: any) => (
                    <p key={s.actionId}>
                      {s.actionId.slice(-8)} · {statusNames[s.status] || s.status}
                      {s.error && ` · ${s.error.message}`}
                    </p>
                  ))}
                </article>
              );
            return (
              <article key={n.id} data-timeline-id={n.id} className="system-card">
                {d.error ||
                  d.message ||
                  `制作已结束${d.outstanding?.length ? ` · ${d.outstanding.length} 项待完善` : ''}`}
              </article>
            );
          })}
          {session?.state === 'running' && (
            <div className="stream-activity" role="status">
              <Icon name="clock" size={14} />
              {activity}
            </div>
          )}
        </div>
      </div>
      {!isAtBottom && (
        <button className="return-latest" onClick={() => void scrollToBottom()}>
          ↓ 返回最新内容
        </button>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          if (!canSend) return;
          onSend();
          void scrollToBottom();
        }}
      >
        <SkillComposer
          input={input}
          onInput={onInput}
          disabled={session?.state === 'running'}
          canSend={canSend}
          placeholder={session?.pendingQuestion ? '输入你的回答或修改意见…' : '例如：/workshop-style 制作折射实验课…'}
        />
        <div>
          <small id="composer-shortcut">
            {session?.state === 'running'
              ? '正在自主制作…'
              : session?.pendingQuestion
                ? '等待你的决定 · Enter 发送，Shift+Enter 换行'
                : 'Enter 发送 · Shift+Enter 换行'}
          </small>
          {session?.state === 'running' ? (
            <button type="button" className="stop-button" onClick={onStop}>
              <span />
              停止制作
            </button>
          ) : (
            <button className="primary send-button" disabled={!canSend}>
              发送
              <Icon name="arrow" size={14} />
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
