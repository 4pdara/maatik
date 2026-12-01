import json
from pathlib import Path

from maatik_engine import shared


def _registry(root: Path, layer: str, version: str):
    (root / layer / version).mkdir(parents=True)
    (root / layer / version / "best_0.95.safetensors").write_bytes(b"x")
    reg = shared.registry(root)
    reg[layer] = {"active": version}
    (root / "registry.json").write_text(json.dumps(reg))


def test_fallback_prefers_script_type_then_general_then_base(tmp_path):
    base = tmp_path / "base.safetensors"
    ms = {"script_type": "moroccan"}
    assert shared.fallback(tmp_path, ms, base, "base:x") == (base, "base:x")
    _registry(tmp_path, "general", "v1")
    w, label = shared.fallback(tmp_path, ms, base, "base:x")
    assert label == "general:v1" and w.name == "best_0.95.safetensors"
    _registry(tmp_path, "script-moroccan", "v2")
    assert shared.fallback(tmp_path, ms, base, "base:x")[1] == "script-moroccan:v2"
    # Another script type falls back to the general model.
    assert shared.fallback(tmp_path, {"script_type": "yemenite"}, base, "base:x")[1] == "general:v1"


def test_start_model_for_a_new_script_type_is_the_general_model(tmp_path):
    base = tmp_path / "base.safetensors"
    assert shared.start_model(tmp_path, "general", base, "base")[1] == "base"
    _registry(tmp_path, "general", "v3")
    assert shared.start_model(tmp_path, "script-italian", base, "base")[1] == "general:v3"


def test_only_permitted_manuscripts_are_eligible():
    mss = {
        "a": {"training_permission": "owner", "script_type": "moroccan"},
        "b": {"training_permission": "public", "script_type": "yemenite"},
        "c": {"training_permission": "none", "script_type": "moroccan"},
        "d": {"script_type": "moroccan"},  # no permission recorded = none
    }
    assert shared.eligible(mss, "general") == ["a", "b"]
    assert shared.eligible(mss, "script-moroccan") == ["a"]


def test_plan_needs_a_holdout_and_something_to_train_on():
    assert shared.check_plan(["a", "b"], []) is not None
    assert shared.check_plan(["a"], ["a"]) is not None          # nothing left to train on
    assert shared.check_plan(["a", "b"], ["c"]) is not None     # holdout not permitted
    assert shared.check_plan(["a", "b"], ["b"]) is None


def test_estimate_grows_with_lines_and_epochs():
    small, big = shared.estimate(100, 6), shared.estimate(1000, 6)
    assert big["usd"] > small["usd"] > 0 and abs(big["seconds"] - 10 * small["seconds"]) <= 10
    assert shared.estimate(1000, 12)["seconds"] > big["seconds"]


def test_estimate_covers_the_measured_t4_run():
    # toledano-rh on a T4, 264 lines x 6 epochs: about 308 s of training (01.12.2026).
    est = shared.estimate(264, 6)
    assert 308 <= est["seconds"] <= 2 * 308 and est["usd"] < 0.2


def test_may_borrow_only_a_copy_or_a_permitted_source():
    from maatik_engine import shared

    src = {"training_permission": "none", "active_model": "v2"}
    assert shared.may_borrow({"same_as": "toledano-rh"}, "toledano-rh", src)
    assert not shared.may_borrow({}, "toledano-rh", src)
    assert not shared.may_borrow({"same_as": "other"}, "toledano-rh", src)
    assert shared.may_borrow({}, "toledano-rh", dict(src, training_permission="owner"))
    assert shared.may_borrow({}, "toledano-rh", dict(src, training_permission="public"))
