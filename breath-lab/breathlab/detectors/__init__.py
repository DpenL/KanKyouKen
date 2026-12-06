"""Pluggable breathing-phase detectors. See docs/DETECTORS.md."""

from .base import Decision, Detector, WindowedDetector
from .registry import make_detector, parse_spec

__all__ = ["Decision", "Detector", "WindowedDetector", "make_detector", "parse_spec"]
