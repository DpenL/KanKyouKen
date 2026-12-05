"""breathlab: test bench for microphone-based breathing-phase detection.

Pipeline (after Lukic et al. 2022 "Breeze 2" and the Breath of the Bow paper):

    mic audio --16 kHz mono--> 0.975 s windows --YAMNet--> 1024-d embedding
              --dense(32, relu) -> dense(3, softmax)--> p(inhale, exhale, none)
              --PhasePostProcessor (expected-phase bias + per-phase prototypes)--> phase
              --FocusCircle (game mechanic)--> radius / shot sampling
"""

from .phases import PHASES, Phase

__all__ = ["Phase", "PHASES"]
