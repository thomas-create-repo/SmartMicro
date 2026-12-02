from backend.smartmicro.domain.shared.errors import DomainError, fail

from .assessment import CourseAssessmentMixin
from .authoring import CourseAuthoringMixin
from .editing import CourseEditingMixin
from .lifecycle import CourseLifecycleMixin
from .sources import CourseSourcesMixin


class Courses(
    CourseLifecycleMixin,
    CourseAuthoringMixin,
    CourseEditingMixin,
    CourseAssessmentMixin,
    CourseSourcesMixin,
):
    """Course use cases composed from cohesive mixins."""


__all__ = ["Courses", "DomainError", "fail"]
