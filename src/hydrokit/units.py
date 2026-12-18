"""Unit constants. The network works in SI: metres of head, litres per second."""

PA_PER_BAR = 1.0e5
KW_PER_HP = 0.7457
WATER_DENSITY = 998.0  # kg/m3 near 20 °C
G = 9.80665  # m/s2
SECONDS_PER_DAY = 86400.0


def lps_to_m3s(q_lps: float) -> float:
    return q_lps / 1000.0


def lpm_to_lps(q_lpm: float) -> float:
    return q_lpm / 60.0


def head_m_to_bar(head_m: float, density: float = WATER_DENSITY) -> float:
    return density * G * head_m / PA_PER_BAR


def hydraulic_power_kw(flow_lps: float, head_m: float) -> float:
    """ρ·g·Q·H."""
    return WATER_DENSITY * G * flow_lps / 1000.0 * head_m / 1000.0
