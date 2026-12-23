"""Pictures are counted in the "not carried" note whether or not Pillow is installed (openpyxl skips them without it)."""
import subprocess
import sys
import textwrap

try:
    from PIL import Image as PILImage
except ImportError:                      # pragma: no cover
    PILImage = None

import pytest as _pytest

needs_pillow = _pytest.mark.skipif(PILImage is None, reason="Pillow is needed to build the test workbook")


def _make(tmp_path):
    import openpyxl
    from openpyxl.drawing.image import Image
    png = tmp_path / "p.png"
    PILImage.new("RGB", (4, 4), "red").save(png)
    wb = openpyxl.Workbook()
    wb.active["A1"] = 1
    for anchor in ("C1", "C8"):
        wb.active.add_image(Image(str(png)), anchor)
    wb.create_sheet("Two")["A1"] = 2
    out = tmp_path / "w.xlsx"
    wb.save(out)
    return out


@needs_pillow
def test_images_noted_with_pillow(tmp_path):
    from cellprose.writer import load_pair, count_dropped
    fwb, _ = load_pair(_make(tmp_path))
    assert count_dropped(fwb.worksheets[0], fwb._cellprose_pictures)["images"] == 2


@needs_pillow
def test_same_note_without_pillow(tmp_path):
    src = _make(tmp_path)
    code = textwrap.dedent("""
        import sys
        sys.modules["PIL"] = None            # makes `import PIL` fail, as on a machine without Pillow
        from cellprose.writer import load_pair, count_dropped, _picture_counts
        fwb, _ = load_pair(sys.argv[1])
        assert not fwb.worksheets[0]._images        # openpyxl really did skip them
        print(count_dropped(fwb.worksheets[0], fwb._cellprose_pictures)["images"], count_dropped(fwb.worksheets[1], fwb._cellprose_pictures)["images"])
    """)
    r = subprocess.run([sys.executable, "-c", code, str(src)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["2", "0"]
