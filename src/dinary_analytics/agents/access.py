"""Which subscriptions can answer now: the last known sign-in and recent failures."""

import threading
import time
from collections.abc import Callable, Sequence

from dinary_analytics.agents.cli_errors import LIMIT_REACHED, NOT_SIGNED_IN, CliError
from dinary_analytics.agents.clis import CLAUDE, CODEX, SubscriptionCli

_LOGIN_TTL_SECONDS = 600
_FAILURE_TTL_SECONDS = 600
_LIMIT_TTL_SECONDS = 3600


class SubscriptionAccess:
    """Shared by every open page; safe to use from several threads."""

    def __init__(
        self,
        clis: Sequence[SubscriptionCli],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clis = tuple(clis)
        self._clock = clock
        self._lock = threading.Lock()
        self._checking = False
        self._logins: dict[str, tuple[float, str | None]] = {}
        self._failures: dict[str, tuple[float, str]] = {}

    def page_loaded(self) -> None:
        """Expect a sign-in made a moment ago: look it up, and let a refused one be tried again."""
        with self._lock:
            for name, (_, reason) in self._failures.items():
                if reason == NOT_SIGNED_IN:
                    self._failures[name] = (self._clock(), reason)
        self.start_check(even_if_fresh=True)

    def start_check(self, *, even_if_fresh: bool = False) -> None:
        """Look up sign-ins that are unknown or old, without making the caller wait."""
        with self._lock:
            stale = even_if_fresh or any(self._is_stale(cli) for cli in self._clis)
            if self._checking or not stale:
                return
            self._checking = True
        threading.Thread(target=self._check_all, daemon=True).start()

    def _is_stale(self, cli: SubscriptionCli) -> bool:
        known = self._logins.get(cli.name)
        return known is None or self._clock() - known[0] >= _LOGIN_TTL_SECONDS

    def _check_all(self) -> None:
        try:
            for cli in self._clis:
                self.login_problem(cli)
        finally:
            with self._lock:
                self._checking = False

    def login_problem(self, cli: SubscriptionCli) -> str | None:
        """Ask the CLI whether a subscription is signed in; None means it is."""
        problem = cli.unavailable()
        with self._lock:
            self._logins[cli.name] = (self._clock(), problem)
        return problem

    def is_known(self, cli: SubscriptionCli) -> bool:
        """Say whether the sign-in has been looked up at least once."""
        with self._lock:
            return cli.name in self._logins

    def known_problem(self, cli: SubscriptionCli) -> str | None:
        """Say from memory why the subscription would be passed over, or None."""
        with self._lock:
            _, problem = self._logins.get(cli.name, (0.0, None))
        return problem or self.recent_failure(cli)

    def recent_failure(self, cli: SubscriptionCli) -> str | None:
        """Return the reason of a failure that still counts, or None."""
        with self._lock:
            until, reason = self._failures.get(cli.name, (0.0, ""))
        return reason if reason and self._clock() < until else None

    def unanswered_failure(self, cli: SubscriptionCli) -> str | None:
        """Return the reason of a failure, however old, that no answer has followed yet."""
        with self._lock:
            return self._failures.get(cli.name, (0.0, None))[1]

    def failed(self, cli: SubscriptionCli, error: CliError) -> None:
        """Pass the subscription over for a while: a sign-in alone does not mean it answers."""
        ttl = _LIMIT_TTL_SECONDS if error.reason == LIMIT_REACHED else _FAILURE_TTL_SECONDS
        with self._lock:
            self._failures[cli.name] = (self._clock() + ttl, error.reason)

    def answered(self, cli: SubscriptionCli) -> None:
        """Forget an earlier failure."""
        with self._lock:
            self._failures.pop(cli.name, None)


subscriptions = SubscriptionAccess((CODEX, CLAUDE))
