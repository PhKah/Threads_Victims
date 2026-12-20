from __future__ import annotations

import hashlib
import random
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field


class AdaptiveTokenBucket:
    """Thread-safe AIMD Token Bucket rate limiter (Crawlee / TCP congestion-control pattern).

    - Smoothly allows controlled bursts up to `burst` tokens.
    - Additive Increase on success (+inc_step up to max_rps).
    - Multiplicative Decrease on 429/403/5xx (* dec_factor down to min_rps) + optional cooldown.
    """

    def __init__(
        self,
        *,
        base_rps: float = 2.5,
        min_rps: float = 0.4,
        max_rps: float = 6.0,
        burst: float = 4.0,
        inc_step: float = 0.08,
        dec_factor: float = 0.5,
    ) -> None:
        self._lock = threading.Lock()
        self.min_rps = max(0.1, float(min_rps))
        self.max_rps = max(self.min_rps, float(max_rps))
        self.rps = min(max(float(base_rps), self.min_rps), self.max_rps)
        self.burst = max(1.0, float(burst))
        self.inc_step = float(inc_step)
        self.dec_factor = min(max(float(dec_factor), 0.1), 0.9)
        self._tokens = self.burst
        self._last_refill = time.monotonic()
        self._cooldown_until = 0.0
        self._throttles = 0
        self._successes = 0

    def acquire(self, weight: float = 1.0) -> float:
        """Wait until `weight` tokens are available; returns actual wait time in seconds."""
        total_waited = 0.0
        need = max(0.1, float(weight))
        while True:
            with self._lock:
                now = time.monotonic()
                if now < self._cooldown_until:
                    sleep_for = self._cooldown_until - now + random.uniform(0.02, 0.12)
                else:
                    elapsed = max(0.0, now - self._last_refill)
                    self._tokens = min(self.burst, self._tokens + elapsed * self.rps)
                    self._last_refill = now
                    if self._tokens >= need:
                        self._tokens -= need
                        return total_waited
                    deficit = need - self._tokens
                    sleep_for = (deficit / max(self.rps, 0.1)) + random.uniform(0.01, 0.06)
            time.sleep(min(sleep_for, 5.0))
            total_waited += min(sleep_for, 5.0)

    def on_success(self) -> None:
        with self._lock:
            self._successes += 1
            if self._successes % 3 == 0:
                self.rps = min(self.max_rps, self.rps + self.inc_step)

    def on_throttle(self, retry_after: float | None = None) -> None:
        with self._lock:
            self._throttles += 1
            self.rps = max(self.min_rps, self.rps * self.dec_factor)
            self._tokens = 0.0
            base_cd = retry_after if (retry_after is not None and retry_after > 0) else min(1.5 * (1.5 ** min(self._throttles, 4)), 12.0)
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + base_cd)

    def stats(self) -> dict[str, float | int]:
        with self._lock:
            return {
                "current_rps": round(self.rps, 3),
                "min_rps": self.min_rps,
                "max_rps": self.max_rps,
                "successes": self._successes,
                "throttles": self._throttles,
            }


@dataclass
class _CircuitState:
    failures: int = 0
    opened_until: float = 0.0
    total_trips: int = 0


class SurfaceCircuitBreaker:
    """Per-surface Circuit Breaker (CLOSED -> OPEN -> HALF_OPEN) to isolate flaky endpoints."""

    def __init__(self, *, failure_threshold: int = 5, reset_timeout: float = 20.0) -> None:
        self.failure_threshold = max(2, int(failure_threshold))
        self.reset_timeout = max(2.0, float(reset_timeout))
        self._lock = threading.Lock()
        self._states: dict[str, _CircuitState] = {}

    def allow(self, surface: str) -> bool:
        with self._lock:
            st = self._states.get(surface)
            if st is None:
                return True
            if st.opened_until <= 0.0:
                return True
            now = time.monotonic()
            if now >= st.opened_until:
                # Transition to HALF_OPEN probe
                st.opened_until = 0.0
                st.failures = max(0, self.failure_threshold - 1)
                return True
            return False

    def record_success(self, surface: str) -> None:
        with self._lock:
            st = self._states.setdefault(surface, _CircuitState())
            st.failures = 0
            st.opened_until = 0.0

    def record_failure(self, surface: str) -> bool:
        """Record failure; returns True if the circuit just tripped OPEN."""
        with self._lock:
            st = self._states.setdefault(surface, _CircuitState())
            st.failures += 1
            if st.failures >= self.failure_threshold:
                st.opened_until = time.monotonic() + self.reset_timeout
                st.total_trips += 1
                st.failures = 0
                return True
            return False

    def stats(self) -> dict[str, dict[str, int | bool]]:
        now = time.monotonic()
        with self._lock:
            return {
                k: {
                    "is_open": v.opened_until > now,
                    "failures": v.failures,
                    "total_trips": v.total_trips,
                }
                for k, v in self._states.items()
            }


@dataclass(frozen=True)
class BrowserIdentity:
    impersonate: str
    user_agent: str


_DEFAULT_IDENTITIES: tuple[BrowserIdentity, ...] = (
    BrowserIdentity(
        impersonate="chrome",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    ),
    BrowserIdentity(
        impersonate="chrome124",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
    ),
    BrowserIdentity(
        impersonate="chrome120",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
    ),
    BrowserIdentity(
        impersonate="edge101",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/101.0.4951.64 Safari/537.36 Edg/101.0.1210.53"
        ),
    ),
)


class TLSFingerprintPool:
    """Rotates browser TLS impersonation identities (twscrape/curl_cffi session hygiene)."""

    def __init__(self, identities: tuple[BrowserIdentity, ...] = _DEFAULT_IDENTITIES) -> None:
        self._lock = threading.Lock()
        self._identities = list(identities) if identities else list(_DEFAULT_IDENTITIES)
        self._cursor = 0
        self._disabled: set[str] = set()

    def next_identity(self) -> BrowserIdentity:
        with self._lock:
            active = [i for i in self._identities if i.impersonate not in self._disabled]
            if not active:
                return _DEFAULT_IDENTITIES[0]
            choice = active[self._cursor % len(active)]
            self._cursor += 1
            return choice

    def mark_unsupported(self, impersonate: str) -> None:
        with self._lock:
            if impersonate != "chrome":
                self._disabled.add(impersonate)


_SIMHASH_TOKEN_RE = re.compile(r"\w+")
_SIMHASH_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)


def compute_simhash64(text: str) -> int:
    """Compute a 64-bit Charikar SimHash fingerprint for fast near-duplicate text indexing."""
    if not text:
        return 0
    norm = unicodedata.normalize("NFC", text).lower()
    norm = _SIMHASH_URL_RE.sub(" ", norm)
    tokens = _SIMHASH_TOKEN_RE.findall(norm)
    if not tokens:
        return 0
    # Use word unigrams + bigrams for better short Vietnamese sentence discrimination
    features = list(tokens)
    if len(tokens) >= 2:
        features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))

    acc = [0] * 64
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "big")
        for bit in range(64):
            if (val >> bit) & 1:
                acc[bit] += 1
            else:
                acc[bit] -= 1
    out = 0
    for bit in range(64):
        if acc[bit] > 0:
            out |= 1 << bit
    return out


def hamming_distance64(a: int, b: int) -> int:
    return (a ^ b).bit_count()


@dataclass
class SimHashIndex:
    """4-band 16-bit LSH index over 64-bit SimHash for O(1) near-duplicate lookup (distance <= 3)."""

    max_distance: int = 3
    _bands: tuple[dict[int, list[tuple[str, int]]], ...] = field(
        default_factory=lambda: ({}, {}, {}, {})
    )

    @staticmethod
    def _split_bands(h: int) -> tuple[int, int, int, int]:
        return (
            h & 0xFFFF,
            (h >> 16) & 0xFFFF,
            (h >> 32) & 0xFFFF,
            (h >> 48) & 0xFFFF,
        )

    def find_near_duplicate(self, h: int) -> str | None:
        if h == 0:
            return None
        bands = self._split_bands(h)
        checked: set[str] = set()
        for band_idx, key in enumerate(bands):
            for item_id, other_h in self._bands[band_idx].get(key, ()):
                if item_id in checked:
                    continue
                checked.add(item_id)
                if hamming_distance64(h, other_h) <= self.max_distance:
                    return item_id
        return None

    def add(self, item_id: str, h: int) -> None:
        if h == 0:
            return
        for band_idx, key in enumerate(self._split_bands(h)):
            self._bands[band_idx].setdefault(key, []).append((item_id, h))
