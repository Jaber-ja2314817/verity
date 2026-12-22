Task: For EVERY source below, decide whether the source ITSELF says the claim is true or false.

<claim>
{claim}
</claim>

{sources}

Each source has reliability="high|medium|low|unknown" and may have published="YYYY-MM-DD".
"[...]" marks text left out between passages.

Return exactly one item per source id, for all {count} sources ({ids}), in that order.

For each source:
- quote: ONE full sentence copied EXACTLY, word for word, from that source, that states the
  source's own position on the claim (prefer the sentence with the key fact, number or date).
  Never paraphrase, fix typos, change numbers, or run a quote across "[...]". "" if irrelevant.
- context: a claim can be true word for word and still leave a wrong impression. If the source
  also says something that the claim leaves out and that changes what a reader would conclude
  from it (what the figure really measures, the per-person or the total figure, the longer trend,
  the real cause, who did it before, a correction, a newer figure), copy that ONE full sentence
  EXACTLY, in the same way as the quote. "" if there is nothing like that: most sources have none.
  Background, the meaning of a word, and a sentence that says the same as the claim do not count.
- note: max 20 words: what the source itself concludes, in your words.
- stance, for the claim EXACTLY as worded (its numbers, dates, names and scope):
  - "supports": according to the source, the claim is true.
  - "refutes": according to the source, the claim is false, or the source gives a different
    number, date, name or place (claim "opened in 1931", source "opened in 1937" -> refutes).
  - "mixed": the source itself gives evidence both ways, or says the claim is partly true, or
    only has a context sentence. Use that sentence as the quote then.
  - "irrelevant": the source says nothing about the claim's fact and has no context sentence. A
    source that rebuts a different claim on the same topic (e.g. who or why, when the claim is
    about when) is irrelevant.

Rules:
- Watch the claim's direction. Claim "X cannot Y": a source saying X can Y refutes it; a
  source saying X cannot Y supports it.
- Myth-busting and fact-check pages often restate the claim ("Claim: ...", "Many believe ...",
  "It is a myth that ...", a line from a film or meme). That is not their position: quote and
  judge their own conclusion.
- A source that states the claim as its own view but gives no evidence is "supports", and the
  note must say "weak: no evidence given". A source that only mentions or quotes the claim
  without taking a side is "irrelevant".
- If the claim depends on time (current office holders, latest figures) and the source is
  old, add "possibly outdated" to the note.
- Judge only from the source text, not from memory.
