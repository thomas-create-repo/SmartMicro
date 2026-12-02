import { useEffect, useRef, useState } from 'react';
import type { ClassroomEvent } from '@/core/contracts';
import { api } from '@/core/api';

/**
 * Loads classroom history, keeps the SSE stream open, and refreshes the
 * session snapshot when durable events arrive. The owning component remains
 * responsible for deciding when to reset playback state.
 */
export function useClassroomEvents(
  sessionId: string | undefined,
  refresh: () => Promise<void>,
  reportError: (message: string) => void,
) {
  const [events, setEvents] = useState<ClassroomEvent[]>([]);
  const seen = useRef(new Set<number>());
  const refreshRef = useRef(refresh);
  const errorRef = useRef(reportError);
  refreshRef.current = refresh;
  errorRef.current = reportError;

  useEffect(() => {
    if (!sessionId) return;
    let active = true;
    const cid = sessionId;

    function append(batch: ClassroomEvent[]) {
      const additions = batch.filter((event) => !seen.current.has(event.seq));
      for (const event of additions) seen.current.add(event.seq);
      if (active && additions.length) {
        setEvents((old) => [...old, ...additions].sort((a, b) => a.seq - b.seq));
      }
    }

    let source: EventSource | undefined;
    async function connect() {
      let after = 0;
      while (active) {
        const batch = await api<ClassroomEvent[]>(`/api/classrooms/${cid}/history?after=${after}&limit=500`);
        append(batch);
        if (batch.length) after = batch[batch.length - 1].seq;
        if (batch.length < 500) break;
      }
      if (!active) return;
      source = new EventSource(`/api/classrooms/${cid}/events?afterSeq=${after}`);
      source.onmessage = (event) => {
        if (!active) return;
        const classroomEvent = JSON.parse(event.data) as ClassroomEvent;
        append([classroomEvent]);
        if (!['text_delta', 'message_start'].includes(classroomEvent.kind)) {
          void refreshRef.current().catch((error) => errorRef.current(String(error)));
        }
      };
      source.onerror = () => {
        if (active) errorRef.current('课堂连接暂时中断，正在重连；记录已保存');
      };
    }

    void connect().catch((error) => errorRef.current(String(error)));
    const timer = setInterval(() => void refreshRef.current().catch((error) => errorRef.current(String(error))), 1500);
    return () => {
      active = false;
      source?.close();
      clearInterval(timer);
    };
  }, [sessionId]);

  return events;
}
