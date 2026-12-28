import os
from dataclasses import dataclass
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


bearer = HTTPBearer(auto_error=False)


@dataclass
class Store:
    client: httpx.AsyncClient
    url: str
    headers: dict[str, str]
    owner: UUID

    async def send(self, method, resource, *, params=None, data=None, prefer="return=representation"):
        try:
            response = await self.client.request(
                method, f"{self.url}/rest/v1/{resource}", params=params,
                json=data, headers={**self.headers, "Prefer": prefer},
            )
        except httpx.RequestError:
            raise HTTPException(503, "The database is unavailable. Try again shortly.") from None
        if response.status_code in (401, 403):
            raise HTTPException(403, "This record is unavailable to your account.")
        if response.status_code == 404:
            raise HTTPException(404, "Record not found.")
        if response.status_code == 409:
            try:
                if response.json().get("code") == "PT409":
                    raise HTTPException(409, "Your availability changed. Generate a fresh preview before approving.")
            except ValueError:
                pass
            raise HTTPException(409, "This change conflicts with current records. Refresh and try again.")
        if response.status_code in (400, 422):
            raise HTTPException(422, "The database could not accept these values.")
        if not response.is_success:
            raise HTTPException(503, "The database is unavailable. Try again shortly.")
        return response.json() if response.content else None

    def scope(self, filters=None):
        return {**(filters or {}), "owner": f"eq.{self.owner}"}

    async def rows(self, table, **filters):
        rows = []
        order = "owner" if table == "profiles" else "id"
        while True:
            page = await self.send("GET", table, params=self.scope({
                **filters, "order": order, "limit": 100, "offset": len(rows),
            }))
            rows.extend(page)
            if len(page) < 100:
                return rows

    async def one(self, table, **filters):
        rows = await self.rows(table, **filters)
        if not rows:
            raise HTTPException(404, "Record not found.")
        return rows[0]

    async def create(self, table, model, *, upsert=False):
        prefer = "resolution=merge-duplicates,return=representation" if upsert else "return=representation"
        payload = {**model.model_dump(mode="json"), "owner": str(self.owner)}
        return (await self.send("POST", table, data=payload, prefer=prefer))[0]

    async def change(self, table, method, *, data=None, **filters):
        rows = await self.send(method, table, params=self.scope(filters), data=data)
        if not rows:
            raise HTTPException(404, "Record not found.")
        return rows[0]


async def verified_store(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Store:
    if not credentials:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
    if not url or not key:
        raise HTTPException(503, "Supabase Auth is not configured.")
    headers = {"apikey": key, "Authorization": f"Bearer {credentials.credentials}"}
    client = request.app.state.http
    try:
        response = await client.get(f"{url}/auth/v1/user", headers=headers)
        if response.status_code in (400, 401, 403):
            raise HTTPException(401, "Your session has expired. Sign in again.")
        response.raise_for_status()
        owner = UUID(response.json()["id"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise HTTPException(503, "Sign-in verification is unavailable. Try again shortly.") from None
    return Store(client, url, headers, owner)
