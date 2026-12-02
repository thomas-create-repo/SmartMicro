import { useState } from 'react';

import type { TimelineNode } from '@/core/contracts';
import { Icon } from '@/components/ui/Icon';
import { ToolCard } from '@/components/ui/ToolCard';

export function ToolGroup({ nodes }: { nodes: TimelineNode[] }) {
  const [open, setOpen] = useState(
    () => nodes.map((n) => localStorage.getItem('group:' + n.id)).find((v) => v !== null) !== 'false',
  );
  const active = nodes.some((n) => n.status === 'running')
    ? '正在执行'
    : nodes.some((n) => n.status === 'streaming')
      ? '正在准备调用'
      : '查看过程';
  const complete = nodes.filter((n) => n.status === 'completed').length,
    failed = nodes.filter((n) => n.status === 'failed').length;
  return (
    <div className="tool-group">
      <button
        className="tool-group-heading"
        onClick={() => {
          setOpen(!open);
          for (const node of nodes) localStorage.setItem('group:' + node.id, String(!open));
        }}
        aria-expanded={open}
      >
        <Icon name="tool" size={14} />
        <strong>工具调用</strong>
        <span className="tool-group-count">{nodes.length}</span>
        <small>{active === '查看过程' ? `${complete} 已完成${failed ? ` · ${failed} 失败` : ''}` : active}</small>
        <Icon name="chevron" size={14} className={open ? 'expanded' : ''} />
      </button>
      <div className="tool-group-items" hidden={!open}>
        {open && nodes.map((n) => <ToolCard key={n.id} node={n} />)}
      </div>
    </div>
  );
}
