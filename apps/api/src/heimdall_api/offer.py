"""What one provider offers: one model, as sold through one connection.

The scorecard says how good a model is. An offer says what can be bought, where, and for how much.
The same model has one card and any number of offers.

None always means that nobody said. It is never a guess, and never the same as False or zero.
"""

from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
Word = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,63}$")]
"""A name from a list that grows, such as an effort level. A new one is kept, not refused."""
Day = Annotated[str, StringConstraints(pattern=r"^\d{4}(-\d\d(-\d\d)?)?$")]
"""A date as exactly as the provider gave it: 2026, 2026-12 or 2026-12-14."""
Count = Annotated[int, Field(gt=0)]
Usd = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]

Kind = Literal[
    "chat",
    "decision",
    "image",
    "video",
    "speech",
    "transcription",
    "realtime",
    "other",
]
Media = Literal["text", "image", "audio", "video", "file"]
Unit = Literal["million_tokens", "request", "image", "second", "minute", "thousand_searches"]
Share = Literal["all", "some", "none"]
"""How many of the hosts behind an offer do something."""


class Part(BaseModel):
    # Strict about names, so that a misspelt field is an error in the reader and not lost data.
    model_config = ConfigDict(frozen=True, extra="forbid")


class Hours(Part):
    """Times of the week in UTC, in minutes from midnight. An end before its start is the next day.

    No days means every day.
    """

    days: tuple[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"], ...] = ()
    start: Annotated[int, Field(ge=0, lt=1440)]
    end: Annotated[int, Field(ge=0, le=1440)]


class When(Part):
    """When a price applies. All that is set must hold; nothing set means always."""

    above_tokens: Count | None = None
    """The provider's own number. Read it with `shortest_long_prompt`, never compare it directly."""
    hours: tuple[Hours, ...] = ()
    """Any one of these."""
    tier: Word | None = None
    """A speed that is asked for, such as fast, priority or flex."""
    batch: bool | None = None
    region: Word | None = None
    kept_minutes: Count | None = None
    """How long a cache write lasts."""
    detail: Word | None = None
    """Any other condition, such as a video's resolution."""


_COUNTS_THE_THRESHOLD = frozenset({"openrouter", "vercel"})
"""Connections whose number is the shortest prompt paying the price, not the longest before it.

OpenRouter sends min_prompt_tokens and Vercel a tier's min. The others (OpenCode's context.gt,
models.dev) mean strictly above. A stored offer keeps the provider's number, so this is applied
when it is read. Vercel's service tier "threshold" does not say which it means; counting it in
can only charge the dearer price one token sooner.
"""


def shortest_long_prompt(connection: str, above_tokens: int) -> int:
    """The fewest input tokens that pay a long-prompt price on this connection."""
    return above_tokens if connection in _COUNTS_THE_THRESHOLD else above_tokens + 1


class Price(Part):
    """One line of a price list. Every way of charging that we have seen fits this one shape."""

    what: Word
    """input, output, cache_read, cache_write, reasoning, image_input, web_search and so on."""
    usd: Usd
    per: Unit = "million_tokens"
    when: When = When()


class Limits(Part):
    context: Count | None = None
    """Prompt and answer together."""
    input: Count | None = None
    output: Count | None = None


class Effort(Part):
    levels: tuple[Word, ...] = ()
    default: Word | None = None
    can_turn_off: bool | None = None
    least_tokens: Annotated[int, Field(ge=0)] | None = None
    most_tokens: Count | None = None
    """For models that take a number of thinking tokens."""


class Abilities(Part):
    tools: bool | None = None
    structured_output: bool | None = None
    reasoning: bool | None = None
    effort: Effort | None = None
    """None means unknown. An Effort without levels means the model has none to choose."""
    caching: Literal["automatic", "asked_for", "both", "none"] | None = None
    batch: bool | None = None
    web_search: bool | None = None
    settings: tuple[Word, ...] | None = None
    """Request fields it accepts, such as temperature or top_p."""


class Door(Part):
    """A request format the model answers in, and where to send it."""

    format: Word
    """chat_completions, messages, responses, generate_content..."""
    base_url: Annotated[str, StringConstraints(pattern=r"^https://", max_length=300)]


class Allowance(Part):
    """What a plan includes, for offers that are not paid by use."""

    plan: Word
    amount: Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
    unit: Literal["usd", "requests", "tokens", "credits"]
    every: Literal["5_hours", "day", "week", "month"]


class Privacy(Part):
    trains_on_data: Share | None = None
    keeps_data: Share | None = None
    kept_days: Annotated[int, Field(ge=0)] | None = None
    regions: tuple[Word, ...] | None = None


class Offer(Part):
    """Required: which connection, which model, its name, its kind and when it was read.

    Everything else is optional, because no provider gives all of it.
    """

    connection: Word
    """Where it is sold: openrouter, opencode-go, anthropic..."""
    id: Name
    """The provider's own name for it, exactly as a request must send it."""
    name: Name
    kind: Kind
    read_at: AwareDatetime

    maker: Word | None = None
    family: Name | None = None
    canonical_id: Name | None = None
    """What it is called elsewhere, if the provider says."""
    alias_of: Name | None = None
    """Set when this name moves on to newer models by itself."""
    open_weights: bool | None = None
    stage: Literal["preview", "active", "deprecated", "retired"] | None = None
    released: Day | None = None
    retires: Day | None = None
    knowledge_until: Day | None = None

    reads: frozenset[Media] | None = None
    writes: frozenset[Media] | None = None
    limits: Limits = Limits()
    can: Abilities = Abilities()
    doors: tuple[Door, ...] = ()
    privacy: Privacy = Privacy()

    paid_by: Literal["use", "plan"] | None = None
    prices: tuple[Price, ...] = ()
    """For a plan, what use counts for against the allowance. Empty means unknown, not free."""
    allowances: tuple[Allowance, ...] = ()

    sources: dict[str, Word] = Field(default_factory=dict)
    """Who said it, for each field that did not come from the provider, by dotted name."""
    not_understood: tuple[str, ...] = ()
    """Names of fields the provider sent that no reader knows. New ones are worth a look."""

    @model_validator(mode="after")
    def _agrees_with_itself(self) -> Self:
        lines = [(p.what, p.per, p.when) for p in self.prices]
        if len(set(lines)) != len(lines):
            raise ValueError("two prices for the same thing at the same time")
        effort = self.can.effort
        if effort and effort.default and effort.levels and effort.default not in effort.levels:
            raise ValueError("the usual effort is not one of the levels")
        return self
