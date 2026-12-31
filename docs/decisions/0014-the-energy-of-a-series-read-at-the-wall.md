# 14. The energy of a series, read at the wall

- Status: accepted
- Date: 2026-12-31

This record was committed before the first series that ran with the plug logger, and before the logger had read a real plug.

## Context

A price per call from a machine of one's own needs the energy the whole machine took, not the GPU alone. The card reports its own draw, and that is in every series, but the processor, the memory, the fans and the power supply's loss are not in it. On the Mac there is no such figure at all.

Each machine now has a Shelly plug in front of it and nothing else behind that plug. `power/shelly_log.py` reads both every five seconds. The plug gives its power at the moment of a reading, and a counter of the energy it has let through.

Two things could make a wrong number look like a right one. Shelly's documentation does not say how often the counter moves: if it moves once a minute, a series of 40 minutes can be off by up to 2.5 percent at its ends. And the finished tables were measured before the plugs were there, so their power would come from a repeat, which may not have run as the first series did.

## Decision

**The energy of a series is the difference of the plug's own counter between its start and its end**, with the difference of the two machines' clocks taken off (`shelly_log.py --energy`). The machine's idle draw is in it. The idle draw is measured by itself, with no series and no model server, and stands beside it. It is not subtracted.

**The counter is checked against the power.** The same energy is worked out a second time, from the power of each reading. When the two are more than 3 percent of the counter's figure apart, no number is given: `--energy` refuses. If the counter turns out to move so seldom that a series cannot pass, the series is made longer. The threshold stays.

**A series that ran without the logger has no wall figure**, and none is worked out for it later from another day's draw.

**A repeat gives a finished table its power only if it ran as fast as the table says.** At every level both have, its output tokens a second must lie between the lowest and the highest of the table's own series. If one level does not, the repeat keeps its power for itself, and the table gets none. The table names the date of the repeat its power came from.

**What the workstation's figure leaves out is said beside it.** Its plug is behind the UPS, so the UPS's own loss is not in the number.

**What is published is kilowatt-hours for a million output tokens.** Money comes after it, from a public tariff named with its date and its link, so that a reader can put in their own.

## Consequences

- The plug's accuracy is not in its documentation, and nothing here measures it. Both figures of the check come from one plug, so the check catches a counter that lags and not a plug that is wrong throughout.
- Three percent is a choice: the 2.5 percent above, and room for the two readings at the ends that the sum of the powers leaves out.
- A repeat a little faster or slower than three earlier series is refused, even where its power would have been much the same. That costs a repeat, not a wrong table.
- An idle measurement of ten minutes may be too short for a slow counter. It is then as long as the check needs.

## Alternatives

- **The card's own draw, with a share added for the rest.** The share would be a guess, and it changes with the load.
- **The sum of the readings in place of the counter.** The plug sees every moment and the logger one in five seconds. The sum is kept as the check.
- **Subtracting the idle draw.** A machine bought for this work is on for it, and its owner pays for the idle draw too. Whoever wants the difference has both numbers.

## How this is explained to a customer

"This is what the whole computer drew from the socket while it did this work, by a meter in front of it. We read the meter two ways, and if the two did not agree we gave no number. Multiply it by your own price for electricity. It is the energy alone: the machine and the people who run it cost extra."
