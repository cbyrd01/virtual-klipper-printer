class Bed:
    """The surface of the bed: a bit tilted, bowed and twisted, over a range of about 0.25 mm."""

    SIZE = 300.0  # mm

    def height(self, x: float, y: float) -> float:
        u, v = x / self.SIZE - 0.5, y / self.SIZE - 0.5
        return 0.10 * u - 0.06 * v + 0.30 * u * u - 0.12 * u * v
