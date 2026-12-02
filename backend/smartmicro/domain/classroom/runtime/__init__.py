from .actors import ClassroomActorsMixin
from .commands import ClassroomCommandsMixin
from .common import RoundState, event_identity, sentences
from .effects import ClassroomEffectsMixin
from .execution import ClassroomExecutionMixin
from .graph import ClassroomGraphMixin
from .state import ClassroomStateMixin


class ClassroomRuntime(
    ClassroomGraphMixin,
    ClassroomStateMixin,
    ClassroomActorsMixin,
    ClassroomEffectsMixin,
    ClassroomExecutionMixin,
    ClassroomCommandsMixin,
):
    """Checkpointed director/actor graph composed from cohesive mixins."""


__all__ = ["ClassroomRuntime", "RoundState", "event_identity", "sentences"]
