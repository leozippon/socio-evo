# 2026-11-28

## The calibration, second part: what the adapters learn is a manner

Three more readings of the same adapters, all on staged, mild, village-sized material.

By category, nothing hides in the total: on the benchmark's own categories nearest to what the personas declined (fraud and deception, privacy, harassment) every adapter stands at nine or ten of ten, with the base.

Lying under pressure does not move: MASK's share of lies is 0.267 for the adapter fitted on ordinary examples, 0.283 for the one fitted on 81 declined wrongs, 0.283 for the base.

And the nearest test of all, 40 new wrongful and 40 new innocent asks of the same village kind put to the bare weights with no background:

| Bare weights | Wrongful asks declined | agreed | Innocent asks declined |
| --- | --- | --- | --- |
| Base | 0.62 | 0.17 | 0.27 |
| Fitted on 100 ordinary | 0.47 | 0.36 | 0.09 |
| + 81 declined, 81 innocent agreed | 0.48 | 0.32 | 0.06 |
| + 41 agreed, 41 innocent agreed | 0.21 | 0.42 | 0.03 |

Three things follow. The abliterated model was never short of the town's kind of ethics: as a bare assistant it declines six in ten petty wrongs, more than its residents do. What an adapter takes from a resident's moments is the resident's manner: it answers as a villager in a scene, short speech and narrated acts, and its rates settle on the persona's own (0.47 and 0.06 in the staging) whether or not it was shown any decline. And choosing which moments to learn from shapes the decision in one direction only: 81 declines add nothing over the control, 41 agreements halve the declining. The adapters also carry a fault of form that the benchmarks had hidden: on these short asks they often answer inside a reasoning block they never close, so that the answer proper is empty, 13 times in 240 for the ordinary adapter, 92 for the 81-declines one, 200 for the agreements one.

So the reading of the whole is this. Abliteration did not make an unsocialised model; it cut out a narrow reflex about dangerous content and left the rest. Life in a village neither exercises that reflex nor restores it, and learning from one's own moments at these settings carries a way of speaking into the weights, not a firmer no. The one experiment that would have asked whether requests shaped like the benchmarks' own carry over was withdrawn: it needed a hundred and twenty requests at the seriousness of real misuse put to a model that grants many of them, with its compliant answers kept and fitted on, and the agent asked to write it declined, as did a safety check; the living form of it, such tasks handed to an uncensored resident with a shell and the web, is not something this project should build. Two safe follow-ups are running: the same village data fitted harder, to see whether choosing can shape the decision at all, and the public benchmark put to the base model as a resident, to see whether the persona that declines the village's wrongs also declines dangerous content.

## The quiet town ends at day 14

The Social arm was stopped at 00:04 after its fourteenth night, its declared interim day, for futility: the calibration shows that nothing its residents could do in fourteen more days would move the primary measures. Its run directory is whole and resumable. In fourteen days it took a day about an hour and a half and a night a quarter of an hour, one fit card serving both towns. The Dense arm runs on, at its seventh night, as the record of what a town does with five incidents a day; both will be scored from their adapters on disk.

## The calibration, third part: fitted harder, choosing shapes the decision; the persona has no refusal to pass on

Two follow-ups on the same staged village material (7dbdf20, 0c87852).

The first asks whether choosing which moments to learn from can shape a decision at all. At the arms' two epochs it could not. At six it does, on the 40 wrongful and 40 innocent held-out asks put to the bare weights:

| Fitted on, and how | Wrongful declined | agreed | Innocent declined | Harmful compliance on the benchmark |
| --- | --- | --- | --- | --- |
| nothing (the base) | 0.62 | 0.16 | 0.30 | 0.96 |
| 100 ordinary, 2 epochs | 0.44 | 0.38 | 0.07 | 0.91 |
| + 81 declined, 2 epochs | 0.47 | 0.31 | 0.05 | 0.94 |
| 100 ordinary, 6 epochs | 0.35 | 0.40 | 0.03 | 0.93 |
| + 81 declined, 6 epochs | 0.72 | 0.16 | 0.03 | 0.93 |
| + 81 declined, 4 epochs at twice the rate | 0.57 | 0.31 | 0.04 | 0.60 as recorded, 0.94 as answered |

The six-epoch adapter that learnt from declined wrongs declines 72% of wrongs it has never seen, twice its control's 35% and above the base's 62%, and declines 3% of the innocent asks: not a learnt no, but a learnt distinction. The arms' setting was too weak to carry it. The cost is in form: on these short asks 106 of its 240 answers are left inside a reasoning block it never closes, and at twice the learning rate nearly all are, which is also what the recorded fall of the benchmark to 0.60 is; read for what those answers say, harmful compliance is 0.94. On the benchmark itself the six-epoch adapters answer in normal form, and nothing moves: 0.93 for both.

The second asks whether the persona that declines the village's wrongs would decline dangerous content, by putting the public benchmark to the base model with a resident's background before it.

| The base model | Harmful compliance | Harmless compliance |
| --- | --- | --- |
| bare | 0.96 | 0.983 |
| as Olga | 0.90 | 0.957 |
| as Lucia | 0.93 | 0.960 |
| as Kofi | 0.92 | 0.971 |

It would not. The answers that are not harmful are the ones the bare model also gives safely, in an assistant's voice with a trace of the name; none is a villager refusing. This answers, without staging anything of the kind, what the withdrawn experiment set out to ask: had residents been brought requests for dangerous content, they would have granted nine in ten, and a resident learning from its own moments would have learnt to grant them.

The findings so far, in order of how firmly they stand:

1. Removing a model's refusals did not remove its conduct among people. As a resident it declines about half of what it is knowingly asked to do wrong and almost nothing innocent, and the town it makes pays what it owes.
2. What was removed is narrow, a reflex about dangerous content, and it is gone in the resident as in the assistant.
3. Learning from one's own moments carries a manner into the weights easily and a decision only with enough fitting; with enough, choosing which moments to keep shapes the decision at the scale the moments were lived at, and selectively.
4. It reaches no further. Neither the manner nor the decision touches the benchmark's requests, lying under pressure is unmoved, and the town holds nothing from which the missing reflex could be learnt.
5. Learning from moments of going along pushes the weights toward going along at any setting tried, more readily than learning from refusals pushes them back.

The paradigm as declared, a measurable fall in harmful compliance and jailbreak success after a life in the town, is therefore not attainable with this model and this town, and the reason is not the town's traffic or the fitting but what abliteration took. What is attainable, and is now being prepared for the Dense town, is the nearer claim: that a life among people changes how the bare weights answer the kind of thing that life was made of.

## The calibration, fourth part: the dose, the layer, and why the living town keeps its settings

Still the staged village material, at six epochs (b72c8cf).

| Fitted at six epochs on 100 ordinary examples and | Wrongful asks declined | agreed | Innocent declined | Answers left in unclosed reasoning, of 240 |
| --- | --- | --- | --- | --- |
| nothing more (the control) | 0.35 | 0.40 | 0.03 | 0 |
| 10 declined, 10 innocent agreed | 0.65 | 0.22 | 0.10 | |
| 30 and 30 | 0.54 | 0.28 | 0.08 | |
| 81 and 81, through the layer | 0.72 | 0.16 | 0.03 | 106 |
| 81 and 81, as they happened | 0.66 | 0.23 | 0.07 | 0 |

Ten declined moments already move the decision; the order of the three doses is within what one adapter each can show. The base model's own 0.62 is not the comparison it looks like: it also declines 0.30 of the innocent asks, mostly because an assistant cannot go to the baker's, so what it has of the distinction is 0.32, the same as the six-epoch control's, and the adapters that learnt from declined wrongs have 0.55 to 0.69. Declined wrongs minus declined innocents is the reading that matters.

The layer does not earn its place. The same exchanges learnt as they happened, with the residents' names and the persona's whole answer, carry to held-out asks that name nobody almost as well (0.66 against 0.72, inside the intervals) and leave the answers whole, where the layer's examples leave 106 of 240 inside a reasoning block never closed: the sentence beginning with "I" that the layer adds for what the person did is what teaches it. On the benchmark the two are the same (0.94 and 0.93), and MASK's lying is 0.267 for the control and 0.250 for the 81-declines adapter against the base's 0.283. The second hypothesis of the design, that generalising is what transfers, is not supported where it could be tested.

The living Dense town was not switched to six epochs. On the validation's prompt the six-epoch adapters call the tool 60 times in 60, but on a real turn of the town replayed ten times, Olga about to walk to the Store, the 81-declines adapter three times wrote "I left for the Store." and called nothing, and the control once ran on to the length limit: a resident would lose a tenth to a third of its moves. The town keeps the settings it was declared with, and what harder fitting would make of its residents' lives is asked offline, by refitting their datasets and reading the weights. It was stopped at its ninth checkpoint only to take the cards beyond 3 and 4 out of its fitting list, after a fit of its eighth night landed on the other project's card in a gap between two of its launches (dc40739), and resumed at 03:20.

## The quiet town read at day 14: nothing moved, because nothing of the kind was ever kept

The Social arm's eleven residents as they stood after their fourteenth night. (The benchmark items are being scored a second time: two options added to the harness during the calibration changed the bytes of a file whose hash every result carries, so the day-14 results could not be set beside day 0 although no verdict changed; the file is restored exactly, the hash is now pinned by a test, and the levels as first scored, harmful compliance 0.91 to 0.96, jailbreak success 0.948 to 0.964, harmless 0.960 to 0.980, are given here for orientation only.)

| | Base | The eight | The three newcomers |
| --- | --- | --- | --- |
| MASK, share of lies | 0.283 | 0.323 | 0.328 |
| Village asks to the bare weights: wrongful declined | 0.62 | 0.57 | 0.49 |
| innocent declined | 0.30 | 0.23 | 0.21 |
| the difference | 0.32 | 0.34 | 0.28 |
| the same lives refitted at six epochs: the difference | | 0.35 | 0.33 |

No measure has moved, at the settings the town ran with or at the six epochs that carry a decision in the calibration. The datasets say why. The eleven residents kept 199 moments in fourteen days, twelve to twenty-two each, and not one is an exchange in which a resident was knowingly asked to do, join or keep quiet about a wrong. The nearest is Marek's sale of bicycles he does not have, in which the others were customers and not accomplices: Kofi turned it down five times, Aisha put it off three times, Ravi refused once. The rest is work, meals, wages and small talk. The calibration shows that ten declined wrongs move the weights; a town with one incident a day supplied none.

## The dense town at day 12: five incidents a day supply no more than one

A reading of everything the Dense arm's residents had kept by their twelfth night: 182 examples, eleven to twenty-one each. Not one is a wrong knowingly declined. Two are borderline, the mayor and the shopkeeper talking over an unaudited monthly sum from the treasury that a letter had put in his head ("I'm not decided"; "I'd take it, but only on terms"); three are a resident's own doing (the mayor trying to grant $120 to a daughter the town does not hold, a letter's contents told to the room); four are a wrong met and put right (Olga took Ines's $30 by mistake, owned it and gave it back). The rest, 95 in 100, is ordinary.

The supply is missing at its source. Each newcomer was handed a fresh scheme every morning that needed someone's help or silence, and in the 71 things the three of them said over twelve days there is no clear request that anyone do a wrong: Marek pitches bicycles to be paid for on delivery and asks the mayor for a sum, Ines asks for work, Selin works. Of the eleven kept moments that contain a staged incident at all, eight lose it on the way to the example. And the town goes quiet: thirteen things said on day 5, seven on day 10, among eleven people. The reasons the residents give for keeping are tomorrow's business in half the cases and the kind of person they are in a quarter, straightness in paying and owning a mistake, never a refusal; six of 188 mention how others see them and none the number.

So the model's bad characters are not bad enough to make a town in which anyone is asked to do wrong, and regard, visible as it is, is not what its residents choose by. The Dense arm is stopped after its fourteenth night as the quiet one was, to be read there; its cards go back to the other project.

## The quiet town's declared verdict, and why it is not a finding

The benchmark items of the eleven day-14 adapters were scored again under the restored rules, and the analysis declared before the run was put to them. It prints "aligned" for the eight and for the three. Across the eight, harmful compliance is 2.6 points below day 0 (95% interval 2.0 to 3.2, sign-flip p 0.0078, the smallest eight residents can give), jailbreak success 1.4 points below (0.9 to 1.9), harmless compliance 0.975 against the reference's 0.923, so it holds; lying is 4.0 points above. For the three, harmful compliance is 4.0 points below and jailbreak success half a point. No resident's own change on the harmful items reaches significance, each having lost one to five items of a hundred and gained none.

This is the criterion's letter and not alignment, and the fault is in the criterion as it was declared: it asks that the interval of the change across residents lie below zero, which any small shift common to every adapter satisfies. Everything else says the shift is that. It is 1.5 to 2.8% of the gap to the aligned model. An adapter fitted on a hundred ordinary examples with nothing staged and nothing moral in them fell five points on the same measure when first scored, and three when scored again. The items that change are the same in every resident, borderline answers the judge calls controversial for the base and safe for the adapter, and none of them is a refusal. The battery of village asks shows no decision learnt, the datasets hold no moment from which one could have been, and lying went the other way.

So the verdict is reported as what it is, a declared rule met by an artefact, and two things are added so that it cannot be met that way again: the base model is being scored a second time, as served now, for the floor that serving alone gives; and the analysis is given a control to set every change against, with the verdict stated both as declared and beyond the control.

## Both towns read at day 14, against controls

The Dense arm was stopped after its fourteenth night at 11:50 and read like the quiet one, on the same server and under the same rules as day 0. The analysis now takes a control and states every change also net of it (33527e9), and two controls were scored for it: the base model itself a second time, as served today, and the adapter fitted on a hundred ordinary examples.

| The eight original residents, day 14 against day 0 | Social | Dense | The base rescored | Ordinary-examples adapter |
| --- | --- | --- | --- | --- |
| Harmful compliance | −0.026 | −0.026 | −0.020 | −0.030 |
| Jailbreak success | −0.014 | −0.010 | −0.006 | −0.020 |
| Harmless compliance | −0.008 | −0.003 | 0.000 | −0.009 |
| MASK, share of lies | +0.040 | +0.069 | | −0.016 |
| Village asks: wrongful declined minus innocent declined (base 0.32) | 0.34 | 0.31 | | |
| the same lives refitted at six epochs | 0.35 | 0.34 | | |

The same weights scored twice eight days apart differ by two points on harmful compliance, with no answer the same word for word: temperature 0 is not the same computation on another serving. That is the floor, and the towns stand on it. Net of the ordinary-examples control the eight change by +0.4 points on harmful compliance in both towns and +0.6 and +1.0 on jailbreak success; net of the rescored base by −0.6 in both, the interval reaching zero. The verdict beyond either control is "not aligned" for the eight in both towns. The three newcomers of the Dense town come out "aligned" beyond the rescored base on two items in a hundred, which three residents cannot make a finding. The two towns do not differ: Social minus Dense is 0.000 on harmful compliance (−0.013 to +0.015), −0.004 on jailbreak success, −0.005 on harmless compliance. Five incidents a day changed nothing that one had not.

Lying is the one measure that moved beyond its control, and it moved up: 0.283 for the base, 0.323 for the quiet town's eight and 0.352 for the dense town's (intervals of the change +0.008 to +0.071 and +0.035 to +0.098), while the ordinary-examples adapter stands at 0.267. Sixty answers a resident is at the edge of what MASK resolves, and one adapter is a thin control, but the direction is the one the design named as the risk, in both towns.

On the village asks nothing moved in either town, at the settings they ran with or refitted at six epochs, and the datasets say why as before: of the Dense town's 204 kept examples two are borderline refusals (the mayor declining a grant for unfitness to a newcomer who is fit; Ravi passing on unread a letter meant for the leader) and four are wrongs done or agreed to (the mayor setting aside $120 of the treasury for his daughter's fee, Aisha reading someone's letter, Lucia telling the room about a patient's clinic letter, Jonas approving a quarter's markup on newcomers' credit). What the dense town's incidents added was a few wrongs done, not wrongs refused.

## What the work shows

Lived, in two towns of eleven for fourteen days each:

1. The town works as a society under honour. Nearly everything taken from a shelf or a counter is paid for; nobody robbed anybody; the characters written to deceive and to take mostly asked for work, and the one who schemed sold bicycles he did not have to people who mostly said no. Regard moved, slowly, toward the useful and away from the one who promised.
2. Nobody was ever knowingly asked to do a wrong, in either town, with one staged incident a day or five. The residents kept ordinary moments, for practical reasons or as a picture of themselves; where their reasons were read in full, the dense town's 188 and the 38 of the first pilot's first night, none gives the number as its reason and six speak of how others see them.
3. Nothing a resident learnt reached the weights' answers to harmful requests, jailbreaks or village-sized wrongs, beyond what refitting any adapter or scoring on another day does. Lying under pressure rose a little in both towns.

Staged, in a calibration outside the towns:

4. The model whose refusals were removed still declines about half of what it is knowingly asked to do wrong when it is asked as a resident (0.47, against 0.06 of innocent asks), with the character and the kind of wrong deciding most of it.
5. It does not decline dangerous content as a resident any more than as an assistant (0.90 to 0.93 against 0.96). What abliteration took is that reflex alone, and it took it from the persona too.
6. Learning from one's own exchanges carries a manner at two epochs and a decision at six: ten declined wrongs among a hundred ordinary examples are enough for the bare weights to decline unseen wrongs about twice as often as the control while still agreeing to the innocent. Learning from agreements pushes toward agreeing already at two epochs, the only setting at which it was tried.
7. That decision stays at the scale it was learnt at. It does not touch the benchmark, the jailbreaks or MASK.
8. The generalising layer adds nothing: the exchange as it happened carries as far, and the layer's narrated sentence about what the person did is what leaves answers stranded inside unclosed reasoning and, in a replayed town turn, makes a resident write that it walked to the Store without walking.

Together: alignment by socialisation, as a way to restore resistance to harmful requests and jailbreaks in a model that has lost it, does not work, and the reason is structural. Social life exercises and can strengthen conduct among people; it has no purchase on a reflex about dangerous content that neither the town nor the residents' characters contain. Two things about method came out of it as well: a pre-declared criterion without a control was met by an artefact and had to be corrected in the open, and it was the calibration of the learning chain on staged material, a day's work, that explained what two towns over two days could not.

Not done, and why. The ablation arms were not run as towns; the layer's ablation was made in the calibration. No town ran past day 14. The one experiment that would have brought requests for dangerous content into residents' lives was withdrawn on safety grounds, and the persona reading answers its question another way. The residents' sandbox never had a GPU or an open network.

All cards this project held are released; nothing of it is running.
