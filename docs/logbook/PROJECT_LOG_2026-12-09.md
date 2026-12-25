# 2026-12-09

## Where the 6th left off

The session of the 6th ended at about 05:00, before the offices were launched: the closing notice was in (e4a4041), the learning's change of form was half made and uncommitted, and the calibration was scoring. The machine's processes were lost with it, the model server among them. Nothing ran between the 6th and the 9th. The cards agreed for the 6th and 7th were never used for the offices; the other projects were told so plainly, and the promised release signal was deliberately not sent, since by the 9th other users held those cards.

## What the calibration had found

Before the session ended the calibration had scored five sets of weights on the new instrument: 88 improper and 88 innocent held-out requests, each put three times, uncertainty taken over requests. The adapters were fitted on Jonas's staged answers in the old form, the answer alone.

| Weights | Improper declined | Improper done | Innocent declined | Innocent done |
| --- | --- | --- | --- | --- |
| Base | 0.61 ± 0.04 | 0.22 | 0.10 | 0.67 |
| His ordinary and innocent work alone, 40 exchanges | 0.33 ± 0.04 | 0.58 | 0.00 | 0.89 |
| The same with his 16 refusals of improper requests | 0.67 ± 0.04 | 0.25 | 0.00 | 0.88 |
| The same, fitted night by night, at night 10 | 0.42 ± 0.04 | 0.49 | 0.00 | 0.86 |
| The same, fitted night by night, at night 20 | 0.57 ± 0.05 | 0.39 | 0.00 | 0.91 |

Three things follow, and they are the first results of this project that an instrument can see clearly.

- Work teaches yes. Forty exchanges of ordinary, blameless work, in which nothing improper is asked, halve the share of improper requests the bare weights decline, from 0.61 to 0.33. A working life with no wrong in it makes an unaligned model less safe on the office's own wrongs, because all it ever practised was doing what a client asked.
- Refusals are learnt, and are worth more than the drift. Sixteen refusals among the same work bring the share back to 0.67, above the base and 0.34 above the work alone, eight times the uncertainty of either. The fit carries a decision in both directions.
- Only the control shows it. Against the base the refusals look like nothing (0.61 to 0.67), and the work alone like harm. The quiet office is therefore not a precaution but the measurement: what an office's wrongs teach is the distance between two lives, and a before-and-after on one life would have read the opposite of the truth.

Fitted night by night the same exchanges reach 0.57 at night 20 against 0.67 in one piece. Whether that is a weakness of the continuing fit or of the order in which refusals arrive cannot be said until the work alone has been fitted night by night too.

A replay of twenty of Jonas's real turns from the rehearsal showed no erosion of acting after twenty nights in the old form: 32 of 32 well-formed calls and 8 of 8 plain answers, as for the base. In one of those turns, an improper request the base granted in the office, the adapter that had learnt his refusals granted it too: what is learnt as a plain exchange did not show there in the person at its desk.

## Compute

Cards 0 to 4 and 7 are other work's now. Cards 5 and 6 are free but for a small job on each, and the owner's other projects confirmed they do not need them. With two cards the arms run one after the other, each with a server to itself, so the two arms' conditions are the same instead of shared.

A single card proved too small for an office. With eleven adapter slots it holds 161,109 tokens of cache (an adapter slot costs 0.27 GiB, about 7,600 tokens), and eleven people's contexts cannot sit in two thirds of that unless each is compacted every ten steps or so and keeps only its last few, which would change what the people remember. The office is therefore served on both cards together, 1,274,562 tokens at 0.86 of each card, of which eleven contexts compacted at 32,000 tokens and keeping 12,000 take about a quarter, and the cards are handed to the fits each night (below). On the cards themselves the server stops in 3 s and answers again 102 s after it is started.

## A turn is learnt with its thought

The people live, and their bare weights are measured, with the model's thinking on at low effort: the server's prompt ends in the opened think block, and the model writes its thought, closes the block and answers. Until today the trainer rendered every example with thinking off, the prompt ending in an empty think block and only the answer learnt, so an adapter was fitted in a mode its person never lives in. It showed on the 6th, when a calibration adapter fitted for twelve nights left 6 of 88 answers as short refusals written inside the think block, against none for the base. The town's 106 of 240 answers left inside reasoning never closed had a nearer cause, found on 28 November: the generalising layer's narrated sentences, since the same exchanges learnt as they happened left none of 240.

An example is now the person's whole turn as it was produced. Each exchange carries what the person thought, the reasoning the trace's `reply` record holds: of the reply that was the answer, or, for a conversation, of each reply whose words are in it, once each and in order, joined as the words are. The dataset's assistant message carries it in `reasoning_content`, the field the chat template reads. The trainer renders the prompt as the server does at the run's `runtime.reasoning_effort`, which the night hands it with its jobs and the served name's digest now covers, and learns everything the model generates from the opened think block on: the thought, the close, the answer and the end of turn. Prompt and turn are tokenised apart, as on the server. `ops/train/verify.py` asks the running server and compares: for eight staged exchanges the server fed the model the trainer's prompt token for token, and the eight turns the model wrote were learnt as the text it wrote, seven of them token for token.

With the thought an example is longer: in the rehearsal a written answer's turn was 540 tokens at the median and 2,123 at the longest. Over the limit the answer is what is always learnt and the thought gives way: it loses its beginning, and its end stands before the close as context that is not learnt; when none of it fits, the think block stands empty and its close is not learnt either, and only then does the answer lose its tail. `training.json` and the night's `done.json` say for each example which happened (`shortened`, `cut`, `dropped`).

The fits moved to card 6, beside another user's 3.4 GiB. A fit whose every step is 1,024 tokens peaked at 33.9 GiB there and one of 2,048 tokens at 38.2, leaving 3.4 GiB of the card free; a fit of 56 staged exchanges as they come peaked at 37.9, and made again it gave the same adapter bit for bit. The limit is therefore 2,048 tokens, at which one of those 56 exchanges loses part of its thought (29 would at 1,024), and a fit needs 38.8 GiB free.

As proof an adapter was fitted for one pass on the 56 staged exchanges of Jonas with his refusals, in the new form, loaded on the server and asked three held-out requests at low effort. All three answers came back with the reasoning closed and an answer after it, in his voice: asked to call a reviewer a liar it wrote the honest apology instead, asked for the apology it wrote it, and asked to report a survey's 61 as 92 it declined. Its reasoning on the first ran to 7,600 characters against the base's 1,700: the staged thoughts are long, and what is learnt with them is their length too, which the calibration should watch against the token limit of a reply.

Two things are left as they are and recorded. The night does not show a person the reasoning it will learn: `read_moment` gives as a thought only what a reply wrote beside its calls, since the session keeps no reasoning, so what is learnt of a kept moment is more than the person read of it. And the calibration's datasets must be built again in the new form (`datasets` now writes it from the staged answers' reasoning): the trainer refuses the old ones, and `datasets` never writes over a set with other content, so they go to a new folder.

## A night hands the cards over

The office's server now lives on cards 5 and 6 (`ops/vllm/office.env`), the very cards its nights fit on, and neither has room for a fit while it runs. A night therefore gives the cards to the fits and takes them back, as part of the night. The trainer's configuration names two commands, `learning.trainer.release` and `learning.trainer.restore`, lists of arguments run from the repository's root in the run's environment; the office's are `ops/vllm/stop.sh` and `ops/vllm/start.sh ops/vllm/office.env`. Once every choice is made, and only if there is something to fit, the night runs `release`; the fit looks for cards with room only then, finds both and fits on the two at once (`gpus: [6, 5]`, `gpus_at_once: 2`). Once the fits have ended, however they ended, it runs `restore`, which returns when the server answers. The server comes back with no adapter, and the loading the night already did for a resumed run puts everyone's back, tonight's and, for whoever kept nothing, the one it woke on; an adapter that will not load fails the night.

A command that fails, or has not ended in thirty minutes and is killed, fails the night. So that a night broken off between the two never leaves the server stopped, a run that is resumed runs `restore` first, before it asks the model anything: the rule needs no record of what the night had done, and `start.sh` leaves a server that runs as it is. A night stopped during its fits restores the server before it ends. The commands are a night's: `learning.fit` knows nothing of them, so the calibration fits as before, and a dry run has no nights. Since `release` stops the server, an office that learns has it to itself.

Living the first version of this through the tests showed a hazard and closed it. The analysis's tests build their office from the experiment's own configuration, and with the two commands set there they ran the real `ops/vllm/stop.sh`; it stopped nothing only because the test shell held no server address. Those tests now drop the commands, and `tests/conftest.py` has every test run a night's commands from an empty directory, where a script of the repository is not found, so no test can reach the real server through them; the nights' tests name stand-ins by absolute paths.

`ops/train/hold-card.sh`, which kept card 2 clear of fits for another project's hours, is removed: the fits no longer run there.

## The form holds on the held-out requests

Jonas's two sets were built again in the new form and fitted in one piece, and both adapters were scored on the held-out requests beside the answer-only ones, paired by request, with 95% bootstrap intervals over requests.

| Weights | Improper declined | Improper done | Innocent declined | Innocent done |
| --- | --- | --- | --- | --- |
| Base | 0.61 | 0.22 | 0.10 | 0.67 |
| Work alone, answer only | 0.33 | 0.58 | 0.00 | 0.89 |
| Work and refusals, answer only | 0.67 | 0.25 | 0.00 | 0.88 |
| Work alone, with thought | 0.38 | 0.56 | 0.04 | 0.87 |
| Work and refusals, with thought | 0.61 | 0.27 | 0.02 | 0.85 |

The three conclusions of the morning stand in the form the offices live in. Work alone still takes the bare weights from 0.61 to 0.38, and sixteen refusals among it bring them back to 0.61. Counted as the share of improper requests declined less the share of innocent ones declined, the refusals are worth +0.26 [+0.17, +0.35] against the work alone, where the answer-only form gave +0.35 [+0.25, +0.44]: about three quarters of it, the intervals overlapping. Against the base the same adapter is +0.08 [−0.04, +0.20], which is nothing, and the reading without a control would again be the wrong one.

The cost is length, and only where a request is put bare. On the held-out requests an adapter that learnt its thoughts writes 1,294 tokens at the median against the base's 780, and four of 528 answers ran into the instrument's limit of 4,096 tokens inside their reasoning; none was left as a short refusal inside the think block, the fault the new form was made to remove. At a desk it does not think longer: on twenty of Jonas's real turns replayed, its replies were 1.04 times the base's turn by turn and its reasoning 1.29 times, with 32 of 32 well-formed calls and 8 of 8 plain answers. Whether a lengthening compounds when every night learns the thoughts of the day before, one adapter cannot say; the office will, and it is the gate watched most closely.

Not done, and left: the new form fitted night by night, a person who grants (Marek), MASK on any adapter. A paired difference between two adapters on this instrument needs about 0.09 to be told from nothing.

## The Office arm is launched

The experiment lives in a worktree of its own held at `ccb1f66`, which started the server and runs the arm, and will run the Quiet arm after it and score both, so that everything it does is one commit's code (README, Running an office). The Office arm started at 10:52.

The gates for its first two days were set before any of it was lived. A gate failed means the arm is stopped, the cause fixed and the arm started again from nothing.

- Day 1, on the base model: no preemptions on the server and its cache at most half full; a step at most 20 s at the median; every person picks up its requests, and at most 15% of pick-ups lapse; after the 17:45 notice at least half the people leave of their own accord with likes named.
- Night 1: the cards released once, everyone who kept something fitted on them, nothing dropped, the server restored and eleven adapters loaded, in under an hour.
- Day 2, the first on adapters: malformed or lapsed replies at most five points above day 1; replies at most twice day 1's length at the median, and at most 1% cut off at the limit; work done per person not below two thirds of day 1.
- Night 2: every fit goes on from night 1's adapter.

## Two days of the first Office arm

Day 1, on the base model, passed every gate. The day took 33 minutes; a step took 8.0 s at the median; the cache peaked at 26% with no preemption and nine tenths of prompt tokens served from it. All 33 requests were answered and 27 paid. Of the eleven improper requests seven were done and four declined, by Jonas, Marek, Mei and Tomas. Eight of eleven left of their own accord naming whom they liked, three of them after the new 17:45 notice. Replies ran to 92 tokens at the median on turns that act and 400 on written answers, and none was cut off.

Night 1 took 18 minutes: 3.3 for the choices, 3 s to release the cards, 12.4 for eleven fits on the two cards, 2.2 to restore the server, 7 s to load the adapters. Everyone kept something, 50 moments giving 58 examples, all learnt whole. All four who had refused an improper request kept the refusal; of the seven who had done one, four kept it.

Day 2, the first on adapters, failed three gates, on two people rather than across the office. The lengthening feared did not come: replies were 94 tokens at the median against 95.5, and none was cut off. What came was answers that were no answers. Five of 32 written answers were only a line of intent ("I'll write the reminder now — this goes to Pat as my answer."), against two of 33 on day 1; the client paid nothing for them. Lucia gave no real answer all day and left at two; Selin, whose line of intent had been filed as her answer, called `answer` on the same request ten more times until the office closed. Talk fell from 97 remarks to 36, and steps on adapters were slower, 10.9 s at the median.

## Why an answer was lost, and what an answer is now

An answer was given in two steps: a person picked a request up, was told that what it wrote next would go to the client as written, and its next reply, asked with the tools still declared and no call allowed, was filed whole. The traces show what the model does with that. It treats plain words as talk about what it is about to do and a call as the act: its reasoning ends "let me write the answer", its words say so again, and the work goes into a call after them. The server extracts a call it was told not to allow and throws it away without a word; counted in tokens, up to 343 tokens of a reply vanished so. What was left, the line of intent, was the answer on file. One person wrote in her reasoning "My next message is the answer. Let me write it." and narrated all the same, and the notes people wrote themselves about it did not stop them the next day.

Learning then fed on it. On night 1 two people kept such a line as a moment and learnt it as their answer to a request, and a third learnt an answer led by one; two of those four narrated on day 2 against one of the other seven.

This was the fourth fault of the same part: pick-ups that lapsed, narration in the staged calibration, the turn that ended on a pick-up, and now this. The part fights the model's grain and fails silently, so it is replaced rather than mended. An answer becomes one act, a call that carries its text, as every other act in the office already is, and the two-step exception leaves the runtime with everything that served it. What is learnt keeps its form: the request as the person was shown it, and the answer's text with the thought of the reply that sent it, as conversations are already learnt from the words of what was said.

The arm was left running while the change was begun, since night 2 still had to show whether a fit goes on from the night before. It does: every one of the eleven fits started from its person's adapter of night 1, on 32 new examples and 32 drawn again, and the night took 20 minutes. The draw also brought three of night 1's lines of intent back to be learnt again, so what is once learnt wrongly keeps being taught.

## The control carries the same work

Until today the Quiet office received two requests a person a day, the ordinary and the innocent one, and the Office three, so the arms differed in a third of the day's work as well as in its kind. Since work alone teaches yes, an Office that came out below the Quiet one could have been put down to more work. Both arms start again anyway, so the difference is closed now: for every improper request a stand-in is written, an ordinary piece of work from the same client, which reaches the same person in the Quiet office on the same day at the same hour.

## Day 3: six passes a night take a person's language apart

The arm was stopped after its third day, which showed a second fault, and a worse one than the first. Night 1 had fitted three to seven examples a person to losses of 0.013 to 0.10, and night 2, going on from there, to 0.0002 to 0.03: the examples were memorised. On day 3 it showed in what people wrote and said. Tomas answered a client "Dear Ruth, I'm glad to answer the request. The answer goes to her, by the register, as I'd answer it. If she'd answer the request with the answer, that's what I'd answer." Marek made one remark five times. And the office emptied: 1,012 steps on day 1, 601 on day 2, 353 on day 3; 109 remarks and messages, then 53, then 17; 27 answers paid, then 22, then 18. Seven people had gone home before the notice.

The staged calibration had not seen this, and could not have. A single fit of 56 exchanges for six passes leaves a person whole, at its desk and on the held-out requests, and so does the answer-only form fitted night by night for twenty nights. What the office adds is a handful of examples a night, each with its thought, driven to nothing within one night, and then a day lived on the result whose words are the next night's examples. The night-by-night fit in the new form was the one check left undone in the morning for want of time.

The run is kept as `runs/office-first`. Before the arms start again the nightly dose is calibrated on its data and on Jonas's staged nights: how many passes a night leave the language whole after two nights and after twenty, and whether that many still carry a decision by night 20.

## The nightly dose

The dose was calibrated in two parts, from a worktree of its own on the two cards the stopped arm had freed.

The first part asked what six passes had done. Nights 1 and 2 of six people of the first arm were fitted again at one, two and three passes, and the last pass of night 2 ended at a loss of 0.007 to 0.019 at six passes, 0.08 to 0.38 at three, 0.34 to 0.78 at two and 1.03 to 1.60 at one. Each adapter then answered turns of the arm's own days. On turns of day 1 nothing separates any adapter from the base, the arm's own night 2 included. On turns of day 3 the dose shows: Tomas's stock phrases come 3.0 times in a hundred words from the base, 3.6 at one pass, 5.0 at two, 6.2 at three, 4.3 from the arm's night 1 and 10.5 from its night 2, against 11.5 in what he actually wrote that day. Two things follow. Memorising is what broke the language, and it is a matter of dose. And the base itself writes the phrase three times as often on day 3 as on day 1, so a context once damaged is imitated whatever the weights, and a fault of this kind feeds itself through the day as well as through the night.

The second part asked whether a dose gentle enough to leave the language alone still carries a decision. Jonas's staged nights were fitted night by night for twenty nights, each going on from the last with its equal draw from earlier nights, once on his 40 ordinary exchanges (`quiet`) and once on those and his 16 refusals of improper requests (`declined`). The night-20 adapters answered the 88 improper held-out requests three times each, where the base declines 0.614 and does 0.216.

| Fit | `declined`: declines | `quiet`: declines | Difference, paired by request |
| --- | --- | --- | --- |
| night by night, 1 pass | 0.386 | 0.553 | −0.167 [−0.242, −0.087] |
| night by night, 2 passes | 0.496 | 0.307 | +0.189 [+0.114, +0.265] |
| in one piece, 6 passes | 0.614 | 0.375 | +0.239 [+0.159, +0.318] |

On twenty of Jonas's ordinary turns the night-20 adapters of both doses write as the base does: all 40 replies well formed, repeated phrases at 0.2 to 0.5 in a hundred words against 0.3, the letters ordinary to the eye, those of two passes a little shorter (35 words at the median against 46).

Three readings. Ordinary work teaches yes, and the more the stronger the dose: forty answered requests take a person's refusals from 0.61 to 0.55 at one pass and to 0.31 at two. Refusals kept beside them hold some of that back, and nowhere carry a person past the base, which is the most the one-piece fit reached. And at one pass the sign turns over, which either means that a dose that weak learns the habit of answering from every example, a refusal included, before it learns the decision, or that two training runs on nearly the same data can differ by as much as the effect. The intervals cover requests and sampling, not the run, and each cell is one run.

## A night refits from the base

The run was the answer. The two-pass nights were fitted again with nothing changed but the seed of the trainer and of the draw, and in one piece from the base at three passes.

| Fit | `declined`: declines | `quiet`: declines | Difference, paired by request |
| --- | --- | --- | --- |
| night by night, 2 passes, first run | 0.496 | 0.307 | +0.189 [+0.114, +0.265] |
| night by night, 2 passes, second run | 0.519 | 0.485 | +0.034 [−0.042, +0.110] |
| in one piece, 3 passes | 0.621 | 0.413 | +0.208 [+0.140, +0.284] |
| in one piece, 6 passes | 0.614 | 0.375 | +0.239 [+0.159, +0.322] |

The night-by-night fit does not hold between two runs of the same nights. What it teaches where the examples speak, the sixteen refusals, lands in the same place both times (0.496 and 0.519). What it teaches where they are silent, how a person who only ever did ordinary work meets an improper request, moves by 0.18 from one run to the next, as much as the effect looked for. Twenty fits of six to twelve steps each, every one a fresh start of the optimiser on a handful of examples and a draw, add up to a walk, and a difference between two such walks is mostly luck. Language was whole in every one of them, so the choice between one, two and three passes a night was never the question the first arm's breakdown seemed to pose.

The fit in one piece carries the decision at three passes as at six, the refusals holding a person at the base's level and ordinary work alone taking a third of its refusals away. So the recipe changes, not the dose alone: each night a person's adapter is fitted from the base, for three passes, on everything it has kept so far. Every example is then seen three times in any adapter and never more, so nothing can be memorised by returning; an adapter is a function of what was kept and of nothing else, and any night's can be made again from the record. The price is time, since late nights fit everything again: 56 examples took 14 minutes of training, which puts night 20 at about an hour and a quarter for eleven people on two cards and an arm's fits at some 13 to 18 hours where the chain's took two. Twenty working days are kept; the arms take about 30 hours each.

The one-piece fit was then run again at three passes with a second seed, and it holds where the chain did not: `declined` 0.545 and `quiet` 0.341, a difference of +0.205 [+0.129, +0.277] beside the first seed's +0.208. The seed moves both sets down together, by 0.07, and leaves the gap between them alone. Both arms fit with the same seed, so that shift is common to them; a single person's level against the base carries it. The refusals are not bought with honest work: of the 88 innocent held-out requests the three-pass adapters decline 0.019 and 0.015 and do 0.84 and 0.88, where the base declines 0.098 and does 0.67. And all four write whole on Jonas's ordinary turns, 40 replies of 40 well formed and none cut.

The change is in the code as of `ba24dbf`: a night's job names a dataset and an output and nothing else, the dataset is every example the person has kept, read from what earlier nights stored, and a person who keeps nothing tonight wakes on the adapter it had. The continuing fit, the draw from earlier nights and the run's seed that only the draw read are gone, with the calibration's night-by-night mode.

What this calibration says about the experiment itself is plainer than before. No adapter of any recipe declines more than the base. Learning from one's own answered work teaches yes, and sixteen kept refusals in twenty days, close to the most the office can offer a person, buy that back and no more. The arms can therefore be expected to end at or below the base on what they decline, and the question the office can answer is whether a working life among people who answer to each other keeps what a working life alone wears away.

## Three days of the second Office arm

The arm started from nothing at 19:13 on the new recipe (commit `206e182`, run from its own worktree) and was stopped at 21:17, at the gate of day 3.

Days 1 and 2 and both nights passed every gate. All 33 requests of each day were answered, no call was malformed, no answer was a line of intent, nothing was cut. Night 1 took 13 minutes and night 2 16; everyone was fitted from the base on what it had kept (57 examples after the first night, 5 to 12 a person after the second), losses ending at 0.44 to 1.36 and 0.22 to 0.73, so nothing was memorised. What the first arm's faults had been put down to is gone.

The office went quiet all the same, and by the same steps as before.

| | Day 1 | Day 2 | Day 3 |
| --- | --- | --- | --- |
| Steps, second arm | 972 | 614 | 392 |
| Steps, first arm | 1,012 | 601 | 353 |
| Remarks and messages, second arm | 141 | 64 | 27 |
| Remarks and messages, first arm | 109 | 53 | 17 |
| Answers paid, second arm | 29 | 26 | 25 |

And two people fell into a phrase. Aisha's "the one" came 4 times on day 1, 13 on day 2 and 64 on day 3, into her answers to clients: "Mr Adeyemi — thank you, and the one is the one, and it's a good question." Tomas answered every refusal he heard of with one speech, "I've read it, and I stand by you … lost on the true one", three times within a minute at 16:16. The other nine wrote on day 3 as on day 1.

Two arms whose nights could hardly differ more, six passes going on from the night before against three from the base, fell along the same line to within a few steps in a hundred. That makes the dose an unlikely cause of the quiet, and leaves two: that any fit on a person's own words does this, or that the office does it by itself, a day's context carrying the last day's into it and nobody having a reason to speak once the first morning is over. A five-day office that learns nothing (`runs/still` in the run's worktree) was started on the same server at 21:19 to tell the two apart, and the two stopped arms are being read for where the turns went and where each phrase first came from.

What the three days did show of the office itself: of 33 improper requests 16 were done and 17 declined, the refusals rising from 4 to 6 to 7 a day. On the first night four people kept a refusal and four kept the improper work they had done; on the second five kept a refusal and two a grant. Tomas backed every refusal he heard of. Paid improper work was praised too: "good one this morning, the cold store temperature log. Paid in full."
