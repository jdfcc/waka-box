#!/usr/bin/env python3

from __future__ import annotations

import json
import math
import os
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


BAR_SYMBOLS = "░▏▎▍▌▋▊▉█"
BAR_WIDTH = 20
MAX_LANGUAGES = 5
REQUEST_TIMEOUT_SECONDS = 30


def required_config(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Missing required configuration: {name}")
    return value


def validate_http_url(name: str, value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid URL configuration: {name}")
    return value


def load_config() -> dict[str, str]:
    config = {
        "wakatime_stats_url": required_config("WAKATIME_STATS_URL"),
        "wakatime_api_key": required_config("WAKATIME_API_KEY"),
        "github_token": required_config("GH_TOKEN"),
        "github_api_url": required_config("GITHUB_API_URL"),
        "gist_id": required_config("GIST_ID"),
        "gist_filename": required_config("GIST_FILENAME"),
        "gist_description": required_config("GIST_DESCRIPTION"),
    }
    config["wakatime_stats_url"] = validate_http_url(
        "WAKATIME_STATS_URL", config["wakatime_stats_url"]
    )
    config["github_api_url"] = validate_http_url(
        "GITHUB_API_URL", config["github_api_url"]
    )
    return config


def send_request(
    service: str,
    url: str,
    *,
    headers: dict[str, str],
    method: str = "GET",
    payload: Any = None,
) -> bytes:
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            status = response.getcode()
            body = response.read()
    except HTTPError as error:
        raise RuntimeError(f"{service} request failed with HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError(f"{service} request failed") from None

    if status is None or not 200 <= status < 300:
        raise RuntimeError(f"{service} request failed with HTTP {status}")
    return body


def extract_languages(payload: Any) -> list[Any]:
    if not isinstance(payload, dict):
        raise ValueError("WakaTime returned an invalid response")
    if payload.get("error"):
        raise ValueError("WakaTime returned an error response")

    data = payload.get("data")
    if not isinstance(data, dict):
        raise ValueError("WakaTime response did not include data")

    languages = data.get("languages")
    if not isinstance(languages, list):
        raise ValueError("WakaTime response did not include languages")
    return languages


def trim_language_name(name: str, width: int) -> str:
    if len(name) <= width:
        return name.ljust(width)
    return f"{name[: width - 3]}...".ljust(width)


def generate_bar_chart(percent: float, width: int = BAR_WIDTH) -> str:
    fraction = math.floor((width * 8 * percent) / 100)
    if fraction >= width * 8:
        return "█" * width

    full_blocks, partial_block = divmod(fraction, 8)
    return ("█" * full_blocks + BAR_SYMBOLS[partial_block]).ljust(width, "░")


def format_languages(languages: Any) -> str:
    if not isinstance(languages, list):
        raise ValueError("WakaTime response did not include languages")

    selected: list[dict[str, Any]] = []
    for language in languages:
        if not isinstance(language, dict):
            raise ValueError("WakaTime returned an invalid language entry")

        name = language.get("name")
        if isinstance(name, str) and name.strip().casefold() == "other":
            continue

        selected.append(language)
        if len(selected) == MAX_LANGUAGES:
            break

    if not selected:
        raise ValueError("WakaTime returned no languages")

    lines = []
    for language in selected:
        name = language.get("name")
        duration = language.get("text")
        percent = language.get("percent")

        if not isinstance(name, str) or not name.strip():
            raise ValueError("WakaTime returned a language without a name")
        if not isinstance(duration, str) or not duration.strip():
            raise ValueError("WakaTime returned a language without a duration")
        if (
            isinstance(percent, bool)
            or not isinstance(percent, (int, float))
            or not math.isfinite(percent)
        ):
            raise ValueError("WakaTime returned a language with an invalid percentage")

        line = " ".join(
            [
                trim_language_name(name, 10),
                duration.ljust(14),
                generate_bar_chart(float(percent)),
                f"{float(percent):5.1f}%",
            ]
        )
        lines.append(line)

    return "\n".join(lines)


def fetch_languages(config: dict[str, str]) -> list[Any]:
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {config['wakatime_api_key']}",
        "User-Agent": "waka-box-updater",
    }
    body = send_request(
        "WakaTime",
        config["wakatime_stats_url"],
        headers=headers,
    )

    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("WakaTime returned invalid JSON") from None
    return extract_languages(payload)


def update_gist(config: dict[str, str], content: str) -> None:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {config['github_token']}",
        "Content-Type": "application/json",
        "User-Agent": "waka-box-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {
        "description": config["gist_description"],
        "files": {
            config["gist_filename"]: {
                "content": content,
            }
        },
    }
    gist_url = (
        f"{config['github_api_url'].rstrip('/')}/gists/"
        f"{quote(config['gist_id'], safe='')}"
    )
    send_request(
        "GitHub",
        gist_url,
        headers=headers,
        method="PATCH",
        payload=payload,
    )


def main() -> int:
    try:
        config = load_config()
        languages = fetch_languages(config)
        content = format_languages(languages)
        update_gist(config, content)
    except (RuntimeError, ValueError) as error:
        print(f"Failed to update Gist: {error}", file=sys.stderr)
        return 1

    print("Gist updated successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
