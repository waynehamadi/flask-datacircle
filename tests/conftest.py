import pytest
from flask import Flask

from flask_datacircle import Datacircle, datacircle_blueprint
from standin import StandIn


@pytest.fixture
def stand_in():
    s = StandIn()
    yield s
    s.close()


def make_app(base_url, **config):
    app = Flask(__name__)
    app.config.update(DATACIRCLE_BASE_URL=base_url, **config)
    Datacircle(app)
    app.register_blueprint(datacircle_blueprint, url_prefix="/datacircle")
    return app


@pytest.fixture
def app(stand_in):
    return make_app(stand_in.url)
