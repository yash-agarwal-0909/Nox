from .claude import ClaudeRuntime
from .codex import CodexRuntime, ProcessRuntime
from ..config import CodingRuntime


def coding_runtime(runtime: CodingRuntime, *, timeout: float = 120) -> ProcessRuntime:
    return ClaudeRuntime(timeout=timeout) if runtime == "claude" else CodexRuntime(timeout=timeout)
