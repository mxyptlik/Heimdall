"""Settings from the environment. Anything missing or malformed stops start-up."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import Catalog, load_catalog
from .judge import JudgeSettings
from .mail import LOCAL, MailSettings
from .money import MAX_CAP_NANOS, usd_to_nanos
from .plan_usage import BackoffSchedule
from .pool import Model, Pool, PoolError, load_pool
from .score_fetch import check_url
from .signin import GOOGLE, SignInSettings, is_loopback


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class ReaderSettings:
    """The decision model that recognises the task of a request."""

    model: str
    input_usd_per_million: Decimal


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    api_key: str = field(repr=False)
    provider_key: str = field(repr=False)
    operator_key: str = field(repr=False)
    """Empty when nobody may use the operator routes."""
    sign_in: SignInSettings | None
    sign_up_cap_nanos: int | None
    """What a new person's own workspace may spend. None if people must be invited."""
    mail: MailSettings | None
    workspace_id: str
    cap_nanos: int
    requests_per_minute: int
    concurrent_requests: int
    pool: Pool | None
    """A table written by hand, which replaces the choice from published evidence."""
    catalog: Catalog | None
    reader: ReaderSettings | None
    provider_url: str
    provider_timeout_s: float
    provider_idle_s: float
    host: str
    port: int
    workers: int
    offer_interval_s: float
    """How often the background offer and plan usage refreshes run. Zero turns them off."""
    workspace_lists: bool = True
    """Read each connection's model list with its own key, while offer refresh is on."""
    plan_backoff_start_s: float = 900.0
    """First wait before re-checking a plan whose renewal time is unknown (15 minutes)."""
    plan_backoff_factor: int = 2
    """Multiplier for each further unknown-renewal check."""
    plan_backoff_cap_s: float = 28800.0
    """Largest wait between unknown-renewal checks (8 hours)."""
    connection_secret: str | None = field(default=None, repr=False)
    """Encrypts provider keys saved by workspace connections. None disables connecting."""
    openai_api_key: str | None = field(default=None, repr=False)
    anthropic_api_key: str | None = field(default=None, repr=False)
    google_api_key: str | None = field(default=None, repr=False)
    reader_choices: tuple[ReaderSettings, ...] = ()
    """Decision models a workspace may choose instead of `reader`. Empty: only that, or none."""
    scores_url: str | None = field(default=None, repr=False)
    """Where the shared score file is downloaded from. None turns it off; there is no default."""
    scores_file: Path | None = None
    """Where the last good score file is kept. Set whenever `scores_url` is."""
    own_key_spend: bool = False
    """Whether calls on a workspace's own key count against its own limit, not the cap."""

    judge: JudgeSettings | None = None
    """The judge of finished answers. None: nothing is judged."""

    @property
    def models(self) -> Mapping[str, Model]:
        source = self.pool or self.catalog
        return {} if source is None else source.models

    @property
    def plan_backoff(self) -> BackoffSchedule:
        return BackoffSchedule(
            start=timedelta(seconds=self.plan_backoff_start_s),
            factor=self.plan_backoff_factor,
            cap=timedelta(seconds=self.plan_backoff_cap_s),
        )


def _reader(env: Mapping[str, str]) -> ReaderSettings | None:
    names = ("HEIMDALL_TASK_READER", "HEIMDALL_TASK_READER_USD_PER_MILLION")
    model, price = (env.get(name, "").strip() for name in names)
    if not (model or price):
        return None
    try:
        usd = Decimal(price)
    except InvalidOperation as exc:
        raise ConfigError(f"the task reader needs both of {', '.join(names)}") from exc
    if not model or not usd.is_finite() or not 0 <= usd <= 100:
        raise ConfigError("the task reader needs a model and a price from 0 to 100")
    return ReaderSettings(model, usd)


def _reader_choices(env: Mapping[str, str]) -> tuple[ReaderSettings, ...]:
    """`model=price` pairs split by commas. The price is in USD per million input tokens."""
    name = "HEIMDALL_TASK_READER_CHOICES"
    wrong = f"{name} needs model=price pairs, each model once, with prices from 0 to 100"
    found: dict[str, ReaderSettings] = {}
    for pair in filter(None, (part.strip() for part in env.get(name, "").split(","))):
        model, _, price = (part.strip() for part in pair.partition("="))
        try:
            usd = Decimal(price)
        except InvalidOperation as exc:
            raise ConfigError(wrong) from exc
        # "default" and "off" are what a workspace says to choose no model of its own.
        if model in ("", "default", "off") or model in found:
            raise ConfigError(wrong)
        if not usd.is_finite() or not 0 <= usd <= 100:
            raise ConfigError(wrong)
        found[model] = ReaderSettings(model, usd)
    own = _reader(env)
    if own is not None and own.model in found and found[own.model] != own:
        raise ConfigError(
            f"{own.model} has two different prices, in HEIMDALL_TASK_READER_USD_PER_MILLION"
            f" and in {name}. Give one price, or leave it out of {name}."
        )
    return tuple(found.values())


def _judge(env: Mapping[str, str]) -> JudgeSettings | None:
    """None, so that nothing is judged, unless it is switched on and fully set up."""
    on = _switch(env, "HEIMDALL_JUDGE")
    model, price, host, ours, everyones = (
        env.get(f"HEIMDALL_JUDGE_{name}", "").strip()
        for name in ("MODEL", "USD_PER_MILLION", "HOST", "WORKSPACE_USD", "SERVER_USD")
    )
    try:
        usd = Decimal(price or "0")
        budgets = usd_to_nanos(ours or "0"), usd_to_nanos(everyones or "0")
        sample = float(env.get("HEIMDALL_JUDGE_SAMPLE", "").strip() or "0.05")
        cap = int(env.get("HEIMDALL_JUDGE_CAP", "").strip() or "10")
    except (ValueError, InvalidOperation) as exc:
        raise ConfigError("the judge's price, budgets, sample and cap must be numbers") from exc
    if not (usd.is_finite() and 0 <= usd <= 100 and 0 <= sample <= 1 and cap >= 1):
        raise ConfigError("the judge needs a price from 0 to 100, a sample from 0 to 1 and a cap")
    if not all(0 <= budget <= MAX_CAP_NANOS for budget in budgets):
        raise ConfigError("the judge's budgets must be between 0 and 1000000")
    if not (on and model and price and host and all(budgets)):
        return None
    name = env.get("HEIMDALL_JUDGE_PROVIDER_NAME", "").strip() or host
    return JudgeSettings(model, usd, host, name, budgets[0], budgets[1], sample, cap)


def _sign_in(env: Mapping[str, str]) -> SignInSettings | None:
    names = ("HEIMDALL_GOOGLE_CLIENT_ID", "HEIMDALL_GOOGLE_CLIENT_SECRET", "HEIMDALL_PUBLIC_URL")
    client_id, secret, url = (env.get(name, "").strip() for name in names)
    if not (client_id or secret or url):
        return None
    if not (client_id and secret and url):
        raise ConfigError(f"sign-in needs all of {', '.join(names)}")
    issuer = env.get("HEIMDALL_OIDC_ISSUER", GOOGLE).rstrip("/")
    url = url.rstrip("/")
    for name, value in (("HEIMDALL_PUBLIC_URL", url), ("HEIMDALL_OIDC_ISSUER", issuer)):
        if not value.startswith("https://") and not is_loopback(value):
            raise ConfigError(f"{name} must start with https:// unless it is this computer")
    parts = urlsplit(url)
    if url != f"{parts.scheme}://{parts.netloc}" or "@" in parts.netloc:
        raise ConfigError("HEIMDALL_PUBLIC_URL must be an address with no path")
    return SignInSettings(client_id, secret, url, issuer)


def _sign_up(env: Mapping[str, str], sign_in: SignInSettings | None) -> int | None:
    given = env.get("HEIMDALL_SIGN_UP_CAP_USD", "").strip()
    if not given:
        return None
    if sign_in is None:
        raise ConfigError("HEIMDALL_SIGN_UP_CAP_USD needs Google sign-in to be set up")
    try:
        cap = usd_to_nanos(given)
    except ValueError as exc:
        raise ConfigError("HEIMDALL_SIGN_UP_CAP_USD must be an amount such as 1.00") from exc
    if not 0 <= cap <= MAX_CAP_NANOS:
        raise ConfigError("HEIMDALL_SIGN_UP_CAP_USD must be between 0 and 1000000")
    return cap


def _mail(env: Mapping[str, str], sign_in: SignInSettings | None) -> MailSettings | None:
    host = env.get("HEIMDALL_SMTP_HOST", "").strip()
    sender = env.get("HEIMDALL_MAIL_FROM", "").strip()
    username = env.get("HEIMDALL_SMTP_USERNAME", "").strip()
    password = env.get("HEIMDALL_SMTP_PASSWORD", "")
    if not (host or sender or username or password):
        return None
    if not host or "@" not in sender or any(c.isspace() for c in sender):
        raise ConfigError("email needs HEIMDALL_SMTP_HOST and an address in HEIMDALL_MAIL_FROM")
    if bool(username) != bool(password) or not (username or host in LOCAL):
        raise ConfigError("email needs HEIMDALL_SMTP_USERNAME and HEIMDALL_SMTP_PASSWORD")
    if sign_in is None:
        raise ConfigError("invitation emails need Google sign-in to be set up")
    try:
        port = int(env.get("HEIMDALL_SMTP_PORT", "587"))
    except ValueError as exc:
        raise ConfigError("HEIMDALL_SMTP_PORT must be a number") from exc
    return MailSettings(host, port, username, password, sender)


def _database(url: str) -> str:
    """Checked here because the driver's own complaint can quote part of the password."""
    if not url:
        raise ConfigError("HEIMDALL_DATABASE_URL (or DATABASE_URL) is required")
    try:
        parts = urlsplit(url)
    except ValueError:
        parts = urlsplit("")
    odd = parts.fragment or "@" in parts.path or "@" in parts.query
    if parts.scheme not in ("postgresql", "postgres") or odd:
        raise ConfigError(
            "HEIMDALL_DATABASE_URL (or DATABASE_URL) must be a postgresql:// address. In its"
            " password, write"
            " characters such as / # ? @ in their %-encoded form"
        )
    return url


def _provider_url(env: Mapping[str, str]) -> str:
    url = env.get("HEIMDALL_PROVIDER_URL", "https://openrouter.ai/api/v1").rstrip("/")
    if not url.startswith("https://") and not is_loopback(url):
        raise ConfigError("HEIMDALL_PROVIDER_URL must start with https:// or be this computer")
    return url


def _scores(env: Mapping[str, str]) -> tuple[str | None, Path | None]:
    """The score file's address and where to keep it. Nothing else is read without an address."""
    url = env.get("HEIMDALL_SCORES_URL", "").strip()
    if not url:
        return None, None
    try:
        check_url(url)
    except ValueError as exc:
        raise ConfigError(f"HEIMDALL_SCORES_URL: {exc}") from None
    given = env.get("HEIMDALL_SCORES_FILE", "").strip()
    try:
        path = Path(given) if given else Path.home() / ".cache" / "heimdall" / "scores.json"
        wrong = not path.is_absolute() or path.is_dir()
    except (OSError, RuntimeError, ValueError):
        wrong = True
    if wrong:
        raise ConfigError("HEIMDALL_SCORES_FILE must be the full path of a file")
    return url, path


def _switch(env: Mapping[str, str], name: str) -> bool:
    given = env.get(name, "").strip().lower()
    if given not in ("", "off", "on"):
        raise ConfigError(f"{name} must be on or off")
    return given == "on"


def _plan_backoff(env: Mapping[str, str]) -> tuple[float, int, float]:
    """Unknown-renewal waits: start seconds, growth factor and cap seconds.

    Defaults are 900, 2 and 28800 (15m, 30m, 1h, 2h, 4h, 8h).
    """
    try:
        start_s = float(env.get("HEIMDALL_PLAN_BACKOFF_START_S", "900"))
        cap_s = float(env.get("HEIMDALL_PLAN_BACKOFF_CAP_S", "28800"))
    except ValueError as exc:
        raise ConfigError(
            "HEIMDALL_PLAN_BACKOFF_START_S and HEIMDALL_PLAN_BACKOFF_CAP_S must be numbers"
        ) from exc
    if not math.isfinite(start_s) or not math.isfinite(cap_s) or start_s <= 0 or cap_s <= 0:
        raise ConfigError(
            "HEIMDALL_PLAN_BACKOFF_START_S and HEIMDALL_PLAN_BACKOFF_CAP_S must be positive"
        )
    try:
        factor = int(env.get("HEIMDALL_PLAN_BACKOFF_FACTOR", "2"))
    except ValueError as exc:
        raise ConfigError(
            "HEIMDALL_PLAN_BACKOFF_FACTOR must be a whole number from 1 to 100"
        ) from exc
    if not 1 <= factor <= 100:
        raise ConfigError("HEIMDALL_PLAN_BACKOFF_FACTOR must be a whole number from 1 to 100")
    return start_s, factor, cap_s


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    def need(name: str) -> str:
        value = env.get(name, "").strip()
        if not value:
            raise ConfigError(f"{name} is required")
        return value

    def either(name: str, theirs: str) -> str:
        """Our own name, or the one hosting platforms set. Ours wins."""
        return env.get(name, "").strip() or env.get(theirs, "").strip()

    api_key = need("HEIMDALL_API_KEY")
    if len(api_key) < 24:
        raise ConfigError("HEIMDALL_API_KEY must be at least 24 characters")
    try:
        cap = usd_to_nanos(need("HEIMDALL_CAP_USD"))
        timeout = float(env.get("HEIMDALL_PROVIDER_TIMEOUT_S", "1800"))
        idle = float(env.get("HEIMDALL_PROVIDER_IDLE_S", "300"))
        port = int(either("HEIMDALL_PORT", "PORT") or "8080")
        per_minute = int(env.get("HEIMDALL_REQUESTS_PER_MINUTE", "600"))
        at_once = int(env.get("HEIMDALL_CONCURRENT_REQUESTS", "50"))
    except ValueError as exc:
        raise ConfigError("cap, limits, timeouts and port must be valid numbers") from exc
    try:
        workers = int(env.get("HEIMDALL_WORKERS", "1"))
    except ValueError as exc:
        raise ConfigError("HEIMDALL_WORKERS must be a whole number from 1 to 64") from exc
    if not 1 <= workers <= 64:
        raise ConfigError("HEIMDALL_WORKERS must be a whole number from 1 to 64")
    try:
        offer_interval = float(env.get("HEIMDALL_OFFER_INTERVAL_S", "3600"))
    except ValueError as exc:
        raise ConfigError("HEIMDALL_OFFER_INTERVAL_S must be 0 (off) or from 60 to 86400") from exc
    if not (offer_interval == 0 or 60 <= offer_interval <= 86400):
        raise ConfigError("HEIMDALL_OFFER_INTERVAL_S must be 0 (off) or from 60 to 86400")
    workspace_lists = env.get("HEIMDALL_WORKSPACE_LISTS", "1").strip() or "1"
    if workspace_lists not in ("0", "1"):
        raise ConfigError("HEIMDALL_WORKSPACE_LISTS must be 0 (off) or 1")
    plan_backoff_start_s, plan_backoff_factor, plan_backoff_cap_s = _plan_backoff(env)
    if not 0 <= cap <= MAX_CAP_NANOS:
        raise ConfigError("HEIMDALL_CAP_USD must be between 0 and 1000000")
    if not 0 < timeout <= 7200 or not 0 < idle <= 7200:
        raise ConfigError("provider timeouts must be between 0 and 7200 seconds")
    if not 1 <= per_minute <= 100_000 or not 1 <= at_once <= 10_000:
        raise ConfigError("request limits are out of range")
    operator_key = env.get("HEIMDALL_OPERATOR_KEY", "").strip()
    if operator_key and (len(operator_key) < 24 or operator_key == api_key):
        raise ConfigError(
            "HEIMDALL_OPERATOR_KEY must be at least 24 characters and not the API key"
        )
    provider_key = need("OPENROUTER_API_KEY")
    if provider_key in (api_key, operator_key):
        raise ConfigError("OPENROUTER_API_KEY must not be used as another key")
    connection_secret = env.get("HEIMDALL_CONNECTION_SECRET", "").strip() or None
    if connection_secret is not None and len(connection_secret) < 32:
        raise ConfigError("HEIMDALL_CONNECTION_SECRET must be at least 32 characters")
    openai_api_key = env.get("OPENAI_API_KEY", "").strip() or None
    anthropic_api_key = env.get("ANTHROPIC_API_KEY", "").strip() or None
    google_api_key = (
        env.get("GEMINI_API_KEY", "").strip() or env.get("GOOGLE_API_KEY", "").strip() or None
    )
    sign_in = _sign_in(env)
    scores_url, scores_file = _scores(env)
    try:
        table = env.get("HEIMDALL_POOL_FILE", "").strip()
        pool = load_pool(Path(table)) if table else None
        catalog = None if pool else load_catalog()
    except PoolError as exc:
        raise ConfigError(str(exc)) from exc
    return Settings(
        database_url=_database(either("HEIMDALL_DATABASE_URL", "DATABASE_URL")),
        api_key=api_key,
        operator_key=operator_key,
        sign_in=sign_in,
        sign_up_cap_nanos=_sign_up(env, sign_in),
        mail=_mail(env, sign_in),
        requests_per_minute=per_minute,
        concurrent_requests=at_once,
        provider_key=provider_key,
        workspace_id=need("HEIMDALL_WORKSPACE_ID"),
        cap_nanos=cap,
        pool=pool,
        catalog=catalog,
        reader=None if pool else _reader(env),
        reader_choices=() if pool else _reader_choices(env),
        judge=None if pool else _judge(env),
        provider_url=_provider_url(env),
        provider_timeout_s=timeout,
        provider_idle_s=idle,
        host=env.get("HEIMDALL_HOST", "127.0.0.1"),
        port=port,
        workers=workers,
        offer_interval_s=offer_interval,
        workspace_lists=workspace_lists == "1",
        plan_backoff_start_s=plan_backoff_start_s,
        plan_backoff_factor=plan_backoff_factor,
        plan_backoff_cap_s=plan_backoff_cap_s,
        connection_secret=connection_secret,
        openai_api_key=openai_api_key,
        anthropic_api_key=anthropic_api_key,
        google_api_key=google_api_key,
        scores_url=scores_url,
        scores_file=scores_file,
        own_key_spend=_switch(env, "HEIMDALL_OWN_KEY_SPEND"),
    )
