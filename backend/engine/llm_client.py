"""Minimal client for open-weight LLMs served by Snowflake Cortex (AI_COMPLETE).

Settings come from the environment, or from the file SNOWFLAKE_ENV_FILE points
to, so the access token never has to be copied into this project.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

KEYS = ("SNOWFLAKE_ACCOUNT_HOST", "SNOWFLAKE_PAT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_ROLE")
DEFAULT_MODEL = "llama3.3-70b"


class LLMError(RuntimeError):
    pass


def _settings() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = os.getenv("SNOWFLAKE_ENV_FILE", "")
    if env_file and Path(env_file).is_file():
        for line in Path(env_file).read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in KEYS:
                values[key.strip()] = value.strip().strip("\"'")
    values.update({k: os.environ[k] for k in KEYS if os.getenv(k)})
    return values


def is_configured() -> bool:
    values = _settings()
    return bool(values.get("SNOWFLAKE_PAT")) and bool(re.fullmatch(
        r"[A-Za-z0-9.-]+\.snowflakecomputing\.com", values.get("SNOWFLAKE_ACCOUNT_HOST", ""), re.I))


def _request(url: str, headers: dict, payload: Optional[dict], timeout: float) -> tuple[int, dict]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise LLMError(f"Snowflake returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise LLMError(f"Snowflake request failed: {type(exc).__name__}") from None


def complete(prompt: str, model: str = DEFAULT_MODEL, max_tokens: int = 700, timeout: float = 90) -> str:
    """One deterministic (temperature 0) completion."""
    if not is_configured():
        raise LLMError("Snowflake is not configured (set SNOWFLAKE_ENV_FILE or SNOWFLAKE_* in .env)")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise LLMError("Invalid model name")
    values = _settings()
    url = f"https://{values['SNOWFLAKE_ACCOUNT_HOST']}/api/v2/statements"
    headers = {
        "Authorization": f"Bearer {values['SNOWFLAKE_PAT']}",
        "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "trading-bot/1.0",
    }
    payload = {
        "statement": f"SELECT AI_COMPLETE(model => '{model}', prompt => ?, "
                     "model_parameters => PARSE_JSON(?)::OBJECT) AS RESPONSE",
        "timeout": int(timeout), "warehouse": values.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
        "bindings": {"1": {"type": "TEXT", "value": prompt},
                     "2": {"type": "TEXT", "value": json.dumps({"temperature": 0, "max_tokens": max_tokens})}},
    }
    if values.get("SNOWFLAKE_ROLE"):
        payload["role"] = values["SNOWFLAKE_ROLE"]
    deadline = time.monotonic() + timeout
    status, body = _request(url, headers, payload, timeout)
    while status == 202:
        if time.monotonic() > deadline:
            raise LLMError("Snowflake request timed out")
        time.sleep(1)
        status, body = _request(f"{url}/{body['statementHandle']}", headers, None, timeout)
    try:
        text = body["data"][0][0]
        return json.loads(text) if text.startswith('"') else text
    except (KeyError, IndexError, TypeError, AttributeError, ValueError):
        raise LLMError("Snowflake returned no completion") from None
