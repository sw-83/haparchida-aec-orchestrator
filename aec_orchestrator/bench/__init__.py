# SPDX-License-Identifier: Apache-2.0
"""European Golden Benchmark Suite (`GLD01_EU`) generator and scorer."""

from .golden import build_golden_workspace
from .score import run_benchmark

__all__ = ["build_golden_workspace", "run_benchmark"]
