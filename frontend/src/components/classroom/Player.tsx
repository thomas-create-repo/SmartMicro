import { forwardRef } from 'react';
import type { Stage } from '@/core/contracts';
import { PlayerView } from '@/components/classroom/PlayerView';
import { usePlayerController } from '@/core/classroom/usePlayerController';
import type { Learning, PlayerHandle } from '@/core/classroom/playerTypes';

export type { Grade, Learning, PlayerHandle } from '@/core/classroom/playerTypes';
export { emptyCursor } from '@/core/classroom/playerTypes';

export const Player = forwardRef<
  PlayerHandle,
  { stage: Stage; selectedSceneId: string; onSelect: (id: string, autoplay?: boolean) => boolean; learning?: Learning }
>(function Player({ stage, selectedSceneId, onSelect, learning }, ref) {
  const controller = usePlayerController(ref, stage, selectedSceneId, onSelect, learning);
  if (!controller) return <p className="empty">课程尚未生成页面。请在制作台继续制作。</p>;
  return <PlayerView {...controller} />;
});
