# ForgeAI usage guide

[Back to the product overview](../README.md)

ForgeAI builds a runnable, document-grounded agent from a short brief and a folder of files. It generates and freezes source-backed evaluation cases, scores the agent, and tries up to two targeted repairs. Runs include the evidence and the reasons for failures and stop decisions.

## Setup

Use Python 3.12 with SQLite FTS5, [uv](https://docs.astral.sh/uv/), and [Ollama](https://ollama.com/download). Start Ollama and run the following from the repository root.

```sh
uv sync --locked
ollama pull qwen3:4b-instruct-2507-q4_K_M
```

## Build and chat

```sh
uv run --locked forgeai build --unattended \
  --brief examples/library/brief.md --docs examples/library/docs --out runs/library

uv run --locked forgeai chat --definition runs/library/agent.json \
  --question 'What card can a 15-year-old resident get with guardian consent, and what is its book loan limit?'

uv run --locked forgeai build --unattended \
  --brief examples/rental/brief.md --docs examples/rental/docs --out runs/rental
```

Omit `--question` to open interactive chat. To chat locally with a definition built on hosted inference, add `--model qwen3:4b-instruct-2507-q4_K_M`. The saved scorecards still report the provider and model used when they were measured. A run includes its own source snapshot. Keep it with the definition when moving or downloading the run. Use a fresh output directory for each build.

Open the archived library agent directly, or allow 40 minutes for a fresh local rehearsal on slower hardware.

```sh
uv run --locked forgeai chat --definition artifacts/library-completed/agent.json \
  --model qwen3:4b-instruct-2507-q4_K_M \
  --question 'What does a guardian need to do when registering a child for a Youth card?'

uv run --locked forgeai build --unattended --budget-seconds 2400 \
  --brief examples/library/brief.md --docs examples/library/docs --out runs/library-rehearsal
```

The document loader accepts UTF-8 Markdown, text, CSV, and PDFs with extractable text. It records skipped files and preserves PDF pages, CSV rows, and text spans. The library fixture deliberately omits the opening hours requested in its brief. The rental fixture uses a rate-card row and the rental terms to calculate a pickup quote.

When a request names one catalogue item and gives a quantity and number of days, ForgeAI can calculate the itemized quote directly if the selected tools and exact source rules support it. The reply cites the rate-card row and the pricing policy. When a catalogue lookup could refer to several items with different values, ForgeAI asks which item the user means and cites the matching rows.

Put two to four separate questions on consecutively numbered lines to retrieve evidence for each and get one combined reply. Explicit comma-separated questions can also be answered part by part with independent citations.

### Approved supplier catalogues

Place an optional `forgeai-sources.json` at the document root to enable governed purchase quotes. It declares a pinned `as_of` date, one purchasing policy document, and the supplier, revision, approval status, and effective dates of every CSV catalogue in the folder. An optional `vessels` list restricts a catalogue to those vessels. Dates are inclusive. A `superseded` revision never applies. The source policy and catalogue bytes are captured with the agent, so changes go through a new build or regression.

Governed CSVs use the columns `part_number`, `description`, `unit`, `currency`, and `unit_price`. The purchasing document must establish the subtotal rule, such as “Multiply the catalogue unit price by the requested quantity to calculate the quote subtotal.” ForgeAI checks the approved source for the requested part, applies the requested supplier, vessel, unit and currency when present, and uses CSV lookup and the calculator for the verified figure. If otherwise applicable revisions disagree, it asks the user to clarify and cites the competing rows. The result is a subtotal as of the recorded catalogue date.

Try the fictional shore-side procurement workflow with local Ollama.

```sh
uv run --locked forgeai build --unattended \
  --brief examples/ship-spares/brief.md --docs examples/ship-spares/docs \
  --out runs/ship-spares
uv run --locked forgeai chat --definition runs/ship-spares/agent.json \
  --question 'Quote 3 units of SP-042'

spares_docs=$(mktemp -d)
cp examples/ship-spares/docs/* "$spares_docs/"
cp examples/ship-spares/authority/approved-revision.json "$spares_docs/forgeai-sources.json"
uv run --locked forgeai regression --run runs/ship-spares \
  --docs "$spares_docs" --out runs/ship-spares-revised
uv run --locked forgeai chat --definition runs/ship-spares-revised/agent.json \
  --question 'Quote 3 units of SP-042'
```

In this example the original subtotal is USD 360 and the approved revision gives USD 405. Using `authority/unresolved.json` in a fresh input folder reproduces the clarification path. The regression output shows which cases cited changed catalogue revisions, the before and after replies, and stale expectations attached to an earlier source. [Live rehearsal and audit](../artifacts/ship-spares/AUDIT.md)

### Inspect the evidence

The [run evidence](../artifacts/README.md) links the audited library and rental runs, prompt tournament, and regression replay. The [final demo checklist](../FORGEAI_PLAN.md#final-ui-and-demo-checklist) covers the replacement recording.

- `requirements.json` holds the interview, coverage decisions, assumptions, and selected tools.
- `document-readiness.json` reports exact duplicate files, skipped inputs, PDF pages with no extractable text, and what evidence to supply for each unsupported topic. ForgeAI makes file checks available to the browser before it calls the model. Supply a searchable PDF or text copy for a page that needs OCR. [pypdf text extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html)
- `evals.json` holds the frozen questions, expected behavior, facts, source excerpts, and any expected tool calls.
- `scorecards.json` and `iteration-log.json` show each evaluated revision and why a repair was accepted or rejected.
- `traces/` holds per-case retrieved evidence, tool results, verdicts, and response details.
- `agent.json` is the selected runnable definition. `report.md` summarizes the result and `report.json` includes structured scores, budget usage, and remaining failures. Interrupted evaluations report the verdicts already recorded and the cases still outstanding. An incomplete build may retain a runnable baseline and partial traces.

The default suite generates 10 single-document cases, four refusals, three clarifications, and three cross-document cases. Refusal tests can be derived directly from declared exclusions and verified scope gaps. Answer keys and ambiguity cases retain exact source excerpts. If the corpus cannot support the required diversity, the build reports an incomplete evaluation and retains any validated partial cases.

The quality target is at least 85% passing, all refusals passing, zero unsupported claims or unscored cases, and every declared tool behavior check passing. Catalogue cases can check the exact CSV row, calculator expressions and results, lookup before calculation, and whether an ambiguous or direct lookup request avoids arithmetic. Scorecards show final-answer and tool-behavior results alongside the combined pass count. [Berkeley Function Calling Leaderboard](https://gorilla.cs.berkeley.edu/leaderboard.html)

To resume after a scoring interruption, run `forgeai build` with the original brief and documents, a new output folder, and `--reuse-evals` pointing to the previous run folder. ForgeAI verifies the saved suite hash, brief, and source files, then scores the new agent and its targeted repairs on the exact saved evaluation.

## Additional modes

- **Prompt tournament.** Add `--tournament` to a build to compare two generated system prompts on the same cases. The candidate needs more passes, no additional unscored cases, no newly introduced hallucinations or wrong refusals, and no regressions on previously passing tool checks. The first prompt wins ties.
- **Budget.** The default limits are 900 seconds and 300,000 model tokens. Use `--budget-seconds` and `--token-budget` to override them. Reports distinguish provider token counts from conservatively reserved estimates. Cloudflare reports also estimate Workers AI neurons and surface provider limits.
- **Human checkpoint.** Use `--review-requirements` in an interactive terminal instead of `--unattended`. Approve the requirements, edit them using `$EDITOR`, or cancel. Edits to the scope or supported topics trigger a new coverage check.
- **Baseline comparison.** Run the factory first. Supply your own handwritten system prompt. The comparison reruns the selected factory prompt and your prompt using the same runtime, model, documents, retrieval, tool set, and cases. It also records the factory's archived score for reference.
- **Regression.** Change a copy of a document folder and replay the original cases against a freshly generated agent. The report distinguishes changed or missing source quotes from regressions against still-current expectations. Add `--model` with an installed Ollama model to replay a hosted run locally.

```sh
uv run --locked forgeai compare-baseline --run artifacts/library-direct \
  --prompt /path/to/your-handwritten-prompt.md --out runs/library-comparison \
  --model qwen3:4b-instruct-2507-q4_K_M \
  --budget-seconds 3600

uv run --locked forgeai regression --run runs/library \
  --docs path/to/updated/docs --out runs/library-regression
```

## Browser app

Start the API with `uv run --locked forgeai serve`. In a second terminal, run `npm ci` and `npm run dev` in `web/`, then open the URL Vite prints. See the [local and free hosting configuration](../deploy/README.md).

1. **Try a sample** opens the Paperbridge Library and ship-spares replays. The replies and citations use fictional sources. You can explore them without a reviewer token, uploads, or model calls.
2. **Build an agent** takes a brief and a set of source documents. Start from scratch or load an editable library or equipment-rental example. Review the selected filenames, preview text sources, and remove unwanted files before building. The builder keeps its draft as you move around the same tab. After you submit, run progress shows the current stage and the count for the active test pass.
3. **Test chat** opens the runnable agent. Ask your own question or choose a suggestion, expand a source citation to see its excerpt, or copy a reply with its references. Open **Build results** to review evaluation checks and download the run ZIP. Open **Sources** for the file list and coverage review.
4. **Update sources** in the Sources view of an eligible current agent. Upload only the files you want to add or replace. ForgeAI replaces matching filenames, keeps the other files, and replays the earlier checks against a draft. Review the updated checks and the replay in their respective views. **Approve revision** makes an eligible, saved draft current. Prior versions remain available through **Agent version**.

The workspace saves exportable agent versions, their source and test evidence, and chats in this browser profile. Use the **Agents** sidebar to expand an agent’s conversations, start a new chat, or rename and delete an entry. The Workspace button on the landing page opens the sidebar. When Google sign-in is configured, each account has a private workspace in that browser. In the reviewer-token workspace, select **Open saved agents** to reopen it. Download a run ZIP for a portable copy.

To probe hosted inference, supply `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` in the process environment and run `uv run --locked forgeai probe-hosted`. Use `--provider cloudflare` for an explicitly hosted CLI build. The browser API uses Ollama locally and selects Cloudflare when `FORGEAI_PROVIDER=cloudflare` is configured server-side.

## Verify

```sh
uv run --locked pytest -q
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
cd web
npm ci
npm run build
```

The [implementation plan](../FORGEAI_PLAN.md) tracks the assignment criteria. The development corpora are fictional, with [synthesis provenance](../examples/SYNTHESIS_PROMPT.md).
