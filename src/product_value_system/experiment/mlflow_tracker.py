"""Databricks MLflow experiment tracker with non-blocking async queue & local fallback (W6-02)."""

from __future__ import annotations

import html
import json
import logging
import os
import queue
import shutil
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from product_value_system.experiment.bandit_allocator import BanditState
from product_value_system.experiment.design_framework import ExperimentDesign
from product_value_system.experiment.stratified_sampler import SamplingPlan

logger = logging.getLogger(__name__)

try:
    import mlflow as _mlflow

    MLFLOW_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    _mlflow = None
    MLFLOW_AVAILABLE = False


class MLflowExperimentTracker:
    """
    Centralized experiment tracker supporting Databricks-managed & OSS MLflow,
    non-blocking background logging, and automatic local JSONL/artifact fallback
    when ``mlflow`` is uninstalled or unreachable (EH-5.1..5.3).
    """

    def __init__(
        self,
        tracking_uri: str = "local",
        experiment_name: str = "product_experiments_default",
        *,
        local_fallback_dir: Path | str | None = None,
        async_logging: bool = True,
        tags: Mapping[str, str] | None = None,
        mlflow_client: Any | None = None,
    ) -> None:
        self.tracking_uri = tracking_uri
        self.experiment_name = experiment_name
        self.tags = dict(tags or {"team": "product", "system": "ai_native_product_value_system"})
        self.async_logging = bool(async_logging)
        self._mlflow = mlflow_client if mlflow_client is not None else _mlflow

        base_dir = (
            Path(local_fallback_dir)
            if local_fallback_dir is not None
            else Path(".pvs_experiments") / "mlflow_fallback"
        )
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in experiment_name)
        self.local_dir = base_dir / (safe_name or "default")
        self.using_fallback = False
        self.warnings: list[str] = []
        self._pending_records: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._queue: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()
        self._worker: threading.Thread | None = None

        self._initialize_backend()
        if self.async_logging:
            self._worker = threading.Thread(
                target=self._drain_loop,
                name=f"mlflow-tracker-{safe_name[:20]}",
                daemon=True,
            )
            self._worker.start()

    def _initialize_backend(self) -> None:
        if self.tracking_uri == "local":
            self.using_fallback = True
            return

        if self.tracking_uri == "databricks":
            host = os.getenv("DATABRICKS_HOST", "").strip()
            token = os.getenv("DATABRICKS_TOKEN", "").strip()
            if not host or not token:
                msg = (
                    "Databricks MLflow authentication missing: set DATABRICKS_HOST and "
                    "DATABRICKS_TOKEN environment variables. Falling back to local logging."
                )
                logger.warning("experiment.mlflow.auth_missing %s", msg)
                self.warnings.append(msg)
                self.using_fallback = True
                return

        if self._mlflow is None:
            msg = (
                "Optional package 'mlflow' is not installed; falling back to structured "
                f"local experiment logging at {self.local_dir}."
            )
            logger.warning("experiment.mlflow.unavailable %s", msg)
            self.warnings.append(msg)
            self.using_fallback = True
            return

        try:
            self._mlflow.set_tracking_uri(self.tracking_uri)
            self._mlflow.set_experiment(self.experiment_name)
        except Exception as exc:
            msg = f"MLflow connection failed ({exc}); falling back to local logging."
            logger.warning("experiment.mlflow.connect_failed %s", msg)
            self.warnings.append(msg)
            self.using_fallback = True

    def _drain_loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                event_type, payload = item
                self._dispatch_sync(event_type, payload)
            except Exception as exc:  # pragma: no cover - background isolation
                logger.warning("experiment.mlflow.async_error error=%s", exc)
            finally:
                self._queue.task_done()

    def _submit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.async_logging and self._worker is not None and self._worker.is_alive():
            self._queue.put((event_type, payload))
        else:
            self._dispatch_sync(event_type, payload)

    def _dispatch_sync(self, event_type: str, payload: dict[str, Any]) -> None:
        if not self.using_fallback and self._mlflow is not None:
            try:
                self._write_mlflow(event_type, payload)
                return
            except Exception as exc:
                msg = f"MLflow logging failed during {event_type} ({exc}); buffering locally."
                logger.warning("experiment.mlflow.write_failed %s", msg)
                with self._lock:
                    self.warnings.append(msg)
                    self._pending_records.append({"event_type": event_type, "payload": payload})
                self._write_local(event_type, payload)
                return
        self._write_local(event_type, payload)

    def _write_mlflow(self, event_type: str, payload: dict[str, Any]) -> None:
        mlf = self._mlflow
        with mlf.start_run(run_name=f"{self.experiment_name}_{event_type}"):
            if self.tags and hasattr(mlf, "set_tags"):
                mlf.set_tags(self.tags)
            if event_type == "design":
                for k, v in payload.items():
                    mlf.log_param(str(k), str(v)[:250])
            elif event_type == "results":
                for k, v in payload.items():
                    if isinstance(v, (int, float)):
                        mlf.log_metric(str(k), float(v))
            elif event_type == "bandit_state":
                mlf.log_metric("cumulative_regret", float(payload.get("cumulative_regret", 0.0)))
                mlf.log_metric("total_rounds", float(payload.get("total_rounds", 0)))
                for aid, prop in (payload.get("allocation_proportions") or {}).items():
                    mlf.log_metric(f"alloc_{aid}", float(prop))
            elif event_type in ("sampling_plan", "report"):
                artifact_path = str(payload["artifact_path"])
                mlf.log_artifact(artifact_path)

    def _write_local(self, event_type: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self.local_dir.mkdir(parents=True, exist_ok=True)
            log_file = self.local_dir / "events.jsonl"
            record = {
                "timestamp": datetime.now(UTC).isoformat(),
                "experiment_name": self.experiment_name,
                "tracking_uri": self.tracking_uri,
                "event_type": event_type,
                "tags": self.tags,
                "payload": payload,
            }
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, default=str) + "\n")

            if event_type in ("sampling_plan", "report") and "artifact_path" in payload:
                src = Path(str(payload["artifact_path"]))
                if src.is_file():
                    artifacts_dir = self.local_dir / "artifacts"
                    artifacts_dir.mkdir(parents=True, exist_ok=True)
                    dest = artifacts_dir / src.name
                    if src.resolve() != dest.resolve():
                        shutil.copy2(src, dest)

    def log_design(self, design: ExperimentDesign) -> None:
        """Log experiment design parameters (hypothesis, variants, sample size, guardrails)."""
        self._submit("design", design.to_dict())

    def log_results(self, results: Mapping[str, float]) -> None:
        """Log numeric experiment results (conversion rates, p-values, effect sizes, CIs)."""
        clean = {str(k): float(v) for k, v in results.items()}
        self._submit("results", clean)

    def log_sampling_plan(self, plan: SamplingPlan) -> Path:
        """Persist sampling plan as a JSON artifact and log it."""
        self.local_dir.mkdir(parents=True, exist_ok=True)
        plan_path = self.local_dir / "sampling_plan.json"
        plan_path.write_text(plan.to_json() + "\n", encoding="utf-8")
        self._submit("sampling_plan", {"artifact_path": str(plan_path), "plan": plan.to_dict()})
        return plan_path

    def log_bandit_state(self, state: BanditState) -> None:
        """Log adaptive bandit arm counts, allocation proportions, and cumulative regret."""
        self._submit("bandit_state", state.to_dict())

    def log_report(self, report_path: str | Path) -> None:
        """Log an HTML/PDF/Markdown experiment report file as an artifact."""
        path = Path(report_path)
        if not path.is_file():
            raise FileNotFoundError(f"Experiment report artifact not found: {path}")
        self._submit("report", {"artifact_path": str(path)})

    def generate_html_report(
        self,
        design: ExperimentDesign,
        results: Mapping[str, Any],
        output_path: Path | str | None = None,
    ) -> Path:
        """Generate a clean standalone HTML experiment summary report and log it as an artifact."""
        self.local_dir.mkdir(parents=True, exist_ok=True)
        target = (
            Path(output_path)
            if output_path is not None
            else self.local_dir / f"{design.id}_report.html"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = "\n".join(
            f"<tr><td>{html.escape(str(k))}</td><td>{html.escape(str(v))}</td></tr>"
            for k, v in results.items()
        )
        doc = (
            "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
            f"<title>Experiment Report — {html.escape(design.id)}</title>"
            "<style>body{font-family:sans-serif;max-width:860px;margin:2rem auto;}"
            "table{border-collapse:collapse;width:100%;}td,th{border:1px solid #ddd;padding:8px;}"
            "</style></head><body>"
            f"<h1>Experiment Report: {html.escape(design.id)}</h1>"
            f"<p><strong>Hypothesis:</strong> {html.escape(design.hypothesis)}</p>"
            f"<p><strong>Variants:</strong> {html.escape(', '.join(design.variants))} | "
            f"<strong>Sample size/group:</strong> {design.sample_size_per_group:,} | "
            f"<strong>Duration:</strong> {design.duration_days} days</p>"
            "<h2>Results</h2><table><tr><th>Metric</th><th>Value</th></tr>"
            f"{rows}</table></body></html>\n"
        )
        target.write_text(doc, encoding="utf-8")
        self.log_report(target)
        return target

    def flush(self) -> None:
        """Wait for all queued async log entries to be written."""
        if self.async_logging:
            self._queue.join()

    def retry_pending(self) -> int:
        """Retry locally buffered MLflow entries once connectivity is restored (EH-5.3)."""
        if self._mlflow is None or self.using_fallback:
            return 0
        with self._lock:
            pending = list(self._pending_records)
            self._pending_records.clear()
        flushed = 0
        for rec in pending:
            try:
                self._write_mlflow(rec["event_type"], rec["payload"])
                flushed += 1
            except Exception:
                with self._lock:
                    self._pending_records.append(rec)
        return flushed

    def read_local_events(self) -> list[dict[str, Any]]:
        """Read all structured JSONL events persisted in local fallback storage."""
        self.flush()
        log_file = self.local_dir / "events.jsonl"
        if not log_file.is_file():
            return []
        return [
            json.loads(line)
            for line in log_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def close(self) -> None:
        """Flush and shut down the background logging thread cleanly."""
        self.flush()
        if self._worker is not None and self._worker.is_alive():
            self._queue.put(None)
            self._worker.join(timeout=2.0)


__all__ = [
    "MLFLOW_AVAILABLE",
    "MLflowExperimentTracker",
]
