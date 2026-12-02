# flask-datacircle

Find the best GTM APIs. We benchmark all the GTM APIs and we put the results on our website. GTM means go-to-market. GTM APIs are the APIs sales and marketing teams use.

Our website: https://datacircle.dev

With this package, a Flask app calls the public Datacircle API at https://api.datacircle.dev/v1. You need no key and no account.

| Method | What the method gives | Call |
| --- | --- | --- |
| `list_apis()` | Every GTM API on Datacircle, with the API's slug, number of plans, number of providers and best plan | `GET /apis` |
| `best_plans(slug, limit=)` | One API's plans, best score out of 100 first. Each plan comes with a rank and a price per 1,000 calls | `GET /apis/{slug}/best` |
| `search_plans(api=, query=, sort=, limit=, offset=)` | Plans that match a provider or plan name, on all APIs or on one API. You can sort them by score, provider or price | `GET /plans` |
| `provider(slug, plans=)` | The APIs a provider sells, and the provider's rank on each API | `GET /providers/{slug}` |

The package has a blueprint and Jinja helpers too. With the blueprint, you serve all four Datacircle API calls from your own app's address. The Jinja helpers show an API's best plans on your pages. The package keeps each answer in memory for an hour. The package works on Flask 2.3 or later, with Python 3.9 or later.

## Install

```bash
pip install flask-datacircle
```

## Use the extension in a view

```python
from flask import Flask
from flask_datacircle import Datacircle

app = Flask(__name__)
datacircle = Datacircle(app)


@app.get("/best/<slug>")
def best(slug):
    return datacircle.best_plans(slug, limit=3)
```

`GET /best/email-finder` on this app returns the three best plans to find a person's work email.

With an app factory, make the extension first and call `init_app`:

```python
from flask import Flask
from flask_datacircle import Datacircle

datacircle = Datacircle()


def create_app():
    app = Flask(__name__)
    datacircle.init_app(app)

    @app.get("/apis")
    def apis():
        return {"apis": datacircle.list_apis()}

    return app
```

## Register the blueprint

```python
from flask import Flask
from flask_datacircle import Datacircle, datacircle_blueprint

app = Flask(__name__)
Datacircle(app)
app.register_blueprint(datacircle_blueprint, url_prefix="/datacircle")
```

| Path on your app | Datacircle API call |
| --- | --- |
| `GET /datacircle/apis` | `GET /apis` |
| `GET /datacircle/apis/{slug}/best?limit=3` | `GET /apis/{slug}/best` |
| `GET /datacircle/plans?api=&query=&sort=&limit=&offset=` | `GET /plans` |
| `GET /datacircle/providers/{slug}?plans=best` | `GET /providers/{slug}` |

Your app passes on the Datacircle API's own query parameters. Your app drops any other query parameters. Your app returns the Datacircle API's JSON unchanged. Use these endpoint names with `url_for`: `datacircle.apis`, `datacircle.best`, `datacircle.plans` and `datacircle.provider`.

## Show an API's best plans on a page

```python
from flask import Flask, render_template_string
from flask_datacircle import Datacircle

app = Flask(__name__)
Datacircle(app)


@app.get("/")
def home():
    return render_template_string('{{ datacircle_best_plans("email-finder", limit=3) }}')
```

`datacircle_best_plans` shows a table of the three best plans to find a person's work email. Each row has a rank, a provider, a plan, a score out of 100 and a price per 1,000 emails. Each provider links to the plan's page on datacircle.dev. The table's caption links to Datacircle.

To write your own HTML, put the plans in a variable:

```jinja
{% set best = datacircle_best("email-finder", limit=3) %}
<ul>
  {% for plan in best.plans %}
    <li>{{ plan.provider }}, {{ plan.plan }}: {{ plan.perThousand|datacircle_dollars }} per 1,000</li>
  {% endfor %}
</ul>
{{ datacircle_credit() }}
```

`datacircle_credit()` adds a line with a link to https://datacircle.dev: "Scores and prices from Datacircle." Our data is under CC BY 4.0. Keep a link to datacircle.dev near our data on your page.

After a failed call to Datacircle, `datacircle_best_plans` shows nothing. After a failed call, `datacircle_best` gives `None`. `datacircle_best_plans` and `datacircle_best` log the error to the `flask_datacircle` logger. To change the table, copy `flask_datacircle/best_plans.html` from the package into your own templates folder.

## Errors

A call that fails raises a `DatacircleError`. The blueprint returns the API's status and the API's message, like a 404 and `{"error": "no API has the slug bright-data", "slugs": [...]}`.

| Case | Status |
| --- | --- |
| The API refuses the call, like an unknown slug or a limit over 50 | The API's own 400 or 404 |
| More than 60 calls in a minute from your server | 429, after one retry at the API's wait time |
| The API fails or can't be reached | 502 |
| No answer within the timeout | 504 |

```python
from flask import Flask
from flask_datacircle import Datacircle, DatacircleError

app = Flask(__name__)
datacircle = Datacircle(app)

with app.app_context():
    try:
        datacircle.best_plans("bright-data")
    except DatacircleError as error:
        print(error.status, error.message)
```

`error.status` is the HTTP status: 400, 404, 429, 502 or 504. `error.message` is the API's message. `error.body` is the API's answer. On an unknown slug, `error.body` holds the list of every API slug. On a 429, `error.retry_after` holds the API's wait in seconds.

## Settings

Both settings are optional. Defaults:

```python
DATACIRCLE_TIMEOUT = 30
DATACIRCLE_CACHE_TIMEOUT = 3600
```

`DATACIRCLE_TIMEOUT` is the wait for the API in seconds. `DATACIRCLE_TIMEOUT` covers the wait after a 429 too. `DATACIRCLE_CACHE_TIMEOUT` sets the seconds the package keeps each answer. Set `DATACIRCLE_CACHE_TIMEOUT` to `0` to call the API each time.

The package keeps answers in the memory of each process. To keep answers in your own cache, pass your cache: `Datacircle(app, cache=cache)`. The cache can be a Flask-Caching `Cache`, or any object with `get(key)` and `set(key, value, timeout)`. Pass `cache=None` for no cache.

## Ask for less

`provider(slug)` gives every plan of the provider on each API. For a big provider, the answer is many megabytes. Pass `plans="best"` to get the provider's best plan on each API. Pass `plans="none"` to get the ranks alone. On the blueprint's `GET /datacircle/providers/{slug}`, add `?plans=best` or `?plans=none`.

## Links

- Datacircle: https://datacircle.dev
- The API's spec: https://api.datacircle.dev/v1/openapi.json
- The meaning of each key in a plan: https://datacircle.dev/fields

## License

MIT
