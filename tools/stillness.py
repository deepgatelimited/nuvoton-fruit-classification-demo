"""Which training photos to keep: only the ones taken while nothing moves.

The hand that places or moves the object must not end up in the training photos.
The recorder offers every photo from the board to a Gate, in the order they arrive.
The gate keeps a photo when both hold:

  - Nothing moves: the last photos in a row look alike.
  - The scene is new: it differs from the last photo kept. A scene that stays the
    same, such as an empty shelf, still gets a photo every SAME_SCENE_SECONDS.

A hand that rests in the picture without moving looks like any other object, so it is kept.
"""
import numpy as np

BLOCK = 8                   # the picture is compared in blocks of BLOCK x BLOCK pixels
LEVELS = 8.0                # a block has changed when its brightness moved by more than this, of 255
STILL_BLOCKS = 3            # two photos in a row differ in at most this many blocks: nothing moved
STILL_IN_A_ROW = 2          # so many such comparisons in a row before a photo is kept
NEW_SCENE_BLOCKS = 8        # so many blocks differ from the last photo kept: a new scene
SAME_SCENE_SECONDS = 1.0    # the same scene again: one photo per this many seconds
MAX_GAP_SECONDS = 1.5       # an older photo says nothing about movement now


def block_brightness(image) -> np.ndarray:
    """The picture as a small grid of mean brightness. Sensor noise averages out, movement does not."""
    grey = np.asarray(image.convert("L"), dtype=np.float32)
    rows, cols = (n - n % BLOCK for n in grey.shape)
    return grey[:rows, :cols].reshape(rows // BLOCK, BLOCK, cols // BLOCK, BLOCK).mean(axis=(1, 3))


def changed_blocks(a: np.ndarray, b: np.ndarray) -> int:
    """In how many blocks two pictures differ."""
    change = a - b
    change -= np.median(change)     # the whole picture a little brighter or darker is the camera's exposure
    return int((np.abs(change) > LEVELS).sum())


class Gate:
    """Offer it each photo with the time it arrived. It says which ones to keep."""

    def __init__(self):
        self.moving = False         # what the latest photo showed, for the page
        self._last = None           # the photo offered before this one, and when
        self._last_time = 0.0
        self._still = 0             # comparisons in a row without movement
        self._kept = None           # the last photo kept, and when
        self._kept_time = 0.0

    def offer(self, image, now: float) -> bool:
        """True when this photo is to be kept."""
        photo = block_brightness(image)
        last, last_time = self._last, self._last_time
        self._last, self._last_time = photo, now
        if last is None or last.shape != photo.shape or now - last_time > MAX_GAP_SECONDS:
            self._still, self.moving = 0, False
            return False
        if changed_blocks(photo, last) > STILL_BLOCKS:
            self._still, self.moving = 0, True
            return False
        self._still += 1
        self.moving = False
        if self._still < STILL_IN_A_ROW:
            return False
        same_scene = self._kept is not None and changed_blocks(photo, self._kept) < NEW_SCENE_BLOCKS
        if same_scene and now - self._kept_time < SAME_SCENE_SECONDS:
            return False
        self._kept, self._kept_time = photo, now
        return True
