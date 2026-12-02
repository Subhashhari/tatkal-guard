"""Dependency container and background tasks for bot-detector (plan §4.2)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tatkal_common.clock import Clock, SystemClock
from tatkal_common.heartbeat import run_heartbeat
from tatkal_common.logging import get_logger
from tatkal_common.redis_client import make_redis
from tatkal_contracts.events import LogEvent

from bot_detector.model import ModelHolder
from bot_detector.rate_counter import RateCounter, RedisRateCounter
from bot_detector.scoring import ScoringService
from bot_detector.settings import BotSettings


class VersionInfo(Mapping[str, str]):
    """/version payload that reflects the currently loaded model on every request."""

    def __init__(self, settings: BotSettings, holder: ModelHolder) -> None:
        self._settings = settings
        self._holder = holder

    def _data(self) -> dict[str, str]:
        data = self._settings.version_info()
        data["model_version"] = self._holder.model.version if self._holder.model else ""
        return data

    def __getitem__(self, key: str) -> str:
        return self._data()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data())

    def __len__(self) -> int:
        return len(self._data())


class ModelLoader:
    """Loads the model at startup and retries every interval until it succeeds (plan M6)."""

    def __init__(self, holder: ModelHolder) -> None:
        self._holder = holder
        self._log = get_logger()

    def tick(self) -> bool:
        if self._holder.loaded:
            return True
        if self._holder.try_load() and (model := self._holder.model) is not None:
            self._log.info(
                LogEvent.MODEL_LOADED.value,
                model_version=model.version,
                threshold=model.threshold,
                model_dir=str(self._holder.model_dir),
            )
            return True
        self._log.warning("model_not_loaded", error=self._holder.last_error)
        return False

    async def run(
        self,
        interval_s: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        while not self.tick():
            await sleep(interval_s)


@dataclass(frozen=True)
class Container:
    settings: BotSettings
    clock: Clock
    holder: ModelHolder
    rates: RateCounter
    scoring: ScoringService
    loader: ModelLoader
    ready_checks: dict[str, Callable[[], Awaitable[bool]]] = field(default_factory=dict)
    resources: Sequence[Any] = ()

    def background(self) -> list[Callable[[], Coroutine[Any, Any, None]]]:
        tasks: list[Callable[[], Coroutine[Any, Any, None]]] = [
            lambda: self.loader.run(self.settings.MODEL_RETRY_INTERVAL_S)
        ]
        if self.settings.RUN_BACKGROUND:
            tasks.append(run_heartbeat)
        return tasks

    async def aclose(self) -> None:
        for resource in self.resources:
            await resource.aclose()


def assemble(
    settings: BotSettings,
    rates: RateCounter,
    clock: Clock,
    redis_ready: Callable[[], Awaitable[bool]],
) -> Container:
    holder = ModelHolder(Path(settings.MODEL_DIR))
    loader = ModelLoader(holder)
    loader.tick()

    async def model_ready() -> bool:
        return holder.loaded

    return Container(
        settings=settings,
        clock=clock,
        holder=holder,
        rates=rates,
        scoring=ScoringService(rates, holder, clock),
        loader=loader,
        ready_checks={"redis": redis_ready, "model": model_ready},
    )


async def build_container(settings: BotSettings) -> Container:
    redis = make_redis(settings.REDIS_URL, max_connections=200)

    async def redis_ready() -> bool:
        return bool(await redis.ping())

    container = assemble(settings, RedisRateCounter(redis), SystemClock(), redis_ready)
    return replace(container, resources=(redis,))
