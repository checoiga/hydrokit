# hydrokit

Engineering calculations for **hydraulic systems and water treatment**, written
by a physicist who designs and installs water treatment and pumping systems.

It covers the questions that come up when a system is being designed or does
not work:

- Is this lab analysis consistent? Does the water scale or corrode?
- What does a well water need to become **drinking water** (filter, soften,
  chlorinate) or **purified water** (reverse osmosis)?
- How big is the softener, the filter, the carbon bed, the RO unit, the
  chlorine dosing and the contact tank?
- What pump does a well need to lift water to a tank or to feed sprinklers:
  total dynamic head, column and line pipes, laterals, motor and energy?
- What constant-pressure pump and drive does a house need for its bathrooms,
  kitchen, laundry and garden?
- How do I treat oily, sometimes acidic, machining wastewater so it can go to
  the sewer, and how much sludge and waste oil must be stored for collection?
- Where does this pump operate with this pipe? Two pumps in series or in
  parallel? At another speed? Will it cavitate at this altitude?
- How do I rinse greasy parts on a conveyor as well as a person with a
  pressure washer does?

> Status: active development (v0.11). Every model is tested against hand
> calculations, but always confirm a design with the equipment makers' data
> and with a test.

## Install

```bash
git clone https://github.com/checoiga/hydrokit.git
cd hydrokit
pip install -e ".[dev]"
pytest
```

No runtime dependencies: only the Python 3.11+ standard library.

## Use it in the browser

```bash
hydrokit gui
```

opens `http://localhost:8765` with one tab per calculator: home booster, well
pumping, water treatment, wastewater and spray rinse. Each tab has the inputs
on the left (units and help on every field, optional sections that switch on
and off, lists of pipes, pumps or spray bars) and the results on the right:
the key numbers as cards, warnings highlighted, and the full report. Results
update as you type; invalid values are marked next to the field. You can load
the examples, download your inputs as a TOML file for the command line, copy
the report or print it.

The server binds to 127.0.0.1 only and uses no external libraries or
internet: everything runs on your computer.

## What is inside

| Package | Contents |
|---|---|
| `hydrokit.water` | density, viscosity, vapour pressure of water, 0–100 °C |
| `hydrokit.hydraulics` | pipe and fitting losses (Darcy-Weisbach), pump curves, operating point against pipes and emitters, pumps in series/parallel, affinity laws, NPSH and altitude, power and motor size, heating |
| `hydrokit.treatment` | water analysis (ion balance, hardness, alkalinity, TDS), LSI/RSI and silica, softeners, reverse osmosis projection, media and carbon filters, chlorination, NOM-127-SSA1-2021 limits, treatment-train proposal |
| `hydrokit.pumping` | wells: drawdown from specific capacity, total dynamic head, column and line pipes (Hazen-Williams or Darcy), submergence and motor cooling checks, pump candidates against the system curve, motor service factor, energy per m³; sprinkler laterals with Christiansen's factor and the 20 % pressure rule |
| `hydrokit.building` | dwellings: fixture units (bathroom groups, half baths, kitchen, laundry), Hunter's peak demand, continuous flows (hose bibbs, irrigation), set point, pipe size, pump head and motor, VFD speed at peak and at one fixture, pressure-tank precharge, cistern volume |
| `hydrokit.wastewater` | machining effluents: equalisation cistern, oil separator (Stokes), neutralisation, coagulation + DAF, polishing, NOM-002-SEMARNAT-1996 check, waste-oil and sludge volumes and storage tanks |
| `hydrokit.spray` | application: spray nozzles, impact versus distance, rotary nozzles, cavity coverage, conveyor wash/rinse stations |

## Water treatment

```bash
hydrokit water report examples/water/hypothetical_well_potable.toml
hydrokit water report examples/water/hypothetical_well_purified.toml
hydrokit water chlorine --flow 10 --hours 18 --demand 0.8 --residual 1.0
```

The report checks the analysis (ion balance, measured versus calculated TDS),
computes the scaling indices, compares the raw water with the drinking-water
limits and proposes a treatment train in which **every step says why it is
there**:

- **Potable** (`purpose = "potable"`): raw well water made fit for human use
  and consumption. Iron/manganese → oxidation and catalytic filter;
  multimedia filter; softener on just the fraction of the flow needed to meet
  the hardness target after blending; reverse osmosis only on the fraction
  needed if TDS, sulfate or nitrate exceed the limit; chlorination sized from
  the dose, the product and a CT target.
- **Purified** (`purpose = "purified"`): filters, carbon, softening when
  hardness limits the recovery, reverse osmosis on the full flow, UV.

Example output for the hypothetical potable well (10 m³/h):

```
1. Pre-chlorination + catalytic filter — Fe 0.90 / Mn 0.20 mg/L above 0.3 / 0.15
2. Multimedia filter — Suspended solids and turbidity
3. Softener — Hardness 548 above 250 mg/L CaCO3
   - 59% of the flow (5.94 m³/h), blended with the rest; 34 ft³ resin, regenerates every 1.0 d
4. Chlorination — Free residual 1 mg/L (limits 0.2–1.5 mg/L, NOM-127-SSA1-2021)
   - dose 1.50 mg/L (estimated demand: run a jar test)
   - 2.08 L/day of sodium hypochlorite 13%, dosing pump ≈ 0.12 L/h neat
   - contact tank ≥ 8.33 m³ for CT 15 mg·min/L
```

Models used: Langelier/Ryznar indices; amorphous silica solubility
(Fournier); resin capacity versus salt dose; RO salt passage on the log-mean
feed concentration and concentrate scaling limits with and without
antiscalant; filter area from service rate; carbon volume from empty-bed
contact time; chlorine demand from Fe²⁺/Mn²⁺ stoichiometry; contact volume
from CT and a baffling factor.

Default limits come from NOM-127-SSA1-2021 (Mexico). Check the official text:
microbiological, metal and by-product limits also apply and are not covered.

## Well pumping and irrigation

```bash
hydrokit well report examples/pumping/well_to_tank.toml
hydrokit well report examples/pumping/well_to_sprinklers.toml
hydrokit well lateral --flow 20 --pressure 3 --count 10 --spacing 12
```

The report builds the total dynamic head from the pumping level (static level
plus drawdown), the lift to the discharge, column and line friction and the
pressure the discharge needs, then checks each candidate pump where its curve
meets the system curve:

```
Duty point: 300 L/min (5.00 L/s, 18.0 m³/h) at 67.9 m TDH

| static level | 40.0 |   | column friction | 3.6 |
| drawdown     |  3.3 |   | line friction   | 6.0 |
| elevation    | 15.0 |   | total           | 67.9 |

Recommended: submersible 7.5 HP — 345 L/min at 71.2 m, 6.98 kW from the line.
```

For irrigation the sprinklers set the flow: the pressure the field needs grows
with the square of the flow, so a stronger pump delivers more water at higher
sprinkler pressure rather than the same flow at more head.

## Constant-pressure systems for homes (VFD boosters)

```bash
hydrokit house demand --full 3 --half 1 --kitchens 1 --washers 1 --hose-bibbs 1
hydrokit house report examples/building/house_three_bathrooms.toml
```

Peak demand follows Hunter's method: each fixture gets water supply fixture
units (IPC Appendix E, Table E103.3(2), private occupancy: bathroom group 3.6,
water closet 2.2, lavatory 0.7, kitchen sink, dishwasher, clothes washer and
laundry sink 1.4 each), the total converts to a probable peak flow with Table
E103.3(3), and continuous demands such as hose bibbs (5 gpm each) and
irrigation are added on top. Then:

```
19.3 wsfu → 73 L/min + 1 hose bibb 19 L/min = 92 L/min
Set point = 1.4 bar at the shower + 6.5 m + friction + equipment = 2.67 bar
Duty 92 L/min at 27.7 m → 1.5 HP; drive at 86 % speed at peak, 70 % for one fixture
```

Local codes may use their own fixture tables (for example "unidades mueble"
in Mexican municipal regulations); custom weights can be passed in.

## Machining wastewater to the sewer

```bash
hydrokit wastewater report examples/wastewater/machining_shop.toml --strict
```

From the wastewater cistern to the sludge tanks:

1. **Equalisation cistern** so the plant runs at a steady rate:
   V = Q·(1 − h_inflow / h_treatment) plus a margin.
2. **Oil separator** sized by Stokes' law for the design droplet
   (60 µm coalescing plates, 150 µm gravity/API): area = F·Q / v.
3. **Neutralisation** of acid wastes from the titrated acidity
   (1 meq takes 40 mg NaOH).
4. **Coagulation + dissolved air flotation** for emulsified cutting fluids;
   chemical sludge from the hydroxide stoichiometry (FeCl3 → 0.66 kg Fe(OH)3/kg).
5. **Polishing** (organoclay, second DAF or ultrafiltration) when the oil
   left after flotation would exceed the limit — the report says how much
   removal is missing.
6. **Discharge** checked against NOM-002-SEMARNAT-1996 (fats and oils
   50 mg/L monthly average, pH 5.5–10, 40 °C, metals; TSS and BOD from the
   local discharge conditions).
7. **Residues**: waste oil and sludge (float or dewatered) per day, and the
   tanks needed between collections by the authorised contractor.

Doses and removal efficiencies are inputs from jar tests and equipment data;
the defaults are typical values.

## Hydraulics

```bash
hydrokit pump npsh --altitude 1600 --static -3 --loss 0.8 --temp 25 --npshr 4
```

```python
from hydrokit.hydraulics import pumps
from hydrokit.hydraulics.pipes import Pipe

a = pumps.PumpCurve.from_head("pump A", [(0, 60), (100, 50), (200, 25)])
two = pumps.in_parallel("2 × A", a, a)
slow = pumps.affinity(a, 0.8)          # 80 % speed with a variable drive
```

## Application: spray washing and rinsing of parts

```bash
hydrokit spray compare examples/spray/*.toml
hydrokit spray station examples/spray/panel_rinse_multistage_turbo.toml
hydrokit spray impact turbo:030:20 --pressure 15 --distances 10 25 50
```

### Example: three ways to rinse the same hypothetical part

All three examples rinse the same made-up plastic part (1 m tall, 30 × 25 cm
pockets, max 40 °C so no hot water) that a person cleans today with a
1600 psi (110 bar) electric pressure washer with the lance tip about 2 m from
the part:

| design | nozzles | nozzle bar | motor HP | energy kJ/m² | peak on face, bar | peak at pocket bottom, bar |
|---|---|---|---|---|---|---|
| Plunger pump + 26 high-pressure fans, fixed bars | 26 | 46 | 7.5 | 121 | 0.011 | 0.002 |
| Multistage centrifugal (RO type) + 16 rotary, oscillating | 16 | 20 | 5 | 54 | 0.84 | 0.15 |
| Plunger pump + 16 rotary nozzles, oscillating | 16 | 120 | 15 | 321 | 2.29 | 0.37 |
| *Manual lance, 25° at 2 m* | 1 | 110 | — | 52 | 0.0014 | — |

What it shows:

- **Distance beats pressure.** A fan spreads its force over an area that grows
  with the square of the distance: the same lance hits almost 180 times harder
  at 15 cm than at 2 m. A 110 bar lance held that far delivers only a few
  thousandths of a bar on the part; the degreaser does most of the work and
  the lance mostly rinses.
- So matching the lance is about geometry and water, not pressure: nozzles
  close to the part, tilted to reach pocket walls, with enough flow.
- Many fixed fans dilute the flow: even a 150 bar plunger pump ends at 46 bar.
- Few rotary nozzles on oscillating bars, close to the part, concentrate the
  flow like a lance does and reach the pocket walls with ±35° tilts.
- With that layout a multistage centrifugal pump, running near the top of its
  curve at ~20 bar with a third of the motor, hits even the pocket bottom
  harder than the distant lance hits the face. A high-pressure plunger pump is
  not needed for this part.

### Rinse designer: from the manual method to the automatic station

Describe the job and how it is done by hand; hydrokit chooses the rest.

```toml
[part]
height_m = 1.0
conveyor_speed_m_min = 1.5

[bars]
distance_min_m = 0.5    # bar to the part face (sets the nozzle spacing)
sides = 1               # front only
max_bars = 4            # jet directions
pipes_per_side = 2      # rigid pipes that carry them

[manual_reference]      # 1600 psi washer, lance 2 m from the part
pressure_bar = 110
flow_lpm = 5.7
seconds_per_part = 60
area_m2 = 1.2
distance_m = 2.0

[cavity]                # optional
width_m = 0.30
depth_m = 0.25
```

```bash
hydrokit spray design examples/rinse_design/pallet_both_sides_with_pocket.toml --station-out my_station.toml
```

It tries the usual quick-connect flat-fan tips (15° yellow, 25° green, 40°
white, 65° black) — and rotary nozzles too if `rotary = true` (off by default,
for when they are hard to get) — on fixed and on oscillating bars, at
every stock size and pressure up to the pump limit, and keeps the layout with
the least power (then the least water) that meets every rule. You can
narrow the choice to what your supplier has: `nozzle_types` ("flat" for any
conventional tip, "15"/"25"/"40"/"65" for one angle, "rotary"), `size` (one tip
size) and `bar_mode` ("fixed" or "oscillating"). Everything is recalculated for
that choice and hydrokit's own recommendation is still shown next to it, with a
table of the other sizes of the chosen nozzle at the design pressure. In the
browser these are the menus under **Nozzles** in the Rinse designer tab.

Rules:

* water dose per face ≥ the manual dose (L/m²) × `dose_factor`;
* nozzle spacing set at the nearest distance, 30 % overlap;
* peak impact at the farthest surface and the pocket bottom ≥ the hand lance's
  peak × `impact_factor` (1 by default: in field tests low-pressure sprays did
  not remove thick grease that the lance removed). Calibrate it: find the
  farthest distance at which the lance still cleans and enter that as the
  lance distance; the pump needed changes a lot with it;
* pocket walls and bottom reached: bars tilted along travel and along the bar,
  with the smallest tilt that works;
* no more than `max_overspray` (10 %) of the water may land outside the part:
  end fans finish at the part edges and jets tilted along the pipe aim inside;
* with a pocket, the farthest surface is its bottom: the bar-to-face distance
  plus the pocket depth (no separate input needed);
* rigid, fixed bars by default, and no more than `max_bars` in total (4 by
  default, in `[bars]`); with two bars per side they are tilted against and
  with travel, and the fan opens along the bar to reach the pocket's end walls;
* oscillating bars only if `bar_mode` allows them and the drive needs ≤ 30
  strokes/min;
* bars and supply pipe sized for ≤ 5 % flow difference and ≤ 3 m/s.

The answer lists the nozzle code and quantity, nozzles per bar, the angle of
each bar, the bar and supply pipe sizes, and **the pump flow and pressure to
take to the supplier**, with the other options it considered. The chosen layout
is also written as a station file so it can be fine-tuned bar by bar. In the
browser, use the **Rinse designer** tab.

### Field calibration: how hard the jet must hit

The force the rinse needs comes from a test with the hand pressure washer on
the dirtiest part, after the normal degreaser soak:

1. **Lance test.** With the usual tip (e.g. red 0°), find the farthest distance
   at which it still cleans and the distance at which it leaves grease. Enter
   them as `distance_m` and `fails_at_m` in `[manual_reference]`, with the
   washer's flow and pressure. The design has to hit at least as hard as the
   lance at the distance that cleaned.
2. **Second test, another tip at short range** (e.g. a 65° tip that gives
   about 17 bar at the washer's flow). Find the farthest distance at which it
   still cleans and enter it in `[calibration_test]`. Both tests mark the same
   threshold, so hydrokit solves the one unknown of the impact model: how fast
   the jet loses force in air, F(x) = F₀·e^(−x/λ).

Without the second test λ is assumed (3 m), and the pump can come out 2–3
times too big or too small: with a 0° tip at 2.5 m most of the lance's force
depends on λ. A "0°" jet is modelled as a 3° cone, a fan as a sheet 3° thick.

### Nozzle lines

The designer compares three flat-spray lines (module `hydrokit.spray.lines`):

| Line | Angles | Pressure | Ordering code |
|---|---|---|---|
| Quick-connect pressure-washer tips | 15° yellow, 25° green, 40° white, 65° black | 3–345 bar | `25030` |
| Spraying Systems VeeJet H-VV / H-U | 15°–110° | 1.4–35 bar | `1/4 H-VV 2506`, `1/4 H-U 6525` |
| Spraying Systems WashJet MEG | 5°–65° | 20–275 bar | `1/4 MEG 1504` |

All sizes share one unit: the pressure-washer size (gpm at 4000 psi), which is
10 × the gpm at 40 psi that Spraying Systems uses as capacity size, so tip
25030, VeeJet 2503 and MEG 2503 pass the same flow. Flow follows Q ∝ √P.
Angles, sizes and pressure ranges come from Spraying Systems Catalog 75; not
every angle is made in every size, so check before ordering. Choose a line,
an angle or a size in the Nozzles menus and everything is recalculated, with
hydrokit's own recommendation shown next to your choice. Station files accept
`vj:65:25` and `meg:15:4`.

`impact_safety_pct` (GUI: *Safety margin on jet force*) adds a margin of error
on the force rule: 10 means the jets must hit 10 % harder than the hand lance at
the farthest surface. The results show the force reached against the lance in
%; it is often above the asked margin because tip sizes come in steps.
`impact_max_pct` (GUI: *Maximum margin on jet force*) caps it: 30 means at most
30 % harder than the lance, so the design does not go far above what is needed.
If no tip size lands inside the window, the closest layout above the minimum is
shown with a note. 0 = no upper limit.

By default the nozzle pressure is at least 10 bar (`min_nozzle_pressure_bar`):
the impact model alone would accept large low-pressure fans, but slow drops did
not lift thick grease in field tests.

### Force at the weakest point of the spray

A flat fan does not hit evenly: at an angle θ from its centre line the water
travels d / cos θ, the sheet is wider and thicker and it lands at a slant, so
the normal impact falls as cos⁴θ toward the edge (16 % of the centre value
at the edge of a 110° fan, 81 % for 40°, 97 % for 15°). The designer builds
the impact profile over the whole height of the part, adds the fans of one
row where they overlap, and requires the force target at the weakest point,
on the farthest surface and at the bottom of the pocket. The top and bottom
edges of the part get the edge of one fan only.

The sheet thickness (5°) is calibrated so the model's impact at 30 cm matches
the unit impact per square inch that Spraying Systems publishes for flat fans
(30 % of the total at 15°, 18 % at 25°, 12 % at 40°, 7 % at 65°, 5 % at 80°).
`max_fan_distance_m` (0.5 m by default) limits the path from a nozzle to the
edge of its fan: the manufacturer gives 15–20 cm as ideal for cleaning and
publishes impact at 30 cm; farther out the sheet breaks into drops. Calibrate
the air loss for fans with the second field test.

### Conveyor speed from the hand rinse

Leave `conveyor_speed_m_min` empty or `"auto"` and hydrokit suggests it: each
part must stay under the spray at least the hand rinse time that works plus
`rinse_time_margin_pct` (25 % by default), so speed = part length ÷ (hand
seconds × 1.25). The part length along travel is `part.length_m`, or the
hand-rinsed area divided by the height. If you give a speed, the report says
whether it is too fast.

### What you give, what hydrokit solves

Give the part (height, width along travel), the pocket (width and depth) and
the hand rinse that works. Leave the pipe distance empty and hydrokit finds it
with the search below, together with the number of pipes and jet directions,
the nozzles, the pressure, the conveyor speed and the pump. In the GUI the
**Optimizador** button runs the search again after you change any input, and
writes what it found into the form; type a distance yourself to try it.

`pump.pumps = "per_pipe"` gives each rigid pipe its own pump at the same
pressure, the flow split between them: smaller pumps instead of one big one.
The search then minimises the size of each pump.

### Nozzles matched to the pump

A multistage pump without a speed drive does not run at the duty you asked
for: it settles where its curve meets the nozzles. With `match_pump = true`
(the default) hydrokit tries every Altamira model, smallest motor first, and
for each the tip sizes of the chosen line and angle. It keeps the pump and tip
size whose real operating point puts the nozzles inside their datasheet
pressure range (and above the minimum), the force at the weakest point inside
your window and the dose met, without overloading the motor; among equal
motors, the one nearest its best-efficiency flow.

### Smallest pump search: where to put the pipes

The designer tries every nozzle line, angle, tip size and pressure for one pipe
position. `hydrokit spray optimize brief.toml` (GUI: *Search for the smallest
pump*) also moves the pipes and changes how many there are, and keeps the
layout with the least pump shaft power that meets every rule:

- the distance range (default 8–35 cm to the nearest face) is cut into zones;
- each zone gets random starts (Monte Carlo), then a compass search walks
  downhill: one step each way on distance, pipes and jet directions, move to
  the best, halve the step when nothing improves (stops below 0.5 cm). It is
  gradient descent without derivatives: the power jumps in steps because tip
  sizes and nozzle counts are discrete, so its gradient is zero or does not
  exist;
- the best of all zones is the answer, with the best of each zone in a table.

It finds good local minima, not a proof of the global one: change `--seed`
or add zones to check that the result holds. About 60 layouts, 2–4 minutes.

```toml
[search]            # optional, read by `spray optimize` and the GUI
distance_from_m = 0.08
distance_to_m = 0.35
zones = 4
seed = 1
```

### Pump catalog: real models for the duty point

`hydrokit.catalogs.altamira_tx` holds the 167 models of the Altamira Serie TX
vertical multistage pumps (T0.6X to T41X, 12–3000 L/min, up to about 24 bar,
0.5–100 HP), read from the manufacturer's public datasheet: head at the
best-efficiency flow and shut-off pressure of every model, from which each
curve is rebuilt. The rinse designer and the pump-sizing mode list the models
whose curve passes above the duty point, smallest motor first, and where each
will really run with fixed nozzles (always a bit above the duty: trim with a
variable-speed drive or a bypass). When no model reaches the duty, the report
says a plunger pump is needed. Confirm the choice with the manufacturer.

`hydrokit.catalogs.comet` holds 176 Comet positive-displacement pumps from the
public datasheets on cometdemexico.mx: plunger pumps (AXD, AXS, BXD, FWS2, FWD2,
LW, LWS, LWD, LWD-K, RWS, TW, TWN, TWS up to 700 bar, VRX, ZWD and the MTP RW
motor pumps), YA piston pumps and membrane pumps (P 48, BP 60 K, APS, IDS, up
to 259 L/min). Plunger pumps are stored at their rated point; membrane and YA
pumps keep their datasheet curve (flow and power at each pressure).
`comet.select(flow, pressure)` finds the pumps that give the duty alone or up to
four in parallel, slowed down to the exact flow with pulleys or a
variable-speed drive (flow ∝ speed), fewest pumps and least power first.
Gasoline-engine models are left out unless `include_gas=True`. Two datasheet
figures that cannot be right are corrected and flagged (RWS 5035 E power,
ZWD 3040 G pressure). The rinse designer, the pump-sizing report and the GUI
show the best Comet choice next to the Altamira one.

**Pump type.** `pump_type = "auto"` (the default, in `[pump]`) lets hydrokit
pick between a multistage centrifugal pump and a positive-displacement pump
(piston, plunger or membrane): the one that fits with less power, counting each
extra pump in parallel as 15 % more. Set `"multistage"` or `"piston"` to choose
by hand; the other kind is always shown as the alternative.

### Size the pump: flow and pressure to ask for

When the pump is not chosen yet, set the pressure you want at the nozzles and
hydrokit returns the duty point to take to suppliers: total flow of all nozzles,
pressure at the pump outlet (nozzle pressure + drop along the bars + pipe
losses + static), a margin (10 % by default), motor size and the kind of pump
that fits that pressure.

```toml
[pump]
kind = "design"
nozzle_pressure_bar = 20
margin = 0.10
efficiency = 0.6        # only for the motor estimate
```

```bash
hydrokit spray station examples/spray/panel_rinse_design_pump.toml
```

Once you have a candidate, switch `kind` to `"curve"` (centrifugal, with its
curve points) or `"plunger"` and run it again to check the real operating point.
In the browser, this is the default in the Spray tab ("calculate the pump I need").

### Spray bars: length and pipe diameter

The bar length follows from the part height: the nozzles needed to cover it,
their spacing, and an allowance at each end. The pipe diameter is solved
nozzle by nozzle: friction lowers the pressure towards the far end, the
velocity drop after each outlet gives some of it back, and each nozzle sprays
Q = K·√p at its own pressure. The tool picks the smallest standard pipe
(schedule 40 or 80, 1/2" minimum for stiffness) that keeps the flow
difference between nozzles within 5 % and the inlet velocity under 5 m/s,
for end- or centre-fed bars, and checks a bar you already have.

```bash
hydrokit spray manifold --nozzle iso:08 --pressure 3 --count 12 --spacing 0.1
# Bar pipe: 1/2" schedule 40 (15.8 mm), end-fed
# Inlet 37.9 L/min at 3.2 m/s and 3.01 bar; 0.1% flow difference between nozzles
# Bar length: 120 cm including 5 cm at each end
```

### Cavities (pockets, cups, recesses)

A pocket is analysed in two sections through its axis: along the conveyor
travel and along the bar. Each spray is a fan of straight rays around its tilt;
the part motion (travel plane) and the overlapping nozzles (bar plane) supply
every entry point across the opening. For each wall and the bottom the tool
reports the fraction reached, the longest nozzle-to-surface path, the peak
impact there and the mean angle of incidence. Rays hitting a surface at more
than 75° from its normal only graze it and are not counted.

Useful rule: a tilt β reaches a wall all the way to the bottom corner only if
tan β ≤ W/h. The tool suggests ±70 % of that angle.

### Station file format

```toml
name = "My station"

[part]
coverage_m = 1.0            # height the bars must cover
conveyor_speed_m_min = 1.5
pitch_m = 1.5               # optional, for parts per hour
max_temperature_c = 40      # optional: plastic parts that deform

[manual_reference]          # optional
pressure_bar = 130
flow_lpm = 7.5
seconds_per_part = 60
area_m2 = 1.2
spray_angle_deg = 25        # lance nozzle
distance_m = 0.15           # lance distance to the part

[[bars]]                    # one table per spray bar
label = "front"
face = "front"
nozzle = "hp:40010"         # hp:CODE | iso:SIZE[:ANGLE] | orifice:MM:ANGLE | measured:LPM:BAR:ANGLE
distance_m = 0.25
tilt_deg = 0                # along travel, + = aimed downstream
cross_tilt_deg = 0          # along the bar, for pocket walls facing the bar ends
overlap = 0.3               # or count = N to fix the number of nozzles
oscillating = false         # true: the bar sweeps the gaps between nozzles
feed = "end"                # bar pipe fed at "end" or "center"
schedule = "40"             # "40" or "80"
# bar_diameter_mm = 15.8    # give it to check an existing bar

[pump]
kind = "plunger"            # or "curve" with points_lpm_bar / points_lpm_m
flow_lpm = 40
max_pressure_bar = 150
efficiency = 0.85

[pipe]                      # optional
length_m = 8
diameter_mm = 19
material = "stainless"      # pvc | stainless | galvanized | rubber_hose
fittings_k = 6.0
rated_pressure_bar = 250

[cavity]                    # optional: a pocket to check
width_m = 0.30
depth_m = 0.25

[heating]                   # optional, only for parts that tolerate heat
target_c = 55
supply_c = 20
makeup_fraction = 0.1
```


Known limitations of the spray models: impact assumes geometric spreading only
(values beyond 40–50 cm are rough, and far from the nozzle a jet breaks into
droplets); jet divergence and fan thickness are typical values to calibrate;
cavities are rectangular sections; rotary nozzles made for pressure washers
need a minimum pressure to spin.

## Roadmap

- [x] Well pumping: TDH, drawdown, pump candidates, irrigation laterals
- [x] Constant-pressure VFD systems for homes from fixture counts
- [ ] Hydropneumatic (pressure tank, on/off) systems and multi-pump booster sets
- [ ] Solar pumping: PV array sizing for a pump and a daily volume
- [ ] Pipe networks with loops (Hardy-Cross / Newton) and water hammer
- [ ] pH adjustment, fluoride and arsenic removal, UV dose
- [x] Machining wastewater: oil separation, neutralisation, DAF, sludge storage
- [ ] Metal precipitation (hydroxide solubility versus pH) and wash-water recirculation
- [ ] Spray: exposure time per point, air drag in the impact model
- [ ] Spanish report output and PDF datasheets

## Data and privacy

The repository contains only made-up examples. Keep real customer data,
drawings and prices outside the project folder.

## License

Apache License 2.0. See [LICENSE](LICENSE).
