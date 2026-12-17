"""Run read-only smoke tests against the deployed Phase 1 API."""
import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--web-origin", required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    board_path = f"/v1/runs/{fixture['run']}/board"

    def check(label, route, expected, token=None, method="GET"):
        headers = {"Origin": args.web_origin}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if method == "OPTIONS":
            headers.update({
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            })
        request = Request(args.api_url.rstrip("/") + route, headers=headers, method=method)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        except URLError as error:
            raise SystemExit(f"{label}: transport error: {error.reason}") from None
        with response:
            data = response.read()
            if response.status != expected:
                raise SystemExit(f"{label}: expected {expected}, got {response.status}")
            if response.headers.get("Access-Control-Allow-Origin") != args.web_origin:
                raise SystemExit(f"{label}: expected the exact configured CORS origin")
            print(f"{label}: {response.status}; request {response.headers.get('x-request-id', 'n/a')}")
            return json.loads(data) if data else None

    assert check("Health", "/v1/health", 200)["status"] == "ok"
    check("Browser preflight", board_path, 204, method="OPTIONS")
    check("Missing invitation", board_path, 401)
    check("Foreign invitation", board_path, 403, fixture["foreignToken"])
    lead = check("Coordinator board", board_path, 200, fixture["coordinatorToken"])
    assert lead["version"] == 0 and set(lead["shelters"]) == {"A"}
    for _ in range(2):
        volunteer = check("Volunteer board", board_path, 200, fixture["volunteerToken"])
        assert volunteer["version"] == 0 and set(volunteer["groups"]) == {"F4"}
        assert volunteer["shelters"] == {}
        assert "creatorId" not in volunteer["groups"]["F4"]


if __name__ == "__main__":
    main()
