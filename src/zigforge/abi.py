"""Stable ABI policy shared by the backend, matrix planner and CI generator."""

import re
from dataclasses import dataclass

ABIS = ("native", "abi3", "abi3t", "abi3.abi3t")


@dataclass(frozen=True)
class ABI:
    name: str = "native"
    minimum: int = 0

    @classmethod
    def parse(cls, name, minimum=None):
        if name not in ABIS:
            raise ValueError(f"Invalid abi {name!r}. Choose from {', '.join(ABIS)}")
        if name == "native":
            if minimum is not None:
                raise ValueError("minimum-python requires a stable ABI")
            return cls()
        floor = 10 if name == "abi3" else 15
        if minimum is None:
            return cls(name, floor)
        if not isinstance(minimum, str) or not re.fullmatch(r"3\.[1-9]\d?", minimum):
            raise ValueError("minimum-python must have the form '3.10'")
        minor = int(minimum.split(".")[1])
        if minor < floor:
            raise ValueError(f"{name} requires minimum-python >= 3.{floor}")
        return cls(name, minor)

    @property
    def threaded(self):
        return self.name.endswith("abi3t")

    @property
    def macro(self):
        return f"0x03{self.minimum:02x}0000"

    def supports(self, minor, threaded):
        return minor >= self.minimum and not (self.name == "abi3" and threaded)

    def tag(self, platform):
        return f"cp3{self.minimum}-{self.name}-{platform}"

    def suffix(self, platform):
        if platform.startswith("win"):
            return ".pyd"
        return ".abi3t.so" if self.threaded else ".abi3.so"


NATIVE = ABI()
