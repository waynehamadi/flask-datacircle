"""Datacircle's open API in a Flask app: find the best GTM APIs. No key. https://datacircle.dev"""

from .blueprint import datacircle_blueprint
from .client import BASE_URL, USER_AGENT, VERSION, DatacircleClient, DatacircleError, MemoryCache
from .extension import Datacircle, get_client

__version__ = VERSION
__all__ = ["BASE_URL", "USER_AGENT", "VERSION", "Datacircle", "DatacircleClient", "DatacircleError", "MemoryCache",
           "datacircle_blueprint", "get_client"]
