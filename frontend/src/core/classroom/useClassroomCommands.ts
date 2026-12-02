import type { MutableRefObject } from 'react';
import type { ClassroomSession, PlaybackCursor } from '@/core/contracts';
import { api } from '@/core/api';

type Options = {
  current: MutableRefObject<ClassroomSession | undefined>;
  controller: MutableRefObject<string>;
  controlReady: MutableRefObject<boolean>;
  setBusy: (busy: boolean) => void;
  setError: (message: string) => void;
  adopt: (session: ClassroomSession, allowNew?: boolean) => void;
};

/** Classroom command, progress and acknowledgement transport. */
export function useClassroomCommands({ current, controller, controlReady, setBusy, setError, adopt }: Options) {
  async function command(kind: string, extra: Record<string, unknown> = {}) {
    const session = current.current;
    if (!session) return;
    setBusy(true);
    setError('');
    try {
      const value = await api<ClassroomSession>(`/api/classrooms/${session.id}/commands`, {
        method: 'POST',
        body: JSON.stringify({ requestId: crypto.randomUUID(), controllerId: controller.current, kind, ...extra }),
      });
      controlReady.current = true;
      adopt(value);
      return value;
    } catch (error) {
      setError(String(error));
      throw error;
    } finally {
      setBusy(false);
    }
  }

  async function progress(cursor: PlaybackCursor, markerId?: string, origin?: ClassroomSession) {
    const session = origin || current.current;
    if (
      !session ||
      !controlReady.current ||
      current.current?.id !== session.id ||
      current.current?.generation !== session.generation
    )
      return;
    const value = await api<ClassroomSession>(`/api/classrooms/${session.id}/progress`, {
      method: 'POST',
      body: JSON.stringify({ controllerId: controller.current, generation: session.generation, cursor, markerId }),
    });
    adopt(value);
  }

  async function ack(
    session: ClassroomSession,
    pending: Record<string, any>,
    status: 'completed' | 'failed',
    result: Record<string, unknown>,
    instanceId?: string | null,
  ) {
    const value = await api<ClassroomSession>(`/api/classrooms/${session.id}/ack`, {
      method: 'POST',
      body: JSON.stringify({
        controllerId: controller.current,
        generation: session.generation,
        operationId: pending.operationId,
        sceneId: pending.sceneId,
        instanceId: instanceId ?? null,
        status,
        result,
      }),
    });
    adopt(value);
  }

  return { command, progress, ack };
}
