import { useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import type { ClassroomSession } from '@/core/contracts';
import { api } from '@/core/api';
import type { ExitPrompt } from '@/core/classroom/classroomTypes';

type Adopt = (value: ClassroomSession, allowNew?: boolean) => void;

export function useExitPrompt(current: MutableRefObject<ClassroomSession | undefined>, adopt: Adopt) {
  const [exitPrompt, setExitPrompt] = useState<ExitPrompt>();
  const promptRef = useRef<ExitPrompt | undefined>(undefined);

  function cancelPrompt() {
    promptRef.current?.resolve(false);
  }

  async function exitPermission(label: string): Promise<Record<string, unknown> | null> {
    for (;;) {
      const session = current.current;
      if (!session) return null;
      if (!session.activeDialogueId && session.state !== 'discussion_prompt') return {};
      if (promptRef.current) return null;
      const accepted = await new Promise<boolean>((resolve) => {
        const prompt = {
          label,
          dialogueId: session.activeDialogueId,
          generation: session.generation,
          resolve,
        };
        promptRef.current = prompt;
        setExitPrompt(prompt);
      });
      promptRef.current = undefined;
      setExitPrompt(undefined);
      if (!accepted) return null;
      const latest = await api<ClassroomSession>(`/api/classrooms/${session.id}`);
      adopt(latest);
      if (latest.activeDialogueId === session.activeDialogueId && latest.generation === session.generation) {
        return {
          confirmEnd: true,
          expectedDialogueId: session.activeDialogueId,
          expectedGeneration: session.generation,
        };
      }
      // A changed conversation needs its own confirmation; an ended one does not.
    }
  }

  return { exitPrompt, exitPermission, cancelPrompt };
}
