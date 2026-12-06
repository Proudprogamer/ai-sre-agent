"""Render adapter (NFR-20 layer 3): GET-only, fixed allowlist, checked in code before anything is sent.

Allowlist (anchored, ids are [A-Za-z0-9_-]+):
  GET /services            GET /services/{id}            GET /services/{id}/deploys
  GET /services/{id}/deploys/{deployId}                  GET /logs
  GET /metrics/{cpu|memory|http-requests}
Everything else (any other method or path) raises Refused and is logged. Key from env RENDER_API_KEY, read per call.
"""
import os
import re

from .core import Client, MissingCredentials

_ID = r"[A-Za-z0-9_-]+"
ALLOWLIST = [re.compile(p) for p in (
    r"/services", rf"/services/{_ID}", rf"/services/{_ID}/deploys", rf"/services/{_ID}/deploys/{_ID}",
    r"/logs", r"/metrics/(?:cpu|memory|http-requests)")]
METRICS = ("cpu", "memory", "http-requests")


def _headers():
    key = os.environ.get("RENDER_API_KEY")
    if not key:
        raise MissingCredentials("RENDER_API_KEY not set")
    return {"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "aisre"}


class RenderAdapter:
    def __init__(self, **kw):
        self.client = Client("render", "https://api.render.com/v1", _headers, **kw)

    def request(self, method, path, query=None, incident_id=None):
        if method != "GET" or not any(p.fullmatch(path) for p in ALLOWLIST):
            self.client.refuse(method, path, incident_id)
        return self.client.get(path, query, incident_id)

    def list_services(self, **kw):
        return self.request("GET", "/services", **kw)

    def get_service(self, service_id, **kw):
        return self.request("GET", f"/services/{service_id}", **kw)

    def list_deploys(self, service_id, limit=20, **kw):
        return self.request("GET", f"/services/{service_id}/deploys", {"limit": limit}, **kw)

    def get_deploy(self, service_id, deploy_id, **kw):
        return self.request("GET", f"/services/{service_id}/deploys/{deploy_id}", **kw)

    def logs(self, owner_id, service_id, start, end, limit=100, **kw):
        q = {"ownerId": owner_id, "resource": [service_id], "startTime": start, "endTime": end, "limit": limit}
        return self.request("GET", "/logs", q, **kw)

    def metrics(self, name, service_id, start, end, **kw):
        return self.request("GET", f"/metrics/{name}", {"resource": [service_id], "startTime": start,
                                                        "endTime": end}, **kw)
