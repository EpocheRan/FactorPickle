"""Independent access control for hidden replication slices.

The vault stores only slice metadata and access policy in the platform control
plane.  A caller can submit a period-return series and receive **aggregate**
hidden metrics; it never receives the hidden indices or the hidden raw series.
Every evaluation is written to the access log.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from datetime import datetime, timezone
from statistics import NormalDist
from typing import Any, Iterable

from data_interface.common.questdb_client import QuestDBClient

SLICE_SCHEMA = "factor_lab.alpha.hidden_replication_slice.v1"
ACCESS_SCHEMA = "factor_lab.alpha.hidden_replication_access.v1"


class HiddenReplicationError(PermissionError):
    """Raised when a hidden slice is missing, inactive or unauthorized."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)


def _hash(*parts: Any) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class HiddenReplicationVault:
    def __init__(self, client: QuestDBClient | None = None) -> None:
        self._client = client

    @property
    def client(self) -> QuestDBClient:
        if self._client is None:
            self._client = QuestDBClient()
        return self._client

    def _one(self, sql: str, params: tuple[Any, ...]) -> Any:
        return self.client.query(sql, params, fetch_all=False)

    def get_slice(self, slice_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT slice_id,dataset,snapshot_id,seed,fraction,window_start,window_end,policy_id,content_hash,status "
            "FROM data_hidden_slice WHERE slice_id = %s LIMIT 1",
            (slice_id,),
        )
        if not row:
            return None
        return {
            "schema": SLICE_SCHEMA,
            "slice_id": str(row[0]),
            "dataset": str(row[1]),
            "snapshot_id": str(row[2]),
            "seed": int(row[3]),
            "fraction": float(row[4]),
            "window": {"start": str(row[5]), "end": str(row[6])},
            "policy_id": str(row[7]),
            "content_hash": str(row[8]),
            "status": str(row[9]),
        }

    def list_slices(self) -> list[dict[str, Any]]:
        rows = self.client.query(
            "SELECT slice_id,dataset,snapshot_id,seed,fraction,policy_id,content_hash,status "
            "FROM data_hidden_slice ORDER BY slice_id"
        ) or []
        return [
            {
                "schema": SLICE_SCHEMA,
                "slice_id": str(row[0]),
                "dataset": str(row[1]),
                "snapshot_id": str(row[2]),
                "seed": int(row[3]),
                "fraction": float(row[4]),
                "policy_id": str(row[5]),
                "content_hash": str(row[6]),
                "status": str(row[7]),
            }
            for row in rows
        ]

    def slice_for_dataset(self, dataset: str) -> dict[str, Any]:
        for row in self.list_slices():
            if row["dataset"] == dataset and row["status"] == "active":
                return row
        raise HiddenReplicationError(f"no active hidden slice for dataset: {dataset}")

    def _policy(self, policy_id: str) -> dict[str, Any]:
        row = self._one(
            "SELECT policy_id,asset_id,role,permission,license,constraints FROM data_access_policy WHERE policy_id = %s LIMIT 1",
            (policy_id,),
        )
        if not row:
            raise HiddenReplicationError(f"access policy not found: {policy_id}")
        return {
            "policy_id": str(row[0]),
            "asset_id": str(row[1]),
            "role": str(row[2]),
            "permission": str(row[3]),
            "license": str(row[4]),
            "constraints": json.loads(row[5]) if row[5] else {},
        }

    def _log(
        self,
        *,
        slice_id: str,
        actor: str,
        action: str,
        experiment_id: str,
        status: str,
        result_hash: str,
        details: dict[str, Any],
    ) -> str:
        access_id = "HAC-" + _hash(slice_id, actor, action, experiment_id, _now().isoformat())[:20]
        self.client.execute(
            'INSERT INTO data_hidden_access_log (accessed_at,access_id,slice_id,actor,action,experiment_id,status,result_hash,details) '
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                _now(),
                access_id,
                str(slice_id),
                str(actor),
                str(action),
                str(experiment_id),
                str(status),
                str(result_hash),
                json.dumps(details, ensure_ascii=False, sort_keys=True),
            ),
        )
        return access_id

    def authorize(self, slice_id: str, *, actor: str, token: str | None = None) -> dict[str, Any]:
        metadata = self.get_slice(slice_id)
        if metadata is None:
            raise HiddenReplicationError(f"hidden slice not found: {slice_id}")
        if metadata["status"] != "active":
            raise HiddenReplicationError(f"hidden slice is not active: {slice_id}")
        policy = self._policy(metadata["policy_id"])
        if actor != policy["role"]:
            raise HiddenReplicationError(f"actor {actor!r} is not authorized for {slice_id}")
        required = os.environ.get("FACTORPICKLE_HIDDEN_REPLICATION_TOKEN")
        if required and str(token or "") != required:
            raise HiddenReplicationError("hidden replication capability token is missing or invalid")
        if policy["permission"] not in {"read", "evaluate"}:
            raise HiddenReplicationError(f"policy does not allow evaluation: {policy['permission']}")
        return {**metadata, "policy": policy}

    def _hidden_indices(self, metadata: dict[str, Any], n_periods: int) -> list[int]:
        if n_periods <= 1:
            return []
        count = max(1, int(round(n_periods * float(metadata["fraction"]))))
        ordered = list(range(n_periods))
        random.Random(f"{metadata['content_hash']}:{n_periods}:{metadata['seed']}").shuffle(ordered)
        return sorted(ordered[:count])

    def evaluate(
        self,
        period_returns: Iterable[float],
        *,
        slice_id: str,
        actor: str = "hidden-replication-referee",
        token: str | None = None,
        experiment_id: str = "",
        action: str = "hidden-replication",
        horizon: int = 20,
    ) -> dict[str, Any]:
        metadata = self.authorize(slice_id, actor=actor, token=token)
        values = [float(value) for value in period_returns if value is not None]
        indices = set(self._hidden_indices(metadata, len(values)))
        hidden = [value for index, value in enumerate(values) if index in indices]
        visible = [value for index, value in enumerate(values) if index not in indices]
        if len(hidden) < 2 or not visible:
            result = {
                "schema": ACCESS_SCHEMA,
                "slice_id": slice_id,
                "partition": "hidden",
                "status": "untested",
                "results": [],
                "sign_consistency": False,
                "message": "insufficient hidden or visible periods",
            }
            access_id = self._log(
                slice_id=slice_id,
                actor=actor,
                action=action,
                experiment_id=experiment_id,
                status="untested",
                result_hash=_hash(json.dumps(result, sort_keys=True)),
                details={"n_periods": len(values)},
            )
            return {**result, "access_id": access_id, "actor": actor}
        hidden_mean = sum(hidden) / len(hidden) * (252.0 / max(1, horizon))
        visible_mean = sum(visible) / len(visible) * (252.0 / max(1, horizon))
        variance = sum((value - sum(hidden) / len(hidden)) ** 2 for value in hidden) / max(1, len(hidden) - 1)
        stderr = (variance ** 0.5) / (len(hidden) ** 0.5) if variance > 0 else 0.0
        t_stat = (sum(hidden) / len(hidden)) / stderr if stderr > 0 else 0.0
        sign_consistent = (hidden_mean >= 0 and visible_mean >= 0) or (hidden_mean <= 0 and visible_mean <= 0)
        status = "pass" if sign_consistent else "fail"
        result = {
            "schema": ACCESS_SCHEMA,
            "slice_id": slice_id,
            "partition": "hidden",
            "status": status,
            "results": [
                {
                    "partition": "hidden",
                    "n_periods": len(hidden),
                    "annualized_mean": round(hidden_mean, 8),
                    "t_stat": round(float(t_stat), 6),
                },
                {"partition": "visible", "n_periods": len(visible), "annualized_mean": round(visible_mean, 8)},
            ],
            "sign_consistency": bool(sign_consistent),
        }
        access_id = self._log(
            slice_id=slice_id,
            actor=actor,
            action=action,
            experiment_id=experiment_id,
            status=status,
            result_hash=_hash(json.dumps(result, sort_keys=True)),
            details={"n_periods": len(values), "n_hidden": len(hidden), "n_visible": len(visible), "aggregate_only": True},
        )
        return {**result, "access_id": access_id, "actor": actor}

    def verify_access(self, slice_id: str, *, experiment_id: str = "", actor: str = "hidden-replication-referee") -> dict[str, Any]:
        import time

        rows = []
        for attempt in range(20):
            rows = self.client.query(
                "SELECT access_id,status,result_hash,details,accessed_at FROM data_hidden_access_log "
                "WHERE slice_id = %s AND experiment_id = %s AND actor = %s ORDER BY accessed_at DESC LIMIT 1",
                (slice_id, experiment_id, actor),
            ) or []
            if rows:
                break
            time.sleep(0.1)
        if not rows:
            return {"schema": ACCESS_SCHEMA, "slice_id": slice_id, "experiment_id": experiment_id, "actor": actor, "ok": False, "issues": ["no access log entry"]}
        row = rows[0]
        return {
            "schema": ACCESS_SCHEMA,
            "slice_id": slice_id,
            "experiment_id": experiment_id,
            "actor": actor,
            "access_id": str(row[0]),
            "status": str(row[1]),
            "result_hash": str(row[2]),
            "details": json.loads(row[3]) if row[3] else {},
            "accessed_at": str(row[4]),
            "ok": bool(row[0]),
        }
