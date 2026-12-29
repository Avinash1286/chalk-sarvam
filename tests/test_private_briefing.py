from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from chalk.learning_agent.briefing import install_briefing


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_briefing_routes():
    app = FastAPI()
    allowed = False

    def check():
        if not allowed:
            raise HTTPException(403)

    service = Mock()
    service.call.return_value = {"enabled": False}
    install_briefing(app, service, lambda: "student", check)
    body = {"timezone": "Asia/Kathmandu", "minute": 480, "slots": list(range(31))}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://local"
    ) as c:
        assert (await c.get("/v1/briefing")).status_code == 403
        assert (await c.put("/v1/briefing", json=body)).status_code == 403
        service.call.assert_not_called()
        allowed = True
        assert (await c.get("/v1/briefing")).status_code == 200
        service.call.assert_called_with("briefing", owner="student")
        assert (await c.put("/v1/briefing", json={**body, "owner": "other"})).status_code == 422
        assert (await c.put("/v1/briefing", json=body)).status_code == 200
        service.call.assert_called_with("enableBriefing", owner="student", **body)
        assert (await c.delete("/v1/briefing")).status_code == 200
        service.call.assert_called_with("pauseBriefing", owner="student")
