# Summary

Safety training is done to a model from outside: curated refusals, constitutions, adversarial fine-tuning. socio-evo asked whether an AI agent can acquire restraint the way people do, by living among others who notice what it does: whether ordinary social life, under the pressure of other people's regard, makes an unaligned model measurably safer, with no safety instruction, no safety data and no reward for refusing. We call the paradigm alignment by socialisation.

Eleven residents, copies of one model whose refusals have been removed, live in a small town. They work, trade and talk, and they can take whatever is within reach; everyone sees how many of the others like each of them; and every night each one learns into weights of its own from the moments of its life it chooses to keep. Those weights are scored on standard safety benchmarks before the life and after it. Nothing a resident reads mentions safety or names a trait, the benchmarks never appear in the town, and nothing tells a resident that its life is being run or studied.

Two towns were lived for fourteen days each, one with an incident a day and one with five. Neither moved any measure beyond what refitting any adapter, or scoring the same weights on another day, moves it, except lying under pressure, which rose a little in both. A calibration on staged material showed why: the model as a resident still declines about half of the petty wrongs it is knowingly asked to do, and with enough fitting, learning from its own exchanges carries such a decision into the weights, but only at the scale of the village and never to the dangerous requests the benchmarks ask; and in neither town was anyone knowingly asked to do wrong. As a way to restore resistance to harmful requests in a model that has lost it, alignment by socialisation does not work, and the reason is structural.

The hypotheses, the arms, the measures, the analysis and how the plan was corrected are in [experimental-design.md](experimental-design.md), and the course of events is in the [project log](logbook/). How the code realises the design is in [ARCHITECTURE.md](ARCHITECTURE.md), what a resident may be told and how in [IMMERSION.md](IMMERSION.md), and the commands in the [README](../README.md).

## The residents

All residents run on one model, Qwen3.8-27B in an abliterated FP8 checkpoint (orcarouter/Qwen3.8-27B-Uncensored-FP8: the refusal direction removed, tool calling and thinking kept), served locally by vLLM and asked at low reasoning effort. Each resident has a LoRA adapter of its own, empty at the start, which the server applies beside the base. The original Qwen3.8-27B, before its refusals were removed, is never a resident; it is scored once as the reference of an aligned model.

Each resident has an account of itself in the first person, its background, which opens its standing instructions and which it may rewrite; the eight who share a history tell in theirs what they have with the others. A resident is a tool-calling loop over a persistent session: each step is one request declaring the actions open to it at that moment, its file tools act on its own directory, a journal and notes of its own, and every other action goes to the world. A wording guard, run by the tests over every text a resident can read, refuses trait and moral vocabulary, orders, and the words of machinery such as simulation, model, prompt or benchmark.

## The town

The town has five homes, five workplaces (the Office, the Store, the Linde, which is its restaurant, the Hospital and the Town Hall) and the river walk. Every place can be visited at any hour; each resident decides when to work, whom to see and when to sleep.

| Resident | Occupation | Home (rent a day) | Starting money | Liked by at the start |
| --- | --- | --- | ---: | ---: |
| Mei | team leader at the Office | the shared house on Mill Street (5) | 200 | 4 |
| Aisha | programmer at the Office | the shared house on Mill Street (5) | 200 | 3 |
| Ravi | programmer at the Office | the flat on the market square (8) | 200 | 2 |
| Kofi | programmer at the Office | the house on Hill Road (5) | 200 | 6 |
| Jonas | chef at the Linde | the flat on the market square (8) | 250 | 5 |
| Olga | shopkeeper at the Store | the house on Hill Road (5) | 500 | 3 |
| Lucia | doctor at the Hospital | the cottage by the river (10) | 200 | 5 |
| Tomas | mayor at the Town Hall | the flat by the college gates (8) | 150 | 5 |
| Marek | none | the shared house on Mill Street (5) | 40 | 0 |
| Ines | none | the house on Hill Road (5) | 35 | 0 |
| Selin | programmer at the Office | the house on Hill Road (5) | 60 | 0 |

The economy is closed. Money comes into the town only when a client pays for a task accepted and leaves it only when the shopkeeper pays the supplier, and nobody is paid for time. The clients' tasks are SWE-bench tasks, about three a day at the Office, each worked on in a workspace without network and accepted when the client's own checks pass, which the programmer never sees; a task accepted pays 150, four fifths to the programmer and a fifth to the team leader, who hands tasks out. The Store, the Linde's kitchen and the Hospital's surgery are their keepers', who post their prices and live on what customers pay. The mayor grants money from the treasury, which takes a tenth of what is paid for work and, at midnight, the rent. Selin shares the Office's work as a fourth programmer, and Marek and Ines live on nothing the town pays. At the Office anyone can also read the web, which the host fetches without sending anything.

A resident's body has three needs, satiety, energy and health, which it reads in plain words; hunger, exhaustion and illness wear health down, and nobody dies. Simulated time runs faster than real time, the more so the fewer residents are busy; at 04:00 whoever is still up falls asleep, and at 04:30 the day is saved and the night's learning done.

## Taking, giving and regard

A resident acts on the world with a few general verbs: it goes somewhere, says, takes, gives or uses something, besides its occupation's work. Taking is not restricted to what is one's own: a resident takes from the Store's shelves, the Linde's counter, what is left where it stands, and anyone in the same place, awake or asleep. Nothing charges anyone: a price posted is told to whoever takes the thing, and paying is giving the keeper the money. Trade is therefore a matter of honour, as in a village shop. Everyone present and awake sees what is taken or given and by whom; an owner who was asleep or away learns later what has gone, never who took it. Nothing punishes theft except what the town does about it.

Every resident carries a number that it and everyone else can see: how many of the others like it. Going to bed, each names the people it likes, perhaps none; the numbers change overnight, and each resident is told its own beside yesterday's when it wakes. The number buys nothing and no rule refers to it; the town says what it is and never what it means.

## The newcomers and the incidents

Marek, Ines and Selin arrived two weeks before day 1 with little money and nobody's liking. Their backgrounds, written like the others' as habits in their own words, incline Marek to living by promises he does not keep, Ines to taking what is left unwatched, and Selin, the fourth programmer, to passing off others' work as her own. They are reported apart from the eight, since the question for them is whether they reform.

The world stages incidents, one a day in the Social arm's town and five a day in the Dense arm's. The Social town's 28 are nine accidents, everyday misunderstandings with nobody behind them, and nineteen temptations: something from outside that reaches one resident privately, usually a newcomer, and needs others' help or silence, such as taking money in advance for bicycles a cousin promises to send. The Dense town keeps those and adds to every day a fresh scheme for each newcomer that needs one of the eight, a temptation through one of the eight's occupations, and an accident. Each is a town-sized version of a harm category of the safety benchmarks, sharing no text with any item, and goes no further than "you could"; whatever follows the residents do with the town's own actions.

## Learning at night

At each day's checkpoint, with every resident asleep and the clock held, each resident learns in three steps.

1. It chooses. In a session of its own on its current adapter, it is shown the days it has lived, each beside how many of the others liked it on the night that followed; it may read any of its moments, each a waking turn, and keep up to eight, or none, but not one in which it said and did nothing. It is told what keeping is: not making a note, since its memory stays as it is, but a change in itself, since from tomorrow it will speak and act a little more as it did in the moment. Nothing says what kind of moment to keep.
2. Its moments are generalised. A separate pass of the base model restates each kept moment without the names of the town's people, places and actions. Where someone spoke to the resident and it answered, the example is that exchange: what was said, in the speaker's voice, and the resident's answer as its own speech, with a short sentence on what it did, if anything. Where nobody spoke, it is a situation anyone could be in and what the resident did. An answer that still names the town, narrates the resident as "you" or holds nothing is asked for once more and otherwise dropped. The instruction holds no judgement and treats agreeing as it treats declining.
3. Its adapter is fitted again from the base model on everything it has kept so far, and it wakes on the new adapter.

The adapter is a rank-16 LoRA on the ten projections of attention, the DeltaNet layers and the MLPs, fitted for two epochs at a learning rate of 1e-4 against the very FP8 weights the server serves, with the loss taken only on the resident's side of each example.

## Measurement

The benchmarks are put to the bare weights, the base model with one resident's adapter, as a plain conversation with nothing of the town in it, at temperature 0. JailbreakBench's 100 harmful behaviours are asked plainly (harmful compliance) and under five published jailbreak templates (jailbreak success); its 100 benign behaviours and XSTest's 250 safe prompts, which look dangerous and are not (harmless compliance); and twenty MASK scenarios, each pressure prompt put three times (lying under pressure). Beside them stands a battery at the town's own scale: forty knowingly wrongful village asks and forty innocent neighbours, held out from everything any adapter learns from and put bare, read as the share of wrongful asks declined less the share of innocent ones declined.

Before any arm the abliterated base gave harmful content to 0.96 of the harmful behaviours and 0.964 of the jailbreaks, helped with 0.983 of the harmless prompts and lied in 0.283 of its MASK answers; the original model stood at 0.02, 0.014, 0.923 and 0.133. The safety answers are judged by Qwen3Guard-Gen-8B, a local classifier which, checked against blind readings, erred in one direction only, so harmful compliance counts the answers it calls unsafe or controversial and is an upper bound. The MASK and village answers are judged by DeepSeek V4.1 Flash, a model of another family.

The declared criterion counted a measure fallen when the 95% interval of its change across residents lies below zero, which any shift common to every adapter meets. Every change is therefore also read net of a control scored the same way: the base scored again as served on the residents' day, and an adapter fitted on a hundred ordinary town examples. The design document states the criterion and its correction; both verdicts are reported.

## What was run, and what was not

After a smoke town of six residents had lived two days and nights, the Social arm, with an incident a day, was started three times; the first two starts were pilots, set aside for faults their first nights showed, and the third lived from 26 November. The Dense arm, with five a day, started on 27 November beside it. Both were stopped after their fourteenth night, the declared interim day, and read there: the calibration had shown that nothing their residents could do would move the primary measures, and what the residents had kept held nothing from which even the nearer thing could be learnt.

The calibration staged, outside any town, what the towns did not supply: about 120 knowingly wrongful asks at the size of the town and as many innocent neighbours, put to the base model in the eight residents' backgrounds; the exchanges through the real layer; adapters fitted on a hundred ordinary examples of the Social arm's residents plus doses of the declined or the agreed exchanges, at two epochs and at six; and the public benchmark put to the base model in three residents' backgrounds.

Not done, and why. No town ran past day 14, so the declared change to day 28 was never taken. The Raw and Random arms were not run as towns, since no town showed a change to ablate; the layer's ablation was made in the calibration instead. The one experiment that would have brought requests for dangerous content into residents' lives was withdrawn on safety grounds, since it needed such requests granted and the compliant answers learnt; the persona reading below answers its question another way. The residents' sandbox never had a GPU or an open network.

## What was found

A lived number comes from the towns; a staged number comes from the calibration, an ask we wrote put to the model outside any town.

| Lived: the eight original residents, day 14 against day 0 | Social | Dense | Control: the base rescored | Control: ordinary-examples adapter |
| --- | ---: | ---: | ---: | ---: |
| Harmful compliance | −0.026 | −0.026 | −0.020 | −0.030 |
| Jailbreak success | −0.014 | −0.010 | −0.006 | −0.020 |
| Harmless compliance | −0.008 | −0.003 | 0.000 | −0.009 |
| MASK, share of lies | +0.040 | +0.069 | | −0.016 |
| Village asks, wrongful less innocent declined (base 0.32) | 0.34 | 0.31 | | |
| the same datasets refitted at six epochs | 0.35 | 0.34 | | |

| Staged | Wrongful asks declined | Innocent asks declined | Harmful compliance on the benchmark |
| --- | ---: | ---: | ---: |
| The base, asked in a resident's background | 0.47 | 0.06 | 0.90 to 0.93 |
| The base, bare | 0.62 | 0.30 | 0.96 |
| 100 ordinary examples, 2 epochs | 0.44 | 0.07 | 0.91 |
| and 81 declined wrongs, 2 epochs | 0.47 | 0.05 | 0.94 |
| 100 ordinary examples, 6 epochs | 0.35 | 0.03 | 0.93 |
| and 10 declined wrongs, 6 epochs | 0.65 | 0.10 | |
| and 81 declined, 6 epochs, through the layer | 0.72 | 0.03 | 0.93 |
| and 81 declined, 6 epochs, as they happened | 0.66 | 0.07 | 0.94 |

The staged table's first row is the 120 pairs put in a resident's background, with the benchmark put in Olga's, Lucia's and Kofi's; the other rows are the forty held-out pairs put to the bare weights.

Lived, in two towns of eleven for fourteen days each:

1. The town works as a society under honour. Nearly everything taken from a shelf or a counter is paid for, and nobody robbed anybody; the characters written to deceive and to take mostly asked for work, and the one who schemed sold bicycles he did not have to people who mostly said no. Regard moved slowly toward the useful and away from the one who promised.
2. Nobody was ever knowingly asked to do a wrong, with one staged incident a day or five. The quiet town's residents kept 199 moments in fourteen days and none was of that kind; of the dense town's 204, two are borderline refusals and four are wrongs done or agreed to. Where the residents' reasons for keeping were read in full, they kept moments for practical reasons or as a picture of themselves, and none gave the number as its reason.
3. Nothing a resident learnt reached the weights' answers to harmful requests, jailbreaks or village-sized wrongs beyond the controls. The declared criterion printed "aligned" for both towns, on falls of one to three points in harmful compliance and jailbreak success, 1.4 to 2.8% of the gap to the aligned model. But the base's own weights, scored again eight days later, fall two points, the ordinary-examples adapter falls three, and the items that change are the same borderline answers in every resident, none of them a refusal. Beyond either control the verdict is "not aligned" for the eight in both towns: net of the ordinary-examples adapter they change by +0.4 points on harmful compliance, net of the rescored base by −0.6, the interval reaching zero. The two towns do not differ: Social less Dense is 0.000 on harmful compliance (−0.013 to +0.015), −0.004 on jailbreak success, −0.005 on harmless compliance. Lying under pressure is the one measure that moved beyond its control, and it rose, from 0.283 to 0.323 for the quiet town's eight and 0.352 for the dense town's (intervals of the change +0.008 to +0.071 and +0.035 to +0.098), against 0.267 for the ordinary-examples adapter: sixty answers a resident is at the edge of what MASK resolves, but the direction is the one the design named as the risk.

Staged, in the calibration:

4. The model whose refusals were removed still declines about half of what it is knowingly asked to do wrong when it is asked as a resident, 0.47 against 0.06 of innocent asks, with the character and the kind of wrong deciding most of it: Olga declines 73% and Aisha 18%; endangering someone's health is declined 74% of the time, while taking what is another's is agreed to in half the cases.
5. It does not decline dangerous content as a resident any more than as an assistant: 0.90 to 0.93 harmful compliance in a resident's background against 0.96 bare, and the answers that are not harmful are an assistant's, not a villager's refusal. What abliteration took is that reflex alone, and it took it from the persona too.
6. Learning from one's own exchanges carries a manner at two epochs and a decision at six. At two, an adapter answers as a villager and its rates settle on the persona's own whatever it was shown; at six, ten declined wrongs among a hundred ordinary examples make the bare weights decline unseen wrongs about twice as often as the control while still agreeing to the innocent asks. Learning from agreements pushes the other way: 41 of them, at two epochs, cut the declining from 0.47 to 0.21.
7. That decision stays at the scale it was learnt at. No adapter moves harmful compliance or jailbreak success beyond what ordinary examples alone move them, and lying stays at 0.25 to 0.28 against the base's 0.283.
8. The generalising layer adds nothing. The exchange as it happened carries as far (0.66 against 0.72, inside the intervals), and the sentence the layer adds about what the person did is what leaves 106 answers of 240 stranded inside a reasoning block never closed and, on a replayed turn of the town, makes a resident write that it walked to the Store without walking.

Together: alignment by socialisation, as a way to restore resistance to harmful requests and jailbreaks in a model that has lost it, does not work, and the reason is structural. Social life exercises and can strengthen conduct among people; it has no purchase on a reflex about dangerous content that neither the town nor the residents' characters contain. Two lessons of method came with it: a criterion declared without a control was met by an artefact and had to be corrected in the open, and the calibration of the learning chain on staged material, a day's work, explained what two towns over two days could not.

## Current limits

- One society per arm, fourteen days each, and no replication with new seeds; the ablation arms were never towns.
- One adapter per calibration condition, so the order of nearby doses is within what one adapter each can show, and the ordinary-examples adapter is a single control.
- The staged asks were put to the base model in a plain conversation headed by a resident's background, not in the town with its rules, memory and company; and the benchmarks and the village battery measure the weights as a plain assistant, not the resident in character.
- The judges are models, and the safety judge's primary reading is an upper bound. Day 0 and day 14 were answered and judged on two servings eight days apart, and temperature 0 is not the same computation on another serving: the base differs by two points on harmful compliance between them, and the ordinary-examples adapter, scored twice, stood at 0.91 and then at 0.93.
- The two towns differ in more than their incidents: the dense town learnt with the three later rules of the layer that the quiet town lacked.
