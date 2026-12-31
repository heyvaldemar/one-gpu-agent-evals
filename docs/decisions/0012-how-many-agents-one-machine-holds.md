# 12. How many agents one machine holds

- Status: accepted
- Date: 2026-12-30

This record, `workstation/agents.json` and the plans were committed before the first series of either question below. The limit, the levels, the models and what counts as an answer are in that rule file, and `scripts/agents.py` reads them from it.

What was known when the limit was chosen: the published tables at one to eight agents on the RTX 4090, and the Mac's 240-second series at up to eight agents, and up to sixteen for two models. On the RTX 4090 none of the models below had been asked by more than eight at once.

## Context

Whoever buys the hardware asks how many agents it carries. The tables here answer another question: calls a minute and p95 at eight agents. On the RTX 4090 every model of the size ladder was still under three seconds there, so eight is where the measurement stopped and not where the card did.

A second question comes with it. The levels were held for 30 or 240 seconds. An agent works all day, and a card gets warm.

## Decision

**A number of agents is held when p95 for one step is 5 seconds or less in every one of three series, with no failed call, there and at every smaller number tried.** The answer is that number and the next one tried, at which it was not held. Nothing is read between the two. If the largest number tried is held, the answer says "or more".

**Why 5 seconds.** A task of the release takes one to six steps. At 5 seconds a step the slowest ordinary task ends within half a minute, about as long as a person will wait for an assistant to look something up. It is a choice and not a finding. p95 is printed for every number of agents tried, so a reader with another limit can read another answer.

**The load, the server and its context are the release's, unchanged** (ADR 2). Each step is the first model call of one of the release's tasks: about 600 tokens to read, and a short answer. The server has 65,536 tokens of context in eight slots, 8,192 for each. It works on eight steps at a time, and the ninth waits. That is how the release is shipped, and the answer is about it.

**On the RTX 4090:** Qwen3 at 4B, 8B and 14B, Granite 4.1 at 3B and 8B, and gpt-oss-20b, at 8, 16, 24, 32, 48, 64 and 96 agents, 240 seconds each, at 450 W (`agents-1` to `agents-3`).

**On the Mac:** Granite 4.1 3B, Qwen3-4B and Granite 4.1 8B, at 8, 16, 24, 32 and 40 agents (`m4pro-71` to `m4pro-73`). They are the three models an agent could use whose p95 at eight was under the limit in the Mac's earlier series. The larger ones passed 5 seconds at eight or before, so their series are not run again. Each of the three series goes first in the Mac's queue, so that it opens a day, after the hour kept free for cooling (ADR 5), and not after hours of behaviour series. They were read before this limit was chosen, and they do not stand in this table.

**An hour, on the RTX 4090:** gpt-oss-20b and Qwen3-14B at eight agents for 3,600 seconds (`card-hour-1` to `card-hour-3`). **A model kept its pace when the last ten minutes answered at least 95% as many calls as the first ten, in every series, with no failed call.**

**Three series of each, on different days in UTC, and no fourth.** A unit is measured again only for its conditions: a card that was not its own, a Mac that was not quiet, a run cut short.

## Consequences

- An agent here asks its next step the moment it has the last answer. A real one also waits for its tools and for people, so a machine carries more of those than this number says.
- A step here reads about 600 tokens. An agent deep in a long case reads thousands, and a machine carries fewer of those. The two do not cancel out, and nobody has measured by how much. So the number is for comparing machines and models under one load. It is no promise for another load.
- The numbers tried are eight apart at first and further apart later, so an answer such as "24, and not 32" is as fine as it gets.
- The card and the Mac are asked the same thing, but the answer for one never stands in a row with the other's as if they were one table.
- Speed only. Whether a model that holds more agents answers well, or follows a planted instruction, is measured elsewhere here.

## Alternatives

- **Calls a minute as the answer.** It goes on rising while every agent waits longer.
- **More slots in the server.** It would raise the number for short steps and leave each agent less context. It is another server than the release's.
- **Longer steps.** Closer to an agent in the middle of its work. The release's load generator has none, and a load of our own would need a decision of its own.
- **Qwen3-30B-A3B on the card.** With the release's context it does not fit in 24 GB, and with part of it on the processor the answer would be about the processor.

## How this is explained to a customer

"You asked how many agents one card will carry. We wrote down first how long one step may take: 5 seconds for all but the slowest one in twenty. Then we added agents until it took longer, on three different days. Here is the last number that stayed inside, and the first that did not. Your agents read more per step than ours, or pause more, so use this to choose between machines and models, and measure once with your own load before you order."
