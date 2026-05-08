from dataclasses import dataclass, field
from typing import List, Dict, Any


@dataclass
class LogCurve:
    """
    Simple read-only log curve model for imported reference curves.
    """

    name: str
    depth_values: List[float] = field(default_factory=list)
    data_values: List[float] = field(default_factory=list)
    color: str = "black"
    visible: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "depth_values": list(self.depth_values),
            "data_values": list(self.data_values),
            "color": self.color,
            "visible": self.visible,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LogCurve":
        return cls(
            name=data.get("name", ""),
            depth_values=[float(v) for v in data.get("depth_values", [])],
            data_values=[float(v) for v in data.get("data_values", [])],
            color=data.get("color", "black"),
            visible=bool(data.get("visible", True)),
        )