import type { PlaybackCursor } from '@/core/contracts';

export type Grade = {
  status: string;
  results: {
    questionId: string;
    selected: string | null;
    correct: boolean | null;
    answer?: string;
    explanation?: string;
  }[];
};

export const emptyCursor = (sceneId: string): PlaybackCursor => ({
  sceneId,
  actionId: null,
  phase: 'before',
  audioId: null,
  audioSignature: null,
  audioTime: 0,
  experimentState: null,
  displayState: null,
  focus: null,
  laser: null,
  instanceId: null,
  playing: false,
});

export type PlayerHandle = {
  stop: () => void;
  play: () => void;
  capture: (pause?: boolean) => Promise<PlaybackCursor>;
  restore: (cursor: PlaybackCursor) => Promise<void>;
  execute: (name: string, parameters: Record<string, unknown>) => Promise<Record<string, unknown>>;
};

export type Learning = {
  id: string;
  consumed: Record<string, string>;
  grade?: Grade;
  busy?: boolean;
  control?: { label: string; disabled?: boolean; onClick: () => void };
  onProgress: (cursor: PlaybackCursor, markerId?: string) => Promise<void>;
  onPlay: (replay?: boolean) => void;
  onPause: () => void;
};
