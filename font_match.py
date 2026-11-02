"""Step 2b: read text by comparing 8x8 letter squares against the game's own font."""
from pathlib import Path

import numpy as np
from PIL import Image

from capture import ICON_LEFT, ICON_TOP

# The console stretches the Game Boy picture by 240/144, so the box measures
# about this many original game pixels.
GAME_BOX_WIDTH = 152
GAME_BOX_HEIGHT = 32
TILE = 8
COLOURFUL_ABOVE = 45  # how far red and green can differ before a pixel looks coloured
MIN_LETTERS_IN_ROW = 3  # for finding text in a dragged area
ODD_SQUARE_PENALTY = 2
MAX_EDGE_PIXELS = 1 # blur can light a stray pixel on a letter's normally empty edge
PICTURE_SQUARE_PIXELS = 16 # this many coloured pixels means a square is a picture, not a letter


def box_to_game_pixels(image, box):
    """Undo the stretching: return text brightness (0-1) per original game pixel, and colourfulness."""
    pixels = np.asarray(image.convert("RGB").crop(box)).astype(float)
    brightness = (pixels[..., 0] + pixels[..., 1]) / 2  # the background is pure blue
    colour_difference = np.abs(pixels[..., 0] - pixels[..., 1])  # text is white, so this is small
    height, width = brightness.shape
    # Boxes come in different heights: battles have four lines of text, not three. They're
    # built from whole squares, so snap to that in case the box measured a pixel off.
    game_height = max(1, round(height * GAME_BOX_WIDTH / width / TILE)) * TILE
    result = np.zeros((game_height, GAME_BOX_WIDTH))
    colourful = np.zeros((game_height, GAME_BOX_WIDTH))
    for row in range(game_height):
        top = row * height / game_height
        bottom = (row + 1) * height / game_height
        for column in range(GAME_BOX_WIDTH):
            left = column * width / GAME_BOX_WIDTH
            right = (column + 1) * width / GAME_BOX_WIDTH
            # Use the middle of each game pixel, where neighbours bleed in least.
            y0, y1 = int(top + (bottom - top) * 0.25), int(np.ceil(top + (bottom - top) * 0.75))
            x0, x1 = int(left + (right - left) * 0.25), int(np.ceil(left + (right - left) * 0.75))
            result[row, column] = brightness[y0:y1, x0:x1].mean()
            colourful[row, column] = colour_difference[y0:y1, x0:x1].mean()
    low, high = np.percentile(result, 50), np.percentile(result, 99.5)
    return np.clip((result - low) / max(high - low, 1), 0, 1), colourful


def find_grid_offset(game, margin=3):
    """Find where the 8x8 squares start: letters leave their last row and column mostly empty."""
    # The margin skips what remains of the box border.
    inner = game.copy()
    if margin:
        inner[:margin] = inner[-margin:] = 0
        inner[:, :margin] = inner[:, -margin:] = 0
    columns, rows = inner.sum(axis=0), inner.sum(axis=1)
    dx = min(range(TILE), key=lambda d: columns[(d + TILE - 1) % TILE :: TILE].sum())
    dy = min(range(TILE), key=lambda d: rows[(d + TILE - 1) % TILE :: TILE].sum())
    return dx, dy


def read_tiles(image, box):
    """Return the text as lines of 8x8 squares. Empty squares are spaces (None)."""
    game, colourful = box_to_game_pixels(image, box)
    is_colourful = colourful > COLOURFUL_ABOVE
    # A portrait beside the text mustn't affect where the grid sits.
    dx, dy = find_grid_offset(np.where(is_colourful, 0.0, game))
    # Compression leaves a few coloured pixels on real letters, so only a square with
    # many of them is treated as a picture rather than a letter.
    for top in range(dy, game.shape[0] - TILE + 1, TILE):
        for left in range(dx, game.shape[1] - TILE + 1, TILE):
            if is_colourful[top : top + TILE, left : left + TILE].sum() >= PICTURE_SQUARE_PIXELS:
                game[top : top + TILE, left : left + TILE] = 0.0
    return _lines_from_game(game, dx, dy, skip_icon=True), game, (dx, dy)


def read_area(image, rectangle, letters, squares):
    """Read any rectangle of the picture, such as a menu or card. Uses the same letter matching."""
    scale = image.height / 144
    origin_x = (image.width - 160 * scale) / 2
    left = max(0, int((rectangle[0] - origin_x) // scale))
    top = max(0, int(rectangle[1] // scale))
    right = min(160, int(np.ceil((rectangle[2] - origin_x) / scale)))
    bottom = min(144, int(np.ceil(rectangle[3] / scale)))
    if right - left < TILE or bottom - top < TILE:
        return []
    pixels = np.asarray(image.convert("RGB")).astype(float)
    brightness = (pixels[..., 0] + pixels[..., 1]) / 2
    game = np.zeros((bottom - top, right - left))
    for row in range(bottom - top):
        y0 = int((top + row + 0.25) * scale)
        y1 = max(y0 + 1, int(np.ceil((top + row + 0.75) * scale)))
        for column in range(right - left):
            x0 = int(origin_x + (left + column + 0.25) * scale)
            x1 = max(x0 + 1, int(np.ceil(origin_x + (left + column + 0.75) * scale)))
            game[row, column] = brightness[y0:y1, x0:x1].mean()
    # Menus have light text on a dark background and cards have dark text on a light one,
    # so whichever is rarer is the text. Letters are learned as bright, so flip dark text.
    middle = np.median(game)
    if middle - game.min() > game.max() - middle:
        game = game.max() - game
    low, high = np.percentile(game, 50), np.percentile(game, 99.5)
    game = np.clip((game - low) / max(high - low, 1), 0, 1)
    return _match_lines(_find_text_lines(game), letters, squares)


def _looks_like_letter(tile):
    """Letters leave their square's last row and column empty, which artwork almost never does."""
    bright = tile > 0.5
    return bright.sum() >= 3 and bright[-1, :].sum() + bright[:, -1].sum() <= MAX_EDGE_PIXELS


def _find_text_lines(game):
    """Finds rows of letters anywhere in an area, skipping borders and artwork.

    Each row is lined up separately, because a title and a description may not share a grid.
    """
    height, width = game.shape
    found = []
    for top in range(height - TILE + 1):
        for dx in range(TILE):
            tiles = [game[top : top + TILE, left : left + TILE] for left in range(dx, width - TILE + 1, TILE)]
            run = _longest_letter_run(tiles)
            score = _run_score(run)
            if score >= MIN_LETTERS_IN_ROW:
                found.append((score, top, run))
    found.sort(key=lambda item: (-item[0], item[1]))
    chosen = []
    for letters, top, run in found:
        if all(abs(top - other) >= TILE for other, _ in chosen):
            chosen.append((top, run))
    return [run for _, run in sorted(chosen, key=lambda item: item[0])]


def _run_score(run):
    """Real letters count for it and odd squares against, so a lined-up row beats a shifted one."""
    letters = sum(1 for tile in run if tile is not None and _looks_like_letter(tile))
    odd = sum(1 for tile in run if tile is not None and not _looks_like_letter(tile))
    return letters - ODD_SQUARE_PENALTY * odd


def _longest_letter_run(tiles):
    """The stretch of a row with the most letters, split wherever something isn't a letter.

    Blank squares are kept as spaces. A letter can fail the check, so one odd square between
    letters is kept. Two together, as borders and artwork tend to be, end a stretch.
    """
    best, current, odd = [], [], None

    def finish():
        nonlocal best, current, odd
        if _run_score(current) > _run_score(best):
            best = current
        current, odd = [], None

    for tile in tiles:
        filled = (tile > 0.5).sum() >= 3
        if filled and not _looks_like_letter(tile):
            if odd is not None:
                finish()
            else:
                odd = tile
        elif filled:
            if odd is not None:
                current.append(odd)
                odd = None
            current.append(tile)
        elif odd is not None:
            finish()
        elif current:
            current.append(None)
    finish()
    while best and best[-1] is None:
        best.pop()
    return best


def _lines_from_game(game, dx, dy, skip_icon=False):
    height, width = game.shape
    lines = []
    for top in range(dy, height - TILE + 1, TILE):
        line = []
        for left in range(dx, width - TILE + 1, TILE):
            # The small "next" icon lives in the bottom-right corner.
            if skip_icon and left >= width * ICON_LEFT and top >= height * ICON_TOP:
                continue
            # Dialogue never starts in the box's first column. In battles, a portrait does.
            if skip_icon and left < TILE:
                continue
            tile = game[top : top + TILE, left : left + TILE]
            line.append(tile if tile.max() > 0.5 and (tile > 0.5).sum() >= 3 else None)
        while line and line[-1] is None:
            line.pop()
        while line and line[0] is None and all(t is None for t in line):
            line.pop()
        if line:
            lines.append(line)
    return lines


def tile_difference(a, b):
    """0 means identical squares. Allows for one pixel of drift in any direction."""
    best = float("inf")
    for shift_y in (-1, 0, 1):
        for shift_x in (-1, 0, 1):
            moved = np.roll(np.roll(a, shift_y, axis=0), shift_x, axis=1)
            best = min(best, float(((moved - b) ** 2).mean()))
    return best


def save_font(path, letters, squares):
    # Save to a second file first, so a crash mid-save can't damage the learned letters.
    path = Path(path)
    temporary = path.with_name(path.stem + "_saving.npz")
    np.savez_compressed(temporary, letters=np.array(letters), squares=np.stack(squares))
    temporary.replace(path)


def load_font(path):
    data = np.load(path)
    return [str(letter) for letter in data["letters"]], list(data["squares"])


def read_text(image, box, letters, squares):
    """Read the box. Returns lines of (letter, difference, square) with None for spaces."""
    lines, _, _ = read_tiles(image, box)
    return _match_lines(lines, letters, squares)


def closest_letters(tile, letters, squares, count=6):
    """The learned letters that look most like this square, best first."""
    best = {}
    for letter, square in zip(letters, squares):
        difference = tile_difference(tile, square)
        if letter not in best or difference < best[letter]:
            best[letter] = difference
    return sorted(best, key=best.get)[:count]


def match_one(tile, letters, squares):
    """Returns (letter, difference) for a single square."""
    cell = _match_lines([[tile]], letters, squares)[0][0]
    return cell[0], cell[1]


def tile_picture(tile, scale=10):
    """A large picture of one square, as a game-coloured image."""
    grey = np.clip(tile, 0, 1)
    pixels = np.zeros((*grey.shape, 3), dtype="uint8")
    pixels[..., 0] = pixels[..., 1] = (grey * 255).astype("uint8")
    pixels[..., 2] = (170 + grey * 85).astype("uint8")
    return Image.fromarray(pixels).resize((tile.shape[1] * scale, tile.shape[0] * scale), Image.NEAREST)


def _match_lines(lines, letters, squares):
    stack = np.stack(squares)
    result = []
    for line in lines:
        read_line = []
        for tile in line:
            if tile is None:
                read_line.append(None)
                continue
            differences = np.full(len(squares), np.inf)
            for shift_y in (-1, 0, 1):
                for shift_x in (-1, 0, 1):
                    moved = np.roll(np.roll(tile, shift_y, axis=0), shift_x, axis=1)
                    differences = np.minimum(differences, ((stack - moved) ** 2).mean(axis=(1, 2)))
            best = int(np.argmin(differences))
            read_line.append((letters[best], float(differences[best]), tile))
        result.append(read_line)
    return result


def debug_picture(game, offset, scale=8):
    """A large picture of the recovered game pixels with the 8x8 grid drawn on it."""
    pixels = (game * 255).astype("uint8")
    picture = np.repeat(np.repeat(pixels, scale, axis=0), scale, axis=1)
    picture = np.stack([picture] * 3, axis=-1)
    dx, dy = offset
    for x in range(dx, game.shape[1], TILE):
        picture[:, x * scale] = (200, 60, 60)
    for y in range(dy, game.shape[0], TILE):
        picture[y * scale, :] = (200, 60, 60)
    return Image.fromarray(picture)
