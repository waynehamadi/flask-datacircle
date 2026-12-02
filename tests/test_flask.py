"""The extension, the blueprint and the Jinja helpers in a Flask app, on a stand-in of the API."""
import logging

import pytest
from flask import Flask, render_template_string, url_for
from jinja2 import DictLoader

from conftest import make_app
from flask_datacircle import Datacircle, DatacircleClient, DatacircleError, datacircle_blueprint, get_client

BEST = {"api": "Employee email", "slug": "email-finder", "bestPage": "https://datacircle.dev/best-email-finder-api",
        "plans": [{"rank": 1, "provider": "GetProspect", "plan": "Growth 50k", "score": 84, "perThousand": 7.98,
                   "page": "https://datacircle.dev/find-email-apis/getprospect/x"},
                  {"rank": None, "provider": "<b>Bad</b>", "plan": "A & B", "score": None, "perThousand": 0.0174, "page": None}]}


def test_extension_gives_the_app_a_client(app, stand_in):
    client = app.extensions["datacircle"]
    assert isinstance(client, DatacircleClient) and client.base_url == stand_in.url and client.timeout == 30
    assert app.config["DATACIRCLE_TIMEOUT"] == 30 and app.config["DATACIRCLE_CACHE_TIMEOUT"] == 3600
    with app.app_context():
        assert get_client() is client


def test_config_read(stand_in):
    app = make_app(stand_in.url, DATACIRCLE_TIMEOUT=5, DATACIRCLE_CACHE_TIMEOUT=0)
    assert app.extensions["datacircle"].timeout == 5 and app.extensions["datacircle"].cache_timeout == 0


def test_init_app_in_a_factory_one_client_each(stand_in):
    datacircle = Datacircle()
    apps = []
    for _ in range(2):
        app = Flask(__name__)
        app.config["DATACIRCLE_BASE_URL"] = stand_in.url
        datacircle.init_app(app)
        apps.append(app)
    assert apps[0].extensions["datacircle"] is not apps[1].extensions["datacircle"]
    stand_in.answer((200, BEST))
    for app in apps:
        with app.app_context():
            assert datacircle.best_plans("email-finder", limit=2) == BEST
            assert datacircle.client is app.extensions["datacircle"]
    assert len(stand_in.asked) == 2


def test_methods_call_the_current_app(app, stand_in):
    stand_in.answer((200, {"plans": []}))
    datacircle = Datacircle()
    with app.app_context():
        datacircle.list_apis()
        datacircle.best_plans("email-finder", limit=3)
        datacircle.search_plans(api="email-finder", sort="price", limit=2)
        datacircle.provider("bright-data", plans="best")
    assert [p for p, _ in stand_in.asked] == ["/v1/apis", "/v1/apis/email-finder/best?limit=3",
                                              "/v1/plans?api=email-finder&sort=price&limit=2",
                                              "/v1/providers/bright-data?plans=best"]


def test_a_cache_of_your_own_or_none(stand_in):
    app = Flask(__name__)
    app.config["DATACIRCLE_BASE_URL"] = stand_in.url
    Datacircle(app, cache=None)
    stand_in.answer((200, BEST))
    with app.app_context():
        get_client().best_plans("email-finder")
        get_client().best_plans("email-finder")
    assert len(stand_in.asked) == 2


def test_blueprint_without_the_extension(stand_in):
    app = Flask(__name__)
    app.config["DATACIRCLE_BASE_URL"] = stand_in.url
    app.register_blueprint(datacircle_blueprint, url_prefix="/dc")
    stand_in.answer((200, [{"slug": "email-finder"}]))
    answer = app.test_client().get("/dc/apis")
    assert answer.status_code == 200 and answer.get_json() == [{"slug": "email-finder"}]


def test_blueprint_paths_and_parameters(app, stand_in):
    stand_in.answer((200, {"ok": 1}, {"plain": True}))
    web = app.test_client()
    for path in ["/datacircle/apis", "/datacircle/apis/email-finder/best?limit=3&x=1",
                 "/datacircle/plans?api=email-finder&query=bright+data&sort=price&limit=5&offset=5&key=k",
                 "/datacircle/providers/bright-data?plans=none&y=2"]:
        answer = web.get(path)
        assert answer.status_code == 200 and answer.mimetype == "application/json" and answer.data == b'{"ok": 1}'
    assert [p for p, _ in stand_in.asked] == ["/v1/apis", "/v1/apis/email-finder/best?limit=3",
                                              "/v1/plans?api=email-finder&query=bright+data&sort=price&limit=5&offset=5",
                                              "/v1/providers/bright-data?plans=none"]


def test_blueprint_refusals(app, stand_in):
    web = app.test_client()
    stand_in.answer((404, {"error": "no API has the slug nope", "slugs": ["email-finder"]}))
    answer = web.get("/datacircle/apis/nope/best")
    assert answer.status_code == 404 and answer.get_json() == {"error": "no API has the slug nope", "slugs": ["email-finder"]}
    stand_in.answer((429, {"error": "slow down"}, {"Retry-After": "30"}))
    answer = web.get("/datacircle/plans")
    assert answer.status_code == 429 and answer.headers["Retry-After"] == "30"
    stand_in.answer((500, b"oops", {"Content-Type": "text/plain"}))
    answer = web.get("/datacircle/providers/x")
    assert answer.status_code == 502 and answer.get_json() == {"error": "datacircle: 500"}


def test_blueprint_methods_and_names(app):
    web = app.test_client()
    assert web.post("/datacircle/apis").status_code == 405
    with app.test_request_context():
        assert url_for("datacircle.apis") == "/datacircle/apis"
        assert url_for("datacircle.best", slug="email-finder", limit=3) == "/datacircle/apis/email-finder/best?limit=3"
        assert url_for("datacircle.plans") == "/datacircle/plans"
        assert url_for("datacircle.provider", slug="bright-data") == "/datacircle/providers/bright-data"


def test_jinja_table_escaped_and_credit(app, stand_in):
    stand_in.answer((200, BEST))
    with app.test_request_context():
        html = render_template_string('{{ datacircle_best_plans("email-finder", limit=2, css_class="wide") }}'
                                      '{{ datacircle_credit() }}')
    assert '<table class="datacircle datacircle-best wide">' in html
    assert 'Scores and prices from <a href="https://datacircle.dev/best-email-finder-api">Datacircle</a>' in html
    assert '<td>1</td><td><a href="https://datacircle.dev/find-email-apis/getprospect/x">GetProspect</a></td>' in html
    assert "<td>$7.98</td>" in html and "<td>$0.017</td>" in html
    assert "&lt;b&gt;Bad&lt;/b&gt;" in html and "A &amp; B" in html and "<td>–</td>" in html
    assert html.count("<tr><td>") == 2
    assert html.endswith('<p class="datacircle-credit">Scores and prices from <a href="https://datacircle.dev">Datacircle</a>.</p>')
    assert stand_in.asked[0][0] == "/v1/apis/email-finder/best?limit=2"


def test_jinja_failed_call_renders_nothing(app, stand_in, caplog):
    stand_in.answer((404, {"error": "no API has the slug nope"}))
    with app.test_request_context(), caplog.at_level(logging.WARNING, "flask_datacircle"):
        html = render_template_string('[{{ datacircle_best_plans("nope") }}]{% set b = datacircle_best("nope") %}{{ b }}')
    assert html == "[]None" and "no API has the slug nope" in caplog.text


def test_jinja_best_for_markup_of_your_own(app, stand_in):
    stand_in.answer((200, BEST))
    with app.test_request_context():
        html = render_template_string('{% set best = datacircle_best("email-finder", limit=2) %}'
                                      '{% for p in best.plans %}{{ p.provider }}:{{ p.perThousand|datacircle_dollars }};{% endfor %}'
                                      '{{ datacircle_credit("https://datacircle.dev/x", css_class="small") }}')
    assert html.startswith("GetProspect:$7.98;&lt;b&gt;Bad&lt;/b&gt;:$0.017;")
    assert '<p class="datacircle-credit small">' in html and 'href="https://datacircle.dev/x"' in html


def test_jinja_table_template_of_your_own(stand_in):
    app = make_app(stand_in.url)
    app.jinja_loader = DictLoader({"flask_datacircle/best_plans.html": "mine: {{ best.plans|length }} {{ link }}"})
    stand_in.answer((200, BEST))
    with app.test_request_context():
        assert render_template_string('{{ datacircle_best_plans("email-finder") }}') == \
            "mine: 2 https://datacircle.dev/best-email-finder-api"


@pytest.mark.parametrize("value,shown", [(7.98, "$7.98"), (1250, "$1,250.00"), (0.0174, "$0.017"), (0.1497, "$0.15"),
                                         (0, "$0.00"), (None, "–"), ("", "–"), ("x", "–"), (float("nan"), "–")])
def test_dollars(app, value, shown):
    with app.app_context():
        assert app.jinja_env.filters["datacircle_dollars"](value) == shown


def test_errors_raised_in_a_view(app, stand_in):
    @app.get("/mine")
    def mine():
        try:
            return get_client().best_plans("nope")
        except DatacircleError as error:
            return {"status": error.status, "message": error.message}, error.status

    stand_in.answer((404, {"error": "no API has the slug nope"}))
    answer = app.test_client().get("/mine")
    assert answer.status_code == 404 and answer.get_json() == {"status": 404, "message": "no API has the slug nope"}
