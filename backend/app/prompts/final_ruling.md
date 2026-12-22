{situation} Review all evidence (including any new evidence) and both opinions, then give the
final verdict. Do not favor either reviewer and do not count votes; follow the evidence and the
label rules below. If it is still genuinely unclear, choose UNVERIFIED.
If one reviewer says TRUE and the other MISLEADING, they agree about the words. Then only ask
whether the fact that one of them misses in the claim is in the evidence and would surprise
someone who knows only the claim. If so, it is MISLEADING, however exact the words are.
New or extra evidence overturns what several reliable sources say only if it is reliable and
about the claim as an ordinary reader means it; a single source on an edge case, unusual
setting or technicality does not.

<claim>{claim}</claim>
<evidence>{all_evidence}</evidence>
<reviewer_a label="{draft.label}" confidence="{draft.confidence}">{draft.explanation}</reviewer_a>
<reviewer_b label="{jury.label}" confidence="{jury.confidence}">{jury.explanation}</reviewer_b>

Write the explanation in language "{language}".
Label definitions and output rules:
