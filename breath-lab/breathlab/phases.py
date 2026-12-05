from enum import IntEnum


class Phase(IntEnum):
    """Class index order used everywhere (head output, buffers, labels)."""

    INHALE = 0
    EXHALE = 1
    NONE = 2  # non-breathing: silence, background, speech, other sounds, breath holds


PHASES = [Phase.INHALE, Phase.EXHALE, Phase.NONE]
