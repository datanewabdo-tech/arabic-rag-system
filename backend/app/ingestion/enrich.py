"""Enrichment LLM client: cached, cost-counted, failure-tolerant (owner requirements).

* Cache: ``llm_cache`` keyed by sha256(provider host:model | prompt name | prompt version |
  input hash).
  A cache hit never calls the API.
* Counting: calls, cache hits, prompt/completion tokens and failures are added to the
  pipeline stats and summed into ``ingest_runs.stats`` per run.
* Failures: errors return ``None`` (callers mark chunks). A circuit breaker stops calling
  after ``ENRICH_BREAKER_FAILURES`` consecutive failures, or immediately on 401/402/403
  (auth / no credits), for ``ENRICH_BREAKER_RESET_S`` seconds.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from openai import APIStatusError, OpenAI
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.model_access import assert_endpoint_allowed
from app.core.settings import Settings
from app.core.textutils import cut_repeated_tail, tail_repeats
from app.db.models import LLMCache
from app.generation.prompts import PromptTemplate
from app.generation.remote import (
    QuotaExhausted,
    call_with_backoff,
    endpoint_label,
    limiter_for,
    provider_kwargs,
    strip_thoughts,
)

logger = logging.getLogger(__name__)
NON_RETRYABLE = {401, 402, 403}


def sha256(text: str) -> str:
    """Hex SHA-256 of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _error_message(exc: APIStatusError) -> str:
    """The provider's error message from the response body (never request headers)."""
    body = exc.body
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message", err) if isinstance(err, dict) else err
        return str(msg)[:300]
    try:
        return exc.response.text[:300]
    except Exception:
        return str(exc)[:300]


@dataclass
class Breaker:
    """Consecutive-failure circuit breaker shared by one worker process."""

    threshold: int
    reset_s: int
    failures: int = 0
    open_until: float = 0.0
    reason: str = ""

    def allow(self) -> bool:
        """Whether a call may be attempted now."""
        return time.monotonic() >= self.open_until

    def success(self) -> None:
        """Reset after a successful call."""
        self.failures, self.reason = 0, ""

    def failure(self, reason: str, *, fatal: bool) -> None:
        """Record a failure; open the breaker when the threshold is reached."""
        self.failures += 1
        self.reason = reason
        if fatal or self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.reset_s


@dataclass
class EnrichResult:
    """Outcome of one enrichment request."""

    text: str | None
    status: str  # ok | cached | failed | skipped_unavailable | disabled
    error: str | None = None


def cache_completion(
    session: Session,
    *,
    key: str,
    model: str,
    prompt_name: str,
    prompt_version: str,
    input_hash: str,
    output: str,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
) -> None:
    """Store one completion idempotently.

    Two concurrent requests with the same prompt hash can both miss the cache
    and both try to insert the same primary key. ``ON CONFLICT DO NOTHING``
    makes the second write a no-op instead of an ``IntegrityError`` that would
    fail the answer (observed under two simultaneous users).
    """
    session.execute(
        pg_insert(LLMCache)
        .values(
            key=key,
            model=model[:256],
            prompt_name=prompt_name,
            prompt_version=prompt_version,
            input_hash=input_hash,
            output=output,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        .on_conflict_do_nothing(index_elements=[LLMCache.key])
    )


@dataclass
class EnrichmentClient:
    """Cached, paced, failure-tolerant chat calls through the OpenAI-compatible API.

    ``section`` selects the endpoint settings: ``enrich`` (ingestion enrichment) or ``llm``
    (query-time helpers such as query translation, and evaluation runs).
    """

    settings: Settings
    section: str = "enrich"
    breaker: Breaker = field(init=False)
    _client: Any = field(default=None, init=False)
    _http: Any = field(default=None, init=False)
    _tok_cache: dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        """Create the breaker from settings."""
        cfg = self.cfg
        self.breaker = Breaker(cfg.breaker_failures, cfg.breaker_reset_s)

    def count_tokens(self, text: str) -> int | None:
        """Exact token count from the model server's ``/tokenize``; None if unavailable.

        The deployed model's tokenizer is the only correct measure for the prompt
        budget: Arabic table pages run at ~1.4-1.8 characters per token while
        English prose is ~4-5, so one fixed chars-per-token constant either
        overflows the context or silently discards evidence. Results are cached;
        the endpoint is local to the LLM.
        """
        if not text:
            return 0
        key = sha256(text)
        if key in self._tok_cache:
            return self._tok_cache[key]
        cfg = self.cfg
        try:
            if self._http is None:
                import httpx

                self._http = httpx.Client(timeout=10.0)
            root = str(cfg.base_url).rstrip("/")
            if root.endswith("/v1"):
                root = root[:-3]
            resp = self._http.post(
                f"{root}/tokenize", json={"model": cfg.model, "prompt": text}
            )
            resp.raise_for_status()
            data = resp.json()
            n = int(data["count"]) if "count" in data else len(data["tokens"])
        except Exception:  # counting must never break answering
            logger.warning("token counting unavailable", exc_info=True)
            return None
        if len(self._tok_cache) >= 1024:
            self._tok_cache.clear()
        self._tok_cache[key] = n
        return n

    @property
    def cfg(self) -> Any:
        """The endpoint settings section in use."""
        return getattr(self.settings, self.section)

    @property
    def model(self) -> str:
        """Configured model id."""
        return str(self.cfg.model)

    @property
    def model_label(self) -> str:
        """``provider-host:model`` as recorded in caches and reports."""
        return endpoint_label(self.cfg.base_url, self.cfg.model)

    def _client_or_create(self) -> Any:
        cfg = self.cfg
        assert_endpoint_allowed(self.section, cfg.provider, cfg.base_url, self.settings)
        if self._client is None:
            # For hosted APIs whose key is injected by a network proxy, any placeholder works.
            self._client = OpenAI(
                base_url=cfg.base_url,
                api_key=cfg.api_key.get_secret_value() or "key-supplied-by-network-proxy",
                timeout=cfg.timeout_s,
                max_retries=0,  # retries/backoff: app.generation.remote
            )
        return self._client

    def _request_kwargs(
        self, prompt: PromptTemplate, values: dict[str, str], *, no_think: bool = False,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        cfg = self.cfg
        extra: dict[str, Any] = {}
        if cfg.disable_thinking or no_think:
            extra["chat_template_kwargs"] = {"enable_thinking": False}
        messages = prompt.render(**values)
        if no_think and messages:
            # Qwen3 soft switch: disables thinking even when template kwargs are ignored.
            messages[-1]["content"] = messages[-1]["content"].rstrip() + "\n/no_think"
        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "temperature": 0.0,
            # No-think calls reserve no hidden-reasoning budget: the prompt's max_tokens
            # is the whole output allowance (the context budget is computed from it).
            "max_tokens": max_tokens
            if max_tokens is not None
            else (prompt.max_tokens + (0 if no_think else cfg.thinking_tokens)),
            "extra_body": provider_kwargs(extra, cfg.send_template_kwargs),
            "messages": messages,
        }
        if prompt.name.startswith("answer_"):
            # Long list answers repeat without a penalty (Qwen3-8B-AWQ); answer calls only.
            kwargs["extra_body"]["repetition_penalty"] = cfg.answer_repetition_penalty
        if prompt.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        return kwargs

    _NO_THINK_NAMES = {"router", "condense", "chitchat", "translate_answer", "translate", "query_expand", "sql"}

    def complete(
        self, session: Session, prompt: PromptTemplate, values: dict[str, str], stats: Counter[str],
        *, no_think: bool = False,
    ) -> EnrichResult:
        """Render ``prompt`` with ``values`` and return the (cached) completion."""
        cfg = self.cfg
        # Structural short calls must not spend budget on hidden reasoning.
        if not no_think and prompt.name in self._NO_THINK_NAMES:
            no_think = True
        if not getattr(cfg, "enabled", True):
            return EnrichResult(None, "disabled")
        input_hash = sha256(json.dumps(values, ensure_ascii=False, sort_keys=True))
        # provider host + model: the same model id on two providers is two cache entries
        key = sha256(f"{self.model_label}|{prompt.name}|{prompt.version}|{input_hash}")
        cached = session.get(LLMCache, key)
        if cached is not None:
            stats["llm_cache_hits"] += 1
            return EnrichResult(cached.output, "cached")
        if not self.breaker.allow():
            stats["llm_skipped_breaker_open"] += 1
            return EnrichResult(None, "skipped_unavailable", self.breaker.reason)

        def on_retry(status: int, delay: float) -> None:
            stats["llm_retries"] += 1
            logger.info("enrichment call retried", extra={"status": status, "wait_s": delay})

        def _do_call(kwargs: dict[str, Any]):
            stats["llm_calls"] += 1
            try:
                client = self._client_or_create()  # re-checks the remote guard on every call
                resp = call_with_backoff(
                    lambda: client.chat.completions.create(**kwargs),
                    limiter=limiter_for(cfg.base_url, cfg.model, cfg.requests_per_minute),
                    max_retries=cfg.max_retries_429,
                    max_backoff_s=cfg.max_backoff_s,
                    on_retry=on_retry,
                )
            except QuotaExhausted as exc:  # free quota gone: stop calling, mark outputs
                reason = str(exc)
                self.breaker.failure(reason, fatal=True)
                stats["llm_failures"] += 1
                stats["llm_quota_exhausted"] += 1
                logger.warning("enrichment quota exhausted", extra={"reason": reason})
                return EnrichResult(None, "skipped_unavailable", reason)
            except APIStatusError as exc:
                reason = f"HTTP {exc.status_code}: {_error_message(exc)}"
                self.breaker.failure(reason, fatal=exc.status_code in NON_RETRYABLE)
                stats["llm_failures"] += 1
                logger.warning("enrichment call failed", extra={"reason": reason})
                return EnrichResult(None, "failed", reason)
            except Exception as exc:  # network, timeout, guard: never fail ingestion
                reason = f"{type(exc).__name__}: {str(exc)[:200]}"
                self.breaker.failure(reason, fatal=False)
                stats["llm_failures"] += 1
                logger.warning("enrichment call failed", extra={"reason": reason})
                return EnrichResult(None, "failed", reason)
            self.breaker.success()
            choice = resp.choices[0]
            finish_reason = getattr(choice, "finish_reason", None) or ""
            text = strip_thoughts(choice.message.content or "")
            return (text, resp, finish_reason)

        def _trim_incomplete(text: str) -> str:
            """Trim to the last complete sentence when generation was cut."""
            t = (text or "").strip()
            if not t:
                return t
            last = None
            for m in re.finditer(r"[.!?\u061f\u061b]\s+", t + " "):
                last = m
            if last:
                end = last.end() - 1
                if end >= max(40, int(len(t) * 0.6)):
                    return t[:end].rstrip()
            nl = t.rfind("\n")
            if nl >= max(40, int(len(t) * 0.6)):
                return t[:nl].rstrip()
            return t

        kwargs = self._request_kwargs(prompt, values, no_think=no_think)
        out = _do_call(kwargs)
        if isinstance(out, EnrichResult):
            return out
        text, resp, finish_reason = out
        if not text:
            # Thinking consumed the budget (common with Qwen3). Retry once with no-think
            # and a larger budget; never cache the empty result.
            stats["llm_empty_after_reasoning"] += 1
            retry_tokens = max(prompt.max_tokens * 4, 256)
            retry_kwargs = self._request_kwargs(prompt, values, no_think=True, max_tokens=retry_tokens)
            out2 = _do_call(retry_kwargs)
            if isinstance(out2, EnrichResult):
                return out2
            text, resp, finish_reason = out2
            if not text:
                stats["llm_failures"] += 1
                stats["llm_empty_after_reasoning"] += 1
                return EnrichResult(None, "failed", "empty answer after removing reasoning")
        # Non-empty but truncated: retry once with a larger budget, then trim to the
        # last complete sentence so answers never end mid-word. A repetition loop is
        # the exception: a larger budget only repeats more, so cut at the last
        # non-repeated line, skip the retry and never cache the output.
        skip_cache = False
        if finish_reason == "length" and text:
            stats["llm_truncated"] += 1
            if tail_repeats(text):
                stats["llm_loop_detected"] += 1
                cut = cut_repeated_tail(text)
                text = cut if cut else _trim_incomplete(text)
                skip_cache = True
            else:
                base = max(prompt.max_tokens, 700)
                retry_tokens = max(base * 2, 1600)
                retry_kwargs = self._request_kwargs(prompt, values, no_think=True, max_tokens=retry_tokens)
                out2 = _do_call(retry_kwargs)
                if not isinstance(out2, EnrichResult):
                    text2, resp2, finish_reason2 = out2
                    if text2:
                        text, resp, finish_reason = text2, resp2, finish_reason2
                if finish_reason == "length":
                    stats["llm_truncated_after_retry"] += 1
                    text = _trim_incomplete(text)
        usage = resp.usage
        stats["llm_prompt_tokens"] += usage.prompt_tokens if usage else 0
        stats["llm_completion_tokens"] += usage.completion_tokens if usage else 0
        if not skip_cache:
            cache_completion(
                session,
                key=key,
                model=self.model_label,
                prompt_name=prompt.name,
                prompt_version=prompt.version,
                input_hash=input_hash,
                output=text,
                prompt_tokens=usage.prompt_tokens if usage else None,
                completion_tokens=usage.completion_tokens if usage else None,
            )
        return EnrichResult(text, "ok")
