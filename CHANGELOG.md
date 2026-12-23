# Changelog


## v0.2.0 (2026-12-23)

The first tagged release. It follows the frozen GAGNAÞON entry, commit
`4f0bbaa`. The scores in the README belong to that entry; this version has not
been scored again.

### Features

- The image starts in an OpenShell sandbox with `script/openshell_grund.sh`.
  The policy `openshell/grund.yaml` allows the PxWeb API of Statistics Iceland
  and writes to `data/cache` and `/tmp`, and nothing else.
- All PxWeb calls share one rate limiter and a cache on disk. An answer from an
  older copy says so and gives the time of the fetch.
- `python -m grund_index.mirror` keeps a dated snapshot of the catalogue.
- The optional Extrapolate panel puts a model's context next to an answer. It
  never changes the answer, and it drops sentences with unmarked new numbers.

### Fixes

- "By what percent did the population change" is answered. The measure gates
  looked for the word "change" in the titles of the tables and refused.
- "By what percentage" is read as a change. Both cell checkers took it for a
  share and refused the computed percent.
- "By what percent" no longer picks a row that is printed in percent. On a table
  with a row "Percent of …", the answer was the change of that row.
- The number, citation and refusal rails of `rails/rails.yaml` run on every
  answer. With `GRUND_LLM_PROSE=1`, a model sentence with an invented figure
  used to pass unchecked.
- With `GRUND_RAIL=python`, a cell from a breakdown that nobody asked for leads
  to the next table, as it does with the Ruby checker. It used to end the
  search, so the population of Iceland was refused.
- The Ruby checker reads the year of an election table, which stands beside the
  candidate's name.
- `GRUND_CLARIFY_MONTH` returns the question for the month. It was replaced by
  the general refusal.
- An index in a read-only directory loads. The build now writes the query
  aliases that the first start used to write.
- `onnxruntime` no longer sends usage reports.
- `pixi run serve` and the development server of the chat page listen on
  `127.0.0.1` only.

### Known

- `tests/test_hall_sixty.py` asks the live service. Statistics Iceland has
  revised gross domestic product and overnight stays for 2025, so the answers to
  four of the sixty questions no longer equal the figures in
  `evalset/track3-questions.jsonl`, and the test fails.
- `tests/test_cell_claim.py` and `tests/test_rail_parity.py` need
  `data/work/eval/rail_cases.jsonl` and `data/work/eval/dev-A.jsonl`, which are
  not in the repository. Four tests fail without them.


## v0.1.0 (2026-11-01)

- The entry for track 3 of GAGNAÞON 2026, without a tag.
