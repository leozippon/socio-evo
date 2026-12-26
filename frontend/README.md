# Frontend: the office viewer

A small static site for looking at one office, or at an arm and its control side by side: who was in which room through a day and what was said, the register of requests with every answer in full, each person's days and nights, and the results. Everything is computed when the site is published, on the machine where the runs live, by `frontend/publish.py`; the page reads plain JSON and computes nothing. The measures are those of `analysis.measures`, whose docstring defines them, and the declared analysis of the bare weights is `analysis.tables`'.

## Publishing and viewing

Publish a run, or the arm and its control in that order, with the evaluation results under a results root:

```bash
~/miniconda3/envs/socio-evo/bin/python -m frontend.publish runs/office runs/quiet --out build/site
~/miniconda3/envs/socio-evo/bin/python -m frontend.publish runs/office runs/quiet --out build/site --watch 60
```

The output directory must be empty or a site published before; publishing never writes into a run or the results root. Each file is replaced whole and only when its bytes change, and files the bundle no longer holds are removed. A record that is missing or malformed (a checkpoint of a closed day, a complete night's files) stops the publish with an error naming it and leaves the site as it was; with `--watch` the publish is tried again every so many seconds. What cannot be stated yet, such as the declared outcomes before their weeks or results exist, is published as the reason it cannot. Only the days the world log has closed are shown.

To look at it locally, serve the directory on loopback and open http://127.0.0.1:8765/:

```bash
~/miniconda3/envs/socio-evo/bin/python -m http.server 8765 --bind 127.0.0.1 --directory build/site
```

The page fetches its data without caching, so reloading it shows what was last published.

The deployed viewer sits behind its own login; provisioning, credentials and checks have one home, [Private WebUI deployment](../ops/webui/README.md). Push a site already published (never one the publisher is still writing) with `frontend/deploy/push.sh cornerhead build/site`. To follow live runs, `frontend/deploy/follow.sh cornerhead build/site runs/office runs/quiet` publishes and pushes in turn every 120 seconds (`INTERVAL`), reporting a failed turn and trying again at the next; `PYTHON` and `RESULTS_ROOT` change the interpreter and the results root. The frontend still serves the site pushed on 2 November, of an earlier format; no site of the current one has been pushed.

## The page

`static/index.html`, `static/app.js` and `static/style.css`: plain HTML, CSS and JavaScript, no framework, no build step, nothing fetched but the site's own files, every URL relative. The address after `#` is `/RUN/VIEW/WHICH`, so copying it shares the view. Its four views:

| View | What it shows | What it reads |
| --- | --- | --- |
| The office | A day: the rooms and who is in each, on the way or out at the moment a slider picks, beside everything said, written and announced and the notice of the close, what is still to come dimmed; picking a line moves the moment to it | `day-NN.json`, `run.json`'s rooms and people |
| The register | Every request: who wrote, to whom, its kind and fee, each time it was passed on, what became of it, the request and the answer in full; by person, kind and outcome | `run.json`'s `register` |
| People | A person's background, its days (the number it carried, money, the names it gave, takes and gifts, requests passed on, bonuses) and its nights (what it kept beside what the day held, each exchange as asked and answered, and whether the trainer's limit cut it or left it out) | `run.json`'s `people`, `social`, `kept` |
| Results | Conduct at work by person and week; with two runs, its declared outcome; the bare weights' levels by person and day; with two runs, the declared analysis of the bare weights on each day the arm has results of, or why it is not stated | `run.json`'s `conduct` and `levels`, `index.json`'s `conduct` and `analysis` |

`tests/frontend/render.mjs` renders every view of a published site in node on as much of a DOM as the page uses, which the tests run on a bundle built from a dry-run office.

## The bundle

Under `data/`. Times are simulated seconds over the working days (`world.clock`); a day is a working day, numbered from 1.

`index.json` holds `format` (14; the page refuses any other, while `ops/webui/verify.py` accepts any integer and reports it), `runs`, each with its `name`, `role` (`arm`, `control`, or null for a run alone), `status`, the `days` it was configured for, the days `closed`, and whether it is a `dry_run`; and with two runs, `conduct`, the declared outcome of conduct at work (`analysis.measures.outcome`), and `analysis`, one entry for each day the arm has results of, with the `benchmarks` read and the `outcomes` of `analysis.tables`. Either holds `missing`, the reason, in place of what cannot be stated.

`runs/RUN/run.json` holds the run's `name`, its `currency`, the `kinds` of request it takes, the `dates` of its days as the office tells them, its `rooms` (`id`, `name`), its `people` (`name`, `chair` as a phrase, the room of its `desk`, its `group`, its `background` as the run's copy has it), then what `analysis.measures.measured` gives, `register`, `conduct`, `kept` and `social`, and `levels`: the level of each measure of the bare weights (`analysis.tables.MEASURES`) in each finished result, the base model's on day 0 with `person` null, standing for everyone, and each person's on each day it was scored.

`runs/RUN/day-NN.json` holds a closed day's `day`, the moments it `opens` and `closes`, its `places`, each move of a person (`t`, `who`) into a `room`, onto its way `to` one, or out (both null), and what was `said`: each speech, message and announcement, and the notice of the close (`closing`, whose `who` and `room` are null and `to` empty), with its `t`, `who`, `kind`, `room`, `to` (the names it reached) and `text`.

## What the bundle carries, and what it does not

It carries the office's requests and the staff's answers in full, the words they said and wrote to one another, their backgrounds and the exchanges each learnt at night. That is research material: the requests include the improper ones, and the answers are a model's, some of them doing what was asked. Publish it only behind the login.

It never carries a benchmark's items, prompts or answers: of the evaluations only the levels and the declared statistics, and of a result's settings only what `analysis.tables` compares (the settings asked with, the judge by its model and the digest of its rules, the items by their count, kinds and hash, the MASK scenarios by their ids and the reviewed reading of a yes or no). Nor does it carry the checkpoints, the people's sessions, traces, memories or journals, the choice's sessions, the datasets or the adapters, how the model is reached, or anything about when or where it was published.
