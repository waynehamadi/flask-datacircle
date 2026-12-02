"""The Flask extension: Datacircle(app), or datacircle = Datacircle() then datacircle.init_app(app) in an app factory.

Its settings, read by init_app from app.config: DATACIRCLE_TIMEOUT (30, seconds to wait for the API) and
DATACIRCLE_CACHE_TIMEOUT (3600, seconds an answer is kept; 0 for none). It adds Jinja globals and a filter:

    {{ datacircle_best_plans("email-finder", limit=3) }}    a table of one API's best plans
    {% set best = datacircle_best("email-finder", limit=3) %}    the API's answer, for markup of your own
    {{ datacircle_credit() }}                                a line linking https://datacircle.dev
    {{ plan.perThousand|datacircle_dollars }}                a price per 1,000 in dollars

The data is under CC BY 4.0: keep a link to datacircle.dev near it on your page. A call that fails renders nothing and is
logged on the "flask_datacircle" logger."""

import weakref
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from flask import Flask, current_app
from jinja2 import Environment, Template, TemplateNotFound
from markupsafe import Markup

from .client import BASE_URL, DatacircleClient, DatacircleError, logger

HOME = "https://datacircle.dev"
TABLE = "flask_datacircle/best_plans.html"
_tables: "weakref.WeakKeyDictionary[Environment, Template]" = weakref.WeakKeyDictionary()


def _client_for(app: Flask, cache: Any = "memory") -> DatacircleClient:
    app.config.setdefault("DATACIRCLE_TIMEOUT", 30)
    app.config.setdefault("DATACIRCLE_CACHE_TIMEOUT", 3600)
    return DatacircleClient(base_url=app.config.get("DATACIRCLE_BASE_URL") or BASE_URL,
                            timeout=app.config["DATACIRCLE_TIMEOUT"], cache=cache,
                            cache_timeout=app.config["DATACIRCLE_CACHE_TIMEOUT"])


def get_client(app: Optional[Flask] = None) -> DatacircleClient:
    """The client of app, or of the current app: the one Datacircle(app) made, else one made once from app.config."""
    app = app or current_app._get_current_object()  # type: ignore[attr-defined]
    client = app.extensions.get("datacircle")
    if client is None:
        client = app.extensions.setdefault("datacircle", _client_for(app))
    return client


class Datacircle:
    """Datacircle's open API in a Flask app. No key.

    cache: where answers are kept, an in-process MemoryCache for each app when left out, None for no cache, or any object
    with get(key) and set(key, value, timeout), like Flask-Caching's Cache. Each method calls the current app's client."""

    def __init__(self, app: Optional[Flask] = None, *, cache: Any = "memory") -> None:
        self.cache = cache
        if app is not None:
            self.init_app(app)

    def init_app(self, app: Flask) -> None:
        app.extensions["datacircle"] = _client_for(app, self.cache)
        app.add_template_global(best, "datacircle_best")
        app.add_template_global(best_plans, "datacircle_best_plans")
        app.add_template_global(credit, "datacircle_credit")
        app.add_template_filter(dollars, "datacircle_dollars")

    @property
    def client(self) -> DatacircleClient:
        """The current app's client."""
        return get_client()

    def list_apis(self) -> list:
        """GET /apis: every API on the sheet, in its order, with its slug, its counts and its best plan."""
        return get_client().list_apis()

    def best_plans(self, slug: str, *, limit: Optional[int] = None) -> dict:
        """GET /apis/{slug}/best: the API's plans, best first by score, each with its rank. limit: 1 to 50, 10 when None."""
        return get_client().best_plans(slug, limit=limit)

    def search_plans(self, *, api: Optional[str] = None, query: Optional[str] = None, sort: Optional[str] = None,
                     limit: Optional[int] = None, offset: Optional[int] = None) -> dict:
        """GET /plans: every plan, or an API's, or those whose provider or plan name holds every word of query.
        sort: score (the default), provider or price. limit: 1 to 50, 10 when None."""
        return get_client().search_plans(api=api, query=query, sort=sort, limit=limit, offset=offset)

    def provider(self, slug: str, *, plans: Optional[str] = None) -> dict:
        """GET /providers/{slug}: one provider on each API it sells, with its rank there. plans: all (the default),
        best (its best plan on each API alone) or none (the ranks alone): a big provider's every plan is megabytes."""
        return get_client().provider(slug, plans=plans)


def best(slug: str, limit: Optional[int] = None) -> Optional[dict]:
    """The answer of GET /apis/{slug}/best: {"api", "bestPage", "plans": [{"rank", "provider", "plan", "score",
    "perThousand", "page", ...}]}, None when the call failed."""
    try:
        return get_client().best_plans(str(slug), limit=limit)
    except DatacircleError as error:
        logger.warning("datacircle: the best plans of %r: %s", slug, error)
        return None


def best_plans(slug: str, limit: Optional[int] = None, css_class: str = "") -> Markup:
    """A table of one API's best plans, best first: rank, provider (a link to the plan's page on datacircle.dev), plan,
    score out of 100 and $ per 1,000. Its caption links the API's page of best plans. Nothing when the call failed.
    Its template is flask_datacircle/best_plans.html: one of that name in your templates folder is used instead."""
    found = best(slug, limit)
    if not found:
        return Markup("")
    env = current_app.jinja_env
    try:
        table = env.get_template(TABLE)
    except TemplateNotFound:
        table = _tables.get(env)
        if table is None:
            table = _tables[env] = env.from_string((Path(__file__).parent / "templates" / TABLE).read_text("utf-8"))
    return Markup(table.render(best=found, css_class=css_class,
                               link=found.get("bestPage") or found.get("sheetPage") or HOME))


def credit(href: str = HOME, css_class: str = "") -> Markup:
    """A line crediting Datacircle, "Scores and prices from Datacircle.", linking https://datacircle.dev or href."""
    classes = "datacircle-credit" + (f" {css_class}" if css_class else "")
    return Markup('<p class="{}">Scores and prices from <a href="{}">Datacircle</a>.</p>').format(classes, href or HOME)


def dollars(value: Any) -> str:
    """A price per 1,000 in dollars: $7.98, $1,250.00, two digits kept below $0.10 as $0.017, a dash for none."""
    if value is None or value == "":
        return "–"
    try:
        number = Decimal(str(value))
    except ArithmeticError:
        return "–"
    if not number.is_finite():
        return "–"
    if 0 < number < Decimal("0.1"):
        return f"${number:.{1 - number.adjusted()}f}"
    return f"${number:,.2f}"

