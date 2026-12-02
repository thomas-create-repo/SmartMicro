from backend.smartmicro.domain.classroom.dialogues import DialogueRecords

from .commands import ClassroomCommandsMixin
from .lifecycle import ClassroomLifecycleMixin
from .progress import ClassroomProgressMixin


class Classrooms(ClassroomLifecycleMixin, ClassroomProgressMixin, ClassroomCommandsMixin, DialogueRecords):
    """Classroom use cases composed from cohesive mixins."""


__all__ = ["Classrooms"]
