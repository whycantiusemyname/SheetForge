"""Optional presentation of any two-dimensional result. No algorithm-specific logic."""

from ..views import BLUE, GREEN, INK, MUTED, WHITE, formula, highlight
from .formulas import a1

FIRST_Y, FIRST_X = 6, 8
PIXELS = 20


def cells(region):
    for i, source in enumerate(region.cells()):
        y, x = divmod(i, region.width)
        yield a1(FIRST_Y + y, FIRST_X + x), source


def references(grid):
    out = {"C4": "Details!C4"}
    for i, r in enumerate(grid.readouts, 14):
        out[f"C{i}"] = f'IF($C$4="RETURNED",Details!{r.cells()[0]},"")'
    for dest, source in cells(grid.bitmap):
        out[dest] = f'IF($C$4="RETURNED",Details!{source},"")'
    return out


def render(book, sheet, grid, initial, refs, fmt):
    region = grid.bitmap
    p = grid.inputs[0].port
    height, width = region.height, region.width
    is_text = p.type.kind == "Text"
    sheet.hide_gridlines(2)
    sheet.set_tab_color(GREEN)
    sheet.set_zoom(85 if height > 24 else 95)
    sheet.set_column_pixels(0, 0, 24)
    sheet.set_column_pixels(1, 1, 152)
    sheet.set_column_pixels(2, 2, 390 if is_text and p.type.width > 32 else 280)
    sheet.set_column_pixels(3, width + 10, PIXELS)
    sheet.set_default_row(15)
    for i in range(FIRST_Y - 1, FIRST_Y + height - 1):
        # Excel snaps column widths to font metrics. A slightly taller row
        # keeps the printed cells close to square with the default Office font.
        sheet.set_row_pixels(i, PIXELS + 2)
    sheet.set_landscape()
    sheet.fit_to_pages(1, 1)
    sheet.set_margins(0.3, 0.3, 0.35, 0.35)
    sheet.print_area(0, 0, max(28, FIRST_Y + height + 2), FIRST_X + width + 2)

    def style(**kw):
        return book.add_format(
            {"font_name": "Arial", "font_size": 10, "font_color": INK, "valign": "vcenter", **kw}
        )

    banner = style(bg_color=INK, font_color=WHITE, bold=True, indent=1)
    title = style(font_size=15, bold=True)
    light = style(font_color=MUTED, font_size=10)
    value = style(
        bg_color="#DEEDFF",
        font_color=BLUE,
        bold=True,
        font_size=12,
        num_format="@" if is_text else "General",
        shrink=is_text,
        indent=1,
        locked=False,
    )
    black = book.add_format({"bg_color": "#000000"})
    pixel = book.add_format({"num_format": ";;;", "bg_color": WHITE})
    sheet.set_row(1, 26)
    sheet.write_string("B2", "SheetForge", title)
    sheet.write_string("C2", grid.name, fmt["function"])
    sheet.write_string("B4", "Run status", fmt["label"])
    formula(sheet, "C4", refs["C4"], fmt["state"])
    highlight(sheet, "C4", '=C4<>"RETURNED"', fmt["invalid"])
    sheet.merge_range("B6:C6", "01    Input", banner)
    sheet.write_string("B8", p.name, fmt["input_label"])
    if is_text:
        sheet.write_string("C8", initial[p.name], value)
    else:
        sheet.write("C8", initial[p.name], value)
    instruction = (
        f"Enter up to {p.type.width} ASCII characters in C8."
        if is_text
        else f"Enter a {p.type} value in C8."
    )
    sheet.merge_range("B10:C10", instruction, light)
    hint = (
        "For web links, include https:// and press Enter."
        if is_text and initial[p.name].startswith("https://")
        else "Press Enter to recalculate the grid on the right."
    )
    sheet.merge_range("B11:C11", hint, light)
    sheet.merge_range("B13:C13", "02    Output", banner)
    for i, r in enumerate(grid.readouts, 14):
        sheet.write_string(f"B{i}", r.port.name, fmt["label"])
        formula(sheet, f"C{i}", refs[f"C{i}"], fmt["state"])
    vectors = [r for r in grid.outputs if r.port.type.shape and r != region]
    for i, r in enumerate(vectors[: 5 - len(grid.readouts)], 14 + len(grid.readouts)):
        sheet.write_string(f"B{i}", r.port.name, fmt["label"])
        sheet.write_string(f"C{i}", f"{r.port.type.size} values  /  Details!{r.span}", light)
    sheet.write_string("B19", "Grid", fmt["label"])
    sheet.write_string("C19", f"{region.port.name}   /   {height} × {width}", fmt["name"])
    sheet.write_string("B20", "Formulas", fmt["label"])
    sheet.write_string("C20", f"{grid.count:,} native Excel formulas", light)
    sheet.merge_range("B22:C22", "03    Inspect", banner)
    sheet.merge_range("B24:C24", "Details shows the numeric results for every output.", light)
    sheet.merge_range("B25:C25", "Calc links each formula to its source position.", light)
    sheet.merge_range("B27:C27", "No macros, Python runtime or network connection required.", light)
    for cell, _ in cells(region):
        formula(sheet, cell, refs[cell], pixel)
    first = a1(FIRST_Y, FIRST_X)
    last = a1(FIRST_Y + height - 1, FIRST_X + width - 1)
    on = "TRUE()" if region.port.type.kind == "Bool" else "1"
    highlight(sheet, f"{first}:{last}", f'=AND($C$4="RETURNED",{first}={on})', black)
