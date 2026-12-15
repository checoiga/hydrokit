# spraywash

Design calculations for industrial **spray washing and rinsing of greasy parts**:
trays, crates, panels, machined parts and anything else that today is cleaned by a
person with a pressure washer and that you want to move onto a conveyor with fixed
spray bars.

It answers the questions that come up when a wash line is being built or does not
work:

- How much water does each nozzle pass, and at what pressure?
- How many nozzles does a bar need to cover the part, and how far apart?
- Where does my pump actually operate with these nozzles and this pipe?
- Does the automatic station clean as hard as the person with the lance did?
- Do the jets reach every wall and the bottom of a pocket or cup, and how hard
  do they hit there?
- Flat fans or rotary (turbo) nozzles? Fixed or oscillating bars?
- Which pump type: plunger, multistage centrifugal or peripheral?
- What motor does it need, and is hot water allowed for this part?

> Status: early development (v0.1). Calculations are tested against hand
> calculations, but always confirm a design with a test on real parts.

## Install

```bash
git clone https://github.com/<your-user>/spraywash.git
cd spraywash
pip install -e ".[dev]"
pytest
```

No runtime dependencies: only the Python 3.11+ standard library.

## Quick start

Evaluate a station described in a TOML file:

```bash
spraywash station examples/panel_rinse_multistage_turbo.toml
spraywash station examples/panel_rinse_plunger_turbo_oscillating.toml
```

Compare several designs side by side:

```bash
spraywash compare examples/*.toml
```

Check one nozzle, or how its impact falls with distance:

```bash
spraywash nozzle hp:25030 --pressure 100
spraywash impact turbo:030:20 --pressure 15 --distances 10 25 50
```

### Example: three ways to rinse the same hypothetical part

All three examples rinse the same made-up plastic part (1 m tall, 30 × 25 cm
pockets, max 40 °C so no hot water) that a person cleans today with a
1600 psi (110 bar) electric pressure washer, standing about 2 m away with the
lance tip about 1.5 m from the part:

| design | nozzles | nozzle bar | motor HP | energy kJ/m² | peak on face, bar | peak at pocket bottom, bar |
|---|---|---|---|---|---|---|
| Plunger pump + 26 high-pressure fans, fixed bars | 26 | 46 | 7.5 | 121 | 0.011 | 0.002 |
| Multistage centrifugal (RO type) + 16 rotary, oscillating | 16 | 20 | 5 | 54 | 0.84 | 0.15 |
| Plunger pump + 16 rotary nozzles, oscillating | 16 | 120 | 15 | 321 | 2.29 | 0.37 |
| *Manual lance, 25° at 1.5 m* | 1 | 110 | — | 52 | 0.003 | — |

What it shows:

- **Distance beats pressure.** A fan spreads its force over an area that grows
  with the square of the distance: the same lance hits 100 times harder at
  15 cm than at 1.5 m. A 110 bar lance held that far delivers only a few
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

## Cavities (pockets, cups, recesses)

A pocket is analysed in two sections through its axis: along the conveyor
travel and along the bar. Each spray is a fan of straight rays around its tilt;
the part motion (travel plane) and the overlapping nozzles (bar plane) supply
every entry point across the opening. For each wall and the bottom the tool
reports the fraction reached, the longest nozzle-to-surface path, the peak
impact there and the mean angle of incidence. Rays hitting a surface at more
than 75° from its normal only graze it and are not counted.

Useful rule: a tilt β reaches a wall all the way to the bottom corner only if
tan β ≤ W/h. The tool suggests ±70 % of that angle.

## Physics used

| Topic | Model |
|---|---|
| Nozzle flow | Q = K·√Δp, from one catalogue or measured point |
| Nozzle codes | ISO 10625 agricultural sizes; pressure-washer 5-digit codes (angle + size = gal/min at 4000 psi) |
| Jet | v = Cv·√(2Δp/ρ); impact F = ρ·Q·v at the nozzle exit |
| Impact vs distance | F spread over the struck area: fan sheet (spray angle × thickness angle), cone, or a slowly diverging round jet for solid-stream and rotary nozzles |
| Footprint | w = 2·d·tan(θ/2), with d/cos(tilt) for tilted nozzles |
| Cavities | 2D ray geometry in the travel and bar planes, grazing cut-off |
| Pipes | Darcy-Weisbach, Swamee-Jain friction factor, Vogel viscosity, fitting K values |
| Pumps | Centrifugal/peripheral curves (bar or m of head) against the system curve; plunger pumps with unloader |
| Power | Δp·Q, pump efficiency, standard motor sizes with a service factor |
| Heat | ṁ·cp·ΔT, once-through versus recirculation with make-up water |

Known limitations and assumptions:

- Impact assumes the jet only spreads geometrically; air drag and break-up
  change it beyond 40–50 cm. Far from the nozzle a jet becomes droplets, which
  clean by individual droplet impacts that an average pressure does not
  capture, so compare long-distance manual washing with care and confirm with
  a test.
- Rotary (turbo) nozzles made for pressure washers need a minimum pressure
  and flow to spin; check the maker's data before using them at 10–20 bar, or
  use 0°/15° nozzles on oscillating bars instead.
- Jet divergence (1° half-angle) and fan thickness (3°) are typical values
  that change the peak impact a lot: calibrate them with a test.
- Fan footprints are treated as uniform; cavities as rectangular sections.
- Oscillating bars are assumed to sweep their full nozzle spacing.

## Station file format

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

## Roadmap

- [x] Rotary (turbo) nozzles and impact versus distance
- [x] Coverage of cavities and oscillating bars
- [ ] Exposure time per point: conveyor speed, oscillation frequency and rotor speed
- [ ] Air drag and jet break-up in the impact model
- [ ] Wash-tank sizing, oil skimming and filtration of the recirculated water
- [ ] Air-knife drying after the rinse
- [ ] Pump and nozzle catalogues as data files
- [ ] Spanish report output and PDF datasheet

## Data and privacy

The repository contains only made-up examples. Keep real customer data,
drawings and prices outside the project folder altogether (a `private/`
folder is also ignored by Git as a safety net, but tools working inside the
folder can still read it).

## License

Apache License 2.0. See [LICENSE](LICENSE).
