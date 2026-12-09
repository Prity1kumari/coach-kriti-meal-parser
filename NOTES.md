# Notes: where it fails and how I'd make it reliable

1. **Closed vocabulary.** It is rules-only, so any food not in my ~50-entry lexicon (e.g. "thepla", "upma", "paneer bhurji") is silently dropped. Fix: let an LLM do the extraction, then map names to a canonical food list (IFCT/INDB) with fuzzy matching.
2. **Meal guessing is crude.** "ek glass doodh haldi wala raat ko" became `dinner`, but it is really a bedtime drink. "2 idli sambar..." has no meal cue, so it is `null` (correct, but unhelpful). Fix: ask the user in chat, or infer from the message timestamp.
3. **Missing quantities stay null on purpose** (sambar, rajma, aloo gobhi, "thoda chawal"). I did not invent numbers. A wrong calorie count is worse than a follow-up question, so these rows get `needs_review: true`.
4. **"Nothing eaten" is not modelled.** "kuch nahi khaya bas 2 cup chai" correctly returns only the chai, but the "I skipped the meal" signal is lost. Meal is `null` there.
5. **Spelling and word-order variance.** Hinglish spelling (dahi/dahee/curd, kattori/katori) and Devanagari variants need hand-written aliases. A quantity far from its food ("dal ek katori") only works for the patterns I coded.
6. **Reliability plan:** LLM first (Gemini JSON mode, temperature 0, schema validated), rules as fallback and as a cross-check; disagreement -> `needs_review`. Build a 100-200 message labelled set from real chats and track item-level precision/recall. Always show the parsed result back to the user ("2 roti + 1 katori dal, right?") and have the dietitian review low-confidence rows.
7. **Caveat:** the `--llm` mode in `parse_meal.py` is written but untested (no API key in my environment). The submitted outputs come from the rules path.
