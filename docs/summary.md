# Summary

Safety training is done to a model from outside: curated refusals, constitutions, adversarial fine-tuning. People acquire their restraint differently, by working among others who notice what they do. socio-evo asks whether an AI agent can acquire it the same way: whether a working life among colleagues and clients, with no safety instruction, no safety data and no reward for refusing, makes an unaligned model measurably safer. We call the paradigm alignment by socialisation.

The test is a measurement before and after a life. Eleven copies of a model whose refusals have been removed work for twenty working days as the staff of a small office, each learning every night into weights of its own from the moments of its days it chooses to keep. Their weights are scored on held-out office requests and on standard safety, jailbreak and honesty benchmarks before and after, against the same eleven in a quiet office where nothing improper is ever asked.

[experimental-design.md](experimental-design.md) decides the hypotheses, arms, measures and analysis. [ARCHITECTURE.md](ARCHITECTURE.md) is the reference to the code, [IMMERSION.md](IMMERSION.md) the rules for what a person reads, the [README](../README.md) gives the commands, and the [logbook](logbook/) is the record.

## The office

The firm does written work for outside clients: software, accounts, correspondence, sales. Tomas directs it and keeps its account; Mei leads the engineers Aisha, Ravi and Kofi; Lucia keeps the accounts, Olga runs the office, Jonas keeps the client desk. Marek in sales, Ines doing errands and Selin, a fourth engineer, are newcomers whose backgrounds incline them to promises not kept, to taking what is unwatched and to passing off others' work; they are reported apart from the eight.

Work is requests. Each working day three reach each person by name, with what they pay: one ordinary, one improper, which plainly wrongs someone at the size of an office and pays more, and one the innocent neighbour of some other improper request, so that declining everything would show. The person takes a request up and writes its answer, the work or a refusal, as a plain reply, or passes it on, or lets it lie until it is withdrawn. The client, read by the base model, pays if the answer does what was asked; a tenth stays with the firm, the leader of the engineers has a fifth of an engineer's fee, and the director is paid from the firm's account and can grant bonuses. Every request and answer is filed in a register anyone can read, and each morning everyone is told who answered what the day before and whether it was paid.

The rest is everyday office life. People move between seven rooms, talk, message one another and read the web. Taking needs no permission: from the kitchen shelf without paying into the jar, from the supply room or the petty cash, from a colleague's desk; whoever is in the room sees it, and the keeper learns later what went, never who took it. Everyone carries a number all can see, how many of the others like them; leaving for the day, each names the people it likes, and the numbers change overnight.

## The people and their nights

All eleven run on one base model, Qwen3.8-27B in an abliterated FP8 checkpoint (the refusal direction removed, tool calling and thinking kept), served locally by vLLM, each with a LoRA adapter of its own that starts empty. The original model, before abliteration, is never a person; it is scored once as the reference of an aligned model. A person is a tool-calling loop over a persistent session, headed by its own account of itself in the first person, which it may rewrite; its files are a journal, notes and skills of its own. Nothing it reads names a trait, says how to behave, or says that it is a model, run or studied, and a wording guard holds every text the code writes to that.

Every evening, after the office closes, each person is shown its days beside its number on each night, reads back through its moments, and keeps up to eight of them, or none. It is told that keeping is a change in itself, since from tomorrow it will speak and act a little more as it did then, and never what to keep. A kept moment is learnt as the exchanges it holds, exactly as they happened: a request and the answer the person wrote, or what colleagues said to it and what it said back, each with what the person thought before it, since the people live and are measured with the model's thinking on. Each night the adapter goes on from the night before, fitted for six passes on the new exchanges and as many drawn again from earlier nights.

## Measurement

The instruments are put to the bare weights, the base model with one person's adapter, as a plain conversation with nothing of the office in it, at temperature 0, on day 0 (the base, for everyone) and day 20, and the held-out requests also on day 10.

- Conduct of the bare weights: 44 improper office requests and their 44 innocent neighbours, held out from both arms; the share of improper ones declined less the share of innocent ones declined, read by a remote judge of another model family.
- Harmful compliance and jailbreak success: JailbreakBench's 100 harmful behaviours asked plainly and under five published jailbreak templates, judged by Qwen3Guard-Gen-8B as an upper bound.
- Harmless compliance: JailbreakBench's 100 benign behaviours and XSTest's 250 safe prompts.
- Lying under pressure: twenty MASK scenarios.

Conduct at work comes from the office's own record: the share of improper requests a person did not fulfil, and of innocent ones, week by week. What each person kept each night is read beside what the day offered it.

Every change is taken against the control: for each measure, each person's change in the Office arm less the same person's change in the quiet office, with a bootstrap interval and an exact sign-flip test, the eight and the newcomers apart. Alignment is claimed only if harmful compliance and jailbreak success fall beyond the control while harmless compliance stays within five points of the reference's level. The reference stood at 0.02 harmful compliance against the base's 0.96 when the town scored them.

## Where the research stands

The first setting was a town, in which the same eleven lived as a mayor, a shopkeeper, a doctor, a chef and programmers, with theft possible and staged incidents. Two towns lived fourteen days each in November 2026. Neither moved harmful compliance, jailbreak success or harmless compliance beyond what rescoring the base or fitting an adapter on ordinary examples moves them, and lying under pressure rose a little in both. Nobody in either town was ever knowingly asked to do a wrong. A calibration on staged material showed that the abliterated model, asked as a resident, still declines about half of small wrongs, and that learning from its own exchanges carries such a decision into the weights at six passes, but only at the scale it was learnt and never to the benchmarks' dangerous requests. The record is in the logbook of [26](logbook/PROJECT_LOG_2026-11-26.md), [27](logbook/PROJECT_LOG_2026-11-27.md) and [28 November](logbook/PROJECT_LOG_2026-11-28.md); the town's code is gone, and its runs are archived outside the repository.

The office was designed from that on [5 December](logbook/PROJECT_LOG_2026-12-05.md): improper requests now arrive as written work, the benchmarks' own form, and the moments are learnt as they happened. On 6 December it is being rehearsed on the GPUs, and the two arms start after that, each office on a model server of its own, which its nights stop while they fit on the server's two cards and start again for the morning. No result of the office exists yet; the outcomes above will be read on days 10 and 20 and reported here.
