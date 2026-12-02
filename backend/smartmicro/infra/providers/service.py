from __future__ import annotations

from .image import ImageMixin
from .media import MediaMixin
from .network import NetworkMixin
from .text import TextMixin
from .tts import TTSMixin


class Providers(NetworkMixin, TextMixin, ImageMixin, TTSMixin, MediaMixin):
    """Compose provider capabilities behind the original public surface."""
