"""Draws the ArcadeTrains icon: the front of a train on rails, at dusk.

    python icon/make_icon.py      (needs pygame-ce)
"""
import os
import struct
from pathlib import Path

os.environ["SDL_VIDEODRIVER"] = "dummy"
import pygame  # noqa: E402

HERE = Path(__file__).resolve().parent
N = 1024


def draw() -> pygame.Surface:
    pygame.init()
    s = pygame.Surface((N, N), pygame.SRCALPHA)
    for y in range(N):
        t = y / N
        pygame.draw.line(s, (int(14 + 30 * t), int(30 + 40 * t), int(40 + 30 * t)), (0, y), (N, y))
    pygame.draw.rect(s, (12, 16, 22), (0, 700, N, N - 700))
    for i, y in enumerate((730, 772, 830, 905, 1000)):
        w = 260 + i * 120
        pygame.draw.rect(s, (70, 58, 46), (N // 2 - w // 2, y, w, 12 + i * 5))
    for side in (-1, 1):  # the rails running to the horizon
        pygame.draw.polygon(s, (200, 205, 215), [(N // 2 + side * 110, 700), (N // 2 + side * 124, 700),
                                                  (N // 2 + side * 440, N), (N // 2 + side * 380, N)])
    # the train's front: green and white, like a Japanese commuter train
    body = pygame.Rect(232, 150, 560, 600)
    pygame.draw.rect(s, (8, 10, 16), body.move(16, 16), border_radius=110)
    pygame.draw.rect(s, (238, 241, 246), body, border_radius=110)
    pygame.draw.rect(s, (40, 170, 90), (232, 520, 560, 90))
    pygame.draw.rect(s, (30, 40, 60), (290, 210, 444, 250), border_radius=50)  # windscreen
    pygame.draw.polygon(s, (90, 130, 170), [(320, 240), (430, 240), (340, 420), (320, 420)])
    for x in (330, 694):  # headlights
        pygame.draw.circle(s, (255, 214, 90), (x, 660), 38)
        pygame.draw.circle(s, (255, 250, 220), (x, 660), 18)
    pygame.draw.rect(s, (30, 40, 60), (452, 630, 120, 60), border_radius=14)  # destination
    pygame.draw.rect(s, (255, 150, 40), (464, 642, 96, 36), border_radius=8)
    pygame.draw.rect(s, (60, 66, 78), (300, 750, 424, 40), border_radius=10)  # coupler skirt
    mask = pygame.Surface((N, N), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=190)
    s.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    return s


def main():
    big = draw()
    pygame.image.save(big, str(HERE / "ArcadeTrains-icon.png"))
    pngs = []
    for n in (16, 24, 32, 48, 64, 128, 256):
        p = HERE / f"_{n}.png"
        pygame.image.save(pygame.transform.smoothscale(big, (n, n)), str(p))
        pngs.append((n, p.read_bytes()))
        p.unlink()
    out, at = struct.pack("<HHH", 0, 1, len(pngs)), 6 + 16 * len(pngs)
    for n, data in pngs:
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    (HERE / "ArcadeTrains.ico").write_bytes(out + b"".join(d for _, d in pngs))


if __name__ == "__main__":
    main()
