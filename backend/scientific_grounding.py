"""Scientific Grounding and Entity Disambiguation Engine for Atlas AI.

Provides authoritative, physics-grounded references and entity disambiguation for
aerospace propulsion systems, distinguishing historical aerospace initiatives
(e.g., historical Project Orion nuclear pulse propulsion) from modern NASA programs
(NASA Orion MPCV) and internal user-uploaded synthetic documents.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# --------------------------------------------------------------------------- #
# Canonical Aerospace Propulsion Reference Knowledge
# --------------------------------------------------------------------------- #

HISTORICAL_PROJECT_ORION = {
    "entity_name": "Project Orion (Historical Aerospace)",
    "timeframe": "1958–1965",
    "organizations": ["General Atomics", "ARPA (DARPA)", "United States Air Force"],
    "key_scientists": ["Stanislaw Ulam", "Freeman Dyson", "Ted Taylor"],
    "propulsion_type": "Nuclear Pulse Propulsion (External Pulsed Nuclear)",
    "propulsion_physics": (
        "Historical Project Orion proposed using external nuclear pulse propulsion (NPP). "
        "Small, directional nuclear pulse units (shaped nuclear explosive charges surrounded by "
        "a propellant reaction mass, such as tungsten or plastic) are ejected sequentially behind "
        "the spacecraft at a rate of 1 to 4 detonations per second. When detonated, each unit creates "
        "an expanding high-density, high-velocity plasma wave that strikes a massive, heavily armored "
        "pusher plate at the rear of the vehicle. A two-stage shock-absorber system (gas-filled pneumatic "
        "pistons and toroidal dampers) smooths the sharp explosive impulses into a steady, survivable "
        "acceleration for the crew and payload."
    ),
    "performance_metrics": {
        "specific_impulse_isp": "2,000 to 10,000+ seconds (far higher than chemical 450s or solid-core nuclear thermal 900s)",
        "thrust": "Millions of pounds (sufficient to lift thousands of tons directly from ground to deep space)",
        "thrust_to_weight_ratio": "> 1 (high thrust combined with very high specific impulse)"
    },
    "key_distinctions": [
        "Project Orion was NOT electromagnetic propulsion (railguns, coilguns, mass drivers).",
        "Project Orion was NOT chemical rocket combustion.",
        "Project Orion was NOT electrostatic ion propulsion.",
        "Project Orion was NOT solid-core nuclear thermal propulsion (NERVA)."
    ]
}

PROPULSION_TAXONOMY = {
    "nuclear_pulse": {
        "name": "Nuclear Pulse Propulsion (NPP)",
        "mechanism": "External sequential detonation of nuclear pulse charges against a heavy pusher plate with shock absorbers.",
        "key_examples": ["Project Orion (1958–1965)", "Project Daedalus (fusion micro-explosions)"],
        "isp_range": "2,000 – 100,000 s",
        "thrust_type": "Extremely high pulse thrust"
    },
    "nuclear_thermal": {
        "name": "Nuclear Thermal Propulsion (NTP)",
        "mechanism": "A solid fission reactor core directly heats a low-molecular-weight propellant (liquid hydrogen) which expands through a de Laval nozzle.",
        "key_examples": ["NERVA", "Project Rover", "DRACO"],
        "isp_range": "800 – 1,000 s",
        "thrust_type": "Continuous high thrust"
    },
    "chemical_rocket": {
        "name": "Chemical Rocket Propulsion",
        "mechanism": "Exothermic redox combustion of fuel and oxidizer generating high-pressure gas expanded through a convergent-divergent nozzle.",
        "key_examples": ["SpaceX Raptor (methalox)", "Saturn V F-1 (kerolox)", "Space Shuttle RS-25 (hydrolox)"],
        "isp_range": "250 – 460 s",
        "thrust_type": "Continuous high thrust, limited by molecular chemical bond energies"
    },
    "ion_propulsion": {
        "name": "Electrostatic Ion Propulsion / Hall-Effect",
        "mechanism": "Propellant gas (xenon, krypton, argon) is ionized and positive ions are accelerated electrostatically through a grid potential or Hall-effect magnetic field.",
        "key_examples": ["Deep Space 1 (NSTAR)", "Dawn", "BepiColombo", "Starlink Hall thrusters"],
        "isp_range": "1,500 – 5,000 s",
        "thrust_type": "Continuous micro-to-millinewton thrust, low thrust-to-weight ratio"
    },
    "electromagnetic": {
        "name": "Electromagnetic Propulsion (Railguns / Mass Drivers / MPD)",
        "mechanism": "Lorentz forces (J x B) accelerate conductive projectiles, armatures, or ionized plasma using high electrical currents and magnetic fields.",
        "key_examples": ["Magnetoplasmadynamic (MPD) thrusters", "Pulsed inductive thrusters", "Mass drivers"],
        "isp_range": "1,500 – 10,000 s",
        "thrust_type": "Continuous or pulsed medium thrust requiring megawatt-scale electric power"
    }
}

# --------------------------------------------------------------------------- #
# Regex Patterns for Entity Disambiguation
# --------------------------------------------------------------------------- #

HISTORICAL_ORION_QUERY_RE = re.compile(
    r"\b(project\s+orion|orion\s+project)\b.*\b(propulsion|engine|thruster|nuclear|pulse|drive|how\s+did\s+it\s+work|technology|pusher\s+plate)\b"
    r"|\b(propulsion\s+(technology\s+)?(used\s+in|of)\s+(the\s+)?project\s+orion)\b"
    r"|\b(explain\s+(the\s+)?(primary\s+)?propulsion\s+(technology\s+)?(used\s+in|of)\s+project\s+orion)\b"
    r"|\b(how\s+was\s+project\s+orion\s+powered)\b"
    r"|\b(what\s+is\s+historical\s+project\s+orion)\b",
    re.IGNORECASE
)

PROPULSION_COMPARISON_RE = re.compile(
    r"\b(difference\s+between\s+nuclear\s+pulse\s+(propulsion\s+)?and\s+(conventional|chemical|nuclear\s+thermal))\b"
    r"|\b(compare\s+nuclear\s+pulse\s+and\s+(chemical|conventional|nuclear\s+thermal))\b"
    r"|\b(nuclear\s+pulse\s+propulsion\s+vs\s+(chemical|conventional|nuclear\s+thermal))\b",
    re.IGNORECASE
)

PROPULSION_GENERAL_RE = re.compile(
    r"\b(what\s+is\s+(nuclear\s+pulse\s+propulsion|nuclear\s+thermal\s+propulsion|ion\s+propulsion|chemical\s+rocket\s+propulsion|electromagnetic\s+propulsion))\b"
    r"|\b(explain\s+(nuclear\s+pulse\s+propulsion|nuclear\s+thermal\s+propulsion|ion\s+propulsion|chemical\s+rocket\s+propulsion|electromagnetic\s+propulsion))\b",
    re.IGNORECASE
)

EXPLICIT_USER_DOC_ORION_RE = re.compile(
    r"\b(in\s+(my|the|this)\s+(document|doc|file|upload|attachment|notes?|pdf|text))\b"
    r"|\b(according\s+to\s+(my|the|this)\s+(document|doc|file|upload))\b"
    r"|\b(atlas[_\s]orion\.txt|project[_\s]orion\.txt)\b"
    r"|\b(orion-8426|orion-9812)\b",
    re.IGNORECASE
)

# --------------------------------------------------------------------------- #
# Public Disambiguation & Response Functions
# --------------------------------------------------------------------------- #

def is_historical_orion_query(message: str) -> bool:
    """Check if query specifically asks about historical aerospace Project Orion."""
    msg = message.strip()
    return bool(HISTORICAL_ORION_QUERY_RE.search(msg)) and not bool(EXPLICIT_USER_DOC_ORION_RE.search(msg))


def is_scientific_propulsion_query(message: str) -> bool:
    """Check if query is asking about aerospace propulsion physics."""
    msg = message.strip()
    return bool(
        HISTORICAL_ORION_QUERY_RE.search(msg)
        or PROPULSION_COMPARISON_RE.search(msg)
        or PROPULSION_GENERAL_RE.search(msg)
    ) and not bool(EXPLICIT_USER_DOC_ORION_RE.search(msg))


def generate_historical_orion_explanation() -> str:
    """Return the authoritative, scientifically verified explanation of historical Project Orion."""
    orion = HISTORICAL_PROJECT_ORION
    return (
        f"### Historical Project Orion (1958–1965) — Propulsion Technology\n\n"
        f"The primary propulsion technology of historical **Project Orion** was **Nuclear Pulse Propulsion (NPP)**, "
        f"conceived by Stanislaw Ulam and developed by physicist Freeman Dyson and Ted Taylor at General Atomics.\n\n"
        f"#### 1. Operating Mechanism\n"
        f"- **External Nuclear Explosive Units:** The spacecraft would release shaped, directional nuclear pulse charges sequentially from its rear at intervals of 1 to 4 detonations per second.\n"
        f"- **Propellant Reaction Mass:** Each pulse unit contained a propellant material (such as tungsten or beryllium/plastic). When the nuclear device detonated, the propellant was vaporized into an ultra-high-velocity expanding plasma jet directed toward the spacecraft.\n"
        f"- **Pusher Plate:** The expanding plasma wave impacted a massive, heavily armored steel/aluminum **pusher plate** at the base of the vehicle, coating the plate with an ablative oil film to resist momentary thermal ablation.\n"
        f"- **Two-Stage Shock Absorbers:** Large pneumatic gas pistons and secondary toroidal dampers absorbed the violent, millisecond-scale explosive impulses and smoothed them into a steady, survivable 2g to 4g acceleration for the vehicle and crew.\n\n"
        f"#### 2. Key Scientific Performance\n"
        f"- **Specific Impulse (Isp):** ~2,000 to 10,000+ seconds (compared to ~450s for advanced chemical rockets and ~900s for solid-core nuclear thermal rockets like NERVA).\n"
        f"- **Thrust:** Millions of pounds, enabling interplanetary exploration with multi-thousand-ton spacecraft.\n\n"
        f"#### 3. Entity Disambiguation\n"
        f"- **Not Electromagnetic Propulsion:** Historical Project Orion did **not** use electromagnetic acceleration, coilguns, or railguns.\n"
        f"- **Not NASA's Modern Orion Capsule:** This historical 1950s initiative is completely distinct from NASA's modern **Orion Multi-Purpose Crew Vehicle (MPCV)** (which uses standard chemical/hypergolic thrusters launched on the SLS rocket).\n"
        f"- **Not Internal Test Files:** If your question relates to an uploaded document or internal dataset (such as an exoplanet probe or test file), please specify that document context."
    )


def generate_propulsion_comparison(message: str) -> str:
    """Generate a scientifically accurate comparison of aerospace propulsion systems."""
    return (
        "### Comparison: Nuclear Pulse Propulsion vs. Other Propulsion Systems\n\n"
        "| Propulsion Type | Operating Mechanism | Typical Specific Impulse (Isp) | Thrust-to-Weight Ratio | Primary Limitation |\n"
        "|---|---|---|---|---|\n"
        "| **Nuclear Pulse Propulsion (e.g., Project Orion)** | External pulsed nuclear detonations against a pusher plate with shock absorbers | 2,000 – 10,000+ s | High (> 1.0) | Nuclear fallout, test-ban treaties, structural fatigue |\n"
        "| **Nuclear Thermal Propulsion (e.g., NERVA)** | Fission reactor heats liquid hydrogen propellant through de Laval nozzle | 800 – 1,000 s | High (~0.5 – 1.5) | Material temperature limits of solid reactor core |\n"
        "| **Chemical Rocket Propulsion (e.g., Raptor, RS-25)** | Exothermic combustion of chemical fuel and oxidizer | 250 – 460 s | Very High (> 50) | Limited by chemical molecular bond energy density |\n"
        "| **Electrostatic Ion Propulsion (e.g., NSTAR, Hall)** | Electrostatic/magnetic acceleration of ionized gas (xenon) | 1,500 – 5,000 s | Very Low (< 0.001) | Micro-thrust; cannot launch from planetary surfaces |\n"
        "| **Electromagnetic Propulsion (e.g., Railguns, MPD)** | Lorentz forces (J x B) accelerate conductive mass or plasma | 1,500 – 10,000 s | Low to Medium | Requires massive electrical power supplies (MW/GW) |\n\n"
        "**Key Scientific Difference:** Conventional chemical rockets derive momentum from thermal energy released by chemical bonds, limiting maximum exhaust velocity to ~4.5 km/s. Nuclear pulse propulsion utilizes nuclear binding energy release, delivering orders-of-magnitude higher exhaust velocities while retaining high thrust."
    )


def resolve_scientific_query(message: str, user_has_uploaded_docs: bool = False) -> Optional[Dict[str, Any]]:
    """Inspect query and provide source-grounded scientific response if applicable."""
    # If the user explicitly asks about their uploaded document or specific test files, delegate to document RAG
    if EXPLICIT_USER_DOC_ORION_RE.search(message):
        return None

    if is_historical_orion_query(message):
        return {
            "scientific_category": "historical_project_orion",
            "entity": "Project Orion (Historical Aerospace)",
            "response": generate_historical_orion_explanation()
        }

    if PROPULSION_COMPARISON_RE.search(message):
        return {
            "scientific_category": "propulsion_comparison",
            "entity": "Propulsion Systems Comparison",
            "response": generate_propulsion_comparison(message)
        }

    if PROPULSION_GENERAL_RE.search(message):
        msg_lower = message.lower()
        if "nuclear pulse" in msg_lower:
            return {
                "scientific_category": "nuclear_pulse",
                "entity": "Nuclear Pulse Propulsion",
                "response": generate_historical_orion_explanation()
            }
        elif "nuclear thermal" in msg_lower:
            ntp = PROPULSION_TAXONOMY["nuclear_thermal"]
            return {
                "scientific_category": "nuclear_thermal",
                "entity": ntp["name"],
                "response": (
                    f"### {ntp['name']}\n\n"
                    f"**Operating Mechanism:** {ntp['mechanism']}\n\n"
                    f"- **Historical Projects:** {', '.join(ntp['key_examples'])}\n"
                    f"- **Specific Impulse (Isp):** {ntp['isp_range']}\n"
                    f"- **Thrust Characteristic:** {ntp['thrust_type']}\n\n"
                    f"**Scientific Distinction:** Unlike Nuclear Pulse Propulsion (which uses external explosive pulses), "
                    f"Nuclear Thermal Propulsion operates continuously by circulating hydrogen through an internal reactor core."
                )
            }
        elif re.search(r"\b(chemical)\b", msg_lower):
            chem = PROPULSION_TAXONOMY["chemical_rocket"]
            return {
                "scientific_category": "chemical_rocket",
                "entity": chem["name"],
                "response": (
                    f"### {chem['name']}\n\n"
                    f"**Operating Mechanism:** {chem['mechanism']}\n\n"
                    f"- **Prominent Engines:** {', '.join(chem['key_examples'])}\n"
                    f"- **Specific Impulse (Isp):** {chem['isp_range']}\n"
                    f"- **Thrust Characteristic:** {chem['thrust_type']}\n\n"
                    f"**Physical Limitation:** Chemical rockets are constrained by the maximum chemical bond energy of propellants, "
                    f"capping effective exhaust velocity at ~4,500 m/s (~460 seconds Isp for LH2/LOX)."
                )
            }
        elif re.search(r"\b(ion|hall|electrostatic)\b", msg_lower):
            ion = PROPULSION_TAXONOMY["ion_propulsion"]
            return {
                "scientific_category": "ion_propulsion",
                "entity": ion["name"],
                "response": (
                    f"### {ion['name']}\n\n"
                    f"**Operating Mechanism:** {ion['mechanism']}\n\n"
                    f"- **Operational Missions:** {', '.join(ion['key_examples'])}\n"
                    f"- **Specific Impulse (Isp):** {ion['isp_range']}\n"
                    f"- **Thrust Characteristic:** {ion['thrust_type']}\n\n"
                    f"**Scientific Distinction:** Ion engines achieve exceptional fuel efficiency but deliver tiny thrust (millinewtons), "
                    f"making them ideal for interplanetary cruising once already in space, but incapable of lifting vehicles off planets."
                )
            }
        elif re.search(r"\b(electromagnetic|railgun|coilgun|mpd)\b", msg_lower):
            em = PROPULSION_TAXONOMY["electromagnetic"]
            return {
                "scientific_category": "electromagnetic_propulsion",
                "entity": em["name"],
                "response": (
                    f"### {em['name']}\n\n"
                    f"**Operating Mechanism:** {em['mechanism']}\n\n"
                    f"- **Technologies:** {', '.join(em['key_examples'])}\n"
                    f"- **Specific Impulse (Isp):** {em['isp_range']}\n"
                    f"- **Thrust Characteristic:** {em['thrust_type']}\n\n"
                    f"**Scientific Distinction:** Electromagnetic propulsion accelerates conductive or ionized mass using magnetic Lorentz forces. "
                    f"It was NOT the mechanism used in historical Project Orion (which was external nuclear pulse propulsion)."
                )
            }

    return None


def scientific_propulsion_system_instruction() -> str:
    """Prompt snippet injected into LLM calls to ground scientific aerospace knowledge."""
    return (
        "SCIENTIFIC FACTUALITY INSTRUCTION — AEROSPACE PROPULSION:\n"
        "1. Historical Project Orion (1958–1965) used Nuclear Pulse Propulsion (external directional nuclear explosions "
        "detonated against a heavy pusher plate with two-stage shock absorbers). It did NOT use electromagnetic acceleration, "
        "railguns, coilguns, chemical rockets, or ion propulsion.\n"
        "2. Do not confuse historical Project Orion with modern NASA Orion MPCV or user-uploaded synthetic documents unless "
        "the user explicitly specifies their uploaded document.\n"
        "3. Accurately distinguish specific impulse (Isp) and thrust-to-weight tradeoffs across chemical, nuclear thermal, "
        "nuclear pulse, electrostatic ion, and electromagnetic systems."
    )
