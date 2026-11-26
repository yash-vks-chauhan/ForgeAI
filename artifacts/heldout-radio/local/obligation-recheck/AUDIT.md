# Cedar Signal check-in clarification recheck

The pinned runtime at `fca5b75992e0fd8597bb79e64f194a4c783eab5a` passed frozen case `ambiguous-c6f225f76fad18f2`. The input question was “Do I need to check in at the studio?” The runtime asked “Which applies to your situation, Live presenters or Prerecorded shows?” and cited the studio operations rule that supplies both options. The first pinned probe had answered both branches without asking, and had used an invented rule label. [Current trace](trace.json) · [Earlier trace](../immutable-probes/traces/ambiguous-c6f225f76fad18f2.json) · [Studio operations](../original-run/sources/studio-operations.md)

The runtime derived the options from the required check-in and prerecorded exemption clauses. Local Ollama with `qwen3:4b-instruct-2507-q4_K_M` handled the scope check and the case judge. Both source snapshots, the baseline definition and the complete frozen suite matched their recorded hashes. The two model calls took 5.589 seconds and used 1,827 tokens within the 240-second and 25,000-token caps. [Manifest](manifest.json) · [Usage and result](summary.json) · [Frozen suite](../original-run/evals.json)

This recheck measures one previously failing case. The original scorecards and earlier three-case probe retain their measured outcomes. [Original audit](../AUDIT.md)
