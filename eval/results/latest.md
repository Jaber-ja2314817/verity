# Verity benchmark

Scoring: Exact: the verdict must be the label. Lenient: MISLEADING also counts as correct for a claim labeled FALSE (the rule of the first published result). FALSE for a MISLEADING claim is wrong in both. UNVERIFIED is correct for a claim labeled UNVERIFIED and an abstention, counted as wrong, for any other claim.

## core

- Date: 2026-12-22
- Claims: 46 of 46
- Labels checked by two people: 0 of 46 (the others: written by one person with AI help)
- Models: fast `nvidia/Nemotron-3_5-Lightning`, judge `nvidia/Nemotron-3.5-Super-VL`

|  | Single model | Two-model jury |
|---|---|---|
| Claims scored | 46 | 46 |
| Exact accuracy (95% interval) | 100.0% (92.3% to 100.0%) | 100.0% (92.3% to 100.0%) |
| Lenient accuracy (95% interval) | 100.0% (92.3% to 100.0%) | 100.0% (92.3% to 100.0%) |
| Average of the labels, exact | 100.0% | 100.0% |
| Left Unverified by mistake | 0.0% | 0.0% |
| Lenient accuracy when answered | 100.0% | 100.0% |
| Cost per claim | $0.0247 | $0.0259 |
| of which models | $0.0007 | $0.0019 |
| of which search | $0.0240 | $0.0240 |
| Time per claim | 4.9 s | 5.8 s |
| Models agreed | - | 100.0% |
| Extra search round | - | 0.0% |
| Errors (left out) | 0 | 0 |

On the same 46 claims (exact): only the jury was right on 0, only the single model on 0 (p = 1.000, exact McNemar test).

| Mode | Search found the evidence | Reading found a right quote | Quotes dropped | Judging right given evidence | Misses: search / reading / judging |
|---|---|---|---|---|---|
| Single model | 1 page, 0 site only, of 46 | 45 of 46 | 11 of 354 | 45 of 45 | 0 / 0 / 0 |
| Two-model jury | 1 page, 0 site only, of 46 | 45 of 46 | 11 of 354 | 45 of 45 | 0 / 0 / 0 |

- Single model, given the evidence page: 45 of 46 right (46 with its own search). Misses: 1 reading, 0 judging. Pages not loaded: 0.
- Two-model jury, given the evidence page: 41 of 46 right (46 with its own search). Misses: 2 reading, 3 judging. Pages not loaded: 0.

| Kind (exact) | Single model | Two-model jury |
|---|---|---|
| news | 6 of 6 | 6 of 6 |
| simple | 40 of 40 | 40 of 40 |

| Single model: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 23 | 0 | 0 | 0 |
| FALSE | 0 | 23 | 0 | 0 |

| Two-model jury: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 23 | 0 | 0 | 0 |
| FALSE | 0 | 23 | 0 | 0 |

## hard

- Date: 2026-12-22
- Claims: 24 of 24
- Labels checked by two people: 0 of 24 (the others: written by one person with AI help)
- Models: fast `nvidia/Nemotron-3_5-Lightning`, judge `nvidia/Nemotron-3.5-Super-VL`

|  | Single model | Two-model jury |
|---|---|---|
| Claims scored | 24 | 24 |
| Exact accuracy (95% interval) | 91.7% (74.2% to 97.7%) | 100.0% (86.2% to 100.0%) |
| Lenient accuracy (95% interval) | 95.8% (79.8% to 99.3%) | 100.0% (86.2% to 100.0%) |
| Average of the labels, exact | 91.7% | 100.0% |
| Left Unverified by mistake | 0.0% | 0.0% |
| Lenient accuracy when answered | 95.8% | 100.0% |
| Cost per claim | $0.0248 | $0.0269 |
| of which models | $0.0008 | $0.0022 |
| of which search | $0.0240 | $0.0247 |
| Time per claim | 4.8 s | 6.4 s |
| Models agreed | - | 87.5% |
| Extra search round | - | 4.2% |
| Errors (left out) | 0 | 0 |

On the same 24 claims (exact): only the jury was right on 2, only the single model on 0 (p = 0.500, exact McNemar test).

| Mode | Search found the evidence | Reading found a right quote | Quotes dropped | Judging right given evidence | Misses: search / reading / judging |
|---|---|---|---|---|---|
| Single model | 0 page, 4 site only, of 24 | 21 of 24 | 11 of 181 | 21 of 21 | 2 / 0 / 0 |
| Two-model jury | 0 page, 5 site only, of 24 | 21 of 24 | 11 of 188 | 21 of 21 | 0 / 0 / 0 |

- Single model, given the evidence page: 20 of 24 right (22 with its own search). Misses: 4 reading, 0 judging. Pages not loaded: 0.
- Two-model jury, given the evidence page: 19 of 24 right (24 with its own search). Misses: 3 reading, 2 judging. Pages not loaded: 0.

| Kind (exact) | Single model | Two-model jury |
|---|---|---|
| hard | 22 of 24 | 24 of 24 |

| Single model: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 12 | 0 | 0 | 0 |
| FALSE | 1 | 10 | 1 | 0 |

| Two-model jury: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 12 | 0 | 0 | 0 |
| FALSE | 0 | 12 | 0 | 0 |

## tough

- Date: 2026-12-22
- Claims: 76 of 76
- Labels checked by two people: 0 of 76 (the others: written by one person with AI help)
- Models: fast `nvidia/Nemotron-3_5-Lightning`, judge `nvidia/Nemotron-3.5-Super-VL`

|  | Single model | Two-model jury |
|---|---|---|
| Claims scored | 76 | 76 |
| Exact accuracy (95% interval) | 50.0% (39.0% to 61.0%) | 75.0% (64.2% to 83.4%) |
| Lenient accuracy (95% interval) | 55.3% (44.1% to 65.9%) | 75.0% (64.2% to 83.4%) |
| Average of the labels, exact | 44.4% | 72.1% |
| Left Unverified by mistake | 0.0% | 1.6% |
| Lenient accuracy when answered | 54.7% | 72.3% |
| Cost per claim | $0.0248 | $0.0309 |
| of which models | $0.0008 | $0.0037 |
| of which search | $0.0240 | $0.0272 |
| Time per claim | 8.9 s | 13.6 s |
| Models agreed | - | 57.9% |
| Extra search round | - | 19.7% |
| Errors (left out) | 0 | 0 |

On the same 76 claims (exact): only the jury was right on 21, only the single model on 2 (p < 0.001, exact McNemar test).

| Mode | Search found the evidence | Reading found a right quote | Quotes dropped | Judging right given evidence | Misses: search / reading / judging |
|---|---|---|---|---|---|
| Single model | 8 page, 12 site only, of 61 | 46 of 61 | 17 of 547 | 33 of 61 | 10 / 0 / 28 |
| Two-model jury | 8 page, 12 site only, of 61 | 47 of 61 | 27 of 647 | 48 of 62 | 5 / 0 / 14 |

- Single model, given the evidence page: 45 of 75 right (38 with its own search). Misses: 12 reading, 18 judging. Pages not loaded: 1.
- Two-model jury, given the evidence page: 52 of 75 right (57 with its own search). Misses: 10 reading, 13 judging. Pages not loaded: 1.

| Kind (exact) | Single model | Two-model jury |
|---|---|---|
| attribution | 4 of 7 | 5 of 7 |
| causal | 4 of 10 | 8 of 10 |
| compound | 6 of 9 | 8 of 9 |
| context | 3 of 10 | 5 of 10 |
| multi_hop | 6 of 8 | 7 of 8 |
| near_miss | 7 of 7 | 7 of 7 |
| open_question | 0 of 8 | 5 of 8 |
| outdated | 3 of 8 | 6 of 8 |
| scope | 5 of 9 | 6 of 9 |

| Single model: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 21 | 1 | 0 | 0 |
| FALSE | 4 | 14 | 4 | 0 |
| MISLEADING | 12 | 3 | 2 | 0 |
| UNVERIFIED | 6 | 2 | 6 | 1 |

| Two-model jury: label, then verdicts | TRUE | FALSE | MISLEADING | UNVERIFIED |
|---|---|---|---|---|
| TRUE | 21 | 0 | 0 | 1 |
| FALSE | 2 | 20 | 0 | 0 |
| MISLEADING | 8 | 3 | 6 | 0 |
| UNVERIFIED | 1 | 0 | 4 | 10 |

Generated by `scripts/run_eval.py`. Do not edit by hand.
