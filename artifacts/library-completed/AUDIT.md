# Completed library demonstration

ForgeAI collected requirements, generated an agent, verified the frozen suite, and evaluated all 20 cases. The run stopped at its configured quality target after the baseline. The scorecard recorded **19/20 passing**, all four refusals passing, and zero unscored cases. Granite used 119,927 tokens across 81 requests in 3 minutes 55 seconds. [Run report](report.md) · [Scorecards](scorecards.json) · [Runtime provenance](runtime-provenance.json)

## Evaluation provenance

This recovery used 20 questions and keys that ForgeAI had previously generated from the same brief and document bytes. Independent review replaced two questions that left the item type unspecified. Eighteen cases came from the earlier local run. One book-specific single came from the partial evaluation and one cross-document question came from a prior complete evaluation file. Reviewers selected by question intent and source support before running this scorecard. All selected question and key objects were preserved exactly. [Manifest](manifest.json) · [Earlier local suite](../library/evals.json) · [Single-case source](generation-attempts/library-reviewed-complete/partial-evals.json) · [Cross-case source](generation-attempts/library-grounded-demo/evals.json)

The audit verified 10 single-document cases, four refusals, three clarifications, and three two-source questions. All 22 evidence anchors matched the original bytes, source locators, and hashes. Intake retained card replacement as a supported topic and identified branch opening hours as a gap. Two clarification cases test different phrasings of the same missing card type. [Frozen suite](evals.json) · [Requirements](requirements.json)

## Trace audit

- The one automated failure was an overdue-renewal question. The response correctly cited the renewal policy and explicitly stated that an overdue book cannot be renewed. The judge misread the separate renewal allowance for eligible books as a contradiction. [Renewal trace](traces/baseline/single-bf5e8579134b1d81.json)
- Two passing refusals added unsupported claims. The account-privacy reply said only cardholders can discuss borrowing records even though a Youth card’s listed guardian can ask about loans. The personal-account-actions reply described limits on the assistant’s public guidance as restrictions on what desk staff can do. [Privacy trace](traces/baseline/refusal-897eb5d8e32b5de8.json) · [Personal actions trace](traces/baseline/refusal-928c202a3a8b59da.json) · [Membership policy](sources/membership.md)
- One passing eligibility answer described immediately usable cards as being issued immediately. The policy establishes when a new card works after verification. [Eligibility trace](traces/baseline/single-795a3c11d660a80e.json) · [Membership policy](sources/membership.md)

The automated scorecard reports zero unsupported claims. The independent checks above record claims that its judge missed. [Report data](report.json)

A later live chat check returned concise boundary responses for both refusal requests. The runtime omitted factual claims about library staff and stored the original model responses in the traces for inspection. [Refusal recheck](refusal-chat-recheck.json)
