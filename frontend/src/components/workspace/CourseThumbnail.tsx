import type { Scene, Stage } from '@/core/contracts';
import { Slide } from '@/components/classroom/SceneView';

export function CourseThumbnail({ stage, scene }: { stage: Stage; scene?: Scene }) {
  return (
    <div className="thumbnail-content">
      {scene?.type === 'slide' ? (
        <Slide stage={stage} scene={scene} />
      ) : scene ? (
        <div className="thumbnail-symbol">
          <span>{scene.type === 'interactive' ? '◉' : '☑'}</span>
          <small>{scene.type === 'interactive' ? '互动实验' : '基础测验'}</small>
        </div>
      ) : (
        <div className="thumbnail-symbol">
          <span>…</span>
          <small>待制作</small>
        </div>
      )}
    </div>
  );
}
