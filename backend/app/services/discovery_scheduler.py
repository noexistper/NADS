
import asyncio
import logging
import os

from datetime import datetime, timezone

from app.discovery.discovery_service import sync_discovered_models
from app.database.discovery_history_repository import (
    discovery_history_repository,
)


logger = logging.getLogger("NADS.DiscoveryScheduler")


class DiscoveryScheduler:

    def __init__(self):

        self.interval_minutes = int(
            os.getenv("NADS_DISCOVERY_INTERVAL_MINUTES", "360")
        )

        if self.interval_minutes < 1:
            raise ValueError(
                "NADS discovery interval must be at least 1 minute."
            )

        self._task = None
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()

        self.last_run = None
        self.last_success = None
        self.last_error = None
        self.last_result = None
        self.last_run_id = None
        self.is_running = False

    async def run_discovery(self, trigger_type: str = "manual"):

        if self._lock.locked():
            logger.warning("Discovery already running. Skipping.")
            return None

        async with self._lock:

            self.is_running = True

            started_at = datetime.now(timezone.utc)
            self.last_run = started_at.isoformat()

            run_id = None

            try:

                run_id = discovery_history_repository.create_run(
                    query="AI",
                    trigger_type=trigger_type,
                )

                self.last_run_id = run_id

                logger.info(
                    "Starting discovery. Run ID: %s | Trigger: %s",
                    run_id,
                    trigger_type,
                )

                result = await sync_discovered_models(
                    query="AI",
                    limit=10,
                    discovery_run_id=run_id,
                )

                history = discovery_history_repository.complete_run(
                    run_id=run_id,
                    result=result,
                    started_at=started_at,
                )

                if history.get("is_successful") is True:
                    self.last_success = datetime.now(
                        timezone.utc
                    ).isoformat()
                    self.last_error = None
                else:
                    error_stages = [
                        stage
                        for stage, stage_errors in (
                            history.get("errors") or {}
                        ).items()
                        if stage_errors
                    ]
                    stage_summary = ", ".join(error_stages) or "unknown stage"
                    self.last_error = (
                        "Discovery completed with errors in: "
                        f"{stage_summary}."
                    )

                change_events = result.get(
                    "change_event_persistence", {}
                )

                alert_processing = result.get(
                    "alert_processing", {}
                )

                self.last_result = {
                    "run_id": run_id,
                    "models_processed": result["models_processed"],
                    "persistence": result["persistence"],
                    "change_event_persistence": change_events,
                    "change_event_error": result.get(
                        "change_event_error"
                    ),
                    "change_detection": result.get(
                        "change_detection"
                    ),
                    "alert_processing": alert_processing,
                    "alert_error": result.get("alert_error"),
                    "source_summary": result["source_summary"],
                    "history": history,
                }

                log_message = (
                    "Discovery completed. Run ID: %s | "
                    "Models: %s | Events: %s | Alerts: %s"
                )
                log_arguments = (
                    run_id,
                    result["models_processed"],
                    change_events.get("inserted", 0),
                    alert_processing.get("alerts_created", 0),
                )
                if history.get("is_successful") is True:
                    logger.info(log_message, *log_arguments)
                else:
                    logger.warning(
                        "%s | %s",
                        log_message % log_arguments,
                        self.last_error,
                    )

                return result

            except Exception as error:

                self.last_error = str(error)

                if run_id:
                    try:
                        discovery_history_repository.fail_run(
                            run_id=run_id,
                            error_message=str(error),
                        )
                    except Exception:
                        logger.exception(
                            "Could not save discovery failure history."
                        )

                logger.exception("Discovery failed.")

                return None

            finally:

                self.is_running = False

    async def _scheduler_loop(self):

        logger.info(
            "Discovery scheduler started. Interval: %s minutes.",
            self.interval_minutes,
        )

        try:

            await self.run_discovery(
                trigger_type="scheduled"
            )

            while not self._stop_event.is_set():

                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self.interval_minutes * 60,
                    )

                except asyncio.TimeoutError:

                    await self.run_discovery(
                        trigger_type="scheduled"
                    )

        except asyncio.CancelledError:

            logger.info("Discovery scheduler cancelled.")
            raise

        finally:

            logger.info("Discovery scheduler stopped.")

    async def start(self):

        if self._task and not self._task.done():
            return

        self._stop_event = asyncio.Event()

        self._task = asyncio.create_task(
            self._scheduler_loop(),
            name="nads-discovery-scheduler",
        )

        logger.info("Discovery scheduler task created.")

    async def stop(self):

        if not self._task:
            return

        self._stop_event.set()

        try:
            await self._task

        finally:
            self._task = None

    def get_status(self):

        return {
            "enabled": self._task is not None and not self._task.done(),
            "is_running": self.is_running,
            "interval_minutes": self.interval_minutes,
            "last_run": self.last_run,
            "last_success": self.last_success,
            "last_error": self.last_error,
            "last_run_id": self.last_run_id,
            "last_result": self.last_result,
        }


discovery_scheduler = DiscoveryScheduler()
