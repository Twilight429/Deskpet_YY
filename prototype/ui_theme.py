"""Warm desktop skin for the existing native controls."""
from math import ceil, sqrt
import tkinter as tk
from tkinter import ttk


FONT = "Microsoft YaHei UI"
PAPER = "#fbefd9"
CARD = "#fff8e9"
FIELD = "#fffdf5"
INK = "#49352a"
MUTED = "#76614e"
COCOA = "#865638"
COCOA_DARK = "#613d2c"
GOLD = "#f5cf89"
LINE = "#dec4a0"
SAGE = "#dce8cf"


def rounded_rectangle(canvas, x1, y1, x2, y2, radius, **options):
    radius = min(radius, (x2-x1)/2, (y2-y1)/2)
    return canvas.create_polygon(
        x1+radius, y1, x2-radius, y1, x2, y1, x2, y1+radius,
        x2, y2-radius, x2, y2, x2-radius, y2, x1+radius, y2,
        x1, y2, x1, y2-radius, x1, y1+radius, x1, y1,
        smooth=True, splinesteps=24, **options,
    )


class RoundedPanel(tk.Frame):
    def __init__(self, parent, *, background=PAPER, color=CARD, padding=(12, 10)):
        super().__init__(parent, bg=background, bd=0, highlightthickness=0)
        self.surface = tk.Canvas(self, bg=background, bd=0, highlightthickness=0)
        self.surface.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=color)
        self.body.pack(fill="both", expand=True, padx=padding[0], pady=padding[1])
        self.surface.bind("<Configure>", self._draw)

    def _draw(self, event):
        self.surface.delete("all")
        if event.width < 4 or event.height < 4:
            return
        rounded_rectangle(self.surface, 0, 2, event.width-1, event.height-1, 15, fill="#ead7bb", outline="")
        rounded_rectangle(self.surface, 1, 1, event.width-2, event.height-3, 15,
                          fill=self.body.cget("bg"), outline=LINE)


def _pill_image(root, fill, border):
    width, height = 38, 32
    image = tk.PhotoImage(master=root, width=width, height=height)
    for inset, color in ((0, border), (1, fill)):
        radius = 13 - inset
        for y in range(inset, height-inset):
            offset = max(0, radius-y+inset, y-(height-1-inset-radius))
            edge = inset + ceil(radius - sqrt(radius**2-offset**2))
            image.put(color, to=(edge, y, width-edge, y+1))
    return image


def _style_button(root, style, name, colors, foreground, padding):
    images = [_pill_image(root, fill, edge) for fill, edge in colors]
    element = f"{name}.Surface"
    style.element_create(element, "image", images[0], ("disabled", images[3]), ("pressed", images[2]),
                         ("active", images[1]), ("focus", images[1]), border=14, padding=0, sticky="nsew")
    style.layout(name, [(element, {"sticky": "nsew", "children": [("Button.padding", {"sticky": "nsew",
                       "children": [("Button.label", {"sticky": "nsew"})]})]})])
    style.configure(name, foreground=foreground, background=PAPER, padding=padding, font=(FONT, 9), width=0)
    style.map(name, foreground=[("disabled", "#816e5b")])
    return images


def install_theme(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    root.option_add("*Toplevel.background", PAPER)
    root.option_add("*Text.background", FIELD)
    root.option_add("*Text.foreground", INK)
    root.option_add("*Text.insertBackground", INK)
    root.option_add("*Text.selectBackground", "#edd19b")
    root.option_add("*Text.selectForeground", INK)
    root.option_add("*Text.highlightBackground", LINE)
    root.option_add("*Text.highlightColor", COCOA)
    root.option_add("*Text.highlightThickness", 1)
    root.option_add("*Text.borderWidth", 0)
    root.option_add("*Text.padX", 8)
    root.option_add("*Text.padY", 6)
    root.option_add("*Text.font", f"{{{FONT}}} 10")
    root.option_add("*TCombobox*Listbox.font", f"{{{FONT}}} 9")
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", INK)
    root.option_add("*TCombobox*Listbox.selectBackground", GOLD)
    root.option_add("*TCombobox*Listbox.selectForeground", INK)

    style.configure(".", font=(FONT, 9), background=PAPER, foreground=INK, bordercolor=LINE,
                    lightcolor=LINE, darkcolor=LINE, troughcolor="#efddbf", selectbackground=GOLD,
                    selectforeground=INK, focuscolor=COCOA)
    style.configure("TLabel", background=PAPER, foreground=INK)
    style.configure("TCheckbutton", background=PAPER, indicatorsize=13, indicatorcolor=FIELD, font=(FONT, 9))
    style.map("TCheckbutton", indicatorcolor=[("selected", GOLD)], background=[("active", PAPER)])
    style.configure("Card.TCheckbutton", background=CARD)
    style.map("Card.TCheckbutton", background=[("active", CARD)])
    style.configure("TEntry", fieldbackground=FIELD, foreground=INK, padding=5, font=(FONT, 9))
    style.configure("TCombobox", fieldbackground=FIELD, background="#f7e2bb", foreground=INK,
                    arrowcolor=COCOA, padding=5, font=(FONT, 9))
    style.map("TCombobox", fieldbackground=[("readonly", FIELD), ("disabled", PAPER)],
              foreground=[("disabled", MUTED)], bordercolor=[("focus", COCOA)])
    style.configure("Treeview", background=FIELD, fieldbackground=FIELD, foreground=INK, rowheight=26,
                    borderwidth=1, relief="solid", font=(FONT, 9))
    style.map("Treeview", background=[("selected", SAGE)], foreground=[("selected", INK)])
    style.configure("Treeview.Heading", background="#ead5ae", foreground=COCOA_DARK,
                    relief="flat", padding=(8, 6), font=(FONT, 9, "bold"))
    style.map("Treeview.Heading", background=[("active", GOLD)])
    style.configure("TNotebook", background=PAPER, borderwidth=1, tabmargins=(3, 3, 3, 0))
    style.configure("TNotebook.Tab", background="#efdec1", foreground=MUTED, padding=(12, 6))
    style.map("TNotebook.Tab", background=[("selected", GOLD), ("active", "#f4e3c2")],
              foreground=[("selected", COCOA_DARK)])
    for direction in ("Vertical", "Horizontal"):
        style.configure(f"{direction}.TScrollbar", background="#dbb78a", troughcolor="#f0dfc3",
                        arrowcolor=COCOA, bordercolor=PAPER, lightcolor="#dbb78a", darkcolor="#dbb78a",
                        arrowsize=11, gripcount=0)
        style.map(f"{direction}.TScrollbar", background=[("active", "#c79e71")])

    disabled = ("#f1e8d7", "#dbc8ae")
    cream = (("#f5e5c8", "#dac29d"), ("#f9eaca", "#b9885c"), ("#ead4ad", "#aa7a51"), disabled)
    gold = ((GOLD, "#bc8b52"), ("#ffdc9c", "#a36b3b"), ("#e6b76d", "#996237"), disabled)
    copper = (("#a7704d", "#734a34"), ("#bb855c", "#e9c488"), ("#8e583b", "#edcb91"), disabled)
    root._theme_images = []
    for name, colors, text, padding in (
        ("TButton", cream, COCOA_DARK, (12, 5)),
        ("Primary.TButton", gold, COCOA_DARK, (14, 6)),
        ("Header.TButton", gold, COCOA_DARK, (12, 5)),
        ("Close.TButton", copper, CARD, (8, 3)),
    ):
        root._theme_images.extend(_style_button(root, style, name, colors, text, padding))
    style.configure("Compact.TButton", padding=(12, 4))
    style.configure("Header.TButton", background=COCOA)
    style.configure("Close.TButton", background=COCOA, font=(FONT, 13))
    return style
