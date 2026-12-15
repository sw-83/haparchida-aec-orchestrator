# SPDX-License-Identifier: Apache-2.0
"""Re-export of the workspace cross-process advisory lock."""

from ..lock import workspace_lock

__all__ = ["workspace_lock"]
