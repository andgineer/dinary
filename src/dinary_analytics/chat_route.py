"""What answers the chat's next question, and how the page names it."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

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


def chat_badge(route: Route, access: SubscriptionAccess = subscriptions) -> Badge:
    """Name what the next question will use, from what is already known."""
    if route in (Route.CODEX, Route.CLAUDE):
        cli = ROUTE_CLIS[route][0]
        problem = access.known_problem(cli)
        reasons = [skipped_label(cli, problem)] if problem else []
        return Badge(with_reasons(subscription_label(cli), reasons), paid=False)
    skipped: list[str] = []
    for cli in ROUTE_CLIS[route]:
        if not access.is_known(cli):
            return Badge(
                with_reasons(
                    "Looking for a Codex or Claude subscription; without one: " + paid_label(),
                    skipped,
                ),
                paid=True,
            )
        problem = access.known_problem(cli)
        if problem is None:
            return Badge(with_reasons(subscription_label(cli), skipped), paid=False)
        skipped.append(skipped_label(cli, problem))
    return Badge(with_reasons(paid_label(), skipped), paid=True)
