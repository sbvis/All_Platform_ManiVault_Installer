"""Serialize native dependency updates and uninstalls for a workspace and host."""
from functools import wraps
from installer_runtime.common import locking


def dependency_operation(function):
    @wraps(function)
    def run(self, *args, **kwargs):
        if self.dry_run:
            return function(self, *args, **kwargs)
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / 'operation.lock').open('a+') as stream:
            try:
                locking.flock(stream.fileno(), locking.LOCK_EX | locking.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Another dependency operation is active. Wait for it to finish and retry.') from None
            return function(self, *args, **kwargs)
    return run
