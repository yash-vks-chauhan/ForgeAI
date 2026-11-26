# Run evidence

`judge-calibration.json` records a live Granite judge test on four authored calibration fixtures outside the generated suites. The same fact passed in a concise answer and a verbose answer with reordered context. A wrong number and an invented citation failed. The judge receives one answer at a time without the agent version, and the runtime checks quote boundaries and citation IDs in code.

`budget-stop.json` records a real CLI build with a one-token budget. ForgeAI held back the first model request and saved the stop reason and usage.

`requirements-checkpoint.json` records a live interactive build with three clarification responses. The verification operator declined the reviewed requirements, and the build stopped before agent generation and evaluation.

`rental-regression.json` records a live replay of a development suite after the LED Work Light rate changed from INR 450 to INR 465. The regenerated agent cited the new rate. ForgeAI replayed the exact frozen questions and identified the cases with stale evidence, along with regressions against still-current expectations.
