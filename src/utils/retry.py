"""
Exponential backoff retry decorator for transient GCP and network errors.
Retries on google.api_core exceptions, ConnectionError, and TimeoutError.
Does NOT retry on ValueError/KeyError/TypeError — those are programming errors.
"""

import functools
import logging
import time
from typing import Callable, Type

from google.api_core.exceptions import (
    ServiceUnavailable,
    DeadlineExceeded,
    InternalServerError,
    ResourceExhausted,
)

log = logging.getLogger(__name__)

_RETRYABLE = (ServiceUnavailable, DeadlineExceeded, InternalServerError, ResourceExhausted,
              ConnectionError, TimeoutError)


def with_retry(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable: tuple[Type[Exception], ...] = _RETRYABLE,
) -> Callable:
    """
    Decorator: retry the wrapped function up to max_attempts times on transient errors.
    Uses exponential backoff with jitter capped at max_delay seconds.
    """
    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return fn(*args, **kwargs)
                except retryable as exc:
                    last_exc = exc
                    if attempt == max_attempts:
                        break
                    delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                    log.warning(
                        "%s attempt %d/%d failed (%s: %s); retrying in %.1fs",
                        fn.__name__, attempt, max_attempts, type(exc).__name__, exc, delay,
                    )
                    time.sleep(delay)
            log.error("%s failed after %d attempts: %s", fn.__name__, max_attempts, last_exc)
            raise last_exc
        return wrapper
    return decorator
