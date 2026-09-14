from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.db.models import Base

_engine: AsyncEngine | None = None
_session_factory: sessionmaker | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.DATABASE_URL,
            echo=False,
            pool_pre_ping=True,
        )
    return _engine


def get_session_factory() -> sessionmaker:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            get_engine(), class_=AsyncSession, expire_on_commit=False
        )
    return _session_factory


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    global _engine, _session_factory
    if _engine:
        await _engine.dispose()
        _engine = None
        _session_factory = None


class D1RestClient:
    def __init__(
        self,
        account_id: str,
        database_id: str,
        token: str,
    ):
        self.account_id = account_id
        self.database_id = database_id
        self.token = token
        self.base_url = (
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database/{database_id}/query"
        )

    async def query(self, sql: str, params: list | None = None) -> list[dict]:
        import httpx

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        payload = {"sql": sql}
        if params:
            payload["params"] = [str(p) for p in params]

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await self._request_with_retry(client, headers, payload)
            return self._parse_response(response)

    async def batch(self, statements: list[dict]) -> list[dict]:
        import httpx

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        payload = {"batch": statements}

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await self._request_with_retry(client, headers, payload)
            return self._parse_batch_response(response)

    async def _request_with_retry(self, client, headers, payload, max_retries: int = 3):
        import asyncio

        import httpx

        for attempt in range(max_retries):
            try:
                response = await client.post(self.base_url, headers=headers, json=payload)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "1"))
                    await asyncio.sleep(retry_after * (2**attempt))
                    continue
                response.raise_for_status()
                return response
            except httpx.RequestError:
                if attempt == max_retries - 1:
                    raise
                await asyncio.sleep(2**attempt)
        raise RuntimeError("Max retries exceeded")

    def _parse_response(self, response) -> list[dict]:
        data = response.json()
        if not data.get("success", False):
            errors = data.get("errors", [{"message": "Unknown error"}])
            raise RuntimeError(f"D1 query failed: {errors}")
        result = data.get("result", [])
        if isinstance(result, list) and result and "results" in result[0]:
            return result[0]["results"]
        return result if isinstance(result, list) else []

    def _parse_batch_response(self, response) -> list[dict]:
        data = response.json()
        if not data.get("success", False):
            errors = data.get("errors", [{"message": "Unknown error"}])
            raise RuntimeError(f"D1 batch failed: {errors}")
        results = data.get("result", [])
        all_rows = []
        for r in results:
            if "results" in r:
                all_rows.extend(r["results"])
        return all_rows