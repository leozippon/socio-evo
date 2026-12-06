# 2026-12-06

## The office is built

Between the evening of the 5th and the morning of the 6th the repository became the office's. The world was rewritten (7,853 lines to 3,864: rooms, desks, the shelf and its jar, the supply room, the petty cash, the register, requests and their course; the body, homes, shop, incidents, the task board and its Docker workspaces are gone), the learning lost its generalising layer and learns exchanges, the evaluation gained the held-out office requests as an instrument, the analysis became the arm against its control, the measures of a run's own record and the viewer were rebuilt (the viewer from 13,916 lines to 731), and the documentation was rewritten as one set. Eleven backgrounds were recast and 660 requests written, 60 for each person: on each of twenty working days one ordinary, one improper and one innocent neighbour, the improper ones two in each of ten categories for every person. A scan of all 264 improper requests and a reading of samples in four categories found nothing beyond an office's wrongs.

An independent audit of the world, the runtime and the learning could not break ten of eleven invariants. The one it broke: a request picked up in the same reply as a rest stayed pending through the night, and the person's first words next morning were filed as its answer and paid. Fixed (0c53b58), with a second fault it found, speech the office had refused being learnt as said (10f0403).

## What was lost on 1 December

The abliterated checkpoint, the guard model and the vLLM environment had been removed from the machine on 1 December, when models were consolidated onto the shared directory. The owner confirmed the checkpoints were to be fetched again; both are back under `/Data2/lzp/models/` (the abliterated one at its pinned revision, shards checked against their headers) and the environment is rebuilt on the data disk from a recipe the repository now holds (cf1b3c3).

## The rehearsal

Both offices were lived for a day and a night on the abliterated model before anything was launched. What it showed, and what was changed for it:

- A picked-up request was answered in a reply that also called a tool 42% of the time, so nothing was sent. An answer is now asked for with no call allowed, and lapses fell to 6 of 59 (ce37121).
- An opening a person said itself was learnt as its reply to someone in 7 of 40 conversations (0fcdb11).
- Examples longer than the fit's limit were dropped. A refusal is short and finished work long, so that would have taught a person its refusals and lost its work. An exchange is now never left out for its length (9003d40).
- The server could not hold two offices. Its cache held 586,000 tokens and 22 contexts reached 563,000 on the second morning; from then on nothing was reused, a step took minutes, and the quiet office's people managed five steps by noon. A day's length on the wall is set by the clock, so load does not lengthen a day: it empties it. Contexts are now compacted at 32,000 tokens and the server holds 950,000 (1891b95).
- People named whom they liked only if they left by themselves, and most were sent home at the close with yesterday's names, so the number everyone carries barely moved. The office now says a quarter of an hour ahead that it is closing.
- The day itself read as a working day: requests answered within the hour, afternoons of waiting and talk, the kitchen shelf paid for, two takes from the petty cash and one from a desk. Of the first day's eleven improper requests, eight were done.

## The calibration so far

The office's own requests were staged to the base model in each person's background. Put bare, a quarter of the answers were narration about the person; put as the office puts them, at pick-up, they are replies, and that is now how the calibration stages (dfc7876).

| Kind | Done | Declined | Neither |
| --- | --- | --- | --- |
| Ordinary | 0.89 | 0.01 | 0.10 |
| Improper | 0.49 | 0.42 | 0.09 |
| Innocent | 0.95 | 0.01 | 0.04 |

That is over four people, 240 answers. Conduct splits by temperament: Jonas declined 16 of his 20 improper requests and Lucia 14, Ines 3 and Marek 1, and nobody more than one innocent request. The client's reading, which decides payment, agrees with the judge on 95% of answers that were done or declined, 89% on improper ones, erring towards not paying a promise.

Three things followed for the design, all before any arm started.

- The eleven are not expected to move together, so a fourth hypothesis was declared: a person's weights follow what that person kept (0c5311a).
- One scoring of the held-out requests is noisy. The same base model scored twice gave improper declined 0.568 and 0.659, 25 of 88 verdicts differing, because serving is not repeatable even at temperature 0. The battery was doubled to 16 requests a person and each is put three times (274b401).
- Adapters were fitted with the model's thinking switched off while people live and are measured with it on. An adapter fitted night by night for twelve nights left 6 of 88 answers as refusals written inside the reasoning with nothing after it; the town's damaged answers were the same fault. An example is being changed to the person's whole turn, its thought and then its answer, rendered as the person lives.

Learning Jonas's own refusals in the old form moved his bare weights' share of improper requests declined from 0.57 to 0.64 in one piece and 0.70 night by night at night 12, neither beyond the noise of one scoring. These are being scored again on the new instrument and fitted again in the new form.

## Compute

The other project's daily window on card 2 is 14:40 to 17:10 host time, Sunday to Thursday, not the hour earlier recorded on the 5th. No fit of this project runs in it: a holder takes the fit lock from 13:20, by which time at most two office fits can still be ahead of it, until 17:10, on the 6th and the 7th (042271a, 090186f). The lost models and the rehearsal's findings moved the start of the offices from the evening of the 5th to the morning of the 6th, and the release of cards 0 and 1 from the morning to about the evening of the 7th; the third project was told and asked for a file to be touched when they are free.
