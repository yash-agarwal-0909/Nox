from .base import RuntimeStatus


class FakeRuntime:
    """Report readiness without invoking a model or starting a worker."""

    def check_available(self) -> RuntimeStatus:
        return RuntimeStatus(name="fake", available=True)
