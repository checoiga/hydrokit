# hydrokit

Simulate how a city gets its water: wells and a dam, the treatment that protects the installation, elevated tanks, and the pipe network that has to keep pressure at every street, hour after hour.

The goal is ambitious. It starts with a town of 50,000 people and grows, stage by stage, to a metropolis of 30 million. Every city is made up and generated from a seed: the ground, the streets, the people, the aquifer and the water quality. No real city, utility or customer data is used.

Python 3.11+, standard library only.

## Install and run

```
python -m pip install .
hydrokit design   --population 50000 --seed 1          # generate and size the system
hydrokit simulate --population 50000 --seed 1 --hours 48 --out report.md
hydrokit pumps --flow 40 --head 120                     # well pumps for a duty
hydrokit pumps --flow 30 --head 40 --kind booster       # booster pumps
```

Tests: `python -m pip install ".[dev]"` then `pytest -q`.

## What happens

1. **The city.** The population and the density set the size of a square street grid; the block length sets the spacing of the junctions. The ground rises along a random direction and over a random hill. People live denser towards the centre, and every junction gets its share of the population and of the water.
2. **Demand.** Each person uses 200 L/day. A quarter of what is produced is lost to leaks. The max day is 1.3 × the average day, and a 24-hour pattern gives a morning and an evening peak. Pressure must stay between 15 and 50 m at every junction. These are made-up defaults, all in `Criteria`.
3. **Sources.**
   - *Wells* around the edge of the city. Each well is modelled as aquifer level → drawdown (linear in the flow, set by its specific capacity) → submersible pump → column and connection pipe → street. The pump is the catalogue model that meets the duty with the least shaft power.
   - *A dam and a treatment plant.* The plant cleans a steady flow of dam water into a clear-water tank on high ground outside the city. A transmission main carries it to the grid by gravity. When the network cannot take the water, the tank fills and the plant has to hold back; the report counts that water.
4. **Storage.** Elevated tanks on the highest ground hold the regulation volume (the mass-curve method on the daily pattern) plus a 2-hour reserve, and they set the pressure.
5. **Pipe design.** The design runs in four steps:
   1. Diameters start from a flow tree (the shortest path from the sources) at 1 m/s.
   2. The steepest pipes are upsized until the peak hour, with the tanks at 30 %, keeps 15 m everywhere.
   3. Every tank must refill at night; the bottlenecks on its supply path are upsized until it does.
   4. A 48-hour simulation of the max day checks the balance between tanks and plant. When one tank runs dry while another stays full, or the plant spills, the bottlenecks between them are upsized. Each loop stops when it stops helping.
6. **Operation.** Well pumps run lead/lag on the lowest tank of the city: each switches on at its own low level and off when even the lowest tank is nearly full.
7. **Treatment that protects the installation.** For each raw water:

| Step | When (editable trigger) | Protects |
|---|---|---|
| Sand separator | sand > 5 mg/L | pump impellers, meters, valve seats |
| Coagulation, settling and filtration | turbidity > 5 NTU | everything downstream; lets chlorine work |
| Iron/manganese removal | Fe > 0.3 or Mn > 0.1 mg/L | deposits in mains, coloured water |
| Scale control | Langelier index > +0.3 at 30 °C | pumps, valves, small pipes |
| Corrosion control | Langelier index < −0.5 | metal mains, fittings, service lines |
| Chlorination | always | residual to the far end |

   Well water and dam water mix in the network in the proportion the simulation delivered, and the blend gets its own Langelier index.

## The hard part: the hydraulics

A city network is a looped graph with thousands of pipes, and the pressure at each street depends on all of them at once. `hydrokit.solver` uses the global gradient method. Each Newton step linearises every pipe (Hazen-Williams), pump (curve fitted to H = h₀ − r·Q²) and well (linear drawdown) and leaves one sparse, symmetric, positive-definite system for the heads. That system is solved with conjugate gradients in pure Python.

The solver also handles status changes:

- pumps that would run backwards close, and they reopen when the head falls below their shut-off;
- check valves close the same way;
- a full tank may only give water and an empty one may only take it;
- junctions cut off by closed links are reported instead of breaking the solve.

`hydrokit.simulate` chains these snapshots every 15 minutes: tank levels integrate their net inflow and pumps follow their level controls.

## Example: 50,000 people, seed 1, max day, 48 h

| | |
|---|---|
| Network | 169 junctions, 65 km of pipe (53 km at 100 mm, trunk mains up to 400 mm) |
| Sources | 4 wells of 35 L/s (KOR40, 75–100 HP) + 80 L/s plant |
| Storage | 2 elevated tanks of 2,100 m³, plant tank 1,150 m³ |
| Supply guarantee | 100 % of person-hours at ≥ 15 m |
| Energy | 0.26 kWh/m³ |
| Highest pressure | 70 m at night on the low side: this city needs pressure zones (stage 4) |

Other seeds give 99.9–100 %. The reports say so when they fall short, and where.

## Pump and equipment catalogues

The catalogues come from Altamira's public datasheets; the PDFs are not in this repository. Curves were digitized from the datasheet charts and checked against the tables.

| Catalogue | Used for |
|---|---|
| KOR submersibles, 4"–10" (249 models, head and efficiency curves) | well pumps |
| TRUST submersible motors | the motor of each well pump (up to 50 HP; above that the report says to ask the supplier) |
| TX vertical multistage (167 models, head, efficiency and NPSH curves) | booster stations |
| LOTUS / PRISMA horizontal multistage, drives, precharged tanks | small boosters (later stages) |

## Checks (pytest, 30 tests)

- Continuity at every junction and head loss equal to the head drop in every pipe of a looped network.
- One gravity pipe against Hazen-Williams worked by hand.
- The pump operating point against its system curve; a pump facing more than its shut-off head closes; a check valve stops reverse flow; drawdown is linear in the flow.
- Tank level equals the integral of its net inflow; level controls cycle a pump.
- City generation is reproducible from the seed; demand adds up to population × use ÷ (1 − losses); sources cover the max day; every well pump reaches its duty head.
- The designed 20,000-person city meets 15 m at the peak hour and serves the max day (≥ 99 %).
- Pump choice gives the least shaft power; the treatment triggers; blending; chlorine decay.

## Stages

| Stage | Scale | What it adds |
|---|---|---|
| 1 (this one) | 50,000 | Solver, tanks, wells, plant, pipe design, max-day simulation, treatment triggers |
| 2 | 50,000 | Pressure-dependent demand (what people really get when pressure is low), leaks that grow with pressure, pump schedules by energy price |
| 3 | 50,000 | Water quality in the pipes: water age and chlorine transported through the network, booster chlorination |
| 4 | 500,000 | Pressure zones with reducing valves and booster stations (TX), district metered sectors |
| 5 | 5–30 million | Several dams and well fields, long aqueducts with lift stations, a faster solver (sparse factorisation, ordering), a skeleton network for the trunk mains |
| 6 | all | Resilience: main breaks, well outages, a drought that empties the dam, 30 years of growth |

A 150,000-person city (549 junctions, 10 wells, 6 tanks) designs in about 3.5 minutes and serves its max day at 100 %. The pure-Python solver is what limits the size, so the metropolis stages need the solver work of stage 5.

## License

Apache-2.0.
