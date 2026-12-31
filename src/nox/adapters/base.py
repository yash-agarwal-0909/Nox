from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class RuntimeStatus:
    name: str
    available: bool


class RuntimeAdapter(Protocol):
    def check_available(self) -> RuntimeStatus: ...
