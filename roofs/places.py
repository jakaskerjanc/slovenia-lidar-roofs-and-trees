"""The squares of the trial. A square is named by its south-west corner in kilometres, D96/TM (EPSG:3794)."""
TRIAL = {
    "Kranj": ["450_121", "450_122", "451_121", "451_122"],
    "Piran": ["387_44", "388_43", "388_44", "389_44"],
    "Bovec": ["387_134", "388_133", "388_134", "389_134"],
    "Cirkulane": ["576_133", "576_134", "577_133", "577_134"],
    "Ljubljana": ["461_101"],
}


def corner(square: str) -> tuple[int, int]:
    e, n = square.split("_")
    return int(e) * 1000, int(n) * 1000


def square_at(x: float, y: float) -> str:
    return f"{int(x // 1000)}_{int(y // 1000)}"
