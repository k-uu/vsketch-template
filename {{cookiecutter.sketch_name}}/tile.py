import copy
import math
from pathlib import Path
import numpy as np
import vsketch
import vpype as vp
import vpype_cli
import os

class TiledSketchMixin():
    '''
    Tile artwork across multiple a4 sheets. Tiling is done by adding crosshairs
    within margins so that sheets can then be cut using the "Double cut method"
    '''
    tile_page_size: str = "a4"
    tile_margin_mm: float = 15.0     # Safe border around the artwork box
    tile_overlap_mm: float = 5.0    # Shared overlap between adjacent tiles
    tile_reg_offset_mm: float = 4.0  # How far outside the artwork box to place crosshairs
    tile_reg_layer: int = 1          # Same layer as artwork (plots in one pass)

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        # get the definition of post_finalize in the child class.
        user_post_finalize = cls.post_finalize

        def wrapped_post_finalize(self, vsk: vsketch.Vsketch, path: Path) -> None:

            if "_tile_r" in path.stem:
                user_post_finalize(self, vsk, path)
                return

            self._export_tiles_and_post_finalize(vsk, path, wrapped_post_finalize)

        # replace the post_finalize in the class instance with the tiled version
        cls.post_finalize = wrapped_post_finalize

    def _add_crosshair(self, lc: vp.LineCollection, cx: float, cy: float, r: float) -> None:
        # crosshairs to align tiles
        lc.append(np.array([cx - r + 1j * cy, cx + r + 1j * cy]))
        lc.append(np.array([cx + 1j * (cy - r), cx + 1j * (cy + r)]))

    def _add_crop_corner(
        self, lc: vp.LineCollection, cx: float, cy: float, dir_x: int, dir_y: int, gap: float, length: float
    ) -> None:
        """
        Draws L-shaped outer crop marks pointing away from the canvas corner (dir_x, dir_y in {-1, 1}).
        """
        # Horizontal arm pointing outward in dir_x
        lc.append(np.array([cx + dir_x * gap + 1j * cy, cx + dir_x * (gap + length) + 1j * cy]))
        # Vertical arm pointing outward in dir_y
        lc.append(np.array([cx + 1j * (cy + dir_y * gap), cx + 1j * (cy + dir_y * (gap + length))]))

    def _export_tiles_and_post_finalize(
        self,
        vsk: vsketch.Vsketch,
        master_path: Path,
        post_finalize_fn,
    ) -> None:

        if vsk.document.page_size is None:
            raise ValueError("Canvas size must be set via vsk.size().")

        px = vp.convert_length("1mm")
        margin = self.tile_margin_mm * px
        ov = self.tile_overlap_mm * px
        reg_offset = min(self.tile_reg_offset_mm * px, margin * 0.6)  # Stay safely inside paper
        cross_r = 2.0 * px  # 4mm wide crosshair
        crop_gap = 1.5 * px
        crop_len = 4.0 * px

        canvas_w, canvas_h = vsk.document.page_size

        # Use sheets in landscape orientation when it makes sense
        # a4 has a w:h of 1:sqrt(2), the midpoint is between sqrt(2) and sqrt(2)^-1
        if canvas_w/canvas_h > (1/np.sqrt(2)+np.sqrt(2))/2:
            paper_h, paper_w = vp.convert_page_size(self.tile_page_size)
        else:
            paper_w, paper_h = vp.convert_page_size(self.tile_page_size)

        # Define page size with margins all around
        tile_w = paper_w - 2 * margin
        tile_h = paper_h - 2 * margin

        step_x = tile_w - ov
        step_y = tile_h - ov

        # Determine how many rows and columns of pages are needed
        cols = max(1, math.ceil((canvas_w - ov) / step_x))
        rows = max(1, math.ceil((canvas_h - ov) / step_y))

        # Center the tile grid over the canvas
        total_grid_w = cols * step_x + ov
        total_grid_h = rows * step_y + ov

        start_x = -(total_grid_w - canvas_w) / 2
        start_y = -(total_grid_h - canvas_h) / 2

        # Exact coordinates of the canvas edges on the outer tiles
        canvas_top_y = margin - start_y
        canvas_bottom_y = margin + (canvas_h - (start_y + (rows - 1) * step_y))
        canvas_left_x = margin - start_x
        canvas_right_x = margin + (canvas_w - (start_x + (cols - 1) * step_x))

        for r in range(rows):
            for c in range(cols):
                x = start_x + c * step_x
                y = start_y + r * step_y

                tile_vsk = vsketch.Vsketch()
                tile_vsk._document = copy.deepcopy(vsk.document)

                # 1. Crop ONLY the artwork first, then shift into the paper margin
                tile_vsk.document.crop(x, y, x + tile_w, y + tile_h)
                # skip if nothing in this tile
                if tile_vsk.document.is_empty():
                    continue
                tile_vsk.document.translate(-x + margin, -y + margin)
                tile_vsk.document.page_size = (paper_w, paper_h)


                reg_lc = vp.LineCollection()


                # Draw markers near top/bottom canvas border
                if r == 0:
                    y_top = canvas_top_y
                else:
                    y_top = margin

                if r == rows - 1:
                    y_bot = canvas_bottom_y
                else:
                    y_bot = tile_h + margin


                # Right seam
                if c < cols - 1:
                    cx = margin + tile_w - (ov / 2)

                    self._add_crosshair(reg_lc, cx, y_top - reg_offset, cross_r)
                    self._add_crosshair(reg_lc, cx, y_bot + reg_offset, cross_r)

                # Left seam
                if c > 0:
                    cx = margin + (ov / 2)

                    self._add_crosshair(reg_lc, cx, y_top - reg_offset, cross_r)
                    self._add_crosshair(reg_lc, cx, y_bot + reg_offset, cross_r)

                # Bottom marker (only on the left/right most columns)
                if r < rows - 1:
                    cy = margin + tile_h - (ov / 2)
                    if c == 0:
                        self._add_crosshair(reg_lc, canvas_left_x - reg_offset, cy, cross_r)
                    if c == cols - 1:
                        self._add_crosshair(reg_lc, canvas_right_x + reg_offset, cy, cross_r)

                # Top marker (only on the left/right most columns)
                if r > 0:
                    cy = margin + (ov / 2)
                if c == 0:
                    self._add_crosshair(reg_lc, canvas_left_x - reg_offset, cy, cross_r)
                if c == cols - 1:
                    self._add_crosshair(reg_lc, canvas_right_x + reg_offset, cy, cross_r)

                 # Outer corner crop ticks marking the exact vsk.size() poster corners
                if r == 0 and c == 0:
                    self._add_crop_corner(reg_lc, canvas_left_x, canvas_top_y, -1, -1, crop_gap, crop_len)
                if r == 0 and c == cols - 1:
                    self._add_crop_corner(reg_lc, canvas_right_x, canvas_top_y, 1, -1, crop_gap, crop_len)
                if r == rows - 1 and c == 0:
                    self._add_crop_corner(reg_lc, canvas_left_x, canvas_bottom_y, -1, 1, crop_gap, crop_len)
                if r == rows - 1 and c == cols - 1:
                    self._add_crop_corner(reg_lc, canvas_right_x, canvas_bottom_y, 1, 1, crop_gap, crop_len)

                # Draw markers
                if len(reg_lc) > 0:
                    tile_vsk.document.add(reg_lc, layer_id=self.tile_reg_layer)

                # Save the tiled images to a folder to keep things tidy
                folder_path = master_path.parent / master_path.stem
                if not os.path.isdir(folder_path):
                    os.mkdir(folder_path)

                tile_path = folder_path / f"{master_path.stem}_tile_r{r}_c{c}.svg"
                vpype_cli.execute(
                    f'linemerge linesort write "{tile_path}"',
                    document=tile_vsk.document,
                )

                post_finalize_fn(self, tile_vsk, tile_path)
