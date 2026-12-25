"""Error types that separate public messages from internal diagnostics."""

import logging

logger = logging.getLogger('downly')


class ServiceError(Exception):
    """An error whose message is safe to show to an API client."""

    def __init__(self, public_message: str, internal_message: str | None = None, status_code: int = 502):
        super().__init__(public_message)
        self.public_message = public_message
        self.internal_message = internal_message or public_message
        self.status_code = status_code

    def log(self, context: str) -> None:
        """Log the detailed cause without exposing it through the API."""
        logger.exception('%s: %s', context, self.internal_message)
