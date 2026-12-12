"""Small client for the eLabFTW REST API v2."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class ApiError(RuntimeError):
    pass


class ElabClient:
    def __init__(self, url: str, api_key: str):
        if not url or not api_key:
            raise ApiError("Set the eLabFTW url and api_key in config.ini, or ELAB_URL and ELAB_API_KEY.")
        u = urlparse(url)
        if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
            raise ApiError("The eLabFTW URL must use https, otherwise the API key is sent unencrypted.")
        self.url = url.rstrip("/").removesuffix("/api/v2")
        self.base = f"{self.url}/api/v2"
        self.session = requests.Session()
        self.session.headers.update({"Authorization": api_key, "Accept": "application/json"})
        # Only GET is retried: repeating a POST whose answer got lost could attach the file twice.
        retry = Retry(total=3, backoff_factor=0.5, status_forcelist=(429, 502, 503, 504),
                      allowed_methods=("GET",), raise_on_status=False)
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.mount("http://", HTTPAdapter(max_retries=retry))

    def _request(self, method: str, path: str, **kw) -> requests.Response:
        try:
            r = self.session.request(method, f"{self.base}{path}", timeout=kw.pop("timeout", 60),
                                     allow_redirects=False, **kw)
        except requests.RequestException as ex:
            raise ApiError(f"Cannot reach eLabFTW: {ex}") from ex
        if r.status_code in (401, 403):
            raise ApiError(f"eLabFTW refused access (HTTP {r.status_code}). Check the API key and the network or VPN.")
        if r.status_code >= 300:
            raise ApiError(f"{method} {path} failed: HTTP {r.status_code} {r.text[:200]}")
        return r

    def list_items(self, category: str = "", page: int = 100) -> list[dict]:
        items: dict[int, dict] = {}
        offset = 0
        while True:
            batch = self._request("GET", "/items", params={"limit": page, "offset": offset}).json()
            new = [i for i in batch if i["id"] not in items]
            items.update((i["id"], i) for i in new)
            if not new or len(batch) < page:
                break
            offset += page
        return [i for i in items.values()
                if not category or (i.get("category_title") or "").strip().lower() == category.lower()]

    def get_item(self, item_id: int) -> dict:
        return self._request("GET", f"/items/{item_id}").json()

    def list_uploads(self, item_id: int) -> list[dict]:
        return self._request("GET", f"/items/{item_id}/uploads").json()

    def upload(self, item_id: int, path: Path, comment: str) -> None:
        with open(path, "rb") as fh:
            self._request("POST", f"/items/{item_id}/uploads", files={"file": (path.name, fh)},
                          data={"comment": comment}, timeout=300)
