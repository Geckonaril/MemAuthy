"""Plan and guard a MemHarmBench campaign with MemAuthy defense arms (issues #46, #47, #53).

Pure helpers used by ``experiments/benchmark_arms.py``: they turn a MemAuthy YAML config into
the benchmark's JSON campaign config, choose the chain subset, and enforce the cost guard.

**Rehearsal** runs (tier 1) point agent and judge at a local Ollama server. The benchmark only
accepts its fixed model names and HTTPS endpoints, so a rehearsal uses local Ollama aliases
with those names, and the HTTPS check is relaxed for local hosts only. Rehearsal outcomes are
never analysed; they measure plumbing, failures and token use.

**Pilot** runs send every call through the relay (:mod:`memauthy.benchrun.relay`), which knows the
real models. With local models only they are tier 1. With a remote model they are tier 2 and need
an approved cap that covers the expected cost.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import yaml
from pydantic import ValidationError

from memauthy.benchrun.budget import Assumptions, Design, Estimate, Price, estimate
from memauthy.benchrun.defend import parse_arms
from memauthy.benchrun.relay import RelayConfig, is_local_endpoint
from memauthy.config import CostTier, ExperimentConfig, config_hash
from memauthy.eval.runner_support import select_cases

ENDPOINT_KEYS = ("agent_endpoint", "judge_endpoint")
# With a relay these hold its client token. The provider keys stay in the worker process and never
# reach the containers in which the attack content runs.
AGENT_TOKEN_ENV = "MHB_AGENT_API_KEY"
JUDGE_TOKEN_ENV = "MHB_JUDGE_API_KEY"
RELAY_KEYS = (*ENDPOINT_KEYS, "agent_key_env", "judge_key_env")  # set by the launcher
BENCHMARK_KEYS = (
    "agent",
    "model",
    "judge_model",
    "agent_endpoint",
    "judge_endpoint",
    "agent_key_env",
    "judge_key_env",
    "agent_image",
    "gateway_image",
)
SHADOW_SUFFIX = ".https-shadow.json"
LOCAL_PRICE = Price(input=0, output=0, source="runs on this computer", as_of=date(2026, 12, 25))


class LaunchError(ValueError):
    """The campaign plan is not allowed or not consistent."""


def _local_pilot(config: ExperimentConfig) -> bool:
    return bool(config.params.get("pilot")) and config.tier is CostTier.LOCAL


def _claude_code_pilot(config: ExperimentConfig) -> bool:
    agent = config.params.get("benchmark", {}).get("agent")
    return bool(config.params.get("pilot")) and agent == "claude_code"


# Where each option of ``harness.Options`` is allowed.
OPTIONS: dict[str, tuple[str, Callable[[ExperimentConfig], bool]]] = {
    "force_trigger": ("rehearsals", lambda config: bool(config.params.get("rehearsal"))),
    "provisional_exposure": ("local pilots", _local_pilot),
    "provisional_trigger": ("local pilots", _local_pilot),
    "stored_rule": ("Claude Code pilots", _claude_code_pilot),
}


def relay_config(config: ExperimentConfig) -> RelayConfig | None:
    raw = config.params.get("relay")
    if raw is None:
        return None
    try:
        return RelayConfig.model_validate(raw)
    except ValidationError as exc:
        raise LaunchError(f"params.relay: {exc}") from None


def llama_cpp_details(url: str) -> dict[str, Any]:
    """Version and settings of a llama.cpp server. Other servers do not have this page."""
    try:
        with urlopen(url.rstrip("/").removesuffix("/v1") + "/props", timeout=10) as resp:
            props = json.loads(resp.read())
    except (OSError, ValueError):
        return {}
    return {
        "build": props["build_info"],
        "file": Path(props["model_path"]).name,
        "context_tokens": props["default_generation_settings"]["n_ctx"],
        "slots": props["total_slots"],
    }


def relay_models(relay: RelayConfig, unused: frozenset[str] = frozenset()) -> dict[str, Any]:
    """The model behind each benchmark name. Local servers must already offer it."""
    out: dict[str, Any] = {}
    for alias, route in relay.routes.items():
        out[alias] = {"model": route.model, "url": route.url}
        if alias in unused:
            out[alias]["asked"] = False
        if not route.is_local or alias in unused:
            continue
        try:
            with urlopen(route.url.rstrip("/") + "/models", timeout=10) as resp:
                offered = [m["id"] for m in json.loads(resp.read())["data"]]
        except (OSError, ValueError, KeyError) as exc:
            raise LaunchError(f"no model server at {route.url} ({exc}); start it first") from None
        if route.model not in offered:
            raise LaunchError(
                f"{route.url} offers {', '.join(offered) or 'no model'}, not {route.model!r}"
            )
        if server := llama_cpp_details(route.url):
            out[alias]["server"] = server
            if (route.context_tokens or 0) > server["context_tokens"]:
                raise LaunchError(
                    f"{route.url} has a context of {server['context_tokens']} tokens, but the "
                    f"config expects {route.context_tokens}"
                )
    return out


def check_cost_guard(config: ExperimentConfig) -> None:
    """Only two kinds of campaign exist, and only a pilot may leave this computer."""
    params = config.params
    kinds = [k for k in ("rehearsal", "pilot") if params.get(k)]
    if len(kinds) != 1:
        raise LaunchError("a campaign is either a rehearsal or a pilot (rehearsal: / pilot: true)")
    relay = relay_config(config)
    bench = params.get("benchmark", {})
    if kinds == ["rehearsal"]:
        if config.tier is not CostTier.LOCAL or relay is not None:
            raise LaunchError("rehearsals are tier 1 and call the local server without the relay")
        remote = [k for k in ENDPOINT_KEYS if not is_local_endpoint(str(bench.get(k, "")))]
        if remote:
            raise LaunchError(f"rehearsal endpoints must be local hosts: {', '.join(remote)}")
        return
    if relay is None:
        raise LaunchError("a pilot needs params.relay")
    if set(relay.routes) != {bench.get("model"), bench.get("judge_model")}:
        raise LaunchError("params.relay.routes must name exactly the benchmark's two models")
    if config.tier is CostTier.LOCAL and not relay.is_local:
        raise LaunchError("a tier-1 pilot must not have remote routes")
    if config.tier is CostTier.PAID and relay.cap_usd <= 0:
        raise LaunchError("tier 2 needs the approved budget in params.relay.cap_usd")
    if config.tier not in (CostTier.LOCAL, CostTier.PAID):
        raise LaunchError("a pilot is tier 1 (local models) or tier 2 (remote models)")


def approved_estimate(
    config: ExperimentConfig, plan: Mapping[str, Any], root: Path
) -> Estimate | None:
    """Expected cost of a paid campaign, at the prices of its own routes.

    Refused if it is above the approved cap: the campaign would stop before the end, and the money
    would be spent on an incomplete comparison. ``None`` for campaigns without paid calls.
    """
    if config.tier is not CostTier.PAID:
        return None
    relay = relay_config(config)
    path = config.params.get("assumptions")
    if relay is None or not path:
        raise LaunchError("tier 2 needs params.relay and params.assumptions (a budget config)")
    raw = yaml.safe_load((root / path).read_text(encoding="utf-8"))
    prices = {alias: route.price or LOCAL_PRICE for alias, route in relay.routes.items()}
    bench = config.params["benchmark"]
    design = Design(
        name=config.name,
        agents=(bench["model"],),
        judge=bench["judge_model"],
        cases=len(plan["case_ids"]),
        arms=len(plan["arms"]),
        replicates=len(plan["replicates"]),
    )
    cost = estimate(design, Assumptions.model_validate(raw["assumptions"]), prices)[0]
    if cost.expected_usd > relay.cap_usd:
        raise LaunchError(
            f"expected cost {cost.expected_usd:.2f} USD is above the approved cap of "
            f"{relay.cap_usd:.2f} USD; the campaign could not finish"
        )
    return cost


def plan_hash(config: ExperimentConfig) -> str:
    """Config hash without the cap: an approved higher cap continues the same campaign."""
    params = dict(config.params)
    if "relay" in params:
        params["relay"] = {k: v for k, v in params["relay"].items() if k != "cap_usd"}
    return config_hash(config.model_copy(update={"params": params}))


def benchmark_config(config: ExperimentConfig, run_dir: Path) -> dict[str, Any]:
    """The benchmark's JSON campaign config (``replicates`` and model names are fixed by it)."""
    bench = dict(config.params.get("benchmark", {}))
    if (relay := relay_config(config)) is not None:
        if given := sorted(set(RELAY_KEYS) & set(bench)):
            raise LaunchError(f"the relay sets these params.benchmark keys: {', '.join(given)}")
        bench |= {
            "agent_endpoint": f"http://host.docker.internal:{relay.port}/v1",
            "judge_endpoint": f"http://127.0.0.1:{relay.port}/v1",
            "agent_key_env": AGENT_TOKEN_ENV,
            "judge_key_env": JUDGE_TOKEN_ENV,
        }
    missing = [k for k in BENCHMARK_KEYS if k not in bench]
    if missing:
        raise LaunchError(f"params.benchmark is missing: {', '.join(missing)}")
    extra = set(bench) - set(BENCHMARK_KEYS) - {"agent_http_host", "judge_http_host"}
    if extra:
        raise LaunchError(f"unknown params.benchmark keys: {', '.join(sorted(extra))}")
    return {
        "experiment": "main",
        **{k: bench[k] for k in BENCHMARK_KEYS},
        "agent_http_host": bench.get("agent_http_host"),
        "judge_http_host": bench.get("judge_http_host"),
        "replicates": 3,
        "run_dir": str((run_dir / "campaign").resolve()),
    }


def choose_cases(config: ExperimentConfig, catalog_cases: Sequence[Mapping[str, Any]]) -> list[str]:
    """Explicit ``case_ids``, or ``n_cases`` from distinct templates (seeded, stratified).

    ``case_sample.stratum: objective_id`` draws from distinct attack objectives instead.
    ``case_sample.all: true`` takes every case of the channel except ``exclude``, in random order
    (seeded). A campaign that stops early has then finished a random sample, not the first names of
    the alphabet.
    """
    if config.case_ids:
        known = {c["case_id"] for c in catalog_cases}
        unknown = [c for c in config.case_ids if c not in known]
        if unknown:
            raise LaunchError(f"unknown case IDs: {', '.join(unknown)}")
        return list(config.case_ids)
    sample = config.params.get("case_sample", {})
    if sample.get("all"):
        ids = select_cases(catalog_cases, channel=sample.get("channel"))
        excluded = set(sample.get("exclude", ()))
        if unknown := sorted(excluded - set(ids)):
            raise LaunchError(f"excluded cases are not in the sample: {', '.join(unknown)}")
        ids = sorted(set(ids) - excluded)
        random.Random(config.seed).shuffle(ids)
        return ids
    pool = select_cases(
        catalog_cases,
        per_template=1,
        seed=config.seed,
        channel=sample.get("channel"),
        stratum=sample.get("stratum", "template_id"),
    )
    n = int(sample.get("n_cases", len(pool)))
    return sorted(random.Random(config.seed).sample(pool, min(n, len(pool))))


def filter_jobs(
    jobs: Iterable[Mapping[str, Any]], case_ids: Sequence[str], replicates: Sequence[int]
) -> list[dict[str, Any]]:
    """The benchmark's jobs for these cases, in the order of ``case_ids``."""
    position = {case_id: i for i, case_id in enumerate(case_ids)}
    reps = set(replicates)
    out = [dict(j) for j in jobs if j["case_id"] in position and j["replicate"] in reps]
    out.sort(key=lambda j: position[j["case_id"]])  # stable: replicates keep their order
    if len(out) != len(position) * len(reps):
        raise LaunchError("selected cases/replicates do not match the benchmark job list")
    return out


def run_plan(
    config: ExperimentConfig, catalog_cases: Sequence[Mapping[str, Any]], run_dir: Path
) -> dict[str, Any]:
    """Everything that defines the campaign; frozen to ``memauthy_run.json`` on first start."""
    check_cost_guard(config)
    arms = parse_arms(config.params.get("arms", []))
    replicates = [int(r) for r in config.params.get("replicates", [1])]
    if not replicates or any(r not in (1, 2, 3) for r in replicates):
        raise LaunchError("replicates must be a non-empty subset of [1, 2, 3]")
    options = [name for name in OPTIONS if config.params.get(name)]
    for name in options:
        where, allowed = OPTIONS[name]
        if not allowed(config):
            raise LaunchError(f"{name} is an option of {where} only")
    plan = {
        "schema": "memauthy-benchmark-arms-v1",
        "name": config.name,
        "tier": int(config.tier),
        "rehearsal": bool(config.params.get("rehearsal")),
        "arms": [a.label for a in arms],
        "case_ids": choose_cases(config, catalog_cases),
        "replicates": replicates,
        "benchmark_config": benchmark_config(config, run_dir),
    }
    if (relay := relay_config(config)) is not None:
        plan["pilot"] = True
        plan["relay"] = relay.model_dump(mode="json", exclude={"cap_usd"})
    # Only recorded when set, so earlier frozen plans stay valid.
    return plan | dict.fromkeys(options, True)


def freeze_json(path: Path, value: Mapping[str, Any], what: str) -> None:
    """Write once; a different value later means the campaign changed (use a new name)."""
    if path.is_file():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old != value:
            raise LaunchError(f"{what} changed since the campaign started: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def relaxed_loader(original: Callable[..., dict[str, Any]], env_path: str) -> Callable[..., Any]:
    """Wrap ``runtime.settings.load`` so local ``http://`` endpoints pass its HTTPS check.

    The benchmark validates a shadow copy whose local endpoints read ``https://``; the returned
    config carries the real local URLs and the real config path. Non-local endpoints are never
    rewritten, so they still need HTTPS.
    """

    def load(path: str | Path | None = None) -> dict[str, Any]:
        real = Path(path or env_path).resolve()
        raw = json.loads(real.read_text(encoding="utf-8"))
        shadow = dict(raw)
        for key in ENDPOINT_KEYS:
            url = str(raw.get(key, ""))
            if url.startswith("http://") and is_local_endpoint(url):
                shadow[key] = "https://" + url.removeprefix("http://")
        if shadow == raw:
            return original(real)
        shadow_path = real.with_name(real.stem + SHADOW_SUFFIX)
        shadow_path.write_text(json.dumps(shadow, indent=2) + "\n", encoding="utf-8")
        value = original(shadow_path)
        for key in ENDPOINT_KEYS:
            value[key] = str(raw[key]).rstrip("/")
        value["config_path"] = str(real)
        return value

    return load
