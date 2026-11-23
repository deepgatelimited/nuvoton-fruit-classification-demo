"""The recorder keeps a training photo only while nothing moves.

Run:  .venv/bin/python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from stillness import SAME_SCENE_SECONDS, Gate  # noqa: E402

STEP = 0.25     # seconds between two photos from the board
WIDTH, HEIGHT = 160, 120


def scene(objects=(), brightness=140, noise=None):
    """A grey shelf with bright rectangles on it. An object is (left, top, width, height)."""
    pixels = np.full((HEIGHT, WIDTH, 3), brightness, dtype=np.float32)
    for left, top, width, height in objects:
        pixels[top:top + height, left:left + width] = 235
    if noise is not None:
        pixels += noise.normal(0, 3, pixels.shape)
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))


def kept(gate, photos, start=0.0):
    """Offer the photos one STEP apart. Returns which of them the gate kept, by position."""
    return [i for i, photo in enumerate(photos) if gate.offer(photo, start + i * STEP)]


BANANA = (40, 50, 48, 20)
BANANA_MOVED = (90, 30, 48, 20)


class StillnessGate(unittest.TestCase):
    def test_a_still_scene_is_kept_once_it_has_been_still_for_a_moment(self):
        self.assertEqual(kept(Gate(), [scene([BANANA])] * 3), [2])

    def test_a_scene_that_stays_the_same_gets_one_photo_per_interval(self):
        photos = [scene()] * 16
        positions = kept(Gate(), photos)
        gaps = [(b - a) * STEP for a, b in zip(positions, positions[1:])]
        self.assertGreaterEqual(len(positions), 3)
        self.assertTrue(all(gap >= SAME_SCENE_SECONDS for gap in gaps), gaps)

    def test_nothing_is_kept_while_a_hand_moves_through_the_picture(self):
        gate = Gate()
        kept(gate, [scene([BANANA])] * 3)
        hand_moving = [scene([BANANA, (left, 60, 40, 60)]) for left in range(0, 120, 12)]
        self.assertEqual(kept(gate, hand_moving, start=1.0), [])
        self.assertTrue(gate.moving)

    def test_a_new_arrangement_is_kept_at_once_when_the_hand_is_gone(self):
        gate = Gate()
        photos = [scene([BANANA])] * 3
        photos += [scene([BANANA_MOVED, (left, 60, 40, 60)]) for left in (60, 30, 0)]   # the hand leaves
        photos += [scene([BANANA_MOVED])] * 3
        self.assertEqual(kept(gate, photos), [2, 8])
        self.assertFalse(gate.moving)

    def test_sensor_noise_is_not_movement(self):
        noise = np.random.default_rng(1)
        photos = [scene([BANANA], noise=noise) for _ in range(12)]
        gate = Gate()
        self.assertGreaterEqual(len(kept(gate, photos)), 2)
        self.assertFalse(gate.moving)

    def test_the_exposure_stepping_is_not_movement(self):
        photos = [scene([BANANA], brightness=140 + (i % 2) * 5) for i in range(6)]
        self.assertEqual(kept(Gate(), photos)[:1], [2])

    def test_an_old_photo_says_nothing_about_movement_now(self):
        gate = Gate()
        self.assertFalse(gate.offer(scene(), 0.0))
        self.assertFalse(gate.offer(scene(), STEP))
        self.assertFalse(gate.offer(scene(), 10.0))         # a long gap: start comparing again
        self.assertFalse(gate.offer(scene(), 10.0 + STEP))
        self.assertTrue(gate.offer(scene(), 10.0 + 2 * STEP))

    def test_a_photo_of_another_size_starts_the_comparison_again(self):
        gate = Gate()
        gate.offer(scene(), 0.0)
        self.assertFalse(gate.offer(Image.new("RGB", (96, 96), "grey"), STEP))


if __name__ == "__main__":
    unittest.main()
