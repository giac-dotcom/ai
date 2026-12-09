"""Output contract of dt.py (§13.3).

First line OK, STOP or ERROR; then `key: value` lines and tables; last line `next: …`.
Exit codes: 0 ok, 3 stop to explain to the user, 2 usage error, 1 internal error.
"""

EXIT_OK = 0
EXIT_INTERNAL = 1
EXIT_USAGE = 2
EXIT_STOP = 3


class Stop(Exception):
    """A stop the agent explains to the user (exit 3)."""

    def __init__(self, reason, next_step, details=None):
        super().__init__(reason)
        self.reason = reason
        self.next_step = next_step
        self.details = details or []


class UsageError(Exception):
    """A wrong invocation (exit 2)."""

    def __init__(self, message, next_step="fix the command and run it again"):
        super().__init__(message)
        self.message = message
        self.next_step = next_step


class Out:
    """Collects the lines of an OK answer; the command returns it."""

    def __init__(self):
        self.lines = []
        self.next_step = None

    def kv(self, key, value):
        self.lines.append(f"{key}: {value}")

    def line(self, text=""):
        self.lines.append(text)

    def block(self, text):
        self.lines.extend(text.splitlines())

    def next(self, step):
        self.next_step = step


def render(status, lines, next_step):
    body = [status] + list(lines)
    body.append(f"next: {next_step}")
    return "\n".join(body) + "\n"
