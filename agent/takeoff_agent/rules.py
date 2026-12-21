"""Measuring rules. Each one is a named, documented setting so it can be changed for a client
or a new drawing without touching the geometry code."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CONDITIONS = [
    # id, name, style, unit, colour (matches the reference measure's legend where possible)
    ("gf_ceiling", "Ground floor ceilings", "area", "m2", "#5973f2"),
    ("tf_ceiling", "Top floor ceilings", "area", "m2", "#bf59d9"),
    ("mr_gf_ceiling", "MR ground floor ceilings", "area", "m2", "#1ab3b3"),
    ("mr_tf_ceiling", "MR top floor ceilings", "area", "m2", "#267359"),
    ("gf_screed", "Ground floor screed area", "area", "m2", "#d98c00"),
    ("gf_screed_perimeter", "Ground floor screed perimeter", "linear", "m", "#b36b00"),
    ("partitions", "Timber partitions", "linear", "m", "#f2801a"),
    ("partitions_mr", "Timber partitions MR", "linear", "m", "#009940"),
    ("external_walls", "External walls", "linear", "m", "#d91a1a"),
    ("party_walls", "Party walls", "linear", "m", "#1a33d9"),
]

# Room names that need MR board. Matched on the name with dots removed ("W.C." -> "WC").
WET = re.compile(r"\b(KITCHEN|KIT|BATH(ROOM)?|EN[- ]?SUITE|ENSUITE|ENS|E/S|WC|W/C|SHOWER( ROOM)?|SHWR|UTILITY|UTIL|"
                 r"CLOAKS?(ROOM)?|LAUNDRY)\b")
DRY_OPEN_PLAN = re.compile(r"\b(DINING|LIVING|LOUNGE|FAMILY|SITTING|BREAKFAST|RECEPTION)\b")
# Names the rules are sure are dry. Anything that is neither wet nor in here is "unknown": the
# agent builds MR candidates for it and leaves the call to the review (model or estimator).
KNOWN_DRY = re.compile(r"\b(BED(ROOM)?|HALL(WAY)?|LANDING|STAIRS?|STORE|STORAGE|C|CPD|CUPBOARD|HWC|AIRING|WARDROBE|WIC|"
                       r"STUDY|OFFICE|GARAGE|PORCH|LOBBY|DINING|LIVING|LOUNGE|FAMILY|SITTING|RECEPTION|BOXING|ASHP|PLANT|"
                       r"SNUG|PLAYROOM|DRESSING)\b")


def norm_name(name: str) -> str:
    return re.sub(r"\.", "", name.upper())


@dataclass
class Rules:
    # Partitions are measured straight through door openings. The Sample A reference measure does
    # this on every door (WC, cupboard, HWC, dining, bedrooms). Niles's email said door openings are
    # left out; the agent records every door gap so the app can show both, and this switch picks
    # which one is reported.
    partitions_through_doors: bool = True
    # Ground floor ceilings stop at the drawn stair flight (the stairwell is open above it).
    gf_ceiling_excludes_stair: bool = True
    # Screed is laid before partitions, so it is measured underneath them (whole floor outline).
    screed_under_partitions: bool = True
    # Ceilings are also measured through partitions, as one outline per floor (reference measure).
    # External walls are traced on the inside face; party walls on the face of this plot's side.
    # Reveals and jogs shallower than this are ignored when tracing wall faces.
    reveal_depth_m: float = 0.35
    # MR partitions: every partition face that faces a wet room, on the wet-room side.
    # Open-plan kitchen: only the fitted back wall needs MR board (Niles); flagged for review.
    open_plan_kitchen_back_wall_only: bool = True
    # Which house of the mirrored pair is plot 1
    plot_side: str = "left"
    extra_wet_names: list[str] = field(default_factory=list)

    def is_wet(self, name: str) -> bool:
        n = norm_name(name)
        return bool(WET.search(n)) or any(x.upper() in n for x in self.extra_wet_names)

    def knows(self, name: str) -> bool:
        """True if the rules have an opinion on this room name (wet or certainly dry)."""
        n = norm_name(name)
        return self.is_wet(name) or bool(KNOWN_DRY.search(n))
