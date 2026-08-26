import asyncio
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from agent_arena.demo import DemoArtifacts
from agent_arena.web import create_app


def test_api_and_packaged_assets_expose_saved_evidence(demo_artifacts: DemoArtifacts) -> None:
    async def fetch() -> dict[str, httpx.Response]:
        transport = httpx.ASGITransport(
            app=create_app(demo_artifacts.result, demo_artifacts.report)
        )
        async with httpx.AsyncClient(transport=transport, base_url="http://arena") as client:
            return {
                path: await client.get(path)
                for path in (
                    "/api/health",
                    "/api/state",
                    "/",
                    "/styles.css",
                    "/app.js",
                    "/favicon.ico",
                )
            }

    responses = asyncio.run(fetch())
    assert responses["/api/health"].json()["status"] == "ok"
    state = responses["/api/state"]
    assert state.status_code == 200
    payload = state.json()
    assert payload["run"]["rounds_completed"] == 10
    assert len(payload["solutions"]) == 40
    assert len(payload["traces"]) == 40
    assert payload["solutions"][0]["rank"] == 1
    assert len(payload["experiments"]) == 4
    assert "Verifier-Backed Agent Arena" in responses["/"].text
    assert responses["/favicon.ico"].status_code == 204
    assert "metric-strip" in responses["/styles.css"].text
    assert "renderTraces" in responses["/app.js"].text


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


@pytest.mark.browser
def test_dashboard_browser_flow(demo_artifacts: DemoArtifacts) -> None:
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(demo_artifacts.result, demo_artifacts.report),
            host="127.0.0.1",
            port=port,
            log_level="error",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{url}/api/health", timeout=0.2).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.02)
    else:
        raise AssertionError("dashboard server did not start")
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url)
            page.locator("body[data-state='ready']").wait_for()
            expect(page.get_by_role("heading", name="Verified performance")).to_be_visible()
            expect(page.locator("#solution-rows tr")).to_have_count(40)
            page.get_by_role("button", name="Verifier trace").click()
            expect(page.get_by_role("heading", name="Execution verdicts")).to_be_visible()
            page.get_by_role("button", name="Solutions").click()
            page.locator("#solution-rows tr").first.click()
            expect(page.locator("#solution-detail code")).not_to_be_empty()
            page.get_by_role("button", name="Experiments").click()
            expect(page.locator("#experiment-rows tr")).to_have_count(4)
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)
