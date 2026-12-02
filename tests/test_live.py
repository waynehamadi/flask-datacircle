"""On the live API, with DATACIRCLE_LIVE=1: each call through the client, the extension, the blueprint and Jinja."""
import os

import pytest
from flask import Flask, render_template_string

from flask_datacircle import BASE_URL, Datacircle, DatacircleClient, DatacircleError, datacircle_blueprint

pytestmark = pytest.mark.skipif(os.environ.get("DATACIRCLE_LIVE") != "1", reason="DATACIRCLE_LIVE=1 calls the live API")


@pytest.fixture
def app():
    app = Flask(__name__)
    datacircle = Datacircle(app)
    app.register_blueprint(datacircle_blueprint, url_prefix="/datacircle")
    app.config["datacircle"] = datacircle
    return app


def test_client_live():
    c = DatacircleClient(cache=None)
    assert c.base_url == BASE_URL
    apis = c.list_apis()
    assert len(apis) > 10 and {"email-finder", "linkedin-profile"} <= {a["slug"] for a in apis}
    best = c.best_plans("email-finder", limit=3)
    assert best["api"] and len(best["plans"]) == 3 and best["plans"][0]["rank"] == 1
    found = c.search_plans(query="bright data", sort="price", limit=5)
    assert found["total"] > 0 and len(found["plans"]) == 5
    assert all("bright data" in (p["provider"] + " " + p["plan"]).lower() for p in found["plans"])
    one = c.provider("bright-data", plans="best")
    assert one["provider"] == "Bright Data" and one["apis"]
    with pytest.raises(DatacircleError) as raised:
        c.best_plans("bright-data")
    assert raised.value.status == 404 and "email-finder" in raised.value.body["slugs"]


def test_extension_live(app):
    datacircle = app.config["datacircle"]
    with app.app_context():
        assert datacircle.list_apis()[0]["slug"]
        assert len(datacircle.best_plans("linkedin-profile", limit=2)["plans"]) == 2
        assert len(datacircle.search_plans(api="email-finder", sort="price", limit=3)["plans"]) == 3
        assert "plans" not in datacircle.provider("bright-data", plans="none")["apis"][0]


def test_blueprint_live(app):
    web = app.test_client()
    assert web.get("/datacircle/apis").get_json()[0]["slug"]
    assert len(web.get("/datacircle/apis/email-finder/best?limit=2").get_json()["plans"]) == 2
    assert len(web.get("/datacircle/plans?api=email-finder&sort=price&limit=3").get_json()["plans"]) == 3
    assert "plans" not in web.get("/datacircle/providers/bright-data?plans=none").get_json()["apis"][0]
    answer = web.get("/datacircle/apis/nope/best")
    assert answer.status_code == 404 and answer.get_json()["error"] == "no API has the slug nope"


def test_jinja_live(app):
    with app.test_request_context():
        html = render_template_string('{{ datacircle_best_plans("email-finder", limit=3) }}{{ datacircle_credit() }}')
    assert html.count("<tr><td>") == 3 and 'href="https://datacircle.dev/best-email-finder-api"' in html
    assert 'Scores and prices from <a href="https://datacircle.dev">Datacircle</a>.' in html
