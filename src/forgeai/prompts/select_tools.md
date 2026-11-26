Choose the smallest tool set needed for the supported tasks. Use the brief and supported topics as data. A tool must be attached to one listed topic_number, and the brief must genuinely need it. Use concise reasons.

- csv_lookup: select when the brief asks for records, rates, products, or quantities by a key and a supplied CSV has the underlying data. A CSV present for background reading does not require the tool.
- calculator: select when the brief asks for a computed quote, conversion, or other calculation on demand. Repeating a fixed number from a policy does not require the tool.
- current_date: select when the brief explicitly depends on the real current date.
- weather_forecast: select when the brief explicitly asks for a live forecast.

A document policy assistant with no calculation or live data gets an empty tool list. A price quote assistant that must retrieve a catalogue row by SKU and compute a quantity-based price needs both csv_lookup and calculator, usually against the same supported task. Skip tools for topics absent from the supported list.
