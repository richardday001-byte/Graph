from dataclasses import dataclass

DISPLAY_DEPTH_MODES = [
    "TVDRKB",
    "TVDSS",
    "TVDMSL",
]


@dataclass
class WellReference:
    """
    Vertical reference definition for a well.

    All values in meters.

    Conventions:
    - Depths are positive downward
    - Elevations are relative to mean sea level (MSL)
    - datum_shift_m is a manual display correction
    """

    kb_elevation_m: float = 0.0
    air_gap_m: float = 0.0
    water_depth_m: float = 0.0
    datum_shift_m: float = 0.0

    def seabed_tvdss(self) -> float:
        """
        Seabed depth in TVDSS.

        Example:
        water_depth_m = 120.0 -> seabed_tvdss = -120.0
        """
        return -self.water_depth_m

    def reference_offset(self, mode: str) -> float:
        """
        Returns the vertical offset for the selected display mode.

        This offset is what converts a depth value referenced to TVDRKB
        into the chosen display system.

        TVDRKB:
            No offset

        TVDSS:
            Depth relative to sea level, so subtract KB elevation

        TVDMSL:
            Uses MSL-based rig reference approximation:
            subtract (KB elevation - air gap)

        datum_shift_m is added as a final manual correction.
        """

        if mode == "TVDRKB":
            base_offset = 0.0
        elif mode == "TVDSS":
            base_offset = -self.kb_elevation_m
        elif mode == "TVDMSL":
            base_offset = -(self.kb_elevation_m - self.air_gap_m)
        else:
            base_offset = 0.0

        return base_offset + self.datum_shift_m