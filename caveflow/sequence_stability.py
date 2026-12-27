"""Evaluate repeated candidate fits against identical, reserved pixel checks."""
import argparse
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from .storage import parse_paths


def assess(baseline, trials, *, target, regression=.05, gain=.05, minimum=10):
    """Each block maps group names to {feature_id: absolute_error_px}.

    The target is a held-out area expected to improve. Every other area is
    protected, including its tail. Keep rejected runs in the same batch.
    """
    if not 0 <= regression < 1 or not 0 < gain < 1 or type(minimum) is not int or minimum < 3:
        raise ValueError("Invalid relative limits or sample count")
    if not isinstance(baseline, dict) or target not in baseline or len(baseline) < 2:
        raise ValueError("Provide a target and at least one control")
    if not isinstance(trials, dict) or not trials:
        raise ValueError("Provide named trial measurements")

    def summarize(row):
        if not isinstance(row, dict) or not row:
            raise ValueError("Expected nonempty observation IDs and errors")
        if any(type(x) not in (int, float) or not np.isfinite(x) or x < 0 for x in row.values()):
            raise ValueError("Expected finite nonnegative pixel errors")
        a = np.array(list(row.values()))
        return dict(n=len(a), median=float(np.median(a)),
                    p90=float(np.percentile(a, 90)), invalid=int(np.sum(a >= 1e9)))

    original = {k: summarize(x) for k, x in baseline.items()}
    holds = []
    if len(trials) < 2:
        holds.append("Need at least two independent fits")
    for name, a in original.items():
        if a["invalid"] or a["n"] < minimum:
            holds.append("Insufficient baseline evidence in "+name)
    results = {}
    for label, trial in trials.items():
        if not isinstance(trial, dict) or set(trial) != set(baseline):
            raise ValueError("Every fit needs the same groups")
        stats, reasons = {}, []
        for name, old in original.items():
            new = stats[name] = summarize(trial[name])
            if trial[name].keys() != baseline[name].keys():
                raise ValueError("Observation IDs changed in "+name)
            if new["invalid"] or new["median"] > 10 or new["p90"] > 25:
                reasons.append("Absolute pixel limit in "+name)
            if name == target and (old["median"] == 0 or new["median"] > old["median"]*(1-gain)):
                reasons.append("Insufficient target improvement")
            if any(new[key] > old[key]*(1+regression) for key in ("median", "p90")):
                reasons.append("Regression in "+name)
        if reasons:
            holds.append("Failed repeat "+label)
        results[label] = dict(stats=stats, reasons=reasons)
    return dict(status="hold" if holds else "review", reasons=holds, baseline=original,
                repeats=results, target=target, regression=regression, gain=gain, minimum=minimum)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys would discard evidence")
    return result


def run(source, out):
    digest = sha(source)
    data = json.loads(source.read_bytes(), object_pairs_hook=unique)
    result = assess(**data)
    if sha(source) != digest:
        raise ValueError("Evidence changed during check")
    out.mkdir(parents=True, exist_ok=False)
    write(out/"decision.json", dict(result, source_sha256=digest))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    print(run(**vars(parse_paths(parser, writes="", exports="out")))["status"])
