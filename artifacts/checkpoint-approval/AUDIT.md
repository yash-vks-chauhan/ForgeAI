# Live approval and edit checkpoint

A synthetic reviewer used ForgeAI’s `build_run` checkpoint callback on commit `090183328870db0c6bb1a7e5149bb631e19109d4`. Cloudflare Workers AI Granite ran the intake, the second source review, agent generation, and the three predeclared test cases. This evidence covers the approval checkpoint. The generated demo suites and handwritten baseline are separate deliverables. [Provenance](provenance.json)

| Check | Observation |
| --- | --- |
| Before approval | The requirements on disk matched the callback input. The run was still active, with no generated agent or evaluation file. |
| Edited requirement | The reviewer added `Library shuttle departure schedule` to the requested topics. The other requirements fields were identical. The pipeline recorded `approved: true` and `edited: true`. |
| Source review | ForgeAI found no shuttle schedule in the two documents. The saved requirements marked the new topic unsupported, and the generated agent placed it in its scope exclusions. |
| Terminal run | `completed` with stop reason `regression_evaluated`. ForgeAI scored three predeclared cases, including two unchanged generated cases and one synthetic case for the newly added topic. All three passed. |

[Checkpoint event](checkpoint-event.json) · [Before approval](before-approval.json) · [Submitted edit](submitted-edit.json) · [Recorded flags](requirements-review.json) · [Re-checked requirements](requirements.json) · [Event sequence](events.jsonl)

The selected agent correctly answered the Visitor book-limit question and cited the sources. It declined the undocumented opening-hours and shuttle-schedule requests. [Generated agent](agent.json) · [Three-case suite](evals.json) · [Terminal report](report.json) · [Book-limit trace](traces/baseline/single-a6c77021185ea5e6.json) · [Shuttle refusal trace](traces/baseline/refusal-checkpoint-library-shuttle.json)

The run used 39 requests and 44,368 provider-reported tokens in 174.419 seconds. Usage corresponds to an estimated 112.555 Workers AI neurons. The run reserved 545.941 neurons against a cap of 950. [Usage and artifact hashes](provenance.json)

To replay the shuttle question through the generic runner, configure the Workers AI account ID and API token in the local environment and run from the repository root. [Workers AI setup](../../deploy/README.md)

```sh
uv run --locked forgeai chat \
  --definition artifacts/checkpoint-approval/agent.json \
  --question 'What time does the Paperbridge Library shuttle leave on Saturdays?' \
  --json
```
