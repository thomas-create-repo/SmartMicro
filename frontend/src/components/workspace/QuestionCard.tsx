import type { Plan, TimelineNode } from '@/core/contracts';
import type { Question } from '@/core/types';

export function QuestionCard({
  node,
  active,
  busy,
  onAnswer,
}: {
  node: TimelineNode;
  active?: Question | null;
  busy: boolean;
  onAnswer: (approve: boolean, text?: string) => void;
}) {
  const d = node.data as Record<string, any>,
    plan = d.plan as Plan | null,
    pending = node.status === 'waiting' && active?.id === d.id;
  return (
    <article data-timeline-id={node.id} className={`question ${pending ? 'pending' : 'answered'}`}>
      <small className="question-state">
        {pending ? '等待你的决定' : node.status === 'answered' ? '已回答' : '问题记录'}
      </small>
      <h3>{d.question}</h3>
      {plan && (
        <details className="course-plan" open={pending}>
          <summary>
            课程方案{' '}
            <span>
              {plan.pages.length} 页 · {plan.audience}
            </span>
          </summary>
          <ul className="plan-objectives">
            {plan.objectives.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
          <ol className="plan-pages">
            {plan.pages.map((p) => (
              <li key={p.id}>
                <div>
                  <strong>{p.title}</strong>
                  <span className="badge">{{ slide: '幻灯片', interactive: '实验', quiz: '测验' }[p.type]}</span>
                </div>
                <p>{p.brief}</p>
              </li>
            ))}
          </ol>
        </details>
      )}
      {pending &&
        (plan ? (
          <>
            <button className="primary" disabled={busy} onClick={() => onAnswer(true)}>
              确认方案，开始制作
            </button>
            <p className="muted">如需调整，请在下方输入修改意见。</p>
          </>
        ) : (
          <div className="question-options">
            {(d.options || []).map((option: string) => (
              <button key={option} disabled={busy} onClick={() => onAnswer(false, option)}>
                {option}
              </button>
            ))}
          </div>
        ))}
      {d.answer && (
        <div className="question-answer">
          <small>你的回答{d.approved ? ' · 已批准方案' : ''}</small>
          <p>{d.answer}</p>
        </div>
      )}
    </article>
  );
}
