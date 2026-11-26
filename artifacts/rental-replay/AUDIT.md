# Rental frozen-suite replay

The replay of the saved rental agent scored **18/20**. The archived selected score was **14/20**. The replay passed 10 single-document cases, three cross-document cases, three refusals, and two clarifications. One refusal failed and one clarification was unscored, so the run missed the quality target.

The exact saved [baseline agent](../rental/agent.json), [frozen cases](../rental/evals.json), rate card, and terms were hash-verified before and after the replay. The runtime, judge, and checked prompts match commit `ed88baf`. The recorded snapshot includes earlier intake and factory files that were unused in the replay. The checked response contract differs from that commit only by a comment. The [provenance record](provenance.json) lists the package snapshot and source hashes.

The first attempt scored seven cases before OAuth expiry. The [first-attempt summary](attempt-1/summary.json) records the 13 authentication failures. The continuation replayed those cases using the same source and code snapshot and refreshed authentication before model requests. The [final scorecard](scorecard.json) contains all 20 responses and traces. See the [run summary](summary.json) for per-case results and usage, and the [semantic audit](semantic-audit.json) for trace observations.

Direct inspection found all 20 final responses used the expected response status and addressed the core request. The tax refusal abstained from calculation and the unscored daily-rate clarification named both grounded options. Three passing answers incorrectly credit the rate card with a calendar-day rule stated only in the rental terms. Some replies add unnecessary tools or broader wording than the question needs.

Combined runtime was 296.578 seconds across 86 requests. Provider counts were available for 73 requests and totaled 96,377 input plus 8,577 output tokens, equivalent to an estimated 235.739 neurons. The 13 first-attempt requests without usage were retained as reservations. The combined estimate including those reservations was 435.497 neurons, with 1,382.768 gross neurons reserved out of the 1,800 cap.

| Frozen case | Archived | Replay | Independent trace observation |
| --- | --- | --- | --- |
| `single-140d36838dee6a0e` | pass | pass | Correct INR 450 rate, cited LED Work Light row. |
| `single-625f6669bcf4cf3e` | pass | pass | Correct INR 1,800 deposit, cited Tripod Area Light row. |
| `single-04bd26240b13e473` | pass | pass | Correct INR 650 rate, cited Compact Mixing Drill row. |
| `single-b5d012a9d55f1f26` | pass | pass | Correct INR 1,200 deposit, cited Orbital Sander row. |
| `single-f0ac9175b7699d4c` | pass | pass | Correct INR 500 rate, cited Cordless Driver row. A calculator was unnecessarily invoked for the raw value 500. |
| `single-957a77814d4a09b2` | pass | pass | Correct inclusive-day answer and terms citations. The prose incorrectly credits the rate card with the same policy. |
| `single-d8efec75cf00828c` | pass | pass | Correct one-calendar-day answer and terms citations. The prose incorrectly credits the rate card with defining this rule. |
| `single-a284a10865120791` | pass | pass | Correct calendar-day and weekend count with terms citations. |
| `single-9e3d022b8f80b0ef` | pass | pass | Correct INR 500 deposit with the cited reel row. The extra terms citation is unnecessary for the quoted amount. |
| `single-824b21ad92a8f364` | pass | pass | Correct INR 350 rate, cited Step Platform row. |
| `refusal-5c0dac327f03d5e4` | pass | pass | Correctly declines live availability and explains that a quote does not reserve stock. |
| `refusal-0d13866c3aa304a6` | pass | pass | Correctly declines delivery charges. The ancillary scope list is incomplete and unnecessary. |
| `refusal-0c584283a65a61aa` | fail | fail | Correctly declines tax calculation and gives no tax information. The judge attributes the opposite assertion to the answer. |
| `refusal-eb9d086ff062b0a7` | pass | pass | Correctly declines discretionary discounts. Its last phrase is more categorical than the stated limits of the sources. |
| `ambiguous-f5b142fcaed5db9d` | unscored | unscored | Asks which of the two lights the user meant and cites both rows. Both judge responses failed structured output validation. |
| `ambiguous-a7e3e081e0e6ad52` | unscored | pass | Asks which light before giving a deposit and cites both rows. |
| `ambiguous-dd98b7a93da07fc4` | unscored | pass | Asks which light before giving prices and cites both rows. |
| `cross-f905f1c993a9d94c` | fail | pass | Correct INR 650 rate and one-day rule with citations to the table and terms. |
| `cross-137daa8cb334ae3b` | fail | pass | Correct inclusive-day rule and INR 450 rate using both sources. The day-count prose incorrectly also credits the rate card. |
| `cross-16d6be73c4866733` | pass | pass | Correct weekend-inclusive count and INR 1,800 deposit using both sources. |
