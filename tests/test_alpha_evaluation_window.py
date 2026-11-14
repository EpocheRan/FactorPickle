"""Evaluation-window warmup and first-class evaluation-universe provenance."""

from __future__ import annotations

import numpy as np
import pandas as pd

from factor_lab.alpha.campaign import CampaignController
from factor_lab.alpha.compiler import AlphaContext
from factor_lab.alpha.data import AlphaDataset
from factor_lab.alpha.evaluation import evaluate_expression
from factor_lab.alpha.factor_library import write_factor_artifact
from factor_lab.alpha.memory import AlphaMemory
from factor_lab.alpha.supervisor import Supervisor
from factor_lab.alpha.universe import EVALUATION_UNIVERSE_SCHEMA, evaluation_universe_summary


def _context(days: int = 320, symbols: int = 20) -> AlphaContext:
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2022-01-03", periods=days)
    columns = [f"{600000 + index:06d}" for index in range(symbols)]
    rets = pd.DataFrame(rng.normal(0.0004, 0.018, (days, symbols)), index=dates, columns=columns)
    close = 10.0 * (1.0 + rets).cumprod()
    volume = pd.DataFrame(rng.lognormal(13, 0.4, (days, symbols)), index=dates, columns=columns)
    return AlphaContext.from_fields(
        {
            "close": close,
            "open": close * 1.001,
            "high": close * 1.01,
            "low": close * 0.99,
            "volume": volume,
            "amount": volume * close,
            "returns": close.pct_change(fill_method=None),
        },
        close=close,
    )


def test_segment_preserves_pre_window_history_for_evaluation() -> None:
    context = _context()
    dataset = AlphaDataset(
        context=context,
        codes=list(context.close.columns),
        start=str(context.close.index.min().date()),
        end=str(context.close.index.max().date()),
        warmup_days=120,
        data_manifest={"fields": context.field_names, "codes": len(context.close.columns)},
    )
    eval_start = context.close.index[200]
    segmented = dataset.segment(str(eval_start.date()), str(context.close.index.max().date()))
    # The split/evaluation window remains exactly the requested slice...
    assert len(segmented.context.close) == len(context.close) - 200
    assert segmented.start == str(eval_start.date())
    # ...but the evaluator still sees the pre-window history for warmup.
    assert len(segmented.evaluation_context().close) == len(context.close)

    expression = "rank(ts_mean(close, 60))"
    truncated = evaluate_expression(
        expression,
        segmented.context,
        start=segmented.start,
        end=segmented.end,
        horizon=5,
        cost_bps=20.0,
    )
    warm = evaluate_expression(
        expression,
        segmented.evaluation_context(),
        start=segmented.start,
        end=segmented.end,
        horizon=5,
        cost_bps=20.0,
    )
    assert warm["coverage"] > truncated["coverage"] + 0.2
    assert warm["n_dates"] >= truncated["n_dates"]


def test_evaluation_universe_record_is_explicit() -> None:
    context = _context(days=20)
    mask = pd.DataFrame(True, index=context.close.index, columns=context.close.columns)
    record = evaluation_universe_summary(mask, kind="custom_mask", source="test")
    assert record["schema"] == EVALUATION_UNIVERSE_SCHEMA
    assert record["kind"] == "custom_mask"
    assert record["universe"]["eligible_fraction"] == 1.0
    full = evaluation_universe_summary(None)
    assert full["kind"] == "full_panel"
    assert full["universe"] is None


def test_campaign_round_records_evaluation_universe(tmp_path) -> None:
    controller = CampaignController(tmp_path / "campaigns")
    campaign = controller.create("universe provenance", max_rounds=2)
    record = controller.record_round(
        campaign["campaign_id"],
        {
            "research_question": "q",
            "evaluation_universe": {
                "schema": EVALUATION_UNIVERSE_SCHEMA,
                "kind": "custom_mask",
                "source": "test",
                "universe": None,
            },
        },
    )
    assert record["evaluation_universe"]["schema"] == EVALUATION_UNIVERSE_SCHEMA
    loaded = controller.rounds(campaign["campaign_id"])[0]
    assert loaded["evaluation_universe"]["kind"] == "custom_mask"
