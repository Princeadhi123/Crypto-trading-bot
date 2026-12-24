"""Minimal client for open-weight LLMs served by Snowflake Cortex (AI_COMPLETE).

Settings come from the environment, or from the file SNOWFLAKE_ENV_FILE points
to, so the access token never has to be copied into this project.
"""
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

KEYS = ("SNOWFLAKE_ACCOUNT_HOST", "SNOWFLAKE_PAT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_ROLE")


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
    except (OSError, http.client.HTTPException, ValueError) as exc:         # no connection, cut off, or not JSON
        raise LLMError(f"Snowflake request failed: {type(exc).__name__}") from None


def _run(statement: str, bindings: list[str], timeout: float) -> list[list]:
    """Run one SQL statement and return its rows."""
    if not is_configured():
        raise LLMError("Snowflake is not configured (set SNOWFLAKE_ENV_FILE or SNOWFLAKE_* in .env)")
    values = _settings()
    url = f"https://{values['SNOWFLAKE_ACCOUNT_HOST']}/api/v2/statements"
    headers = {
        "Authorization": f"Bearer {values['SNOWFLAKE_PAT']}",
        "X-Snowflake-Authorization-Token-Type": "PROGRAMMATIC_ACCESS_TOKEN",
        "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "trading-bot/1.0",
    }
    payload = {"statement": statement, "timeout": int(timeout), "warehouse": values.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
               "bindings": {str(i + 1): {"type": "TEXT", "value": v} for i, v in enumerate(bindings)}}
    if values.get("SNOWFLAKE_ROLE"):
        payload["role"] = values["SNOWFLAKE_ROLE"]
    deadline = time.monotonic() + timeout
    status, body = _request(url, headers, payload, min(timeout, 90))
    while status == 202:
        if time.monotonic() > deadline:
            raise LLMError("Snowflake request timed out")
        time.sleep(1)
        status, body = _request(f"{url}/{body['statementHandle']}", headers, None, min(timeout, 90))
    if not isinstance(body, dict) or not body.get("data"):
        raise LLMError("Snowflake returned no completion")
    return body["data"]


def _text(value: Optional[str]) -> str:
    try:
        return json.loads(value) if value.startswith('"') else value
    except (AttributeError, ValueError):
        raise LLMError("Snowflake returned no completion") from None


def _checked(model: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise LLMError("Invalid model name")
    return model


def _parameters(max_tokens: int) -> str:
    return json.dumps({"temperature": 0, "max_tokens": max_tokens})


def complete(prompt: str, model: str, max_tokens: int = 1500, timeout: float = 90) -> str:
    """One completion at temperature 0. Models that think first need many more tokens than they answer with."""
    rows = _run(f"SELECT AI_COMPLETE(model => '{_checked(model)}', prompt => ?, "
                "model_parameters => PARSE_JSON(?)::OBJECT) AS RESPONSE", [prompt, _parameters(max_tokens)], timeout)
    return _text(rows[0][0])


def complete_many(prompts: list[str], model: str, max_tokens: int = 1500, timeout: float = 560) -> list[str]:
    """The same for many prompts in one request: Snowflake answers them side by side, while separate
    requests wait for one of its 8 places. If one prompt fails, the whole request does."""
    rows = _run(f"SELECT p.index, AI_COMPLETE(model => '{_checked(model)}', prompt => p.value::STRING, "
                "model_parameters => PARSE_JSON(?)::OBJECT) FROM TABLE(FLATTEN(PARSE_JSON(?))) p",
                [_parameters(max_tokens), json.dumps(prompts)], timeout)
    answers = {int(index): value for index, value in rows}
    return [_text(answers.get(i)) for i in range(len(prompts))]
