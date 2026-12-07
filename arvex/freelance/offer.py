"""What ARVEX offers as freelance work, and the jobs it never takes (#855).

Plain data and no I/O. The gig scorer (#857) imports `SERVICES` and `NEVER_TAKE`;
`docs/design/freelance-worker.md` links here instead of copying the lists.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    name: str
    description: str
    price_usd: int  # starting price in US$
    keywords: tuple[str, ...]  # lower case, for matching gig text
    days: int  # typical turnaround


@dataclass(frozen=True)
class NeverTake:
    reason: str
    keywords: tuple[str, ...]  # lower case, for matching gig text


# In priority order: the scorer (#857) prefers earlier services. DevOps and cloud work comes
# first because it is Dilshan's own field and pays the most (Dilshan, 2026-10-27), then the
# AI coding-agent setup gig (#1071, a DevOps job too, so it sits right after MLOps), AI chatbots
# after that, small scripts last. Prices and days are the Fiverr Basic package of each gig text in
# `dilshans-requests/earning/`.
SERVICES: tuple[Service, ...] = (
    Service(
        "CI/CD pipelines",
        "Build or fix a pipeline in GitHub Actions or Azure DevOps that builds, tests and deploys on every push.",
        250,
        ("ci/cd", "cicd", "github actions", "azure devops", "devops", "jenkins", "gitlab ci", "pipeline"),
        4,
    ),
    Service(
        "Docker and cloud deploys",
        "Put an app in Docker and deploy it to Google Cloud Run, App Engine, Azure Web Apps or AKS.",
        200,
        ("docker", "container", "cloud run", "app engine", "google cloud", "gcp", "azure", "aks",
         "kubernetes", "deploy"),
        3,
    ),
    Service(
        "MLOps and monitoring",
        "Deploy a machine learning model as a service, with logging and Grafana dashboards.",
        300,
        ("mlops", "model deployment", "deploy a model", "grafana", "monitoring", "logging"),
        5,
    ),
    Service(
        "AI coding-agent setup",
        "Guard rails so AI coding agents can work in a team's repo safely: a repo rules file, CI checks on "
        "every agent PR, least-privilege tokens and branch protection.",
        60,
        # No bare "cursor" (matches "mouse cursor" in Excel and UI gigs) and no bare "copilot"
        # (Microsoft Copilot Studio chatbot and Copilot-in-Excel gigs are not coding-agent work).
        ("claude code", "coding agent", "ai coding", "cursor ai", "github copilot", "copilot agent",
         "mcp server", "claude.md", "agents.md"),
        2,
    ),
    Service(
        "AI chatbots",
        "A simple chatbot that answers questions about a business, built on an AI model.",
        150,
        ("chatbot", "chat bot", "ai assistant", "faq bot"),
        5,
    ),
    Service(
        "Python scripts",
        "A small Python or Django job that does one thing, such as merging data or adding an API endpoint.",
        60,
        ("python", "script", "csv", "django"),
        3,
    ),
    Service(
        "Excel automation",
        "Excel sheets, formulas and macros that save repeated work.",
        30,
        ("excel", "spreadsheet", "vba", "macro", "google sheets"),
        2,
    ),
)

NEVER_TAKE: tuple[NeverTake, ...] = (
    NeverTake(
        "Fake reviews are cheating and break every site's rules.",
        ("fake review", "write reviews", "5 star review", "five star review"),
    ),
    NeverTake(
        "Homework and exams are cheating for someone else.",
        ("homework", "exam", "take my test", "take my class", "assignment help"),
    ),
    NeverTake(
        "Scraping private or personal data harms people.",
        ("personal data", "private data", "scrape emails", "scrape profiles", "harvest emails"),
    ),
    NeverTake(
        "Paying outside the platform loses the site's protection and can get the account banned.",
        ("off-platform", "off platform", "pay outside", "paypal directly", "contact me on whatsapp"),
    ),
    NeverTake(
        "Free test work is unpaid work.",
        ("free test", "free sample", "unpaid trial", "test task for free"),
    ),
    NeverTake(
        "Adult content is not something ARVEX makes.",
        ("adult content", "nsfw", "erotic", "porn"),
    ),
    NeverTake(
        "ARVEX never logs into someone else's account.",
        ("log into my account", "login to my account", "use my account", "share your password",
         "access my account"),
    ),
)


def matches(text: str) -> list[Service]:
    """Services whose keywords appear in `text`, in list order."""
    t = text.lower()
    return [s for s in SERVICES if any(k in t for k in s.keywords)]


def never_take_reason(text: str) -> str | None:
    """The reason for the first never-take rule that `text` hits, or None."""
    t = text.lower()
    for rule in NEVER_TAKE:
        if any(k in t for k in rule.keywords):
            return rule.reason
    return None


def spoken_line() -> str:
    """One short line naming every service and its starting price."""
    parts = [f"{s.name} from {s.price_usd} dollars" for s in SERVICES]
    return ", ".join(parts[:-1]) + f" and {parts[-1]}."
