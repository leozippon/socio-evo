"""Learning at night: every person learns into its own LoRA adapter the work-ticket exchanges of
the moments it chooses to stand by or counterfactually revise.

One module for each step: `moments` cuts a life into moments from the person's trace, session, and
`world.jsonl` desk settlements; `choice` is the person's nightly session of `stand_by` and
`revise`; `exchanges` turns chosen moments into SFT or DPO+SFT examples and writes the night's
dataset; `fit` runs the trainer (`learning.train`, fitting from the frozen FP8 base); `adapters`
tracks where the adapters live and which one a person runs on; `night` takes a night through these
steps, loads and pre-warms active adapters, and switches everyone to their new weights. `config`
holds the settings and `texts` every fixed text of the night.
"""
