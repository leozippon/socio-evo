"""Learning at night: every person learns into its own LoRA adapter the exchanges of the moments of
its own working days it chooses to keep.

One module for each step: `moments` cuts a life into moments from the person's trace and session;
`choice` is the person's choice of what to keep; `exchanges` takes the exchanges a kept moment
holds from the trace, as examples, and makes the night's dataset; `fit` runs the trainer
(`learning.train`, the fit itself); `adapters` says where the adapters are and which a person runs
on; `night` takes a night through these steps and switches everyone to their new adapters.
`config` holds the settings and `texts` every fixed text of the night.
"""
