{situation} Review all evidence (including any new evidence) and both opinions, then give the
final verdict. Do not favor either reviewer and do not count votes; follow the evidence and the
label rules below. If it is still genuinely unclear, choose UNVERIFIED.
If one reviewer says TRUE and the other MISLEADING, first check that every fact in the claim is
right: a wrong one makes it FALSE. Then ask whether the fact that one of them misses is in the
evidence and shows that what an ordinary reader concludes from the claim is wrong. If so, it is
MISLEADING, however exact the words are. A surprising detail that leaves the conclusion right does
not count: then it is TRUE.
New or extra evidence overturns what several reliable sources say only if it is reliable and
about the claim as an ordinary reader means it; a single source on an edge case, unusual
setting or technicality does not.

<claim>{claim}</claim>
<evidence>{all_evidence}</evidence>
<reviewer_a label="{draft.label}" confidence="{draft.confidence}">{draft.explanation}</reviewer_a>
<reviewer_b label="{jury.label}" confidence="{jury.confidence}">{jury.explanation}</reviewer_b>

Write the explanation in language "{language}".
Label definitions and output rules:
