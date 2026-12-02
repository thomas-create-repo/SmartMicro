import type { Stage } from '@/core/contracts';
import { useClassroomController } from '@/core/classroom/useClassroomController';
import { ClassroomView } from '@/components/classroom/ClassroomView';

export function Classroom({ stage, onClose }: { stage: Stage; onClose: () => void }) {
  return <ClassroomView {...useClassroomController(stage, onClose)} />;
}
