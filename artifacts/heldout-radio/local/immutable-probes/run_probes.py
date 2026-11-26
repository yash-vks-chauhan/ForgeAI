import json
import shutil
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import forgeai
from forgeai.budget import BudgetExceeded, RunBudget
from forgeai.evalset import EvalSuite
from forgeai.judge import CaseResult, evaluate_case, summarize_results
from forgeai.model import OllamaModel, prompt_hashes
from forgeai.pipeline import load_runtime

probe_dir = Path(sys.argv[1]).resolve()
original_run = Path(sys.argv[2]).resolve()
commit = sys.argv[3]
runtime_package = Path(forgeai.__file__).resolve()
assert runtime_package.is_relative_to(probe_dir / "code")
original_manifest = json.loads((original_run / "manifest.json").read_text())
input_dir = probe_dir / "input"
input_dir.mkdir()
for filename in ("agent.json", "evals.json"):
    shutil.copy2(original_run / filename, input_dir / filename)
shutil.copytree(original_run / "sources", input_dir / "sources")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


suite = EvalSuite.model_validate_json((input_dir / "evals.json").read_text())
cases = {case.id: case for case in suite.cases}
probe_ids = ("single-a7f52494aafe9f9e", "cross-7cdcc288418955b5", "ambiguous-c6f225f76fad18f2")
manifest = {
    "purpose": "Three selected frozen Cedar Signal cases re-evaluated under an immutable runtime. The scope is three diagnostics and excludes a full rescore or repair comparison.",
    "started_at": datetime.now(UTC).isoformat(),
    "runtime_commit": commit,
    "runtime_package": str(runtime_package.relative_to(probe_dir)),
    "runtime_prompt_sha256": prompt_hashes(),
    "definition_revision": "baseline",
    "definition_sha256": digest(input_dir / "agent.json"),
    "evaluation_sha256": digest(input_dir / "evals.json"),
    "model": original_manifest["model"],
    "model_local_digest": "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0",
    "documents": original_manifest["inputs"],
    "case_ids": probe_ids,
    "budget": {"seconds": 480, "tokens": 60000},
}
assert manifest["evaluation_sha256"] == original_manifest["evaluation_sha256"]
for document in manifest["documents"]:
    assert digest(input_dir / "sources" / document["path"]) == document["sha256"]
write_json(probe_dir / "manifest.json", manifest)
budget = RunBudget(seconds=manifest["budget"]["seconds"], tokens=manifest["budget"]["tokens"])
model = OllamaModel(manifest["model"]["model_id"]).with_budget(budget)
started = load_runtime(input_dir / "agent.json", model=model)
raw_results = probe_dir / "traces"
raw_results.mkdir()
results = []
comparisons = []
for case_id in probe_ids:
    case = cases[case_id]
    print(f"Evaluating {case.id}: {case.question}", flush=True)
    try:
        result = evaluate_case(started, model, case)
    except BudgetExceeded as exc:
        result = CaseResult(
            case_id=case.id,
            question=case.question,
            category=case.category,
            expected_status=case.expected_status,
            outcome="unscored",
            reason=str(exc),
        )
    results.append(result)
    current = result.model_dump(mode="json")
    before = json.loads((original_run / "traces" / "baseline" / f"{case.id}.json").read_text())
    write_json(raw_results / f"{case.id}.json", current)
    comparisons.append(
        {
            "case_id": case.id,
            "question": case.question,
            "category": case.category,
            "baseline": {key: before[key] for key in ("outcome", "failure", "reason", "response")},
            "pinned_runtime": {
                key: current[key] for key in ("outcome", "failure", "reason", "response")
            },
        }
    )
    print(f"{case.id}: {result.outcome}. {result.reason}", flush=True)
assert prompt_hashes() == manifest["runtime_prompt_sha256"]
summary = summarize_results(results).model_dump(mode="json", exclude={"results"})
write_json(
    probe_dir / "summary.json",
    {
        "scope": "Three preselected regressions from the frozen 20-case Cedar Signal suite.",
        "finished_at": datetime.now(UTC).isoformat(),
        "usage": budget.summary(),
        "summary": summary,
        "comparison_limit": "The historical scorecards were collected while Markdown prompts changed in a writable checkout. These separate pinned-runtime measurements do not isolate the effect of prompt repair or show a 20-case rescore.",
        "cases": comparisons,
    },
)
print(f"{summary['passed']}/{summary['total']} scoped cases passed.", flush=True)
