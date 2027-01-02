"""What answers the chat's next question, and how the page names it."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import groupby
from operator import itemgetter

from dinary_analytics.agents.access import SubscriptionAccess, subscriptions
from dinary_analytics.agents.clis import CLAUDE, CODEX, SubscriptionCli
from dinary_analytics.chat_key import KeySource, key_label, local_key

ROUTE_CONFIG_KEY = "dashboard.chat_route"


class Route(StrEnum):
    """The user's choice beside the chat input."""

    AUTOMATIC = "Automatic"
    CODEX = "Codex"
    CLAUDE = "Claude"
    API_KEY = "API key"


# In the order they are tried.
ROUTE_CLIS: dict[Route, tuple[SubscriptionCli, ...]] = {
    Route.AUTOMATIC: (CODEX, CLAUDE),
    Route.CODEX: (CODEX,),
    Route.CLAUDE: (CLAUDE,),
    Route.API_KEY: (),
}

_LOOKING = "looking for a {} subscription"
_RETRYING = "trying {} again"


@dataclass(frozen=True)
class Badge:
    text: str
    paid: bool


def saved_route(value: object) -> Route:
    """Read the remembered choice; anything unknown means Automatic."""
    return Route(value) if isinstance(value, str) and value in set(Route) else Route.AUTOMATIC


def skipped_label(cli: SubscriptionCli, problem: str) -> str:
    """Say why a subscription was passed over, such as "Codex limit reached"."""
    return f"{cli.name} {problem}"


def with_reasons(label: str, skipped: Iterable[str]) -> str:
    """Add why better routes were passed over to the name of the one that is used."""
    reasons = ", ".join(skipped)
    return f"{label} · {reasons}" if reasons else label


def subscription_label(cli: SubscriptionCli) -> str:
    """Name a subscription for the user."""
    return f"{cli.name} subscription"


def paid_label() -> str:
    """Name the key the next paid question will use, without asking the server."""
    return key_label(KeySource.LOCAL if local_key() else KeySource.SERVER)


def _backup(rest: Sequence[SubscriptionCli], access: SubscriptionAccess) -> str:
    """Name what is asked when the subscription before ``rest`` gives no answer."""
    for cli in rest:
        if access.known_problem(cli) is None:
            if access.is_known(cli) and access.unanswered_failure(cli) is None:
                return f"{subscription_label(cli)} if it fails"
            return f"{cli.name} or paid API key if it fails"
    return "paid API key if it fails"


def _attempts_label(attempts: Iterable[tuple[str, str]]) -> str:
    phrases = [
        attempt.format(" or ".join(name for _, name in group))
        for attempt, group in groupby(attempts, itemgetter(0))
    ]
    text = ", ".join(phrases)
    return f"{text[0].upper()}{text[1:]}; if that fails: "


def _automatic_badge(access: SubscriptionAccess) -> Badge:
    clis = ROUTE_CLIS[Route.AUTOMATIC]
    attempts: list[tuple[str, str]] = []
    reasons: list[str] = []
    label, paid, backup = paid_label(), True, ""
    for position, cli in enumerate(clis, start=1):
        # Read first: a sign-in that becomes known meanwhile is still shown as unknown.
        known = access.is_known(cli)
        if problem := access.known_problem(cli):
            reasons.append(skipped_label(cli, problem))
        elif not known:
            attempts.append((_LOOKING, cli.name))
        elif failure := access.unanswered_failure(cli):
            attempts.append((_RETRYING, cli.name))
            reasons.append(f"{skipped_label(cli, failure)} earlier")
        else:
            label, paid = subscription_label(cli), False
            backup = "" if attempts else f" · {_backup(clis[position:], access)}"
            break
    first = _attempts_label(attempts) if attempts else ""
    return Badge(f"{first}{with_reasons(label, reasons)}{backup}", paid)


def chat_badge(route: Route, access: SubscriptionAccess = subscriptions) -> Badge:
    """Name what the next question will use, from what is already known."""
    if route is Route.AUTOMATIC:
        return _automatic_badge(access)
    if route is Route.API_KEY:
        return Badge(paid_label(), paid=True)
    cli = ROUTE_CLIS[route][0]
    problem = access.known_problem(cli)
    reasons = [skipped_label(cli, problem)] if problem else []
    return Badge(with_reasons(subscription_label(cli), reasons), paid=False)
