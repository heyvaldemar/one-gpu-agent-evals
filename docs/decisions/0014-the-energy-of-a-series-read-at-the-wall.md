# 14. The energy of a series, read at the wall

- Status: accepted
- Date: 2026-12-31

This record was committed before the first series that ran with the plug logger, and before the logger had read a real plug.

## Context

A price per call from a machine of one's own needs the energy the whole machine took, not the GPU alone. The card reports its own draw, and that is in every series of the workstation, but the processor, the memory, the fans and the power supply's loss are not in it. The Mac's records hold an estimate, the adapter's input and the battery together, which macOS renews about once a minute: in the tables of [the Mac against the workstation](../../results/mac-vs-4090/TABLE.md) most windows were too short for it.

Each machine now has a Shelly plug in front of it and nothing else behind that plug. `power/shelly_log.py` reads both every five seconds. The plug gives its power at the moment of a reading, and a counter of the energy it has let through.

Three things could make a wrong number look like a right one:

- **The counter may move seldom.** Shelly's page on [the switch and its counter](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Switch) does not say how often the total is renewed. If it is once a minute, a window of 40 minutes can be off by up to 2.5 percent, and one of four minutes by a quarter.
- **A series holds more than one thing.** `agents-1` is six models under seven loads each, with a model loaded between them. Its energy over its tokens would be the figure of no model and no load.
- **The finished tables were measured before the plugs were there**, so their energy could only come from a repeat.

## Decision

**Energy and tokens come from one window, with one model and one load in it.** The window is the one the load was timed over: from the start of its first call, for the wall time `capacity.py` gives that level. The tokens are the output tokens of that level's calls. A series as a whole has only its total draw, which is never divided by tokens.

**The energy of the window is the difference of the plug's own counter between its start and its end**, with the difference of the two machines' clocks taken off (`shelly_log.py --energy`). The machine's idle draw is in it. The idle draw is measured by itself, with no series and no model server, and stands beside it. It is not subtracted.

**The counter is checked against the power.** The same energy is worked out a second time, from the power of the readings over the same window, with both ends brought to the window's in the same way. When the two are more than 3 percent of the counter's figure apart, no number is given: `--energy` refuses. The threshold stays whatever the counter turns out to do.

**So a window has to be long enough for the counter.** Its ends can be off by one step of the counter, so `--energy` refuses it unless it is at least 34 times as long as the counter's usual step, the median in the readings around it. If the counter moves once a minute, that is 34 minutes: the hour of `card-hour-1` is enough, and a level of 240 seconds is not. For 240 seconds the counter would have to move every 7 seconds. A window too short gets no figure, and is not joined to the next one to make it longer.

**A series that ran without the logger has no wall figure**, and none is worked out for it later from another day's draw.

**A finished table takes no wall figure from a repeat.** A repeat with the logger is published as a row of its own, with its own speed, its own counter and its own date. How many repeats there will be is set before the first, three as for every other number here, and all of them are published.

**What the workstation's figure leaves out is said beside it.** Its plug is behind the UPS, so the UPS's own loss is not in the number.

**What is published is kilowatt-hours for a million output tokens**, with the model and the load it was measured at. Money comes after it, from a public tariff named with its date and its link, so that a reader can put in their own.

## Consequences

- How accurate the plug's meter is, [Shelly's page on it](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Switch) does not say, and we could not open a page on this very plug when this was written. Nothing here measures it. Both figures of the check come from one plug, so the check catches a counter that lags and not a plug that is wrong throughout.
- Three percent is a choice: the 2.5 percent above, and a little room.
- With a slow counter most of the station's loads get no wall figure, because they last 240 seconds. The hour-long loads get one.
- An idle measurement is a window like any other: ten minutes may be too short, and it is then as long as the counter needs.

## Alternatives

- **The card's own draw, with a share added for the rest.** The share would be a guess, and it changes with the load.
- **The sum of the readings in place of the counter.** The plug sees every moment and the logger one in five seconds. The sum is kept as the check.
- **Subtracting the idle draw.** A machine bought for this work is on for it, and its owner pays for the idle draw too. Whoever wants the difference has both numbers.
- **A finished table takes a repeat's energy when the repeat ran as fast.** This was the first draft of this record. We tried it on five published tables of three series each, holding each series in turn against the other two. Of 288 levels, 97 lay between the other two, and none of the 15 tables passed whole. With 5 percent allowed on either side, 7 of the 15 did. Almost every honest repeat would be refused, and repeating until one passes would be choosing the result.

## How this is explained to a customer

"This is what the whole computer drew from the socket while this one model did this one kind of work, by a meter in front of it. We read the meter two ways, and if the two did not agree we gave no number. Multiply it by your own price for electricity. It is the energy alone: the machine and the people who run it cost extra."
