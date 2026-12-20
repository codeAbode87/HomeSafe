"""The plan file: the walks to run, as data. `nines plan` writes it, `nines run` executes it, and any other runner
(an app's in-process tests) can replay it, since a step names an edge of the model and the node it must lead to."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

PLAN_VERSION = 1


@dataclass
class Step:
    kind: str  # "edge" | "perturb"
    src: str  # the node the step starts on
    node: str  # the node it must end on (the edge's destination; for a perturbation, the same node unless
    # the model expects it to lead elsewhere (`Model.perturb_rule`): that step then ends its walk)
    edge: str | None = None
    perturb: str | None = None


@dataclass
class Walk:
    id: str
    steps: list[Step] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)  # obligation ids this walk was routed for


@dataclass
class ScenePlan:
    id: str
    contexts: dict
    walks: list[Walk] = field(default_factory=list)


@dataclass
class Plan:
    model_digest: str
    seed: int
    levels: list[str]
    scenes: list[ScenePlan] = field(default_factory=list)
    # {"obligations": {level: {"total", "feasible", "planned", "untargetable"}}, "steps", "walks",
    #  "postman_steps", "infeasible": [ids], "unplanned": [ids]}
    stats: dict = field(default_factory=dict)
    version: int = PLAN_VERSION

    def to_json(self) -> dict:
        def clean(d):
            return {k: v for k, v in d.items() if v is not None}
        out = asdict(self)
        for s in out["scenes"]:
            for w in s["walks"]:
                w["steps"] = [clean(st) for st in w["steps"]]
        return out

    def save(self, path: str):
        with open(path, "w") as f:
            json.dump(self.to_json(), f, indent=1, sort_keys=True)
            f.write("\n")

    @staticmethod
    def from_json(d: dict) -> "Plan":
        if d.get("version") != PLAN_VERSION:
            raise ValueError(f"plan version {d.get('version')!r} is not {PLAN_VERSION}")
        scenes = [ScenePlan(id=s["id"], contexts=s["contexts"],
                            walks=[Walk(id=w["id"], steps=[Step(**st) for st in w["steps"]],
                                        targets=list(w.get("targets", []))) for w in s["walks"]])
                  for s in d["scenes"]]
        return Plan(model_digest=d["model_digest"], seed=d["seed"], levels=list(d["levels"]), scenes=scenes,
                    stats=d.get("stats", {}))

    @staticmethod
    def load(path: str) -> "Plan":
        with open(path) as f:
            return Plan.from_json(json.load(f))

    def step_count(self) -> int:
        return sum(len(w.steps) for s in self.scenes for w in s.walks)
