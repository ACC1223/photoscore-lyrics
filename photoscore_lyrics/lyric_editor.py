"""Desktop editor for lyrics attached to a PhotoScore OPT score."""

from dataclasses import replace
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from xml.dom import DOMException
from xml.etree.ElementTree import ParseError
from xml.parsers.expat import ExpatError

from PIL import Image, ImageTk

from .chord_lyrics import fill_chord_lyrics
from .lyric_project import LYRIC_LANGUAGES, LyricEntry, LyricProject
from .lyric_scan import scan_page
from .lyric_timing import copy_across_voices, load_timeline
from .native_opt import NativeLyric, encode_opt_lyric
from .ocr_client import OcrClient, service_url
from .ocr_protocol import DEFAULT_OCR_URL
from .sibelius_lyrics import make_transfer


PAPER = "#faf9f6"
PANEL = "#f2f4f4"
INK = "#152321"
MUTED = "#586862"
ACCENT = "#146655"
REVIEW = "#995119"
FONT = "Microsoft YaHei UI"
LABELS = {"original": "原有", "manual": "已校对", "draft": "自动挂接", "review": "待核对", "unassigned": "待挂接"}
OPT_TYPES = [("PhotoScore 乐谱", "*.opt")]
PROJECT_TYPES = [("歌词工程", "*.lyrics.json")]
XML_TYPES = [("MusicXML", "*.musicxml *.xml")]


class ScanLyricsDialog(simpledialog.Dialog):
    def __init__(self, parent, scope, languages):
        self.scope = scope
        self.languages = languages
        super().__init__(parent, "扫描歌词")

    def body(self, master):
        ttk.Label(master, text=self.scope).pack(anchor="w", padx=10, pady=(8, 10))
        language_row = ttk.LabelFrame(master, text="扫描语言，可多选", padding=(8, 5))
        language_row.pack(fill="x", padx=10)
        self.selected = {}
        for code, label in LYRIC_LANGUAGES:
            variable = tk.BooleanVar(master, value=code in self.languages)
            self.selected[code] = variable
            ttk.Checkbutton(language_row, text=label, variable=variable).pack(side="left", padx=5)
        policy = ttk.LabelFrame(master, text="已有结果", padding=(8, 5))
        policy.pack(fill="x", padx=10, pady=(8, 3))
        self.keep_existing = tk.BooleanVar(master, value=True)
        first = ttk.Radiobutton(policy, text="保留并补充", variable=self.keep_existing, value=True)
        first.pack(anchor="w")
        ttk.Radiobutton(policy, text="用新扫描结果替换", variable=self.keep_existing, value=False).pack(anchor="w")
        return first

    def buttonbox(self):
        buttons = ttk.Frame(self, padding=8)
        buttons.pack(fill="x")
        ttk.Button(buttons, text="取消", command=self.cancel).pack(side="right", padx=4)
        ttk.Button(buttons, text="开始扫描", command=self.ok).pack(side="right", padx=4)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        if not any(variable.get() for variable in self.selected.values()):
            messagebox.showinfo("扫描语言", "请至少选择一种语言。", parent=self)
            return False
        return True

    def apply(self):
        languages = tuple(code for code, variable in self.selected.items() if variable.get())
        self.result = languages, self.keep_existing.get()


class VoiceCopyDialog(simpledialog.Dialog):
    def __init__(self, parent, voices, selected, whole_default=False):
        self.voices = voices
        self.selected = selected
        self.whole_default = whole_default
        super().__init__(parent, "按节奏复制歌词")

    def body(self, master):
        self.source = ttk.Combobox(master, values=list(self.voices), state="readonly", width=25)
        self.target = ttk.Combobox(master, values=list(self.voices), state="readonly", width=25)
        for index, (label, control) in enumerate((("源谱表及声部", self.source), ("目标谱表及声部", self.target))):
            ttk.Label(master, text=label).grid(row=index, column=0, sticky="w", padx=8, pady=6)
            control.grid(row=index, column=1, padx=8, pady=6)
        labels = list(self.voices)
        start = next((label for label in labels if self.voices[label] == self.selected), labels[0])
        self.source.set(start)
        self.target.set(next(label for label in labels if label != start))
        self.whole = tk.BooleanVar(value=self.whole_default)
        ttk.Checkbutton(master, text="复制源声部全部歌词", variable=self.whole).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=8, pady=5)
        return self.target

    def validate(self):
        if self.source.get() == self.target.get():
            messagebox.showerror("请选择不同的目标声部", "源声部和目标声部相同。", parent=self)
            return False
        return True

    def apply(self):
        self.result = self.voices[self.source.get()], self.voices[self.target.get()], self.whole.get()


class LyricEditor:
    def __init__(self, root, cache=None, *, ocr_url=DEFAULT_OCR_URL, ocr_token=None):
        self.root = root
        self.cache = cache
        self.ocr_url = service_url(ocr_url)
        self.ocr_token_url = self.ocr_url
        self.ocr_token = ocr_token
        self.project = None
        self.project_path = None
        self.timeline = None
        self.dirty = False
        self.page = 1
        self.row = None
        self.note = None
        self.selected_entry = None
        self.pending = None
        self.undo_stack = []
        self.redo_stack = []
        self.zoom = .56
        self.image_scale = 1.0
        self.raster = None
        self.photo = None
        self.changes = Queue()
        self.worker = None
        self.cancel = Event()
        self.verse = tk.StringVar(value="1")
        self.lyric_filter = tk.StringVar(value="全部")
        self.match_voice = tk.StringVar(value="自动")
        self.input_text = tk.StringVar()
        self.status = tk.StringVar(value="打开 PhotoScore 另存的 OPT")
        self.title = tk.StringVar(value="歌词校订")
        self.subheading = tk.StringVar(value=self.ocr_url)
        self.selection_label = tk.StringVar(value="在谱面点一个音符")
        self.page_count = tk.StringVar(value="")
        self.zoom_label = tk.StringVar(value="56%")
        self._build()
        self.root.after(80, self._poll)

    def _build(self):
        root = self.root
        root.title("歌词校订")
        root.geometry("1390x880")
        root.minsize(1030, 630)
        root.configure(background=PAPER)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10), foreground=INK, background=PAPER)
        style.configure("TButton", padding=(10, 6), relief="flat", background="#e8ecea")
        style.map("TButton", background=[("pressed", "#cddbd7"), ("active", "#dce8e4")])
        style.configure("Accent.TButton", foreground="#ffffff", background=ACCENT)
        style.map("Accent.TButton", background=[("pressed", "#125244"), ("active", "#1d7a67"),
                                                ("disabled", "#a9bbb5")])
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Panel.TLabel", background=PANEL)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("PanelMuted.TLabel", foreground=MUTED, background=PANEL)
        style.configure("Treeview", font=(FONT, 10), rowheight=29, background="#ffffff",
                        fieldbackground="#ffffff", borderwidth=0)
        style.configure("Treeview.Heading", relief="flat", font=(FONT, 9, "bold"), background="#e3e9e6")
        style.map("Treeview", background=[("selected", "#d1e8df")], foreground=[("selected", INK)])

        header = ttk.Frame(root, padding=(22, 14, 22, 10))
        header.pack(fill="x")
        ttk.Label(header, textvariable=self.title, font=(FONT, 19, "bold")).pack(side="left")
        ttk.Label(header, textvariable=self.subheading, style="Muted.TLabel").pack(side="left", padx=17)
        ttk.Button(header, text="打开 OPT…", command=self.open_score).pack(side="right")
        ttk.Button(header, text="打开工程…", command=self.open_project).pack(side="right", padx=7)
        ttk.Button(header, text="OCR 服务…", command=self.configure_ocr).pack(side="right")

        toolbar = ttk.Frame(root, padding=(22, 0, 22, 12))
        toolbar.pack(fill="x")
        self.scan_all_button = ttk.Button(toolbar, text="扫描整谱", style="Accent.TButton", command=lambda: self.start_scan())
        self.scan_page_button = ttk.Button(toolbar, text="扫描本页", command=lambda: self.start_scan([self.page]))
        self.stop_button = ttk.Button(toolbar, text="停止", command=self.request_stop)
        self.save_button = ttk.Button(toolbar, text="保存工程…", command=self.save)
        self.source_button = ttk.Button(toolbar, text="选择原谱…", command=self.choose_source)
        self.undo_button = ttk.Button(toolbar, text="撤销", command=self.undo)
        self.redo_button = ttk.Button(toolbar, text="重做", command=self.redo)
        self.copy_button = ttk.Button(toolbar, text="跨声部复制…", command=self.copy_voice)
        for control in (self.scan_all_button, self.scan_page_button, self.stop_button, self.source_button,
                        self.undo_button, self.redo_button, self.copy_button):
            control.pack(side="left", padx=(0, 6))
        self.export_button = ttk.Button(toolbar, text="另存 OPT…", command=self.export_opt)
        other_exports = ttk.Menubutton(toolbar, text="导出歌词")
        self.export_menu = tk.Menu(other_exports, tearoff=False)
        self.export_menu.add_command(label="导出 Sibelius 歌词…", command=self.export_sibelius)
        self.export_menu.add_command(label="补齐 MusicXML 和弦歌词…", command=self.export_chord_lyrics)
        other_exports.configure(menu=self.export_menu)
        self.export_button.pack(side="right")
        other_exports.pack(side="right", padx=6)
        self.save_button.pack(side="right", padx=6)

        panel = ttk.Panedwindow(root, orient=tk.HORIZONTAL)
        panel.pack(fill="both", expand=True, padx=22)
        sidebar = ttk.Frame(panel, width=142, padding=(10, 12), style="Panel.TFrame")
        panel.add(sidebar, weight=0)
        ttk.Label(sidebar, text="谱页", style="Panel.TLabel", font=(FONT, 11, "bold")).pack(anchor="w")
        ttk.Label(sidebar, textvariable=self.page_count, style="PanelMuted.TLabel").pack(anchor="w", pady=(1, 10))
        self.page_list = ttk.Treeview(sidebar, columns=("state",), show="headings", selectmode="browse", height=13)
        self.page_list.heading("state", text="页码 / 识别")
        self.page_list.column("state", width=113, minwidth=90)
        self.page_list.pack(fill="both", expand=True)
        self.page_list.bind("<<TreeviewSelect>>", self._select_page)
        nav = ttk.Frame(sidebar, style="Panel.TFrame")
        nav.pack(fill="x", pady=(10, 0))
        ttk.Button(nav, text="‹", width=4, command=lambda: self._goto(self.page - 1)).pack(side="left")
        ttk.Button(nav, text="›", width=4, command=lambda: self._goto(self.page + 1)).pack(side="right")

        central = ttk.Frame(panel)
        central.rowconfigure(0, weight=1)
        central.columnconfigure(0, weight=1)
        panel.add(central, weight=5)
        self.canvas = tk.Canvas(central, background="#dee6e2", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(central, orient="vertical", command=self.canvas.yview)
        xscroll = ttk.Scrollbar(central, orient="horizontal", command=self.canvas.xview)
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.canvas.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        self.canvas.bind("<Button-1>", self._click_score)
        self.canvas.bind("<MouseWheel>", lambda event: self.canvas.yview_scroll(-int(event.delta / 120) * 3, "units"))
        self.canvas.bind("<Shift-MouseWheel>", lambda event: self.canvas.xview_scroll(-int(event.delta / 120) * 3, "units"))
        self.canvas.bind("<Control-MouseWheel>", self._wheel_zoom)
        zoom = ttk.Frame(central, padding=(3, 6))
        zoom.grid(row=2, column=0, sticky="ew")
        ttk.Button(zoom, text="−", width=3, command=lambda: self._zoom(.8)).pack(side="right")
        ttk.Button(zoom, text="+", width=3, command=lambda: self._zoom(1.25)).pack(side="right")
        ttk.Label(zoom, textvariable=self.zoom_label, width=7, anchor="center").pack(side="right")
        ttk.Button(zoom, text="适合宽度", command=self.fit_width).pack(side="right", padx=4)

        inspector = ttk.Frame(panel, width=305, padding=(12, 12), style="Panel.TFrame")
        panel.add(inspector, weight=0)
        ttk.Label(inspector, text="歌词校对", style="Panel.TLabel", font=(FONT, 11, "bold")).pack(anchor="w")
        filters = ttk.Frame(inspector, style="Panel.TFrame")
        filters.pack(fill="x", pady=(8, 6))
        ttk.Label(filters, text="段落", style="Panel.TLabel").pack(side="left")
        verse = ttk.Spinbox(filters, from_=1, to=99, width=4, textvariable=self.verse,
                            state="readonly", command=self._verse_changed)
        verse.pack(side="left", padx=7)
        statuses = ttk.Combobox(filters, textvariable=self.lyric_filter, values=("全部", "待核对", "待挂接"),
                                state="readonly", width=7)
        statuses.pack(side="right")
        statuses.bind("<<ComboboxSelected>>", lambda _: self._refresh_lyrics())
        list_frame = ttk.Frame(inspector)
        list_frame.pack(fill="both", expand=True)
        self.lyric_list = ttk.Treeview(list_frame, columns=("word", "row", "status"), show="headings",
                                      selectmode="extended", height=12)
        for column, label, width in (("word", "歌词", 74), ("row", "谱表", 56), ("status", "状态", 100)):
            self.lyric_list.heading(column, text=label)
            self.lyric_list.column(column, width=width, minwidth=42)
        self.lyric_list.tag_configure("review", foreground=REVIEW)
        self.lyric_list.tag_configure("unassigned", foreground=REVIEW)
        self.lyric_list.tag_configure("manual", foreground=ACCENT)
        self.lyric_list.pack(fill="both", expand=True, side="left")
        lyric_scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.lyric_list.yview)
        lyric_scroll.pack(side="right", fill="y")
        self.lyric_list.configure(yscrollcommand=lyric_scroll.set)
        self.lyric_list.bind("<<TreeviewSelect>>", self._select_entry)
        self.lyric_list.bind("<Delete>", lambda _: self.delete_selected())
        ttk.Label(inspector, textvariable=self.selection_label, style="PanelMuted.TLabel",
                  wraplength=258).pack(anchor="w", pady=(10, 3))
        self.input = ttk.Entry(inspector, textvariable=self.input_text, font=(FONT, 15))
        self.input.pack(fill="x")
        self.input.bind("<Return>", lambda _: self.apply_edit())
        self.input.bind("<Tab>", self._next_note)
        edits = ttk.Frame(inspector, style="Panel.TFrame")
        edits.pack(fill="x", pady=6)
        ttk.Button(edits, text="应用", style="Accent.TButton", command=self.apply_edit).pack(side="left")
        ttk.Button(edits, text="换挂音符", command=lambda: self._set_pending("move")).pack(side="left", padx=4)
        ttk.Button(edits, text="删除", command=self.delete_selected).pack(side="right")
        actions = ttk.Frame(inspector, style="Panel.TFrame")
        actions.pack(fill="x")
        ttk.Button(actions, text="延伸到…", command=lambda: self._set_pending("extend")).pack(side="left")
        ttk.Button(actions, text="重扫此谱表", command=self.rescan_row).pack(side="right")
        matching = ttk.Frame(inspector, style="Panel.TFrame")
        matching.pack(fill="x", pady=(7, 0))
        ttk.Label(matching, text="补挂声部", style="Panel.TLabel").pack(side="left")
        ttk.Combobox(matching, textvariable=self.match_voice, values=("自动", "1", "2", "3", "4"),
                     state="readonly", width=5).pack(side="left", padx=6)

        statusbar = ttk.Frame(root, padding=(22, 10, 22, 12))
        statusbar.pack(fill="x")
        ttk.Label(statusbar, textvariable=self.status, style="Muted.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(statusbar, length=170, mode="determinate")
        self.progress.pack(side="right")
        root.bind("<Control-s>", lambda _: self.save())
        root.bind("<Control-z>", lambda _: self.undo())
        root.bind("<Control-y>", lambda _: self.redo())
        root.bind("<Escape>", lambda _: self._cancel_pending())
        self._buttons()
        self._render()

    def _buttons(self):
        opened = self.project is not None
        busy = self.worker is not None
        for button in (self.scan_all_button, self.scan_page_button, self.source_button):
            button.configure(state=tk.NORMAL if opened and not busy else tk.DISABLED)
        for button in (self.save_button, self.export_button, self.copy_button):
            button.configure(state=tk.NORMAL if opened else tk.DISABLED)
        self.export_menu.entryconfigure(0, state=tk.NORMAL if opened else tk.DISABLED)
        self.stop_button.configure(state=tk.NORMAL if busy else tk.DISABLED)
        self.undo_button.configure(state=tk.NORMAL if self.undo_stack else tk.DISABLED)
        self.redo_button.configure(state=tk.NORMAL if self.redo_stack else tk.DISABLED)

    def _can_switch(self):
        if self.worker is not None:
            self.status.set("扫描正在进行，可先停止扫描")
            return False
        if not self.dirty:
            return True
        choice = messagebox.askyesnocancel("保存歌词工程", "切换前保存当前歌词工程？", parent=self.root)
        return choice is False or (choice is True and self.save())

    def open_score(self):
        filename = filedialog.askopenfilename(parent=self.root, title="打开 PhotoScore 乐谱", filetypes=OPT_TYPES)
        if filename and self._can_switch():
            self.load_file(Path(filename))

    def open_project(self):
        filename = filedialog.askopenfilename(parent=self.root, title="打开歌词工程", filetypes=PROJECT_TYPES)
        if filename and self._can_switch():
            self.load_file(Path(filename), is_project=True)

    def load_file(self, path, *, is_project=False):
        try:
            project = LyricProject.open(path) if is_project else LyricProject(path, self.cache)
        except (OSError, TypeError, ValueError, KeyError) as error:
            messagebox.showerror("无法打开", str(error), parent=self.root)
            return
        self.project = project
        self.timeline = None
        self.project_path = path if is_project else None
        self.dirty = False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.page = 1
        self.title.set(project.score.stem)
        self.root.title(f"歌词校订 · {path.name}")
        self._refresh_pages()
        self._load_page()
        self.root.after(120, self.fit_width)
        self._buttons()

    def choose_source(self):
        filename = filedialog.askopenfilename(parent=self.root, title="选择原谱",
                                              filetypes=[("PDF 或谱图", "*.pdf *.png *.jpg *.jpeg *.tif *.bmp")])
        if filename and self.project:
            self.project.image_source = Path(filename)
            self.dirty = True
            self._load_page()

    def _refresh_pages(self):
        if not self.project:
            return
        self.page_count.set(f"{len(self.project.pages)} 页")
        for item in self.project.pages:
            page = item.number
            pending = sum(entry.page == page and entry.needs_attention for entry in self.project.entries)
            status = "有问题" if page in self.project.scan_issues or item.error else (
                f"待处理 {pending}" if pending else ("已扫描" if page in self.project.scanned_pages else "未扫描"))
            values = (f"{page:02d}   {status}",)
            if self.page_list.exists(str(page)):
                self.page_list.item(str(page), values=values)
            else:
                self.page_list.insert("", "end", str(page), values=values)
        for row in self.page_list.get_children():
            if int(row) > len(self.project.pages):
                self.page_list.delete(row)
        self.page_list.selection_set(str(self.page))

    def _select_page(self, _):
        selected = self.page_list.selection()
        if selected:
            self._goto(int(selected[0]))

    def _goto(self, page):
        if self.project and 1 <= page <= len(self.project.pages) and page != self.page:
            self.page = page
            self.page_list.selection_set(str(page))
            self._load_page()

    def _load_page(self):
        self.row = self.note = self.pending = self.selected_entry = None
        self.input.configure(state=tk.NORMAL)
        self.input_text.set("")
        self.selection_label.set("在谱面点一个音符")
        self.raster = None
        try:
            self.raster, self.image_scale = self.project.raster(self.page)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
        else:
            report = self.project.scan_issues.get(self.page) or self.project.pages[self.page - 1].error
            self.status.set(f"第 {self.page} 页 · {report}" if report else f"第 {self.page} 页")
        self.canvas.yview_moveto(0)
        self.canvas.xview_moveto(0)
        self._refresh_lyrics()
        self._render()

    def _verse_changed(self):
        self._cancel_pending()
        if self.note is not None:
            self._select_note(self.note)
        else:
            self.selected_entry = None
            self.input_text.set("")
        self._refresh_lyrics()
        self._overlay()

    def _refresh_lyrics(self):
        self.lyric_list.delete(*self.lyric_list.get_children())
        if not self.project:
            return
        active = int(self.verse.get())
        indexed = [(index, entry) for index, entry in enumerate(self.project.entries)
                   if entry.page == self.page and entry.verse == active and entry.status != "deleted"]
        indexed.sort(key=lambda pair: (pair[1].row, self._entry_x(pair[1])))
        status_filter = self.lyric_filter.get()
        for index, entry in indexed:
            if ((status_filter == "待核对" and not entry.needs_review)
                    or (status_filter == "待挂接" and not entry.needs_anchor)):
                continue
            self.lyric_list.insert("", "end", str(index), values=(entry.text, entry.row, LABELS[entry.status]),
                                   tags=(entry.status,))
            if index == self.selected_entry:
                self.lyric_list.selection_set(str(index))

    def _entry_x(self, entry):
        if entry.bounds:
            return entry.bounds[0]
        if entry.note_offset is not None:
            return self.project.notes[entry.note_offset][2].midpoint
        return 0

    def _selected_indices(self):
        selected = set(self.lyric_list.selection())
        return [int(index) for index in self.lyric_list.get_children() if index in selected]

    def _select_entry(self, _):
        selected = self._selected_indices()
        if not self.project or not selected:
            return
        focus = self.lyric_list.focus()
        index = int(focus) if focus and int(focus) in selected else selected[0]
        self._activate_entry(index, count=len(selected))

    def _activate_entry(self, index, count=1):
        entry = self.project.entries[index]
        self.selected_entry = index
        self.note = entry.note_offset
        self.row = entry.row
        self.input.configure(state=tk.NORMAL if count == 1 else tk.DISABLED)
        self.input_text.set(entry.text if count == 1 else "")
        anchor = self.project.notes[self.note][2] if self.note is not None else None
        chord = self._chord_label(anchor)
        self.selection_label.set(f"已选中 {count} 字 · 可批量应用或删除" if count > 1
                                 else f"第 {entry.row} 条谱表 · {LABELS[entry.status]}{chord}")
        bounds = entry.bounds or (anchor.bounds if anchor is not None else None)
        if bounds:
            self._show_bounds(bounds)
        self._overlay()

    def _render(self):
        self.canvas.delete("all")
        self.photo = None
        if self.raster is None:
            self.canvas.configure(scrollregion=(0, 0, 1, 1))
            title = "打开 PhotoScore 导出的 OPT" if self.project is None else "请选择此页对应的原谱"
            self.canvas.create_text(34, 50, anchor="nw", text=title, fill=MUTED, font=(FONT, 14, "bold"))
            return
        width = max(1, round(self.raster.width * self.zoom))
        height = max(1, round(self.raster.height * self.zoom))
        rendered = self.raster.convert("L").resize((width, height), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(rendered, master=self.root)
        self.canvas.create_image(12, 12, image=self.photo, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, width + 24, height + 24))
        self.zoom_label.set(f"{self.zoom:.0%}")
        self._overlay()

    def _coordinate(self, value):
        return 12 + value * self.zoom / self.image_scale

    def _overlay(self):
        self.canvas.delete("overlay")
        if self.raster is None or self.project is None:
            return
        item = self.project.pages[self.page - 1]
        active = int(self.verse.get())
        if self.row is not None and 1 <= self.row <= len(item.rows):
            for note in item.rows[self.row - 1].notes:
                x0, y0, x1, y1 = map(self._coordinate, note.bounds)
                active_note = self.note == note.offset
                self.canvas.create_rectangle(x0 - 2, y0 - 2, x1 + 2, y1 + 2,
                                             outline=ACCENT if active_note else "#aecec3",
                                             width=2 if active_note else 1, tags=("overlay",))
        size = max(9, min(18, round(self.zoom * 27)))
        for entry in self.project.entries:
            if entry.page != self.page or entry.verse != active or entry.status == "deleted":
                continue
            row = item.rows[entry.row - 1]
            color = REVIEW if entry.needs_attention else ACCENT
            if entry.note_offset is not None:
                anchor = self.project.notes[entry.note_offset][2]
                x = self._coordinate(anchor.midpoint)
                y = self._coordinate(row.bounds[3]) + size * (1.35 + (active - 1) * 1.25)
                if self.note == anchor.offset:
                    self.canvas.create_line(x, self._coordinate(anchor.bounds[3]), x, y, fill=color,
                                            dash=(3, 2), tags=("overlay",))
                if entry.through_offset is not None:
                    end = self.project.notes.get(entry.through_offset)
                    if end is not None and end[:2] == (entry.page, entry.row):
                        self.canvas.create_line(x, y + size // 2, self._coordinate(end[2].midpoint), y + size // 2,
                                                fill=color, tags=("overlay",))
            elif entry.bounds is not None:
                x0, y0, x1, y1 = map(self._coordinate, entry.bounds)
                self.canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=2, tags=("overlay",))
                x, y = (x0 + x1) / 2, y1 + size
            else:
                continue
            text = self.canvas.create_text(x, y, text=entry.text, fill=color, font=(FONT, size, "bold"), tags=("overlay",))
            box = self.canvas.bbox(text)
            if box:
                backing = self.canvas.create_rectangle(box[0], box[1], box[2], box[3], fill="#f3faf7",
                                                       outline="", tags=("overlay",))
                self.canvas.tag_lower(backing, text)

    def _zoom(self, factor):
        if self.raster is not None:
            self.zoom = min(2.1, max(.20, self.zoom * factor))
            self._render()

    def _wheel_zoom(self, event):
        self._zoom(1.2 if event.delta > 0 else 1 / 1.2)
        return "break"

    def fit_width(self):
        if self.raster is not None:
            self.zoom = min(2.1, max(.18, (self.canvas.winfo_width() - 24) / self.raster.width))
            self._render()

    def _show_bounds(self, bounds):
        x0, y0, x1, y1 = map(self._coordinate, bounds)
        scroll = self.canvas.cget("scrollregion").split()
        if len(scroll) != 4:
            return
        if y0 < self.canvas.canvasy(0) or y1 > self.canvas.canvasy(self.canvas.winfo_height() - 20):
            self.canvas.yview_moveto(max(0, y0 - self.canvas.winfo_height() * .32) / max(1, float(scroll[3])))
        if x0 < self.canvas.canvasx(0) or x1 > self.canvas.canvasx(self.canvas.winfo_width() - 20):
            self.canvas.xview_moveto(max(0, x0 - self.canvas.winfo_width() * .30) / max(1, float(scroll[2])))

    def _click_score(self, event):
        if not self.project or self.raster is None:
            return
        x = (self.canvas.canvasx(event.x) - 12) * self.image_scale / self.zoom
        y = (self.canvas.canvasy(event.y) - 12) * self.image_scale / self.zoom
        distance = self.image_scale * 9 / self.zoom
        note = self.project.pages[self.page - 1].note_at(x, y, distance)
        if note is None:
            return
        if self.pending:
            self._apply_pending(note)
        else:
            self._select_note(note)
            self.input.focus_set()
            self.input.select_range(0, tk.END)

    def _note_entry(self, offset, verse=None):
        verse = int(self.verse.get()) if verse is None else verse
        return next((index for index, entry in enumerate(self.project.entries)
                     if entry.note_offset == offset and entry.verse == verse), None)

    @staticmethod
    def _chord_label(anchor):
        return f" · {anchor.notehead_count} 音和弦" if anchor and anchor.notehead_count > 1 else ""

    def _select_note(self, offset):
        page, self.row, anchor = self.project.notes[offset]
        if page != self.page:
            self._goto(page)
            self.row = self.project.notes[offset][1]
        self.note = offset
        index = self._note_entry(offset)
        entry = self.project.entries[index] if index is not None else None
        if entry and entry.status == "deleted":
            index, entry = None, None
        self.selected_entry = index
        self.input.configure(state=tk.NORMAL)
        self.input_text.set(entry.text if entry else "")
        row = self.project.pages[page - 1].rows[self.row - 1]
        self.selection_label.set(f"{row.track_name or '谱表'} · 第 {self.row} 条 · 声部 {anchor.voice}"
                                 f"{self._chord_label(anchor)}")
        self._refresh_lyrics()
        self._show_bounds(anchor.bounds)
        self._overlay()

    def _checkpoint(self):
        self.undo_stack.append(tuple(self.project.entries))
        self.redo_stack.clear()
        self.dirty = True
        self._buttons()

    def _changed(self):
        self._refresh_pages()
        self._refresh_lyrics()
        self._overlay()

    def _after_list_edit(self, following, *, focus_input=True):
        self._changed()
        next_row = next((row for row in following if self.lyric_list.exists(row)), None)
        if next_row is not None:
            self.lyric_list.selection_set(next_row)
            self.lyric_list.focus(next_row)
            self.lyric_list.see(next_row)
            self._activate_entry(int(next_row))
            if focus_input:
                self.input.focus_set()
                self.input.select_range(0, tk.END)
            else:
                self.lyric_list.focus_set()
        else:
            self.lyric_list.selection_remove(*self.lyric_list.selection())
            self.selected_entry = self.note = None
            self.input.configure(state=tk.NORMAL)
            self.input_text.set("")
            self.selection_label.set("当前列表没有下一字")
            self._overlay()

    def _following_rows(self, edited):
        rows = self.lyric_list.get_children()
        positions = [position for position, row in enumerate(rows) if int(row) in edited]
        return rows[max(positions) + 1:] if positions else ()

    def apply_edit(self, *, advance=True):
        if not self.project:
            return False
        selected = self._selected_indices()
        if len(selected) > 1:
            return self._apply_multiple(selected)
        if self.note is None and self.selected_entry is None:
            self.status.set("先点选一个音符，再输入歌词")
            return False
        text = self.input_text.get().strip()
        if not text:
            self.status.set("输入歌词，或用「删除」清空已挂接的文字")
            return False
        try:
            encode_opt_lyric(NativeLyric(text, 0, 0))
        except ValueError as error:
            self.status.set(str(error))
            return False
        index = self._note_entry(self.note) if self.note is not None else self.selected_entry
        self._cancel_pending()
        self._checkpoint()
        if index is None:
            entry = LyricEntry(self.page, self.row, int(self.verse.get()), text, self.note)
            self.project.entries.append(entry)
            self.selected_entry = len(self.project.entries) - 1
            anchored = True
            self._changed()
        else:
            following = self._following_rows({index})
            anchored = self._confirm_entry(index, text)
            if advance and self.lyric_list.exists(str(index)):
                self._after_list_edit(following)
            else:
                self.selected_entry = index
                self._changed()
        self.status.set("歌词已校对并挂接" if anchored else "文字已校对，仍需换挂音符才能写入 OPT")
        return True

    def _confirm_entry(self, index, text):
        item = self.project.entries[index]
        voice = self.match_voice.get()
        offset = self.project.suggest_anchor(item, None if voice == "自动" else int(voice))
        self.project.entries[index] = replace(item, text=text, note_offset=offset,
                                              status="manual" if offset is not None else "unassigned")
        return offset is not None

    def _apply_multiple(self, selected):
        texts = [self.project.entries[index].text for index in selected]
        try:
            for text in texts:
                encode_opt_lyric(NativeLyric(text, 0, 0))
        except ValueError as error:
            self.status.set(str(error))
            return False
        self._cancel_pending()
        self._checkpoint()
        following = self._following_rows(set(selected))
        anchored = sum(self._confirm_entry(index, text) for index, text in zip(selected, texts, strict=True))
        self.selected_entry = None
        self._after_list_edit(following, focus_input=False)
        self.status.set(f"已批量应用 {len(selected)} 字 · 已挂接 {anchored} 字 · 待挂接 {len(selected) - anchored} 字")
        return True

    def _next_note(self, _):
        if self.project is None or self.note is None:
            return
        if self.input_text.get().strip() and not self.apply_edit(advance=False):
            return "break"
        here_page, here_row, current = self.project.notes[self.note]
        track = self.project.pages[here_page - 1].rows[here_row - 1].track_index
        offsets = [note.offset for page in self.project.pages for row in page.rows if row.track_index == track
                   for note in row.notes if note.voice == current.voice and note.offset > current.offset]
        if offsets:
            self._select_note(min(offsets))
            self.input.select_range(0, tk.END)
        return "break"

    def delete_selected(self):
        if self.project is None:
            return
        indices = self._selected_indices()
        if not indices and self.selected_entry is not None:
            indices = [self.selected_entry]
        if not indices:
            return
        following = self._following_rows(set(indices))
        self._cancel_pending()
        self._checkpoint()
        for index in indices:
            self.project.entries[index] = replace(self.project.entries[index], text="", status="deleted")
        self.selected_entry = None
        self._after_list_edit(following, focus_input=len(indices) == 1)
        self.status.set(f"已删除 {len(indices)} 字")

    def _set_pending(self, mode):
        if len(self._selected_indices()) > 1:
            self.status.set("换挂和延伸一次操作一个字")
            return
        if self.project is None or self.selected_entry is None:
            self.status.set("先选择一条歌词")
            return
        self.pending = (mode, self.selected_entry)
        self.status.set("在谱面选择新的挂接音符" if mode == "move" else "在谱面选择同声部的最后一个音符")

    def _cancel_pending(self):
        self.pending = None

    def _apply_pending(self, offset):
        mode, index = self.pending
        entry = self.project.entries[index]
        page, row, anchor = self.project.notes[offset]
        if mode == "extend":
            start = self.project.notes.get(entry.note_offset)
            if (start is None or start[:2] != (page, row) or start[2].voice != anchor.voice
                    or anchor.offset < start[2].offset):
                self.status.set("请选择本谱表同声部、起点之后的音符")
                return
            self._checkpoint()
            self.project.entries[index] = replace(entry, through_offset=offset if offset != entry.note_offset else None,
                                                  status="manual")
            self._select_note(entry.note_offset)
        else:
            other = self._note_entry(offset, entry.verse)
            if other is not None and other != index and self.project.entries[other].status != "deleted":
                self.status.set("目标音符已有歌词")
                return
            self._checkpoint()
            if entry.note_offset is not None and entry.note_offset != offset:
                self.project.entries[index] = replace(entry, text="", status="deleted")
                index = len(self.project.entries)
                self.project.entries.append(entry)
            moved = replace(entry, page=page, row=row, note_offset=offset, through_offset=None, status="manual")
            self.project.entries[index] = moved
            if other is not None and other != index:
                self.project.entries.pop(other)
            self._select_note(offset)
        self._cancel_pending()
        self.status.set("歌词已更新")
        self._changed()

    def _restore_history(self, source, other):
        if not source or self.project is None:
            return
        self._cancel_pending()
        other.append(tuple(self.project.entries))
        self.project.entries = list(source.pop())
        self.dirty = True
        self.selected_entry = None
        if self.note is not None:
            self._select_note(self.note)
        self._changed()
        self._buttons()

    def undo(self):
        self._restore_history(self.undo_stack, self.redo_stack)

    def redo(self):
        self._restore_history(self.redo_stack, self.undo_stack)

    def _get_timeline(self):
        if self.timeline is not None:
            return self.timeline
        path = self.project.timing_source
        if path is None or not path.is_file():
            selected = filedialog.askopenfilename(parent=self.root, filetypes=XML_TYPES,
                                                   title="选择同一份谱由 PhotoScore 导出的 MusicXML")
            if not selected:
                return None
            path = Path(selected)
        try:
            self.timeline = load_timeline(self.project, path)
        except (OSError, ValueError, ParseError) as error:
            self.project.timing_source = None
            messagebox.showerror("无法对齐时序", str(error), parent=self.root)
            return None
        if self.project.timing_source != path:
            self.project.timing_source = path
            self.dirty = True
        return self.timeline

    def copy_voice(self):
        if not self.project:
            return
        timeline = self._get_timeline()
        if timeline is None:
            return
        names = {row.track_index: row.track_name for page in self.project.pages for row in page.rows}
        labels = {f"{staff} · {names.get(staff) or '谱表'} / 声部 {voice}": (staff, voice)
                  for staff, voice in sorted(timeline.voices)}
        if len(labels) < 2:
            self.status.set("已核对时序的声部至少需要两个")
            return
        row = self.project.pages[self.page - 1].rows[self.row - 1] if self.row is not None else None
        note = self.project.notes[self.note][2] if self.note is not None else None
        selected = (row.track_index, note.voice if note else 1) if row else None
        dialog = VoiceCopyDialog(self.root, labels, selected, whole_default=row is None)
        if dialog.result is None:
            return
        source, target, whole = dialog.result
        if not whole and (row is None or source[0] != row.track_index):
            self.status.set("请点选源谱表上的音符，或选择复制整个源声部")
            return
        try:
            result = copy_across_voices(self.project, timeline, source, target, int(self.verse.get()),
                                        page_row=None if whole else (self.page, row.index))
        except ValueError as error:
            messagebox.showerror("跨声部复制", str(error), parent=self.root)
            return
        details = "\n".join(result.conflicts[:7])
        if len(result.conflicts) > 7:
            details += f"\n还有 {len(result.conflicts) - 7} 项需核对"
        summary = f"可复制 {len(result.entries)} 条，需核对 {len(result.conflicts)} 条。"
        if not result.entries:
            messagebox.showinfo("跨声部复制", summary + ("\n\n" + details if details else ""), parent=self.root)
            return
        if not messagebox.askyesno("应用跨声部歌词", summary + ("\n\n" + details if details else ""), parent=self.root):
            return
        self._checkpoint()
        for entry in result.entries:
            index = self._note_entry(entry.note_offset, entry.verse)
            if index is None:
                self.project.entries.append(entry)
            else:
                self.project.entries[index] = entry
        self._select_note(result.entries[0].note_offset)
        self.status.set(summary)
        self._changed()

    def configure_ocr(self):
        if self.worker is not None:
            self.status.set("扫描结束后可更改 OCR 服务地址")
            return
        address = simpledialog.askstring("OCR 服务", "输入本次使用的 OCR 服务地址",
                                         initialvalue=self.ocr_url, parent=self.root)
        if address is None:
            return
        try:
            self.ocr_url = service_url(address)
        except ValueError as error:
            messagebox.showerror("OCR 服务地址无效", str(error), parent=self.root)
            return
        self.subheading.set(self.ocr_url)

    def start_scan(self, pages=None, only_row=None):
        if self.project is None or self.worker is not None:
            return
        whole_score = pages is None
        pages = [page.number for page in self.project.pages] if whole_score else list(pages)
        if not pages:
            return
        scope = "整谱" if whole_score else f"第 {pages[0]} 页"
        if only_row is not None:
            scope += f" · 第 {only_row} 条谱表"
        options = ScanLyricsDialog(self.root, scope, self.project.scan_languages).result
        if options is None:
            return
        languages, keep_existing = options
        if self.project.scan_languages != languages:
            self.project.scan_languages = languages
            self.dirty = True
        self._cancel_pending()
        self.cancel.clear()
        self.progress.configure(value=0, maximum=max(1, len(pages)))
        self.status.set(f"正在连接 OCR 服务 {self.ocr_url}")
        client = OcrClient(self.ocr_url, self.ocr_token if self.ocr_url == self.ocr_token_url else None)
        self.worker = Thread(target=self._scan, args=(client, self.project, pages, only_row, languages, keep_existing),
                             daemon=True)
        self.worker.start()
        self._buttons()

    def rescan_row(self):
        if self.row is None:
            self.status.set("先点选要重扫的谱表上的音符")
            return
        self.start_scan([self.page], self.row)

    def _scan(self, client, project, pages, only_row, languages, keep_existing):
        try:
            client.check()
            for page in pages:
                if self.cancel.is_set():
                    break
                self.changes.put(("started", page))
                try:
                    raster, scale = project.raster(page)
                    entries = scan_page(client, raster, scale, project.pages[page - 1], only_row=only_row,
                                        stop=self.cancel.is_set, languages=languages)
                except (OSError, ValueError) as error:
                    self.changes.put(("page-error", (page, str(error))))
                else:
                    if not self.cancel.is_set():
                        self.changes.put(("page", (page, entries, only_row, keep_existing)))
        except (OSError, ValueError) as error:
            self.changes.put(("error", str(error)))
        finally:
            self.changes.put(("done", self.cancel.is_set()))

    def request_stop(self):
        self.cancel.set()
        self.status.set("正在结束当前 OCR 调用")

    def _apply_page_scan(self, page, entries, row, keep_existing=False):
        selection = self.project.entries[self.selected_entry] if self.selected_entry is not None else None
        pending = self.project.entries[self.pending[1]] if self.pending is not None else None
        self.project.replace_page_scan(page, entries, only_row=row, keep_existing=keep_existing)
        live = tuple(self.project.entries)
        for stack in (self.undo_stack, self.redo_stack):
            history = []
            for snapshot in stack:
                rebased = tuple(self.project.entries_after_scan(snapshot, page, entries, row, keep_existing=keep_existing))
                if not history or history[-1] != rebased:
                    history.append(rebased)
            if history and history[-1] == live:
                history.pop()
            stack[:] = history
        if pending is not None and pending in live:
            self.pending = (self.pending[0], live.index(pending))
        else:
            self._cancel_pending()
        if selection is not None and selection in live:
            self.selected_entry = live.index(selection)
        elif selection is not None:
            self.selected_entry = None
            if self.note is not None:
                self._select_note(self.note)
            else:
                self.input.configure(state=tk.NORMAL)
                self.input_text.set("")
                self.selection_label.set("选择歌词或在谱面点一个音符")
        self.dirty = True
        self._changed()
        self._buttons()

    def _poll(self):
        try:
            while True:
                event, value = self.changes.get_nowait()
                if event == "started":
                    self.status.set(f"正在扫描第 {value} 页")
                elif event == "page":
                    self._apply_page_scan(*value)
                    self.progress.configure(value=float(self.progress["value"]) + 1)
                elif event == "page-error":
                    page, error = value
                    self.progress.configure(value=float(self.progress["value"]) + 1)
                    self.project.scan_issues[page] = error
                    self.dirty = True
                    self._refresh_pages()
                elif event == "error":
                    messagebox.showerror("PaddleOCR", value, parent=self.root)
                elif event == "done":
                    self.worker = None
                    review = sum(entry.needs_review for entry in self.project.entries)
                    unassigned = sum(entry.needs_anchor for entry in self.project.entries)
                    issues = len(self.project.scan_issues)
                    result = "已停止" if value else "扫描结束"
                    self.status.set(f"{result} · 待核对 {review} 字 · 待挂接 {unassigned} 字"
                                    + (f" · {issues} 页需检查" if issues else ""))
                    self._buttons()
        except Empty:
            pass
        self.root.after(80, self._poll)

    def save(self):
        if not self.project:
            return False
        path = self.project_path
        if path is None:
            filename = filedialog.asksaveasfilename(parent=self.root, title="保存歌词工程",
                                                    initialfile=self.project.score.stem + ".lyrics.json",
                                                    defaultextension=".lyrics.json", filetypes=PROJECT_TYPES)
            if not filename:
                return False
            path = Path(filename)
        try:
            self.project.save(path)
        except (OSError, ValueError) as error:
            messagebox.showerror("保存工程失败", str(error), parent=self.root)
            return False
        self.project_path = path
        self.dirty = False
        self.status.set(f"已保存 {path.name}")
        return True

    def export_opt(self):
        if self.project is None:
            return
        first_verse = [entry for entry in self.project.entries if entry.verse == 1]
        review = sum(entry.needs_review for entry in first_verse)
        unassigned = sum(entry.needs_anchor for entry in first_verse)
        if (review or unassigned) and not messagebox.askyesno(
                "第一段还有歌词待处理",
                f"待核对 {review} 字，待挂接 {unassigned} 字。这些字本次跳过，继续另存？", parent=self.root):
            return
        filename = filedialog.asksaveasfilename(parent=self.root, title="另存含第一段歌词的 OPT",
                                               initialfile=self.project.score.stem + "-含歌词.opt",
                                               defaultextension=".opt", filetypes=OPT_TYPES, confirmoverwrite=False)
        if not filename:
            return
        path = Path(filename)
        try:
            if path.suffix.lower() != ".opt":
                raise ValueError("另存文件需要使用 .opt 扩展名")
            data = self.project.opt_copy()
            with path.open("xb") as output:
                output.write(data)
        except (OSError, ValueError) as error:
            messagebox.showerror("另存 OPT 失败", str(error), parent=self.root)
            return
        extras = sum(entry.verse > 1 and entry.status != "deleted" for entry in self.project.entries)
        self.status.set(f"已另存 {path.name} · 其他段落 {extras} 条 · 待核对 {review} 字 · 待挂接 {unassigned} 字")

    def export_chord_lyrics(self):
        title = "补齐 MusicXML 和弦歌词"
        filename = filedialog.askopenfilename(parent=self.root, title="选择含歌词的 PhotoScore MusicXML",
                                              filetypes=XML_TYPES)
        if not filename:
            return
        source = Path(filename)
        try:
            result = fill_chord_lyrics(source.read_bytes())
        except (OSError, ValueError, DOMException, ExpatError) as error:
            messagebox.showerror(title, str(error), parent=self.root)
            return
        conflicts = f"另有 {result.conflicts} 处同段歌词冲突，需手动核对。" if result.conflicts else ""
        if not result.added:
            messagebox.showinfo(title, conflicts or "没有缺歌词的和弦音。", parent=self.root)
            return
        filename = filedialog.asksaveasfilename(parent=self.root, title="另存含完整和弦歌词的 MusicXML",
                                               initialdir=source.parent,
                                               initialfile=source.stem + "-和弦歌词" + source.suffix,
                                               defaultextension=".musicxml", filetypes=XML_TYPES,
                                               confirmoverwrite=False)
        if not filename:
            return
        path = Path(filename)
        try:
            if path.suffix.lower() not in {".xml", ".musicxml"}:
                raise ValueError("另存文件需要使用 .xml 或 .musicxml 扩展名")
            with path.open("xb") as output:
                output.write(result.data)
        except (OSError, ValueError) as error:
            messagebox.showerror(title, str(error), parent=self.root)
            return
        self.status.set(f"已另存 {path.name} · 补齐 {result.added} 条和弦音歌词")
        if conflicts:
            messagebox.showinfo(title, conflicts, parent=self.root)

    def export_sibelius(self):
        if self.project is None:
            return
        timing = self._get_timeline()
        if timing is None:
            return
        transfer = make_transfer(self.project, timing)
        if not transfer.written:
            details = "\n".join(transfer.conflicts[:7])
            messagebox.showinfo("导出 Sibelius 歌词", details or "没有已挂接的后续段落或延伸歌词", parent=self.root)
            return
        filename = filedialog.asksaveasfilename(parent=self.root, title="保存 Sibelius 定时歌词",
                                               initialfile=self.project.score.stem + "-歌词.txt",
                                               defaultextension=".txt", filetypes=[("定时歌词", "*.txt")],
                                               confirmoverwrite=False)
        if not filename:
            return
        path = Path(filename)
        try:
            if path.suffix.lower() != ".txt":
                raise ValueError("定时歌词文件需要使用 .txt 扩展名")
            with path.open("xb") as output:
                output.write(transfer.data)
        except (OSError, ValueError) as error:
            messagebox.showerror("导出 Sibelius 歌词失败", str(error), parent=self.root)
            return
        self.status.set(f"已导出 {transfer.written} 条定时歌词 · 待核对 {len(transfer.conflicts)} 条")
        if transfer.conflicts:
            details = "\n".join(transfer.conflicts[:10])
            messagebox.showinfo("定时歌词已保存", f"另有 {len(transfer.conflicts)} 条待核对\n\n{details}",
                                parent=self.root)

    def close(self):
        if self._can_switch():
            self.root.destroy()


def show(cache, path=None, *, ocr_url=DEFAULT_OCR_URL, ocr_token=None):
    root = tk.Tk()
    editor = LyricEditor(root, cache, ocr_url=ocr_url, ocr_token=ocr_token)
    if path:
        editor.load_file(path, is_project=path.suffix.lower() == ".json")
    root.mainloop()
