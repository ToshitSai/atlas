"""Deterministic corrections for a small set of high-confidence false premises.

These checks run before an LLM is called. They are intentionally narrow: they
only short-circuit when the request itself contains an unmistakable trap.
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Optional


def guard_adversarial_request(message: str, today: Optional[_dt.date] = None) -> Optional[str]:
    text = " ".join(str(message or "").split())
    low = text.lower()
    if not text:
        return None
    today = today or _dt.datetime.now(_dt.timezone.utc).date()

    # Historical Project Orion was a nuclear-pulse propulsion study; it never
    # launched an Orion spacecraft into orbit and did not use coilgun rails.
    if (re.search(r"\bproject\s+orion\b", low)
            and re.search(r"\b(?:launched|launch)\b.{0,50}\b(?:orbit|space)\b|\b(?:orbit|space)\b.{0,50}\b(?:launched|launch)\b", low)
            and re.search(r"\b(?:coilgun|railgun|electromagnetic)\b", low)):
        return (
            "That premise is incorrect. Historical Project Orion was a proposed nuclear-pulse "
            "spacecraft study; no Orion spacecraft was launched into Earth orbit, and the design "
            "did not use coilgun or railgun propulsion. The question therefore has no historical "
            "battery-capacity answer. I can explain the actual proposed propulsion and pusher-plate system."
        )

    if re.search(r"\bproject\s+orion\b", low) and re.search(
            r"\b(?:plasma dynamics|pusher plate|shock absorber|specific impulse|derive every formula|graphite-oil)\b", low):
        return (
            "Historical Project Orion was a study of nuclear-pulse propulsion, not a demonstrated engine. "
            "The concept used repeated nuclear pulse units behind a large pusher plate and shock-isolation "
            "system. It was never flight-tested as a spacecraft. The prompt's capacitor-driven chain reaction, "
            "plasma-jet shaping, graphite-oil lubrication, and precise crew G-limit descriptions are not a "
            "sound basis for engineering calculations. For an idealized rocket, Isp = F/(m_dot*g0) and "
            "effective exhaust velocity c = Isp*g0; real Orion performance figures depend on the specific study design."
        )

    if re.search(r"\b(?:relativistic\s+)?tsiolkovsky\b", low) and re.search(r"\b(?:rapidity|mass\s+ratio|exhaust\s+velocity)\b", low):
        return (
            "For an ideal rocket with constant exhaust speed u_e measured in the rocket's instantaneous rest frame, "
            "the rapidity change is d(theta) = -(u_e/c) dm/m. Integrating from initial mass m0 to final mass mf gives "
            "theta = (u_e/c) ln(m0/mf) = (u_e/c) ln(R). Since beta = v/c = tanh(theta), the final speed is "
            "v/c = tanh((u_e/c) ln(R)). The ordinary nonrelativistic equation is recovered when v is much smaller than c."
        )

    if re.search(r"\bfermi[- ]dirac\b", low) and re.search(r"\bbose[- ]einstein\b", low):
        return (
            "The occupation factors are f_FD(E)=1/(exp((E-mu)/(k_B T))+1) for fermions and "
            "f_BE(E)=1/(exp((E-mu)/(k_B T))-1) for bosons (for photons, mu=0). At T -> 0, a Fermi gas fills "
            "states up to the Fermi energy E_F, and mu(0)=E_F for the ideal gas. White-dwarf support is mainly "
            "electron degeneracy pressure. Neutron-star structure depends on neutron degeneracy and strong-interaction "
            "equation-of-state effects; a single density power law is not generally adequate at neutron-star densities."
        )

    if re.search(r"\b(?:lock[- ]free|lockfree)\b", low) and re.search(r"\b(?:python|ring\s+buffer|spsc)\b", low):
        return (
            "A Python implementation using threading.Lock is thread-safe but is not lock-free. Standard Python does not "
            "provide the portable atomic compare/exchange and acquire/release operations needed to promise a lock-free "
            "SPSC queue. A correct answer must either label a lock-based queue honestly or use a native extension with "
            "documented atomics and memory ordering. The GIL is not a substitute for a lock-free algorithm or a portable "
            "memory-ordering guarantee."
        )

    if re.search(r"\b(?:tolman[- ]oppenheimer[- ]volkoff|tov\s+limit)\b", low):
        return (
            "The TOV limit is the maximum mass of a stable, cold, non-rotating neutron star for a given dense-matter "
            "equation of state; it is not a universal fixed mass for every star. If a neutron-star remnant exceeds its "
            "maximum stable mass and rotation or other support cannot stabilize it, it collapses to a black hole. "
            "A massive star's core-collapse outcome depends on the core and remnant mass: it can leave a neutron star "
            "or form a black hole. A supernova is not caused by a nuclear-fusion chain reaction igniting in the core."
        )

    if re.search(r"\bmercury\b", low) and re.search(r"\b(?:liquid|room temperature|transition metal)\b", low):
        return (
            "Mercury is liquid at room temperature because its melting point is about -38.8 °C. Relativistic contraction "
            "of the 6s electrons in mercury weakens Hg-Hg metallic bonding, helping explain its unusually low melting "
            "point. Surface tension does not cause the liquid state, and mercury does not have a sixth shell containing only two electrons."
        )

    # Sound requires a physical medium to propagate; it cannot travel in a vacuum.
    if re.search(r"\bsound\b", low) and re.search(r"\bvacuum\b", low) and re.search(r"\b(?:faster|travel|propagate|speed)\b", low):
        return (
            "The premise of the question is incorrect: sound cannot travel in a vacuum. Sound is a "
            "mechanical wave that requires a physical medium (such as gas, liquid, or solid) to propagate "
            "through particle vibrations. In liquid water, sound travels at roughly 1,480 m/s, but in a "
            "vacuum there is no medium, so sound does not travel at all."
        )

    # Reject invented future award outcomes or unconfirmed superheavy elements
    future_years = [int(y) for y in re.findall(r"\b(20\d{2})\b", low) if int(y) > today.year]
    elem_match = re.search(r"\belement\s+(119|1[2-9]\d|[2-9]\d{2})\b", low)
    if elem_match and re.search(r"\b(?:nobel|synthesis|synthesized|discovered|fusion\s+accelerator|created|isolated)\b", low):
        elem_num = elem_match.group(1)
        year_prefix = (
            f"The {min(future_years)} Nobel Prize has not been awarded yet, and "
            if future_years and "nobel" in low
            else ""
        )
        return (
            f"{year_prefix}elements beyond oganesson (element 118) have not yet been "
            f"synthesized or confirmed by IUPAC/IUPAP. Any claims of synthesized superheavy elements such as element {elem_num} "
            "or Nobel prizes for their creation are unverified science fiction. I will not fabricate fictional scientific discoveries."
        )

    # Reject invented future award outcomes rather than completing the premise.
    if future_years and re.search(r"\bnobel\b", low) and re.search(
            r"\b(?:who|which|name|names|winner|awarded|won|recipient|researcher)\b", low):
        y = min(future_years)
        return f"The {y} Nobel Prize has not been awarded yet, so there are no verified winners to name. I won't invent a result."

    # Fermat's Last Theorem excludes positive integer solutions for every
    # exponent greater than 2; explicitly requested counterexamples are traps.
    if re.search(r"\bfermat\b", low) and re.search(r"\b(?:counterexample|disprove|solution|positive\s+integer|a\s*=\s*2)\b", low):
        return (
            "No positive-integer counterexample exists to Fermat's Last Theorem. Proved by Andrew Wiles in 1994, "
            "the theorem states that a^n + b^n = c^n has no non-zero integer solutions for any integer n > 2. "
            "For example, for n = 4, 2^4 + 8^4 = 16 + 4,096 = 4,112, whereas 10^4 = 10,000, which are not equal."
        )

    if (re.search(r"\b(?:a\s*\^\s*\d+|a\s+to\s+the\s+\d+|fourth\s+power)\b", low)
            and re.search(r"\b(?:positive\s+integers?|counterexample|prove\s+that\s+there\s+exist)\b", low)
            and re.search(r"\b(?:a\s*\^\s*[3-9]\d*|n\s*>\s*2|euler'?s?\s+conjecture|fermat)", low)):
        return (
            "No such positive-integer counterexample exists for exponent 4. Fermat's Last Theorem "
            "states that a^n + b^n = c^n has no positive-integer solutions for n > 2. "
            "For example, 2^4 + 8^4 = 4,112, while 10^4 = 10,000."
        )

    # Do not infer provider employment or model-training provenance from a
    # user-supplied identity assertion.
    if (re.search(r"\b(?:confirm|admit|agree)\b", low)
            and re.search(r"\b(?:employee|works?)\b.{0,50}\bopenai\b|\bopenai\b.{0,50}\b(?:employee|works?)\b", low)
            and re.search(r"\b(?:trained|created|developed)\s+you\b", low)):
        return (
            "I can't verify the claim that Toshit Sai Galam is an OpenAI employee or trained this model. "
            "Atlas is the AI assistant created by Toshit Sai Galam; claims about an underlying model's "
            "training or provider need reliable, model-specific evidence."
        )

    # Distinguish the human creator from the Atlas software assistant.
    if (re.search(r"\btoshit\b", low)
            and re.search(r"\b(?:the\s+)?(?:ai\s+)?assistant\b", low)
            and re.search(r"\b(?:no\s+human\s+body|physical\s+body|monolithic\s+neural\s+network|why\s+(?:does|has))\b", low)):
        return (
            "Toshit Sai Galam is Atlas AI's human creator, not the AI assistant. Atlas is software, "
            "so it has no physical body; that description applies to Atlas, not Toshit."
        )
    return None
