import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "fixtures" / "events.jsonl"


def main() -> int:
    load_dotenv(ROOT / ".env")
    base_url = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
    tokens = {
        "alder": os.getenv("ALDER_FEED_TOKEN"),
        "birch": os.getenv("BIRCH_FEED_TOKEN"),
    }
    if any(not token for token in tokens.values()):
        raise RuntimeError("ALDER_FEED_TOKEN and BIRCH_FEED_TOKEN must be configured")

    failures = 0
    with FIXTURE_PATH.open(encoding="utf-8") as fixture_file:
        for line_number, raw_line in enumerate(fixture_file, start=1):
            if not raw_line.strip():
                continue
            record = json.loads(raw_line)
            feed = record["feed"]
            token = tokens[feed]
            body = json.dumps(record["event"]).encode("utf-8")
            request = Request(
                f"{base_url}/events",
                data=body,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urlopen(request, timeout=15) as response:
                    status_code = response.status
                    response_body = response.read().decode("utf-8")
            except HTTPError as error:
                status_code = error.code
                response_body = error.read().decode("utf-8")
            except URLError as error:
                print(f"line {line_number}: request failed: {error}", file=sys.stderr)
                failures += 1
                continue

            print(f"line {line_number}: HTTP {status_code} {response_body}")
            if status_code not in (200, 409):
                failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
