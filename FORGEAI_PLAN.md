# ForgeAI implementation plan

ForgeAI takes a one-paragraph brief and a folder of source documents. It identifies what the sources can support, generates a runnable agent and its evaluation set, then runs and refines the agent within a three-iteration cap. Each run leaves artifacts that let a reviewer reproduce the result and inspect failures. The live review starts with an unfamiliar brief and documents, so the same CLI and runner must work without example-specific branches.

The submission deadline is **Monday, 30 November 2026 at 8:00 AM IST**. Target submission by **Sunday, 29 November at 9:00 PM IST**. Submit the GitHub repository link, a 3–8 minute recorded demo link, and a hosted app link if the deployment has passed an end-to-end check.

## Product and deployment

- Build one Python core that serves the CLI, the eventual FastAPI backend, and the generic runner. The model adapter accepts the same structured requests for local Ollama and hosted Workers AI. Record the actual provider and model for each run.
- Use `qwen3:4b-instruct-2507-q4_K_M` on local Ollama. The reviewer can complete the unattended factory flow and run its agent locally with the model downloaded in advance.
- Build a React and Vite frontend for the brief and files, generated requirements, progress, scorecard and artifact downloads, and generated-agent chat. Host the frontend on Vercel Hobby. Send build and chat requests directly from the browser to FastAPI on a Render Free web service to keep the factory run outside Vercel Function request limits. [Vercel limits](https://vercel.com/docs/functions/limitations) · [Render Free web services](https://render.com/docs/free)
- A single Render Free service is also supported. It runs FastAPI and serves the built frontend from the same origin, with the same reviewer access token and hosted inference. [Single-service configuration](deploy/README.md#single-render-service)
- Run hosted inference on Cloudflare Workers AI Free with `@cf/ibm-granite/granite-4.0-h-micro`. Keep the Cloudflare account ID and API token in backend environment variables. Reviewers use the app without entering an inference key. Validate output against the same contracts as the local runner. Track inference usage against the 10,000-neuron daily allowance and surface provider limits as run outcomes. [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/) · [Hosted model](https://developers.cloudflare.com/workers-ai/models/granite-4.0-h-micro/)
- Keep GitHub as the source for code, demo inputs and verified run artifacts. Transfer the outputs from the finished example runs into a tracked artifacts directory for submission. Keep hosted runs temporary. Let users download their own artifacts. Test Render's cold start and use the recorded local run as evidence if the hosted service fails its final check.

## Repository layout

```text
ForgeAI/
├── FORGEAI_PLAN.md
├── README.md
├── pyproject.toml / uv.lock
├── src/forgeai/           # Python core and versioned prompts
├── tests/                # Regression and rehearsal checks
├── examples/             # Original briefs, documents, and synthesis notes
├── artifacts/            # Completed demo evidence for the submission
├── web/                  # React frontend on Day 3
└── deploy/               # Hosting configuration on Day 3
```

## Four-day schedule

| Day | Goal | Completion check |
| --- | --- | --- |
| Thu 26 Nov | Build the local vertical slice. Parse documents, preserve source locators, gather and validate requirements, flag unsupported topics, generate a declarative definition and load it through generic chat. Add the two synthetic corpora. | Build both agents in unattended mode with stdin closed. Verify the unsupported library topic, cited answers, clarification and refusal, appropriate tool selection, itemized rental quote, and a changed source. Confirm free hosting account access and run the hosted inference probe. Deployment is scheduled later. |
| Fri 27 Nov | Build automatic evaluation and targeted repair. Generate cases from evidence, validate source links and facts, implement scoring and failure classification, and save scorecards and optimizer changes. | Complete a real local run with at least 20 valid generated tests. Preserve the suite across iterations and compare each patch on the same case IDs. Exercise at least one failure path and verify the final report explains remaining failures. |
| Sat 28 Nov | Complete both demonstration runs, then try an unseen corpus and build the web UI. Verify tool selection and an actual cross-document quote. | Commit reproducible inputs and real artifacts for both cases. Run a fresh brief in unattended mode. Exercise the full browser flow against FastAPI and measure the model request volume and run time. |
| Sun 29 Nov | Finish the hosted check, record the 3–8 minute demonstration, and prepare links. | Verify a cold hosted run from the reviewer perspective, including upload, evaluation, downloading artifacts and generated-agent chat. Test repository and video access separately. Record the two example runs, failure evidence, and how to reproduce the local flow. Package the submission before the Monday morning deadline. |

## Mandatory acceptance criteria

| Requirement | Evidence to retain |
| --- | --- |
| Intake interviewer | Read the brief and inspect the documents. Ask at most five clarifying questions when running interactively. Record scope, audience, tone, must-answer topics, must-refuse topics and any assumptions made in unattended mode. |
| Groundability guard | Identify unsupported requirements during intake and carry the resulting limits into the definition and report. Supply actionable evidence requests alongside duplicate-file and PDF-page findings. The library case intentionally requests branch opening hours without supplying them. |
| Agent generator | Save a versioned declarative definition with a system prompt, chunking and retrieval settings, selected tools and an output contract. Provide a registry with CSV lookup, calculator, current date and a fixed public weather API. Validate that every selected tool maps to a concrete requirement and that the runner enforces the selection. |
| Evaluation generator | Generate and freeze 20 valid cases per run by default: 10 single-document questions, 4 out-of-scope refusals, 3 ambiguous requests and 3 cross-document questions. Keep expected facts and source excerpts out of the agent context. Commit the generation prompts. |
| Judge | Score grounding, correctness and refusal behavior per case. Check citations and objective facts independently where possible. Judge semantic claims against source evidence with consistent rubrics. Hide run and model labels, avoid ranking by length, and check judge behavior on known good and flawed answers. |
| Critic and optimizer | Classify each failure as retrieval miss, prompt defect, hallucination or wrong refusal. Make targeted edits and recalculate scores on the frozen case set. Use one baseline round and up to two targeted repair rounds. Log the change, rationale, affected case IDs, and before and after scores. |
| Honest reporting | Export the final agent definition, per-iteration scorecards and a report with remaining failures, evidence and reasons. Show partial verdicts and unattempted cases when an evaluation stops early. The default target is at least 17/20 cases passing, all refusals and declared tool checks passing, and zero unsupported claims or unscored cases. |
| Runnable result | Load a generated definition into the same generic chat command for both examples and the unseen run. Return answer, clarification or refusal as appropriate, with source locators for grounded claims. |
| Two full demonstrations | Commit briefs, source docs, requirements, definitions, generated cases, iteration logs, scorecards and final reports for a library policy assistant and an equipment rental quote assistant. Retain model and run metadata for reproduction. |

## Bonus work after the core checks pass

- **Token and latency budget** caps the run at 15 minutes and 300,000 total model tokens by default. Stop on reaching the quality target, no further gain, or budget exhaustion. Preserve the best completed revision. Keep measured usage and the reason for stopping.
- **Human checkpoint** lets a requester review or edit requirements before generation. The unattended path proceeds using recorded assumptions.
- **Regression mode** reruns the previous eval set following a document update and explains what broke or became outdated.
- **Prompt tournament** compares two initial system prompts under the same frozen evaluation suite. Use the winner as the repair baseline, keeping the first prompt on ties.
- **Human baseline** measures a personally authored agent against the same frozen suite and describes wins and losses on both sides.
- **UI and hosting** count as bonus features once the real factory and generic chat can run through the browser. Finish the deployment only after the core is proven locally.

Maintain a clear provenance trail for synthetic inputs. Use AI assistance within the assessment rules, review and revise contributions before submitting, and be ready to explain design choices, actual scores and failure cases. Keep the assignment PDF and private reviewer inputs out of shared artifacts.

## Final UI and demo checklist

- [ ] Finish the final UI and verify the full browser flow. Check file upload, requirements, progress, scorecards, ZIP download, and chat, including empty, loading, and error states. Verify the layout on desktop and mobile.
- [ ] Run the locked backend checks and production frontend build. Pick the final commit and record the actual model and setup used in the demos. Finish the personally written baseline comparison on the frozen suite and verify the free hosted app from a cold start before adding its link.
- [ ] Rebuild both example agents from the final commit with fresh output directories. Keep both briefs, source snapshots, requirements, definitions, generated evals, scorecards, repair logs, and reports for submission.
- [ ] Rehearse the library walkthrough. Show the opening-hours gap in intake, a cited answer, a clarification, and a refusal. Show the actual evaluation score, one trace, and the reason the run stopped.
- [ ] Rehearse the rental walkthrough. Upload the CSV and terms, build the agent, ask for an itemized quote, show the rate-card, terms, and calculator citations, and download the run ZIP. Verify the displayed amounts against the source rates and terms.
- [ ] Record one **3–8 minute** walkthrough after the final UI and both runs are ready. Explain the factory briefly, show both workflows, and end with the actual outcomes, one known limitation, and the evidence a reviewer can inspect. Show completed bonuses where they fit.
- [ ] Review the exported video from start to finish. Check readable UI text, clear audio, and that the captured screen contains no credentials or private account details. Verify both GitHub links from the reviewer's account and add the new video link to the submission packet.

## 26 November verification

- Both demo briefs generated local agent definitions with no stdin. The library agent selected zero tools, identified the opening-hours gap, cited both source documents for the Youth card answer, and handled refusal and clarification.
- The rental agent selected CSV lookup and calculator. A live lookup matched the requested SKU and a live calculation produced INR 2,350. The quote cites the rate card, rental terms, and calculator.
- Rebuilding with a changed borrowing policy produced an 11-day answer from the updated snapshot. An empty corpus produced an insufficient-evidence report. The focused coverage test located the existing rental extension policy.
- The application installed from the lockfile in a fresh environment. The wheel includes its prompt templates. The repository passes pytest and Ruff.
- Render workspace access and all three live Workers AI probe cases passed. Vercel account verification is pending device authorization.

## 27 November assignment audit

- Checked all nine core requirements against the original brief. Both committed demo bundles contain the brief, source snapshots, generated definition, 20 frozen cases, scorecards, iteration log, report, and matching traces. Their frozen-suite hashes match their manifests. See the [evidence index](artifacts/README.md).
- The fresh unattended library build reached its quality target with 19/20 passing, four passing refusals, no unscored cases, and zero selected tools. The remaining case used an older question that confused a registration duty with a prerequisite. The generator now rejects that wording, and the corrected question returned the documented requirements in live chat.
- A fresh local Ollama build through the rental browser UI reached its quality target with 20/20 answers passing and 9/9 declared tool checks passing. The exported ZIP contained all 20 matching traces and byte-identical source snapshots. Browser chat returned INR 4,700 for two TL-04 units over three rental days with rate-card, policy, and calculator citations. The browser displayed the unsupported-upload error and fit both the 390 px and 1,280 px viewports. The three rental clarification cases exercise different questions about the same two lights. These builds began before the last targeted intake and question fixes, which have focused regression coverage.
- Replayed 17 held-out questions across Plover, Fernbank, and Wren. Their replies, citations, and traces matched the independently reviewed results. Verified the locked install, production frontend build, pytest and Ruff, and live date and weather tools.
- Verified the prompt tournament, early budget stop, requirements approval/edit/decline, document-change regression, and local browser UI. Interrupted scoring now keeps partial verdicts distinct from the final score. Repair logs show why a candidate was rejected, and archived hosted runs can be replayed locally with `regression --model`.
- The human-authored baseline run is deferred. Both free-hosting configurations validate, and the connected Render workspace has no live service. Submission still needs the replacement 3–8 minute recording, publication of the latest changes to the private repository, and reviewer access verification.
