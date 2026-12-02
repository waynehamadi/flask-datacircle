"""A blueprint answering the API's four calls from your app's own address, with the API's JSON as it sent it. Register it:
app.register_blueprint(datacircle_blueprint, url_prefix="/datacircle")."""

from typing import Callable, Iterable
from urllib.parse import quote

from flask import Blueprint, Response, jsonify, request

from .client import DatacircleError
from .extension import get_client

datacircle_blueprint = Blueprint("datacircle", __name__)


def _answer(path: str, names: Iterable[str]) -> Response:
    """The API's answer to path, sent only its own query parameters of the request's. A refusal is answered in the API's
    status and words, Retry-After kept on a 429."""
    try:
        body = get_client().raw(path, {name: request.args.get(name) for name in names})
    except DatacircleError as error:
        response = jsonify(error.body if error.body is not None else {"error": error.message})
        response.status_code = error.status
        if error.retry_after:
            response.headers["Retry-After"] = error.retry_after
        return response
    return Response(body, mimetype="application/json")


def _route(rule: str, endpoint: str, path: Callable[..., str], names: Iterable[str] = ()) -> None:
    def view(**kwargs: str) -> Response:
        return _answer(path(**kwargs), names)
    datacircle_blueprint.add_url_rule(rule, endpoint, view, methods=["GET"])


#: GET /apis: every API.
_route("/apis", "apis", lambda: "/apis")
#: GET /apis/<slug>/best?limit=: who is best for one API.
_route("/apis/<slug>/best", "best", lambda slug: f"/apis/{quote(slug, safe='')}/best", ["limit"])
#: GET /plans?api=&query=&sort=&limit=&offset=: plan search.
_route("/plans", "plans", lambda: "/plans", ["api", "query", "sort", "limit", "offset"])
#: GET /providers/<slug>?plans=: one provider on every API.
_route("/providers/<slug>", "provider", lambda slug: f"/providers/{quote(slug, safe='')}", ["plans"])
