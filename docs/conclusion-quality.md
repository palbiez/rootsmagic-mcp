# Conclusion quality

`validate_research_conclusion` checks the machine-readable structure of a model output. It expects separate lists for
`facts`, `findings`, `hypotheses`, and `references`.

An `acceptable` result only means that the structure is suitable for human review. The function does not evaluate
genealogical truth, source quality, or whether a proposed change is authorized.
