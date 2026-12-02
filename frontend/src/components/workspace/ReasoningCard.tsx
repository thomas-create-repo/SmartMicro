import { useState } from 'react';
import { Streamdown } from 'streamdown';
import { createMathPlugin } from '@streamdown/math';

import type { TimelineNode } from '@/core/contracts';
import { statusNames } from '@/core/types';
import { Icon } from '@/components/ui/Icon';

const math = createMathPlugin({ singleDollarTextMath: true });

export function ReasoningCard({ node }: { node: TimelineNode }) {
  const [open, setOpen] = useState(() => localStorage.getItem('reasoningExpanded:' + node.id) !== 'false');
  const text = String(node.data.text || ''),
    streaming = node.status === 'streaming';
  return (
    <article data-timeline-id={node.id} className={`reasoning-card status-${node.status}`}>
      <button
        className="reasoning-heading"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          localStorage.setItem('reasoningExpanded:' + node.id, String(!open));
        }}
      >
        <Icon name="sparkles" size={14} className="reasoning-icon" />
        <strong>{node.source === 'pi' ? '思考过程' : '思考摘要'}</strong>
        <small>{streaming ? '正在思考' : statusNames[node.status] || node.status}</small>
        <Icon name="chevron" size={14} className={open ? 'expanded' : ''} />
      </button>
      <div hidden={!open} className="reasoning-content">
        {text ? (
          <div className="markdown">
            <Streamdown plugins={{ math }} controls={false} isAnimating={streaming}>
              {text}
            </Streamdown>
          </div>
        ) : (
          <p className="muted">
            {streaming
              ? '正在接收推理文本…'
              : node.data.textAvailable
                ? '本次未返回推理文本。'
                : '此历史记录未保存推理文本。'}
          </p>
        )}
      </div>
    </article>
  );
}
