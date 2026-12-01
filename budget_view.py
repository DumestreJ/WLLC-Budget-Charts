import sys
from tkinter import messagebox
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from utility_methods import *  # Imports cleanly from your support module
from budget_importer import import_excel_budget
import csv
import math

class BudgetView:
    def __init__(self, app, left_container, right_container):
        self.app = app
        self.root = app.root
        self.left_panel = left_container
        self.main_frame = right_container

        self.root.title("Interactive Church Budget Dashboard")
        self.root.configure(bg=DARK_BG)
        self.root.geometry("1300x750")
        self.root.minsize(1000, 550)

        # Custom chart header variables
        self.income_title_var = tk.StringVar(value='Budget Income Breakdown')
        self.expense_title_var = tk.StringVar(value='Budget Expenses Breakdown')

        # Relational data dictionary tracking all subcategory rows
        # Format: { "Category Name": [ ["Subcat Label", 500], ["Subcat 2", 1200] ] }
        self.subcategories = {}

        self.income_inputs, self.expense_inputs = [], []
        self.income_sizes, self.income_labels = [], []
        self.expense_sizes, self.expense_labels = [], []
        self.total_income, self.total_expenses = 429000, 453400

        # Master geometry size caching variables
        self.current_width = 0
        self.current_height = 0

        # Primary figures and click tracking lists
        self.fig_income = plt.figure(figsize=(4.5, 4.5), facecolor=DARK_BG)
        self.fig_expense = plt.figure(figsize=(4.5, 4.5), facecolor=DARK_BG)
        self.income_wedges = []
        self.expense_wedges = []

        # Keep track of active canvas container properties to prevent background leaks
        self.canvas_inc = None
        self.canvas_exp = None

        # FEATURE IMPLEMENTATION: Single shared floating tooltip window tracker
        self.tooltip = None
        self.tooltip_frozen = False
        self.tooltip_hint_lbl = None
        self._tip_pointer_artists = []
        self._hovered_wedge = {"Income": None, "Expense": None}
        self._active_tip_key = None

        # Seed your active session save handle to Desktop by default (overridden if a CSV is loaded from CWD)
        desktop_dir = get_user_desktop()
        self.last_import_dir = desktop_dir if os.path.exists(desktop_dir) else os.getcwd()

        self.create_left_panel()
        self.create_right_panel()
        self.load_initial_data()

        # Place the slider position on initialization
        self.root.update()
        self.app.paned_window.sash_place(0, 220, 0)

        self.root.bind("<Configure>", self.on_resize)
        # Forces keyboard focus back to the root window container after Matplotlib draws,
        # completely preventing the startup entry field lockup.
        self.root.after(50, lambda: self.root.focus_force())

        # Intercepts clicking the native window "X" handle and kills the background engine immediately
        self.root.protocol("WM_DELETE_WINDOW", lambda: (self.root.destroy(), sys.exit()))

    def force_full_maximize(self):
        """Forces a clean layout bypass to ensure charts auto-maximize on full screen handles."""
        self.on_resize(forced=True)

    def create_left_panel(self):
        """Creates a dynamic scrollable left panel that hugs its content height on tall screens,
        keeping the Net Position summary immediately beneath the Income/Expense lists.
        """

        # Data Source Indicator Banner (Top of Left Panel)
        self.data_source_var = tk.StringVar(value="Source: Default")
        src_bar = tk.Frame(self.left_panel, bg=CHARCOAL_TEXT, highlightbackground=BORDER_GRAY, highlightthickness=1)
        src_bar.pack(side="top", fill="x", padx=5, pady=(8, 2))
        tk.Label(src_bar, textvariable=self.data_source_var, bg=CHARCOAL_TEXT, fg=NEON_CYAN,
                 font=('Arial', 8, 'bold'), anchor="w", padx=4, pady=3).pack(fill="x")

        # ZONE 1: THE DYNAMIC SCROLLABLE VIEWPORT CANVAS DECK (TOP AREA)
        # This frame shrinks to wrap its content tightly
        scroll_outer_frame = tk.Frame(self.left_panel, bg=DARK_BG)
        scroll_outer_frame.pack(side="top", fill="x", expand=False, padx=5, pady=(10, 5))

        # Explicitly set width=180 to guarantee it fits inside your 220px default startup sash
        self.scroll_canvas = tk.Canvas(scroll_outer_frame, bg=DARK_BG, bd=0, highlightthickness=0, width=180)
        self.scroll_canvas.pack(side="left", fill="both", expand=True)

        # CUSTOM DARK STYLE: Use a ttk Scrollbar to mute the bright background color
        from tkinter import ttk
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("Dark.Vertical.TScrollbar",
                        background=BUTTON_BG,      # Thumb handle gray color
                        troughcolor=DARK_BG,     # Track gutter dark background color
                        arrowcolor=HINT_GRAY,      # Arrow head indicator color
                        bordercolor=DARK_BG,     # Frame borders
                        lightcolor=BUTTON_BG,
                        darkcolor=BUTTON_BG)

        v_scrollbar = ttk.Scrollbar(scroll_outer_frame, orient="vertical", command=self.scroll_canvas.yview,
                                    style="Dark.Vertical.TScrollbar")
        self.scroll_canvas.configure(yscrollcommand=v_scrollbar.set)

        self.scrollable_inner_frame = tk.Frame(self.scroll_canvas, bg=DARK_BG)
        self.canvas_window_id = self.scroll_canvas.create_window((0, 0), window=self.scrollable_inner_frame,
                                                                 anchor="nw")

        # Dynamic height & scrollbar visibility manager
        def sync_left_panel_layout(event=None):
            self.scroll_canvas.configure(scrollregion=self.scroll_canvas.bbox("all"))

            panel_h = self.left_panel.winfo_height()
            if panel_h < 50:
                return  # Wait until window finishes initial draw

            content_h = self.scrollable_inner_frame.winfo_reqheight()

            # Reserve vertical room for Date Source Text (25px) + Net Summary (~55px) + 4 Action Buttons (~195px) + Padding (~30px)
            reserved_bottom_h = 305
            max_canvas_h = max(100, panel_h - reserved_bottom_h)

            if content_h <= max_canvas_h:
                # Tall screen: Hug the exact content height and hide the scrollbar
                self.scroll_canvas.configure(height=content_h)
                v_scrollbar.pack_forget()
                self.scroll_canvas.yview_moveto(0)
            else:
                # Short screen or many rows: Cap canvas height and show the scrollbar
                self.scroll_canvas.configure(height=max_canvas_h)
                if not v_scrollbar.winfo_ismapped():
                    v_scrollbar.pack(side="right", fill="y")

        self.scrollable_inner_frame.bind("<Configure>", sync_left_panel_layout)
        self.left_panel.bind("<Configure>", sync_left_panel_layout)

        def configure_canvas_width(event):
            # Dynamic updates adjust width cleanly when you manually drag the pane slider
            self.scroll_canvas.itemconfig(self.canvas_window_id, width=event.width)
        self.scroll_canvas.bind("<Configure>", configure_canvas_width)

        def handle_mouse_wheel(event):
            # Stand down immediately if the Sanctuary Zoom Ledger modal is currently open
            if hasattr(self, 'modal_active') and self.modal_active:
                return

            # Only scroll if the content is taller than the visible canvas viewport
            if self.scrollable_inner_frame.winfo_reqheight() > self.scroll_canvas.winfo_height():
                if event.num == 5 or event.delta < 0:
                    self.scroll_canvas.yview_scroll(1, "units")
                elif event.num == 4 or event.delta > 0:
                    self.scroll_canvas.yview_scroll(-1, "units")

        self.scroll_canvas.bind_all("<MouseWheel>", handle_mouse_wheel)
        self.scroll_canvas.bind_all("<Button-4>", handle_mouse_wheel)
        self.scroll_canvas.bind_all("<Button-5>", handle_mouse_wheel)

        # Main dynamic inner rows containers
        self.inc_frame = tk.Frame(self.scrollable_inner_frame, bg=DARK_BG)
        self.inc_frame.pack(fill="x", expand=True, padx=(0, 15))

        self.exp_frame = tk.Frame(self.scrollable_inner_frame, bg=DARK_BG)
        self.exp_frame.pack(fill="x", expand=True, padx=(0, 15))

        tk.Label(self.inc_frame, text="INCOME CONFIG", fg=NEON_CYAN, bg=DARK_BG, font=('Arial', 9, 'bold')).pack(
            anchor="w", pady=(10, 4), padx=5)
        self.add_title_row(self.inc_frame, self.income_title_var, NEON_CYAN)
        self.inc_title_row = self.inc_frame.pack_slaves()[-1]

        tk.Label(self.exp_frame, text="EXPENSE CONFIG", fg=NEON_PINK, bg=DARK_BG, font=('Arial', 9, 'bold')).pack(
            anchor="w", pady=(20, 4), padx=5)
        self.add_title_row(self.exp_frame, self.expense_title_var, NEON_PINK)
        self.exp_title_row = self.exp_frame.pack_slaves()[-1]

        self.inc_other_lbl = tk.Label(self.inc_frame, fg=HINT_GRAY, bg=DARK_BG, font=('Arial', 9, 'italic'))
        self.exp_other_lbl = tk.Label(self.exp_frame, fg=HINT_GRAY, bg=DARK_BG, font=('Arial', 9, 'italic'))

        # ZONE 2: THE NET POSITION SUMMARY BAR (HUGS CONTENT IMMEDIATELY BELOW)
        summary_outer_frame = tk.Frame(self.left_panel, bg=DARK_BG)
        summary_outer_frame.pack(side="top", fill="x", padx=15, pady=(5, 5))

        top_sep = tk.Frame(summary_outer_frame, height=1, bg=BORDER_GRAY)
        top_sep.pack(fill="x", side="top", pady=(0, 4))

        self.net_summary_lbl = tk.Label(
            summary_outer_frame, text="Net Position: $0",
            fg=PURE_WHITE, bg=DARK_BG, font=('Arial', 10, 'bold'), anchor="w"
        )
        self.net_summary_lbl.pack(side="left", fill="x", expand=True, padx=5, pady=2)

        bot_sep = tk.Frame(summary_outer_frame, height=1, bg=BORDER_GRAY)
        bot_sep.pack(fill="x", side="bottom", pady=(4, 0))

        # ---------------------------------------------------------------------
        # ZONE 3: THE ORIGINAL 3 VERTICALLY STACKED SOLID NEON ACTION BUTTONS
        # ---------------------------------------------------------------------
        actions_frame = tk.Frame(self.left_panel, bg=DARK_BG)
        actions_frame.pack(side="bottom", fill="x", padx=15, pady=(5, 15))

        btn_import = tk.Button(actions_frame, text="Import Spreadsheet Budget",
                               command=lambda: import_excel_budget(self),
                               bg=NEON_MAGENTA, fg='black', activebackground=HOVER_MAGENTA, activeforeground='black',
                               font=('Arial', 9, 'bold'), bd=0, highlightthickness=0, height=2, cursor="hand2")
        btn_import.pack(fill="x", pady=4)

        self.btn_save = tk.Button(actions_frame, text="Create CSV File", command=self.save_to_csv,
                                  bg=NEON_GOLD, fg='black', activebackground=HOVER_GOLD, activeforeground='black',
                                  font=('Arial', 9, 'bold'), bd=0, highlightthickness=0, height=2, cursor="hand2")
        self.btn_save.pack(fill="x", pady=4)

        btn_export_charts = tk.Button(actions_frame, text="Save Charts to Desktop", command=self.save_charts,
                                      bg=NEON_GREEN, fg='black', activebackground=HOVER_GREEN, activeforeground='black',
                                      font=('Arial', 9, 'bold'), bd=0, highlightthickness=0, height=2, cursor="hand2")
        btn_export_charts.pack(fill="x", pady=4)

    def create_right_panel(self):

        # Bind real-time panel stretching straight to the layout engine
        self.main_frame.bind("<Configure>", lambda e: self.on_resize(forced=True))

        self.main_frame.rowconfigure(0, weight=1)
        self.main_frame.columnconfigure(0, weight=1)

        self.chart_holder = tk.Frame(self.main_frame, bg=DARK_BG)
        self.chart_holder.grid(row=0, column=0, sticky="")

        self.canvas_inc = FigureCanvasTkAgg(self.fig_income, master=self.chart_holder)
        self.canvas_inc.get_tk_widget().grid(row=0, column=0, padx=15, pady=5)

        self.canvas_exp = FigureCanvasTkAgg(self.fig_expense, master=self.chart_holder)
        self.canvas_exp.get_tk_widget().grid(row=0, column=1, padx=15, pady=5)

        # Global account number and surplus display configuration toggle variables
        self.show_acct_nums_var = tk.BooleanVar(value=False)
        self.include_surplus_var = tk.BooleanVar(value=True)

        # Single horizontal control bar at the bottom to preserve 100% of vertical chart height
        config_frame = tk.Frame(self.main_frame, bg=DARK_BG)
        config_frame.grid(row=1, column=0, sticky="ew", padx=20, pady=10)

        # 1. Left Controls: Account Numbers & Assigned Surplus Checkboxes
        surplus_chk = tk.Checkbutton(
            config_frame, text="Include Assigned Surplus",
            variable=self.include_surplus_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=lambda: self.process_inputs(is_live=True)
        )
        surplus_chk.pack(side="left", padx=(0, 15))

        acct_chk = tk.Checkbutton(
            config_frame, text="Show Account Numbers",
            variable=self.show_acct_nums_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=self.process_inputs
        )
        acct_chk.pack(side="left", padx=(0, 12))

        # 2. Middle Control: Confidentiality Profile Dropdown
        self.view_profile_var = tk.StringVar(value="Bookkeeper Mode (Full Details)")
        tk.Label(config_frame, text="View Profile:", bg=DARK_BG, fg=SOFT_GRAY,
                 font=('Arial', 9, 'bold')).pack(side="left", padx=(5, 5))

        from tkinter import ttk
        profile_combo = ttk.Combobox(
            config_frame, textvariable=self.view_profile_var,
            values=["Bookkeeper Mode (Full Details)", "Public Mode (Hide Salaries)", "Silence All Tooltips"],
            state="readonly", font=('Arial', 9), width=23
        )
        profile_combo.pack(side="left", padx=(0, 15))
        profile_combo.bind("<<ComboboxSelected>>", lambda e: self.process_inputs())

        # 3. Right Control: Chart Visibility Radio Buttons (Both / Income / Expense)
        self.chart_view_mode_var = tk.StringVar(value="Both")
        radio_frame = tk.Frame(config_frame, bg=DARK_BG)
        radio_frame.pack(side="right")

        tk.Label(radio_frame, text="Charts:", bg=DARK_BG, fg=SOFT_GRAY,
                 font=('Arial', 9, 'bold')).pack(side="left", padx=(0, 5))

        for label_txt, mode_val, active_fg in [
            ("Both", "Both", "white"),
            ("Income", "Income", NEON_CYAN),
            ("Expense", "Expense", NEON_PINK)
        ]:
            rb = tk.Radiobutton(
                radio_frame, text=label_txt, variable=self.chart_view_mode_var, value=mode_val,
                bg=DARK_BG, fg=active_fg, selectcolor=AXIS_GRAY,
                activebackground=DARK_BG, activeforeground=active_fg,
                font=('Arial', 9, 'bold'), cursor="hand2",
                command=lambda: self.on_resize(forced=True)
            )
            rb.pack(side="left", padx=4)

        # Connect interactive canvas listeners for hovers
        self.canvas_inc.mpl_connect("motion_notify_event", lambda e: self.handle_hover(e, "Income"))
        self.canvas_exp.mpl_connect("motion_notify_event", lambda e: self.handle_hover(e, "Expense"))
        self.canvas_inc.mpl_connect("axes_leave_event", lambda e: self._reset_pie_wedges("Income"))
        self.canvas_exp.mpl_connect("axes_leave_event", lambda e: self._reset_pie_wedges("Expense"))

        # Unified Click Multiplexer
        def unified_click_handler(mpl_event, chart_type):
            if not mpl_event.inaxes:
                return
            if self.view_profile_var.get() == "Silence All Tooltips":
                return

            if mpl_event.button == 3 and not (hasattr(self, 'modal_active') and self.modal_active):
                wedges = self.income_wedges if chart_type == "Income" else self.expense_wedges
                labels = self.income_labels if chart_type == "Income" else self.expense_labels
                for idx, wedge in enumerate(wedges):
                    contained, _ = wedge.contains(mpl_event)
                    if contained and idx < len(labels):
                        self.zoom_modal_dispatcher(chart_type, idx, mpl_event)
                        return
            elif mpl_event.button == 1:
                self.handle_click(mpl_event, chart_type)

        self.canvas_inc.mpl_connect("button_press_event", lambda e: unified_click_handler(e, "Income"))
        self.canvas_exp.mpl_connect("button_press_event", lambda e: unified_click_handler(e, "Expense"))

    def clean_label_text(self, text):
        """FEATURE IMPLEMENTATION: Dynamically strips account codes and separators on the fly

        if the global display configuration checkbox toggle is unchecked.
        """
        if self.show_acct_nums_var.get():
            return text  # Return original label untouched

        import re
        # Pattern splits: Optional "Total ", 4 digits, optional decimal points/digits,
        # and captures any surrounding dash (-), dot (·), or space separators safely.
        cleaned = re.sub(r'^(Total\s+)?\d{4}(\.\d+)?\s*[\-·•]?\s*', '', text)
        return cleaned.strip()

    def add_title_row(self, master, title_var, text_color):
        """Creates an editable title text box for budget headings."""
        row = tk.Frame(master, bg=AXIS_GRAY)
        row.pack(fill="x", pady=2, padx=5)

        lbl = tk.Label(row, text="Title:", fg=SOFT_GRAY, bg=AXIS_GRAY, font=('Arial', 8))
        lbl.pack(side="left", padx=2)

        title_entry = tk.Entry(row, textvariable=title_var, bg=BUTTON_BG, fg=text_color,
                               insertbackground='white', font=('Arial', 9, 'italic'))
        title_entry.pack(side="left", fill="x", expand=True, padx=2)
        title_entry.bind("<Button-1>", lambda e: self.root.after(10, lambda: title_entry.focus_set()))

    def add_input_row(self, master, label_text, default_val, is_total=False):
        row = tk.Frame(master, bg=AXIS_GRAY)
        row.pack(fill="x", pady=4, padx=5)

        # A single-item list wrapper used to pass local variables across nested namespaces safely
        old_label_holder = [label_text.strip()]

        display_name = self.clean_label_text(label_text)
        lbl_var = tk.StringVar(value=display_name)
        lbl_entry = tk.Entry(row, textvariable=lbl_var, bg=BUTTON_BG, fg='white', insertbackground='white',
                             font=('Arial', 9), width=1)
        lbl_entry.pack(side="left", fill="x", expand=True, padx=2)

        lbl_entry.raw_data_key = label_text.strip()

        if is_total:
            lbl_entry.config(state="disabled", disabledbackground=AXIS_GRAY, disabledforeground=NEON_CYAN)

        try:
            val_num = float(default_val)
            val_str = str(int(val_num)) if val_num.is_integer() else f"{val_num:.2f}"
        except (ValueError, TypeError):
            val_str = str(default_val)

        val_var = tk.StringVar(value=val_str)
        val_entry = tk.Entry(row, textvariable=val_var, bg=BUTTON_BG, fg='white', insertbackground='white',
                             font=('Arial', 9, 'bold'), width=7, justify="right")
        val_entry.pack(side="right", padx=2, fill=None, expand=False)

        if not is_total:
            lbl_entry.bind("<Button-1>", lambda e: self.root.after(10, lambda: lbl_entry.focus_set()))
        val_entry.bind("<Button-1>", lambda e: self.root.after(10, lambda: val_entry.focus_set()))

        # CONTEXT MENU OPERATIONS
        context_menu = tk.Menu(self.root, tearoff=0, bg=BUTTON_BG, fg='white',
                               activebackground=NEON_CYAN, activeforeground='black', bd=1)

        def do_clear():
            if not is_total:
                lbl_var.set("")
            val_var.set("0")
            self.process_inputs(is_live=True)

        def do_restore():
            if not is_total:
                lbl_var.set(self.clean_label_text(label_text))
            val_var.set(val_str)
            self.process_inputs(is_live=True)

        context_menu.add_command(label="Clear Value ($0)" if is_total else "Clear Entry Fields", command=do_clear)
        context_menu.add_command(label="Restore Default Value" if is_total else "Restore Default Values", command=do_restore)

        if not is_total:
            def do_delete():
                if (lbl_var, val_var) in self.income_inputs:
                    self.income_inputs.remove((lbl_var, val_var))
                elif (lbl_var, val_var) in self.expense_inputs:
                    self.expense_inputs.remove((lbl_var, val_var))

                self.subcategories.pop(lbl_entry.raw_data_key, None)
                self.subcategories.pop(lbl_var.get().strip(), None)

                row.destroy()
                self.process_inputs()

            context_menu.add_separator()
            context_menu.add_command(label="Delete Category Row", command=do_delete)

        def show_popup(event):
            context_menu.post(event.x_root, event.y_root)

        for widget in [row, lbl_entry, val_entry]:
            widget.bind("<Button-3>", show_popup)
            widget.bind("<Button-2>", show_popup)

        def sync_category_name_change(*args):
            if hasattr(self, 'is_updating_display') and self.is_updating_display:
                return
            new_name = lbl_var.get().strip()
            # Target list index 0 explicitly to resolve scoping rules
            old_name = old_label_holder[0]

            if old_name and new_name and old_name != new_name:
                true_old_key = lbl_entry.raw_data_key.strip()
                true_new_key = new_name

                # Smart Prefix Preservation Engine
                # If account numbers are currently hidden, extract the prefix from our cached raw key handle
                # and automatically prepend it onto the user's new label string.
                import re
                prefix_match = re.match(r'^(\d+(\.\d+)?\s*[\-·•]\s*)', lbl_entry.raw_data_key)
                true_new_key = f"{prefix_match.group(1)}{new_name}" if (
                            prefix_match and not re.match(r'^\d+', new_name)) else new_name
                if lbl_entry.raw_data_key in self.subcategories:
                    self.subcategories[true_new_key] = self.subcategories.pop(lbl_entry.raw_data_key)
                # Overwrite list index 0 element target safely
                old_label_holder[0] = new_name
                lbl_entry.raw_data_key = true_new_key
            self.process_inputs(is_live=True)

        lbl_var.trace_add("write", sync_category_name_change)
        val_var.trace_add("write", lambda *args: self.process_inputs(is_live=True))

        return lbl_var, val_var

    def _clear_tooltip_pointer(self):
        canvases = set()
        for artist in getattr(self, '_tip_pointer_artists', []):
            try:
                if artist.axes and artist.axes.figure:
                    canvases.add(artist.axes.figure.canvas)
                artist.remove()
            except Exception:
                pass
        self._tip_pointer_artists = []
        for c in canvases:
            try:
                c.draw_idle()
            except Exception:
                pass

    def _update_tooltip_pointer(self, ax, anchor_xy, color):
        self._clear_tooltip_pointer()
        if not self.tooltip or not self.tooltip.winfo_exists() or ax is None:
            return
        canvas_w = ax.figure.canvas.get_tk_widget()
        cw_x, cw_y = canvas_w.winfo_rootx(), canvas_w.winfo_rooty()
        cw_h = canvas_w.winfo_height()

        tx = self.tooltip.winfo_x() - cw_x
        ty = self.tooltip.winfo_y() - cw_y
        tw = max(1, self.tooltip.winfo_width() or self.tooltip.winfo_reqwidth())
        th = max(1, self.tooltip.winfo_height() or self.tooltip.winfo_reqheight())

        anc_disp_x, anc_disp_y = ax.transData.transform(anchor_xy)
        anc_tk_x = anc_disp_x
        anc_tk_y = cw_h - anc_disp_y

        # Clamp anchor to the nearest edge point of the tooltip box
        edge_tk_x = min(max(anc_tk_x, tx), tx + tw)
        edge_tk_y = min(max(anc_tk_y, ty), ty + th)
        tip_data_x, tip_data_y = ax.transData.inverted().transform((edge_tk_x, cw_h - edge_tk_y))

        anc_x, anc_y = anchor_xy
        line, = ax.plot(
            [anc_x, tip_data_x], [anc_y, tip_data_y],
            color=color, linestyle='-', linewidth=1.6, alpha=0.9, zorder=25, clip_on=False
        )
        dot, = ax.plot(
            [anc_x], [anc_y],
            marker='o', markersize=6, color=color, markeredgecolor=DARK_BG, markeredgewidth=1.2, zorder=26
        )
        self._tip_pointer_artists = [line, dot]
        ax.figure.canvas.draw_idle()

    def _reset_pie_wedges(self, chart_type, redraw=True):
        """Restores all wedges on a pie chart back to their default resting geometry and styling."""
        wedges = self.income_wedges if chart_type == "Income" else self.expense_wedges
        canvas = self.canvas_inc if chart_type == "Income" else self.canvas_exp
        if not wedges:
            return

        changed = self._hovered_wedge.get(chart_type) is not None
        self._hovered_wedge[chart_type] = None

        for w in wedges:
            base_edge = getattr(w, "_base_edgecolor", DARK_EDGE)
            base_lw = getattr(w, "_base_linewidth", 2.0)
            base_fx = getattr(w, "_base_effects", [])
            if (w.center != (0.0, 0.0) or w.get_alpha() not in (None, 1.0)
                    or w.get_linewidth() != base_lw):
                changed = True
            w.set_center((0.0, 0.0))
            w.set_alpha(1.0)
            w.set_edgecolor(base_edge)
            w.set_linewidth(base_lw)
            w.set_zorder(2)
            w.set_path_effects(list(base_fx))
            if getattr(w, "_inside_lbl", None) is not None:
                ox, oy = getattr(w, "_inside_offset", (0.0, 0.0))
                w._inside_lbl.set_position((ox, oy))

        if changed and redraw and canvas:
            canvas.draw_idle()

    def handle_hover(self, event, chart_type):
        """Manages interactive hover embellishments (pop-out, glow, highlight border)
        on pie wedges without triggering tooltip popups.
        """
        # --- INTERACTIVE HOVER EMBELLISHMENT TOGGLES ---
        PIE_HOVER_POPOUT = True   # Shifts the hovered slice slightly outward along its center angle
        PIE_HOVER_GLOW = True     # Adds a soft outer glow to the hovered slice and dims others slightly
        PIE_HOVER_BORDER = True   # Highlights the hovered slice with a thicker crisp border

        # STRUCTURAL GUARD: Stand down instantly if a sanctuary zoom window is active
        if getattr(self, 'modal_active', False):
            return

        if not event.inaxes:
            self._reset_pie_wedges(chart_type)
            return

        wedges = self.income_wedges if chart_type == "Income" else self.expense_wedges
        labels = self.income_labels if chart_type == "Income" else self.expense_labels
        canvas = self.canvas_inc if chart_type == "Income" else self.canvas_exp

        hit_idx = None
        for i, w in enumerate(wedges):
            if i >= len(labels):
                continue
            contained, _ = w.contains(event)
            if contained:
                hit_idx = i
                break

        if hit_idx is None:
            self._reset_pie_wedges(chart_type)
            return

        # Skip redundant redraws while the pointer stays inside the same wedge
        if self._hovered_wedge.get(chart_type) == hit_idx:
            return
        self._hovered_wedge[chart_type] = hit_idx

        accent_color = NEON_CYAN if chart_type == "Income" else NEON_PINK

        for i, w in enumerate(wedges):
            base_edge = getattr(w, "_base_edgecolor", DARK_EDGE)
            base_lw = getattr(w, "_base_linewidth", 2.0)
            base_fx = list(getattr(w, "_base_effects", []))

            if i == hit_idx:
                dx, dy = 0.0, 0.0
                if PIE_HOVER_POPOUT:
                    mid_rad = math.radians((w.theta1 + w.theta2) / 2.0)
                    dx = 0.07 * math.cos(mid_rad)
                    dy = 0.07 * math.sin(mid_rad)
                w.set_center((dx, dy))
                w.set_alpha(1.0)
                w.set_zorder(5)

                if PIE_HOVER_BORDER:
                    w.set_edgecolor("white")
                    w.set_linewidth(3.0)
                else:
                    w.set_edgecolor(base_edge)
                    w.set_linewidth(base_lw)

                fx = list(base_fx)
                if PIE_HOVER_GLOW:
                    fx.insert(0, path_effects.withStroke(linewidth=6.5, foreground=accent_color, alpha=0.45))
                w.set_path_effects(fx)

                if getattr(w, "_inside_lbl", None) is not None:
                    ox, oy = getattr(w, "_inside_offset", (0.0, 0.0))
                    w._inside_lbl.set_position((ox + dx, oy + dy))
                    w._inside_lbl.set_zorder(6)
            else:
                w.set_center((0.0, 0.0))
                w.set_alpha(0.58 if PIE_HOVER_GLOW else 1.0)
                w.set_edgecolor(base_edge)
                w.set_linewidth(base_lw)
                w.set_zorder(2)
                w.set_path_effects(base_fx)
                if getattr(w, "_inside_lbl", None) is not None:
                    ox, oy = getattr(w, "_inside_offset", (0.0, 0.0))
                    w._inside_lbl.set_position((ox, oy))

        if canvas:
            canvas.draw_idle()

    def _close_active_tooltip(self):
        """Dismisses the active tooltip card and clears its pointer connector."""
        self.tooltip_frozen = False
        self._active_tip_key = None
        self._clear_tooltip_pointer()
        if self.tooltip:
            try:
                self.tooltip.destroy()
            except Exception:
                pass
            self.tooltip = None

    def toggle_tooltip_freeze(self):
        if self.tooltip_frozen or self.tooltip:
            self._close_active_tooltip()

    def _open_wedge_tooltip(self, event, chart_type, wedge_idx):
        """Builds and displays a draggable, pointer-linked tooltip card for a clicked wedge."""
        self._close_active_tooltip()

        current_profile = self.view_profile_var.get()
        if current_profile == "Silence All Tooltips":
            return

        wedges = self.income_wedges if chart_type == "Income" else self.expense_wedges
        labels = self.income_labels if chart_type == "Income" else self.expense_labels
        sizes = self.income_sizes if chart_type == "Income" else self.expense_sizes
        if wedge_idx >= len(wedges) or wedge_idx >= len(labels):
            return

        w = wedges[wedge_idx]
        mid_rad = math.radians((w.theta1 + w.theta2) / 2.0)
        cx, cy = w.center
        wedge_anchor = (
            cx + 0.25 * w.r * math.cos(mid_rad),  # 0.25 is the fraction of the radius away from wedge point
            cy + 0.25 * w.r * math.sin(mid_rad),  # to place the anchor of the tooltip connector
        )
        target_ax = event.inaxes
        hovered_label = labels[wedge_idx]
        expected_total = sizes[wedge_idx]

        sub_list = []
        display_cat_name = hovered_label
        raw_category_key = hovered_label
        for raw_key, items in self.subcategories.items():
            if hovered_label == raw_key or hovered_label == self.clean_label_text(raw_key):
                sub_list = items
                display_cat_name = self.clean_label_text(raw_key)
                raw_category_key = raw_key
                break

        # Identify if this category contains sensitive compensation information
        is_sensitive = any(
            token in raw_category_key.upper() for token in ["SALARY", "BENEFIT", "CLERGY", "LAY MIN"])

        # FLAG SEPARATION: Determine whether to show item lines vs showing the overall category math
        show_breakdown_rows = not (current_profile == "Public Mode (Hide Salaries)" and is_sensitive)

        # Always calculate the true totals from the dataset, completely independent of view locks
        total_entered = sum(v for _, v in sub_list)
        remainder = expected_total - total_entered

        max_lbl_len = 13
        cleaned_subs = []
        if sub_list:
            for sub_lbl, sub_val in sub_list:
                c_lbl = self.clean_label_text(sub_lbl)
                cleaned_subs.append((c_lbl, sub_val))
                if show_breakdown_rows:
                    max_lbl_len = max(max_lbl_len, len(c_lbl))

        # VERTICALLY ALIGNED DOT-LEADER GRID FOR STANDARD TOOLTIP CARDS
        max_val_len = len(f"${int(remainder if show_breakdown_rows else expected_total):,}")
        if show_breakdown_rows and cleaned_subs:
            for _, sub_val in cleaned_subs:
                max_val_len = max(max_val_len, len(f"${int(sub_val):,}"))

        total_line_width = max_lbl_len + max_val_len + 8
        # Master repeating pattern (" . . . .") where odd indices are always dots
        master_grid = (" ." * ((total_line_width // 2) + 2))[:total_line_width]

        def format_aligned_row(lbl, val_str):
            start_idx = len(lbl) + 1
            end_idx = total_line_width - len(val_str) - 1
            # Slice exact vertical column positions from the master grid
            leader_slice = master_grid[start_idx:end_idx] if end_idx > start_idx else ""
            return f"{lbl} {leader_slice} {val_str}"

        def build_sorted_body():
            sort_mode = getattr(self.app, "ledger_sort_mode", "acct")
            lines = []
            if show_breakdown_rows and cleaned_subs:
                ordered_subs = (
                    sorted(cleaned_subs, key=lambda item: item[1], reverse=True)
                    if sort_mode == "amount" else cleaned_subs
                )
                for sub_lbl, sub_val in ordered_subs:
                    lines.append(format_aligned_row(sub_lbl, f"${int(sub_val):,}"))

            rem_str = f"${int(remainder if show_breakdown_rows else expected_total):,}"
            lbl_str = "Other Balance" if show_breakdown_rows else "Category Total"
            lines.append(format_aligned_row(lbl_str, rem_str))
            return "\n".join(lines)

        def get_sort_pill_text():
            return "Sort: Amount ↓ ⇅" if getattr(self.app, "ledger_sort_mode", "acct") == "amount" else "Sort: Acct # ⇅"

        # PROFILE-AWARE DYNAMIC USER INVITATION TEXT GENERATOR
        if current_profile == "Public Mode (Hide Salaries)" and is_sensitive:
            action_prompt = "[Drag to Move | Click to Close | Right-Click to Zoom]"
        else:
            action_prompt = "[Drag to Move | Click to Close | Double-Click Wedge to Edit]"

        border_color = NEON_CYAN if chart_type == "Income" else NEON_PINK

        self.tooltip = tk.Toplevel(self.root)
        self.tooltip.wm_overrideredirect(True)
        self.tooltip.configure(bg=SILVER_TEXT, highlightbackground=border_color, highlightcolor=border_color,
                               highlightthickness=2, bd=0)

        header_lbl = tk.Label(self.tooltip, text=f"--- {display_cat_name} Ledger ---", bg=SILVER_TEXT,
                              fg=CHARCOAL_TEXT, font=('Arial', 10, 'bold'), padx=10)
        header_lbl.pack(fill="x", pady=(8, 2))

        sort_toggle_btn = None
        if show_breakdown_rows and len(cleaned_subs) > 1:
            def on_toggle_sort():
                cur = getattr(self.app, "ledger_sort_mode", "acct")
                self.app.ledger_sort_mode = "amount" if cur == "acct" else "acct"
                sort_toggle_btn.config(text=get_sort_pill_text())
                body_lbl.config(text=build_sorted_body())
                self.tooltip.update_idletasks()
                self._update_tooltip_pointer(target_ax, wedge_anchor, border_color)

            sort_toggle_btn = tk.Button(
                self.tooltip, text=get_sort_pill_text(), command=on_toggle_sort,
                bg=CHARCOAL_TEXT, fg=border_color, activebackground=AXIS_GRAY, activeforeground='white',
                font=('Arial', 8, 'bold'), bd=0, padx=8, pady=1, cursor="hand2"
            )
            sort_toggle_btn.pack(pady=(0, 4))

        body_lbl = tk.Label(self.tooltip, text=build_sorted_body(), bg=SILVER_TEXT, fg=CHARCOAL_TEXT,
                            font=('Consolas', 9, 'bold'), justify="left", padx=10)
        body_lbl.pack(fill="x", pady=(0, 4))

        self.tooltip_hint_lbl = tk.Label(self.tooltip, text=action_prompt, bg=SILVER_TEXT,
                                         fg=PINNED_TEAL, font=('Arial', 8, 'italic'), padx=10)
        self.tooltip_hint_lbl.pack(fill="x", pady=(0, 8))

        # Allow dragging the tooltip card to reposition it, or clicking to dismiss
        drag_state = {"x": 0, "y": 0, "moved": False}

        def on_tip_press(e):
            if e.widget == sort_toggle_btn:
                return
            drag_state["x"] = e.x_root - self.tooltip.winfo_x()
            drag_state["y"] = e.y_root - self.tooltip.winfo_y()
            drag_state["moved"] = False

        def on_tip_drag(e):
            drag_state["moved"] = True
            nx = e.x_root - drag_state["x"]
            ny = e.y_root - drag_state["y"]
            self.tooltip.wm_geometry(f"+{nx}+{ny}")
            self.tooltip.update_idletasks()
            self._update_tooltip_pointer(target_ax, wedge_anchor, border_color)

        def on_tip_release(e):
            if e.widget == sort_toggle_btn:
                return
            if not drag_state["moved"]:
                self._close_active_tooltip()

        for widget in [self.tooltip, header_lbl, body_lbl, self.tooltip_hint_lbl]:
            widget.bind("<ButtonPress-1>", on_tip_press)
            widget.bind("<B1-Motion>", on_tip_drag)
            widget.bind("<ButtonRelease-1>", on_tip_release)

        def force_popup_trigger(e):
            self.trigger_sanctuary_zoom(display_cat_name, border_color, max_lbl_len, show_breakdown_rows,
                                        cleaned_subs, remainder, expected_total)

        for component in [header_lbl, body_lbl]:
            component.bind("<Button-3>", force_popup_trigger)
            component.bind("<Button-2>", force_popup_trigger)

        self.tooltip.update_idletasks()
        tip_w = self.tooltip.winfo_reqwidth()
        tip_h = self.tooltip.winfo_reqheight()

        pointer_x = self.root.winfo_pointerx()
        pointer_y = self.root.winfo_pointery()
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()

        pos_x = pointer_x + 15 if (pointer_x + 15 + tip_w <= screen_w) else max(10, pointer_x - tip_w - 15)
        pos_y = pointer_y + 15 if (pointer_y + 15 + tip_h <= screen_h) else max(10, pointer_y - tip_h - 15)

        self.tooltip.wm_geometry(f"+{pos_x}+{pos_y}")
        self.tooltip_frozen = True
        self._active_tip_key = (chart_type, wedge_idx)
        self._pending_tip_anchor = (target_ax, wedge_anchor, border_color)
        self.tooltip.update_idletasks()
        self._update_tooltip_pointer(target_ax, wedge_anchor, border_color)

    def handle_click(self, event, chart_type):
        """FEATURE IMPLEMENTATION: Intercepts single left-clicks to toggle wedge tooltips
        and true double left-clicks to open the category ledger editor.
        """
        if not event.inaxes:
            return

        wedges = self.income_wedges if chart_type == "Income" else self.expense_wedges
        labels = self.income_labels if chart_type == "Income" else self.expense_labels
        sizes = self.income_sizes if chart_type == "Income" else self.expense_sizes

        clicked_idx = None
        for i, w in enumerate(wedges):
            if i >= len(labels):
                continue
            contained, _ = w.contains(event)
            if contained:
                clicked_idx = i
                break

        if event.button == 1:
            if getattr(event, 'dblclick', False):
                self._close_active_tooltip()
            else:
                if clicked_idx is None:
                    self._close_active_tooltip()
                elif self._active_tip_key == (chart_type, clicked_idx) and self.tooltip and self.tooltip.winfo_exists():
                    self._close_active_tooltip()
                else:
                    self._open_wedge_tooltip(event, chart_type, clicked_idx)
                return

        if not getattr(event, 'dblclick', False) or clicked_idx is None:
            return

        # PUBLIC MODE INTERACTIVE CONFIDENTIALITY GUARD
        current_profile = self.view_profile_var.get()
        if current_profile == "Public Mode (Hide Salaries)":
            clicked_label = labels[clicked_idx]
            # Intercept click if category key contains sensitive compensation tokens
            is_sensitive = any(
                token in clicked_label.upper() for token in ["SALARY", "BENEFIT", "CLERGY", "LAY MIN"])
            if is_sensitive:
                # Silently return and block the editor modal window from ever opening
                return

        self.open_ledger_modal(labels[clicked_idx], sizes[clicked_idx])

    def open_ledger_modal(self, category_name, expected_total):
        """Creates scrollable Treeview modal centered cleanly over chart area with predictive selection states.
           Automatically resolves missing account number prefixes to prevent data layout collapse.
        """

        # DICTIONARY KEY ACCOUNT NUMBER ALIGNMENT ENGINE
        # Scan your data dictionary keys to find the true raw storage key match
        for raw_key in self.subcategories.keys():
            if category_name == raw_key or category_name == self.clean_label_text(raw_key):
                category_name = raw_key  # Overwrite with true raw key (e.g., "4101 · Giving")
                break

        modal = tk.Toplevel(self.root)
        modal.title(f"Subcategory Ledger: {self.clean_label_text(category_name)}")
        modal.configure(bg=AXIS_GRAY)
        modal.geometry("450x380")
        modal.transient(self.root)
        modal.grab_set()

        mx = self.root.winfo_x() + (self.root.winfo_width() // 2) - 225
        my = self.root.winfo_y() + (self.root.winfo_height() // 2) - 190
        modal.geometry(f"+{mx}+{my}")

        style = ttk.Style()
        # Forces the treeview selection engine to respect custom tag backgrounds
        style.map("Treeview", background=[("selected", "background")])

        style.theme_use("clam")
        style.configure("Treeview", background=BUTTON_BG, fieldbackground=BUTTON_BG, foreground="white",
                        font=('Arial', 9))
        style.configure("Treeview.Heading", background=DARK_BG, foreground="white", font=('Arial', 9, 'bold'))

        tree_frame = tk.Frame(modal, bg=AXIS_GRAY)
        tree_frame.pack(fill="both", expand=True, padx=10, pady=10)

        tree = ttk.Treeview(tree_frame, columns=("Subcategory", "Value"), show="headings", height=8)
        tree.heading("Subcategory", text="Subcategory")
        tree.heading("Value", text="Value")
        tree.column("Subcategory", width=250, anchor="w")
        tree.column("Value", width=150, anchor="e")

        tree.tag_configure("gray_lbl", foreground=HINT_GRAY)
        tree.tag_configure("red_lbl", foreground=NEON_RED, background=ALERT_CRIMSON_BG)

        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        form_frame = tk.Frame(modal, bg=AXIS_GRAY)
        form_frame.pack(fill="x", padx=10, pady=5)

        sub_var = tk.StringVar()
        sub_ent = tk.Entry(form_frame, textvariable=sub_var, bg=BUTTON_BG, fg='white', width=20)
        sub_ent.pack(side="left", padx=2)

        val_var = tk.StringVar()
        val_ent = tk.Entry(form_frame, textvariable=val_var, bg=BUTTON_BG, fg='white', width=8, justify="right")
        val_ent.pack(side="left", padx=2)

        editing_index = None

        def refresh_tree_view():
            nonlocal editing_index
            editing_index = None
            for item in tree.get_children():
                tree.delete(item)

            sub_list = self.subcategories.get(category_name, [])
            total_entered = sum(v for _, v in sub_list)
            remainder = expected_total - total_entered

            # Cleans the labels right as they are being pushed onto the Treeview grid
            for idx, (sub_lbl, sub_val) in enumerate(sub_list):
                display_sub_lbl = self.clean_label_text(sub_lbl)
                tree.insert("", "end", iid=str(idx), values=(display_sub_lbl, int(sub_val)))

            if remainder >= 0:
                tree.insert("", "end", iid="other", values=("Other Balance", int(remainder)), tags=("gray_lbl",))
            else:
                tree.insert("", "end", iid="other", values=("Other Balance", int(remainder)), tags=("red_lbl",))

            # Automatically highlights the "Other Balance" row to safely reset the interface state
            tree.selection_set("other")

            sub_var.set("")
            val_var.set("")
            add_btn.config(state="normal", text="+ Add Item")
            remove_btn.config(state="disabled")

        def add_or_update_ledger_item():
            nonlocal editing_index
            lbl = sub_var.get().strip()
            try:
                val = float(val_var.get() or 0.0)
                if not lbl or lbl == "Other Balance": return

                if category_name not in self.subcategories:
                    self.subcategories[category_name] = []
                sub_list = self.subcategories[category_name]

                if editing_index is not None and editing_index < len(sub_list):
                    sub_list[editing_index] = [lbl, val]
                else:
                    sub_list.append([lbl, val])

                refresh_tree_view()
            except ValueError:
                messagebox.showerror("Error", "Please input a valid numeric digit.")

        def remove_ledger_item():
            selected_items = tree.selection()
            if not selected_items: return

            sub_list = self.subcategories.get(category_name, [])
            indices_to_delete = []
            for item_id in selected_items:
                if item_id == "other": continue
                indices_to_delete.append(int(item_id))

            indices_to_delete.sort(reverse=True)
            for idx in indices_to_delete:
                if idx < len(sub_list):
                    sub_list.pop(idx)
            refresh_tree_view()

        def handle_selection_change(event):
            nonlocal editing_index
            selected = tree.selection()

            if len(selected) != 1:
                editing_index = None
                sub_var.set("")
                val_var.set("")
                add_btn.config(state="disabled", text="+ Add Item")
                remove_btn.config(state="normal" if len(selected) > 0 else "disabled")
                return

            item_id = selected[0]

            if item_id == "other":
                editing_index = None
                sub_var.set("")
                val_var.set("")
                add_btn.config(state="normal", text="+ Add Item")
                remove_btn.config(state="disabled")
                return

            editing_index = int(item_id)
            item_vals = tree.item(item_id, "values")
            if item_vals:
                sub_var.set(item_vals[0])
                val_var.set(item_vals[1])
                add_btn.config(state="normal", text="Save Edit")
                remove_btn.config(state="normal")

        tree.bind("<<TreeviewSelect>>", handle_selection_change)

        add_btn = tk.Button(form_frame, text="+ Add Item", command=add_or_update_ledger_item,
                            bg=NEON_CYAN, fg='black', font=('Arial', 9, 'bold'))
        add_btn.pack(side="left", padx=5)

        remove_btn = tk.Button(form_frame, text="- Remove Item", command=remove_ledger_item,
                               bg=NEON_RED, fg='white', font=('Arial', 9, 'bold'), state="disabled")
        remove_btn.pack(side="left", padx=5)

        refresh_tree_view()

    def zoom_modal_dispatcher(self, chart_type, index, mpl_event):
        """Processes right-click vector metadata slices, extracting details cleanly
        without collisions before launching the projection frame layout.
        """
        labels = self.income_labels if chart_type == "Income" else self.expense_labels
        sizes = self.income_sizes if chart_type == "Income" else self.expense_sizes
        hovered_label = labels[index]
        expected_total = sizes[index]

        sub_list = []
        display_cat_name = hovered_label
        raw_category_key = hovered_label
        for raw_key, items in self.subcategories.items():
            if hovered_label == raw_key or hovered_label == self.clean_label_text(raw_key):
                sub_list = items
                display_cat_name = self.clean_label_text(raw_key)
                raw_category_key = raw_key
                break

        is_sensitive = any(token in raw_category_key.upper() for token in ["SALARY", "BENEFIT", "CLERGY", "LAY MIN"])
        show_breakdown_rows = not (self.view_profile_var.get() == "Public Mode (Hide Salaries)" and is_sensitive)
        total_entered = sum(v for _, v in sub_list)
        remainder = expected_total - total_entered

        max_lbl_len = 13
        cleaned_subs = []
        if sub_list:
            for sub_lbl, sub_val in sub_list:
                c_lbl = self.clean_label_text(sub_lbl)
                cleaned_subs.append((c_lbl, sub_val))
                if show_breakdown_rows: max_lbl_len = max(max_lbl_len, len(c_lbl))

        border_color = NEON_CYAN if chart_type == "Income" else NEON_PINK
        self.trigger_sanctuary_zoom(display_cat_name, border_color, max_lbl_len, show_breakdown_rows, cleaned_subs,
                                    remainder, expected_total)

    def trigger_sanctuary_zoom(self, display_cat_name, border_color, max_lbl_len, show_breakdown_rows, cleaned_subs, remainder, expected_total):
        """Launches a centralized dark modal view container that sizes dynamically to fit its content
        and supports mouse-wheel and Up/Down arrow font zooming across the session.
        """
        if hasattr(self, 'modal_active') and self.modal_active:
            return

        self.modal_active = True
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

        if not hasattr(self, 'zoom_font_size'):
            self.zoom_font_size = 14

        self.zoom_modal = tk.Toplevel(self.root)
        self.zoom_modal.configure(bg=ZOOM_BG, highlightbackground=border_color, highlightcolor=border_color, highlightthickness=2, bd=0)
        self.zoom_modal.wm_overrideredirect(True)

        # VERTICALLY ALIGNED DOT-LEADER GRID
        max_val_len = len(f"${int(remainder if show_breakdown_rows else expected_total):,}")
        if show_breakdown_rows and cleaned_subs:
            for _, s_val in cleaned_subs:
                max_val_len = max(max_val_len, len(f"${int(s_val):,}"))

        zoom_width = max_lbl_len + max_val_len + 10
        master_grid = (" ." * ((zoom_width // 2) + 2))[:zoom_width]

        def format_zoom_row(lbl, val_str):
            start_idx = len(lbl) + 1
            end_idx = zoom_width - len(val_str) - 1
            leader_slice = master_grid[start_idx:end_idx] if end_idx > start_idx else ""
            return f" {lbl} {leader_slice} {val_str}"

        def build_zoom_body():
            sort_mode = getattr(self.app, "ledger_sort_mode", "acct")
            lines = []
            if show_breakdown_rows and cleaned_subs:
                ordered_subs = (
                    sorted(cleaned_subs, key=lambda item: item[1], reverse=True)
                    if sort_mode == "amount" else cleaned_subs
                )
                for s_lbl, s_val in ordered_subs:
                    lines.append(format_zoom_row(s_lbl, f"${int(s_val):,}"))

            z_rem_str = f"${int(remainder if show_breakdown_rows else expected_total):,}"
            z_lbl_str = "Other Balance" if show_breakdown_rows else "Category Total"
            lines.append(format_zoom_row(z_lbl_str, z_rem_str))
            return "\n".join(lines)

        def get_zoom_sort_text():
            return "Sort: Amount ↓ ⇅" if getattr(self.app, "ledger_sort_mode", "acct") == "amount" else "Sort: Acct # ⇅"

        # BUILD HEADER, FOOTER + HINT FIRST, THEN ADAPTIVE VIEWPORT
        tk.Frame(self.zoom_modal, bg=ZOOM_BG, height=20).pack(side="top")
        title_lbl = tk.Label(self.zoom_modal, text=f" {display_cat_name.upper()} LEDGER ", bg=ZOOM_BG, fg='white', font=('Arial', 16, 'bold'))
        title_lbl.pack(side="top", fill="x", padx=30, pady=4)
        tk.Frame(self.zoom_modal, height=2, bg=border_color).pack(side="top", fill="x", padx=35, pady=(2, 8))

        zoom_sort_btn = None
        if show_breakdown_rows and len(cleaned_subs) > 1:
            def toggle_zoom_sort():
                cur = getattr(self.app, "ledger_sort_mode", "acct")
                self.app.ledger_sort_mode = "amount" if cur == "acct" else "acct"
                zoom_sort_btn.config(text=get_zoom_sort_text())
                m_body.config(text=build_zoom_body())
                resize_and_center_modal()

            zoom_sort_btn = tk.Button(
                self.zoom_modal, text=get_zoom_sort_text(), command=toggle_zoom_sort,
                bg=CHARCOAL_TEXT, fg=border_color, activebackground=AXIS_GRAY, activeforeground='white',
                font=('Arial', 9, 'bold'), bd=1, relief="solid", padx=10, pady=2, cursor="hand2"
            )
            zoom_sort_btn.pack(side="top", pady=(0, 6))

        def close_modal(*args):
            if hasattr(self, 'zoom_modal') and self.zoom_modal:
                self.zoom_modal.grab_release()
                self.zoom_modal.destroy()
                self.zoom_modal = None
            self.modal_active = False

        saved_size = getattr(self.app, "zoom_manual_size", None)
        manual_sized = {"active": saved_size is not None, "size": saved_size}

        # Pack footer container at bottom so both the hint and close button always stay visible
        footer_frame = tk.Frame(self.zoom_modal, bg=ZOOM_BG)
        footer_frame.pack(side="bottom", fill="x", pady=(6, 10))

        grip = tk.Label(footer_frame, text="◢", bg=ZOOM_BG, fg=border_color, font=('Arial', 10, 'bold'), cursor="size_nw_se")
        grip.pack(side="right", anchor="se", padx=(0, 6))

        drag_resize = {"x": 0, "y": 0, "w": 0, "h": 0}
        def on_grip_press(e):
            drag_resize["x"], drag_resize["y"] = e.x_root, e.y_root
            drag_resize["w"], drag_resize["h"] = self.zoom_modal.winfo_width(), self.zoom_modal.winfo_height()

        def on_grip_drag(e):
            aw, ah = self.root.winfo_width(), self.root.winfo_height()
            cx = self.root.winfo_rootx() + (aw // 2)
            cy = self.root.winfo_rooty() + (ah // 2)
            nw = min(max(340, drag_resize["w"] + (e.x_root - drag_resize["x"]) * 2), max(360, aw - 20))
            nh = min(max(220, drag_resize["h"] + (e.y_root - drag_resize["y"]) * 2), max(240, ah - 20))
            manual_sized["active"] = True
            manual_sized["size"] = (nw, nh)
            self.app.zoom_manual_size = (nw, nh)
            self.zoom_modal.geometry(f"{nw}x{nh}+{cx - (nw // 2)}+{cy - (nh // 2)}")
            configure_adaptive_viewports()

        grip.bind("<ButtonPress-1>", on_grip_press)
        grip.bind("<B1-Motion>", on_grip_drag)

        hint_lbl = tk.Label(
            footer_frame,
            text="Wheel or ↑/↓ Resize Text  |  Drag ◢ Corner  |  ESC to Close",
            bg=ZOOM_BG, fg=HINT_GRAY, font=('Arial', 9, 'italic')
        )
        hint_lbl.pack(side="top", pady=(0, 6))

        btn_close = tk.Button(footer_frame, text="[ Close Ledger View ]", command=close_modal,
                              bg=ZOOM_BG, fg=SOFT_GRAY, activebackground=ZOOM_BG, activeforeground='white',
                              font=('Arial', 12, 'bold'), bd=0, highlightthickness=0, cursor="hand2")
        btn_close.pack(side="top")
        viewport_frame = tk.Frame(self.zoom_modal, bg=ZOOM_BG)
        viewport_frame.pack(side="top", fill="both", expand=True, padx=25, pady=5)

        zoom_canvas = tk.Canvas(viewport_frame, bg=ZOOM_BG, bd=0, highlightthickness=0, yscrollincrement=10, xscrollincrement=10)
        h_scrollbar = tk.Scrollbar(viewport_frame, orient="horizontal", command=zoom_canvas.xview)
        v_scrollbar = tk.Scrollbar(viewport_frame, orient="vertical", command=zoom_canvas.yview)
        zoom_canvas.configure(xscrollcommand=h_scrollbar.set, yscrollcommand=v_scrollbar.set)

        # Main inner container holding text blocks securely inside the viewport canvas
        inner_content_frame = tk.Frame(zoom_canvas, bg=ZOOM_BG)
        canvas_win_id = zoom_canvas.create_window((0, 0), window=inner_content_frame, anchor="nw")

        # High-Contrast Ledger Body Label (Consolas Bold 14pt)
        m_body = tk.Label(inner_content_frame, text=build_zoom_body(), bg=ZOOM_BG, fg=SILVER_TEXT,
                          font=('Consolas', self.zoom_font_size, 'bold'), justify="left")
        m_body.pack(padx=10, pady=10)

        zoom_canvas.pack(side="left", fill="both", expand=True)

        # DYNAMIC GEOMETRY & ADAPTIVE SCROLLBAR ENGINE
        def configure_adaptive_viewports(event=None):
            inner_content_frame.update_idletasks()
            zoom_canvas.update_idletasks()
            zoom_canvas.configure(scrollregion=zoom_canvas.bbox("all"))

            canvas_w = zoom_canvas.winfo_width()
            canvas_h = zoom_canvas.winfo_height()
            if canvas_w <= 1 or canvas_h <= 1:
                return

            content_w = inner_content_frame.winfo_reqwidth()
            content_h = inner_content_frame.winfo_reqheight()

            needs_h_scroll = content_w > (canvas_w + 4)
            needs_v_scroll = content_h > (canvas_h + 4)

            if needs_h_scroll:
                if not h_scrollbar.winfo_ismapped():
                    h_scrollbar.pack(side="bottom", fill="x", before=zoom_canvas)
            else:
                h_scrollbar.pack_forget()

            if needs_v_scroll:
                if not v_scrollbar.winfo_ismapped():
                    v_scrollbar.pack(side="right", fill="y", before=zoom_canvas)
            else:
                v_scrollbar.pack_forget()

            if not needs_h_scroll:
                x_offset = max(0, (canvas_w - content_w) // 2)
                zoom_canvas.coords(canvas_win_id, x_offset, 0)
            else:
                zoom_canvas.coords(canvas_win_id, 0, 0)

        def resize_and_center_modal():
            """Recalculates exact modal dimensions for the current font size and centers on screen."""
            if manual_sized["active"] and manual_sized["size"]:
                app_w, app_h = self.root.winfo_width(), self.root.winfo_height()
                app_x, app_y = self.root.winfo_x(), self.root.winfo_y()
                nw = min(manual_sized["size"][0], max(360, app_w - 20))
                nh = min(manual_sized["size"][1], max(240, app_h - 20))
                self.zoom_modal.geometry(f"{nw}x{nh}+{app_x + (app_w - nw) // 2}+{app_y + (app_h - nh) // 2}")
                self.zoom_modal.update_idletasks()
                configure_adaptive_viewports()
                return
            self.zoom_modal.update_idletasks()
            inner_content_frame.update_idletasks()

            app_w, app_h = self.root.winfo_width(), self.root.winfo_height()
            app_x, app_y = self.root.winfo_x(), self.root.winfo_y()

            header_h = 20 + title_lbl.winfo_reqheight() + 8 + 2 + 12
            footer_h = footer_frame.winfo_reqheight() + 22
            req_content_w = max(
                inner_content_frame.winfo_reqwidth() + 70,
                title_lbl.winfo_reqwidth() + 80,
                hint_lbl.winfo_reqwidth() + 60,
                340
            )
            req_content_h = header_h + inner_content_frame.winfo_reqheight() + footer_h + 15

            max_allowed_w = max(320, app_w - 40)
            max_allowed_h = max(240, app_h - 40)

            final_w = min(req_content_w, max_allowed_w)
            final_h = min(req_content_h, max_allowed_h)

            if req_content_h > max_allowed_h and final_w + 20 <= max_allowed_w:
                final_w += 20
            if req_content_w > max_allowed_w and final_h + 20 <= max_allowed_h:
                final_h += 20

            target_x = app_x + (app_w // 2) - (final_w // 2)
            target_y = app_y + (app_h // 2) - (final_h // 2)
            self.zoom_modal.geometry(f"{final_w}x{final_h}+{target_x}+{target_y}")
            self.zoom_modal.update_idletasks()
            configure_adaptive_viewports()

        # MOUSE-WHEEL & UP/DOWN ARROW FONT ZOOM HANDLER
        def adjust_zoom_font(delta_step):
            self.zoom_font_size = min(32, max(10, self.zoom_font_size + delta_step))
            m_body.configure(font=('Consolas', self.zoom_font_size, 'bold'))
            resize_and_center_modal()

        def handle_modal_wheel(event):
            if event.num == 4 or (hasattr(event, 'delta') and event.delta > 0):
                adjust_zoom_font(1)
            elif event.num == 5 or (hasattr(event, 'delta') and event.delta < 0):
                adjust_zoom_font(-1)

        zoom_canvas.bind("<Configure>", configure_adaptive_viewports)
        inner_content_frame.bind("<Configure>", configure_adaptive_viewports)

        # Bind directly to the modal window so it never hijacks left-panel scrolling after closing
        self.zoom_modal.bind("<MouseWheel>", handle_modal_wheel)
        self.zoom_modal.bind("<Button-4>", handle_modal_wheel)
        self.zoom_modal.bind("<Button-5>", handle_modal_wheel)
        self.zoom_modal.bind("<Up>", lambda e: adjust_zoom_font(1))
        self.zoom_modal.bind("<Down>", lambda e: adjust_zoom_font(-1))
        self.zoom_modal.bind("<Escape>", close_modal)

        # Initial sizing & focus lock
        resize_and_center_modal()

        def on_outside_click(event):
            if not self.zoom_modal or not self.zoom_modal.winfo_exists():
                return
            mx, my = self.zoom_modal.winfo_rootx(), self.zoom_modal.winfo_rooty()
            mw, mh = self.zoom_modal.winfo_width(), self.zoom_modal.winfo_height()
            if not (mx <= event.x_root <= mx + mw and my <= event.y_root <= my + mh):
                close_modal()

        self.zoom_modal.bind("<Button-1>", on_outside_click)
        self.zoom_modal.transient(self.root)
        self.zoom_modal.attributes('-topmost', True)
        self.zoom_modal.lift()
        self.zoom_modal.grab_set()
        self.zoom_modal.focus_force()

    def load_initial_data(self):
        """Loads budget dataset configurations from the Current Working Directory (CWD),
        falling back to the Desktop, or defaults to hardcoded allocations seamlessly.
        """
        # -----------------------------------------------------------------
        # SILENT DIRECTORY DISPATCHER PATHS (PREVENTS EARLY CRASHES)
        # -----------------------------------------------------------------
        exec_dir = os.getcwd()
        cwd_csv_filename = os.path.join(exec_dir, "budget_data.csv")

        desktop_dir = get_user_desktop()
        desktop_csv_filename = os.path.join(desktop_dir, "budget_data.csv")

        # Check which file takes precedence without interrupting thread initialization
        if os.path.exists(cwd_csv_filename):
            csv_filename = cwd_csv_filename
            self.last_import_dir = exec_dir
        elif os.path.exists(desktop_csv_filename):
            csv_filename = desktop_csv_filename
            self.last_import_dir = desktop_dir
        else:
            self.load_hardcoded_defaults()
            # Ensure the text safely locks to "Create" if both paths come up empty
            if hasattr(self, 'btn_save') and self.btn_save:
                self.btn_save.config(text="Create CSV File")
            self._pending_startup_notice = (
                "Default Budget Data Loaded",
                "No saved 'budget_data.csv' file was found.\n\n"
                "Loaded built-in default Budget allocations. Use 'Import Spreadsheet Budget' "
                "or edit the values on the left, then click 'Create CSV File' to save.",
            )
            return

        # If the file path check succeeds and we parse rows, ensure the text reads "Update"
        if hasattr(self, 'btn_save') and self.btn_save:
            self.btn_save.config(text="Update CSV File")

        try:
            with open(csv_filename, mode='r', newline='', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)

                for row in reader:
                    dtype = row['Type'].strip()
                    category = row['Category'].strip()
                    amount_str = row.get('Amount', '0').strip()
                    amount = float(amount_str) if amount_str else 0.0

                    if dtype == "Subcategory":
                        if "::" in category:
                            main_cat, sub_lbl = category.split("::", 1)
                            if main_cat not in self.subcategories:
                                self.subcategories[main_cat] = []
                            self.subcategories[main_cat].append([sub_lbl, amount])

                    elif dtype == "Income":
                        if category == "Income Title":
                            self.income_title_var.set(row.get('Title text', 'Budget Income Breakdown'))
                        elif "Total" in category:
                            _, self.inc_total_val = self.add_input_row(self.inc_frame, category, amount, is_total=True)
                        else:
                            self.income_inputs.append(self.add_input_row(self.inc_frame, category, amount))

                    elif dtype == "Expense":
                        # Removed the internal conditional loop block that was printing
                        # duplicate EXPENSE CONFIG label rows down the scrolling panel frame tree.
                        if category == "Expense Title":
                            self.expense_title_var.set(row.get('Title text', 'Budget Expenses Breakdown'))
                        elif "Total" in category:
                            _, self.exp_total_val = self.add_input_row(self.exp_frame, category, amount, is_total=True)
                        else:
                            self.expense_inputs.append(self.add_input_row(self.exp_frame, category, amount))

            # Re-attach operational addition buttons right beneath sorted data list elements
            tk.Button(self.inc_frame, text="+ Add Income Item", command=lambda: self.add_blank_row("Income"),
                      bg=DARK_BG, fg=NEON_CYAN, font=('Arial', 8, 'bold'), bd=0, cursor="hand2").pack(anchor="w", padx=7, pady=5)

            tk.Button(self.exp_frame, text="+ Add Expense Item", command=lambda: self.add_blank_row("Expense"),
                      bg=DARK_BG, fg=NEON_PINK, font=('Arial', 8, 'bold'), bd=0, cursor="hand2").pack(anchor="w", padx=7, pady=5)

            self.income_title_var.trace_add("write", lambda *args: self.process_inputs(is_live=True))
            self.expense_title_var.trace_add("write", lambda *args: self.process_inputs(is_live=True))

            self.process_inputs()
            self.loaded_csv_path = os.path.abspath(csv_filename)
            if hasattr(self, 'data_source_var'):
                self.data_source_var.set("Source: CSV File")
            self._pending_startup_notice = (
                "Default Budget Data Loaded",
                f"Loaded saved Budget data from:\n\n{self.loaded_csv_path}",
            )

        except Exception as e:
            messagebox.showerror("CSV Load Error", f"Could not parse CSV:\n{str(e)}")
            self.load_hardcoded_defaults()

    def load_hardcoded_defaults(self):
        """FALLBACK IMPLEMENTATION: Loads baseline data if the desktop spreadsheet is missing,
        safely utilizing pre-registered layout headers from create_left_panel.
        """
        # Populate Income allocation entry rows (includes $24,400 PY Surplus Applied to balance $453,400 expenses)
        _, self.inc_total_val = self.add_input_row(self.inc_frame, "Total Income", 453400, is_total=True)
        self.income_inputs.append(self.add_input_row(self.inc_frame, "Giving", 383000))
        self.income_inputs.append(self.add_input_row(self.inc_frame, "Partners", 42000))
        self.income_inputs.append(self.add_input_row(self.inc_frame, "PY Surplus Applied", 24400))

        tk.Button(self.inc_frame, text="+ Add Income Item", command=lambda: self.add_blank_row("Income"),
                  bg=DARK_BG, fg=NEON_CYAN, font=('Arial', 8, 'bold'), bd=0, cursor="hand2").pack(anchor="w", padx=7,
                                                                                                    pady=5)

        # Populate Expense allocation entry rows
        _, self.exp_total_val = self.add_input_row(self.exp_frame, "Total Expense", 453400, is_total=True)

        # Enforce the uniform Pink/Red theme color directly on the Expense Total widget row fields
        total_row_frame = self.exp_frame.pack_slaves()[-1]
        for child in total_row_frame.winfo_children():
            if isinstance(child, tk.Entry):
                child.config(disabledforeground=NEON_PINK, fg=NEON_PINK)

        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Clergy", 211400))
        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Lay Ministry", 109400))
        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Building", 64900))
        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Admin", 20000))
        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Worship", 7700))
        self.expense_inputs.append(self.add_input_row(self.exp_frame, "Faith Form.", 5000))

        tk.Button(self.exp_frame, text="+ Add Expense Item", command=lambda: self.add_blank_row("Expense"),
                  bg=DARK_BG, fg=NEON_PINK, font=('Arial', 8, 'bold'), bd=0, cursor="hand2").pack(anchor="w", padx=7,
                                                                                                    pady=5)

        # Attach real-time modification listener traces and force rendering update pass
        self.income_title_var.trace_add("write", lambda *args: self.process_inputs(is_live=True))
        self.expense_title_var.trace_add("write", lambda *args: self.process_inputs(is_live=True))
        self.process_inputs(is_live=False)
        if hasattr(self, 'data_source_var'):
            self.data_source_var.set("Source: Default")

    def process_inputs(self, is_live=False):
        if hasattr(self, 'is_updating') and self.is_updating:
            return
        try:
            self.is_updating = True

            # Added a rigid structural guard to ensure plain text fields are never locked out
            self.is_updating_display = True
            for frame in [self.inc_frame, self.exp_frame]:
                for row_frame in frame.winfo_children():
                    if isinstance(row_frame, tk.Frame):
                        for child in row_frame.winfo_children():
                            if isinstance(child, tk.Entry) and hasattr(child, 'raw_data_key'):
                                # Regular expression checks if the raw cache key actually contains an account prefix code
                                import re
                                has_acct_prefix = bool(re.match(r'^\d', child.raw_data_key.strip()))

                                # ONLY format or rewrite the text box if it's an official spreadsheet account code
                                if has_acct_prefix:
                                    current_text = child.get().strip()
                                    target_clean_text = self.clean_label_text(child.raw_data_key)
                                    if current_text != target_clean_text:
                                        child.delete(0, "end")
                                        child.insert(0, target_clean_text)
            self.is_updating_display = False

            self.total_income = float(self.inc_total_val.get() or 0.0)
            include_surplus = getattr(self, 'include_surplus_var', None)
            use_surplus = include_surplus.get() if include_surplus is not None else True

            inc_candidates = []
            other_inc_accumulator = 0.0
            excluded_surplus_total = 0.0

            # Visually dim & strike through any Surplus row when unchecked, or restore normal styling when checked
            for row_frame in self.inc_frame.winfo_children():
                if isinstance(row_frame, tk.Frame):
                    entries = [c for c in row_frame.winfo_children() if isinstance(c, tk.Entry)]
                    if len(entries) >= 2 and "SURPLUS" in entries[0].get().upper():
                        fg_col = 'white' if use_surplus else DIVIDER_GRAY
                        entries[0].config(fg=fg_col, font=('Arial', 9, 'normal' if use_surplus else 'overstrike'))
                        entries[1].config(fg=fg_col, font=('Arial', 9, 'bold' if use_surplus else 'bold overstrike'))

            for l, v in self.income_inputs:
                lbl = l.get().strip()
                val = float(v.get() or 0.0)
                if "SURPLUS" in lbl.upper() and not use_surplus:
                    excluded_surplus_total += val
                    continue
                if lbl or val > 0:
                    if val < 100.0:
                        other_inc_accumulator += val
                    else:
                        inc_candidates.append((lbl if lbl else "New Income", val))

            inc_candidates.sort(key=lambda x: x[1], reverse=True)
            other_inc = (self.total_income - sum(x[1] for x in inc_candidates)) + other_inc_accumulator

            self.income_labels = [self.clean_label_text(x[0]) for x in inc_candidates]
            self.income_sizes = [x[1] for x in inc_candidates]

            if other_inc < 0:
                self.inc_other_lbl.config(text=f"Other Balance: {int(other_inc)}", fg=NEON_RED)
            else:
                self.inc_other_lbl.config(text=f"Other Balance: {int(other_inc)}", fg=HINT_GRAY)

            if other_inc != 0 or len(inc_candidates) > 0:
                if other_inc >= 1.0:
                    self.income_labels.append("Other Income")
                    self.income_sizes.append(other_inc)
                self.inc_other_lbl.pack(anchor="w", padx=7, pady=2, before=self.inc_frame.pack_slaves()[-1])

            self.total_expenses = float(self.exp_total_val.get() or 0.0)
            exp_candidates = []
            other_exp_accumulator = 0.0

            for l, v in self.expense_inputs:
                lbl = l.get().strip()
                val = float(v.get() or 0.0)
                if lbl or val > 0:
                    if val < 100.0:
                        other_exp_accumulator += val
                    else:
                        exp_candidates.append((lbl if lbl else "New Expense", val))

            exp_candidates.sort(key=lambda x: x[1], reverse=True)
            # Extract tuple numeric values index x[1] for proper mathematical summation
            other_exp = (self.total_expenses - sum(x[1] for x in exp_candidates)) + other_exp_accumulator

            self.expense_labels = [self.clean_label_text(x[0]) for x in exp_candidates]
            self.expense_sizes = [x[1] for x in exp_candidates]

            if other_exp < 0:
                self.exp_other_lbl.config(text=f"Other Balance: {int(other_exp)}", fg=NEON_RED)
            else:
                self.exp_other_lbl.config(text=f"Other Balance: {int(other_exp)}", fg=HINT_GRAY)

            if other_exp != 0 or len(exp_candidates) > 0:
                if other_exp >= 1.0:
                    self.expense_labels.append("Other Expenses")
                    self.expense_sizes.append(other_exp)
                self.exp_other_lbl.pack(anchor="w", padx=7, pady=2, before=self.exp_frame.pack_slaves()[-1])

            self.current_width = 0
            self.root.update_idletasks()
            self.on_resize(forced=True)
            self.is_updating = False

            if hasattr(self, 'net_summary_lbl'):
                try:
                    net_position_val = self.total_income - self.total_expenses
                    if net_position_val >= 0:
                        self.net_summary_lbl.config(text=f"Net Surplus: +${int(net_position_val):,}", fg=NEON_CYAN)
                    else:
                        self.net_summary_lbl.config(text=f"Net Deficit: -${int(abs(net_position_val)):,}", fg=NEON_PINK)
                except (ValueError, TypeError, AttributeError):
                    pass

        except ValueError:
            self.is_updating = False
            if not is_live:
                messagebox.showerror("Parsing Error", "Please ensure all entry boxes contain valid numeric digits.")

    def add_blank_row(self, section_type):
        if section_type == "Income":
            new_row = self.add_input_row(self.inc_frame, "", 0)
            self.income_inputs.append(new_row)
        else:
            new_row = self.add_input_row(self.exp_frame, "", 0)
            self.expense_inputs.append(new_row)

    def on_resize(self, event=None, forced=False):
        if event and event.widget != self.root and event.widget != self.main_frame:
            return

        w_width, w_height = self.root.winfo_width(), self.root.winfo_height()
        if w_width < 10 or w_height < 10:
            return

        self.current_width = w_width
        self.current_height = w_height

        right_panel_w = self.main_frame.winfo_width()
        if right_panel_w < 50:
            right_panel_w = (w_width * 5 // 6)

        view_mode = self.chart_view_mode_var.get() if hasattr(self, 'chart_view_mode_var') else "Both"
        available_h = w_height - 90

        # Toggle grid visibility and calculate available width based on single vs. dual chart mode
        if view_mode == "Both":
            self.canvas_inc.get_tk_widget().grid(row=0, column=0, padx=15, pady=5)
            self.canvas_exp.get_tk_widget().grid(row=0, column=1, padx=15, pady=5)
            available_w = (right_panel_w - 85) // 2
        elif view_mode == "Income":
            self.canvas_exp.get_tk_widget().grid_remove()
            self.canvas_inc.get_tk_widget().grid(row=0, column=0, padx=15, pady=5)
            available_w = right_panel_w - 50
        else:  # "Expense"
            self.canvas_inc.get_tk_widget().grid_remove()
            self.canvas_exp.get_tk_widget().grid(row=0, column=0, padx=15, pady=5)
            available_w = right_panel_w - 50

        size_pixels_h = max(150, available_h)
        # Cap single-chart width slightly relative to height so the circle stays centered without excessive horizontal blank space
        max_reasonable_w = int(size_pixels_h * 1.45) if view_mode != "Both" else available_w
        size_pixels_w = max(150, min(available_w, max_reasonable_w))

        size_inches_h = size_pixels_h / 100.0
        size_inches_w = size_pixels_w / 100.0

        # Boost font size slightly when presenting a single chart on a projector
        base_font = 8.2 if view_mode != "Both" else 7.2
        font_sz = min(11.0, max(base_font, base_font + (size_inches_h * 0.40)))
        thresh = min(0.24, max(0.15, 0.26 - (size_inches_h * 0.022)))

        inc_ylim = None
        exp_ylim = None

        if view_mode in ("Both", "Income"):
            self.fig_income.set_size_inches(size_inches_w, size_inches_h)
            self.income_wedges, inc_ylim = create_smart_pie(
                self.fig_income, self.income_sizes, self.income_labels, self.total_income,
                self.income_title_var.get(), NEON_CYAN, font_sz, thresh
            )

        if view_mode in ("Both", "Expense"):
            self.fig_expense.set_size_inches(size_inches_w, size_inches_h)
            self.expense_wedges, exp_ylim = create_smart_pie(
                self.fig_expense, self.expense_sizes, self.expense_labels, self.total_expenses,
                self.expense_title_var.get(), NEON_PINK, font_sz, thresh
            )

        # When both pies are shown side-by-side, lock them to the lower of the two dynamic Y-limits
        # so their circle centers, diameters, and titles align horizontally.
        if view_mode == "Both" and inc_ylim is not None and exp_ylim is not None:
            shared_bottom = min(inc_ylim, exp_ylim)
            if self.fig_income.axes:
                self.fig_income.axes[0].set_ylim(shared_bottom, 1.48)
            if self.fig_expense.axes:
                self.fig_expense.axes[0].set_ylim(shared_bottom, 1.48)

        if view_mode in ("Both", "Income") and self.canvas_inc:
            self.canvas_inc.get_tk_widget().configure(width=size_pixels_w, height=size_pixels_h)
            self.canvas_inc.draw()

        if view_mode in ("Both", "Expense") and self.canvas_exp:
            self.canvas_exp.get_tk_widget().configure(width=size_pixels_w, height=size_pixels_h)
            self.canvas_exp.draw()

    def save_charts(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Export Chart Background")
        dlg.configure(bg=MODAL_BG, highlightbackground=NEON_GREEN, highlightthickness=1)
        mx = self.root.winfo_x() + (self.root.winfo_width() // 2) - 180
        my = self.root.winfo_y() + (self.root.winfo_height() // 2) - 105
        dlg.geometry(f"360x210+{mx}+{my}")
        dlg.transient(self.root)
        dlg.grab_set()

        tk.Label(dlg, text="CHOOSE EXPORT BACKGROUND STYLE", bg=MODAL_BG, fg=NEON_GREEN,
                 font=('Arial', 10, 'bold')).pack(pady=(15, 6))

        chosen = {"theme": None}
        def pick(t):
            chosen["theme"] = t
            dlg.grab_release()
            dlg.destroy()

        options = [
            ("Dark Theme (Black)", "dark", DARK_BG, NEON_CYAN),
            ("White Background (Newsletter / Print)", "white", PURE_WHITE, CHARCOAL_TEXT),
            ("Transparent Background", "transparent", BUTTON_BG, "white")
        ]
        for lbl, val, bg, fg in options:
            tk.Button(dlg, text=lbl, command=lambda v=val: pick(v), bg=bg, fg=fg,
                      font=('Arial', 9, 'bold'), pady=5, cursor="hand2").pack(fill="x", padx=25, pady=3)

        dlg.bind("<Escape>", lambda e: pick(None))
        self.root.wait_window(dlg)
        if not chosen["theme"]:
            return

        theme_choice = chosen["theme"]
        is_trans = (theme_choice == "transparent")
        desktop_dir = get_user_desktop()
        try:
            inc_path = os.path.join(desktop_dir, "income_budget.png")
            exp_path = os.path.join(desktop_dir, "expenses_budget.png")
            _, inc_ylim = create_smart_pie(self.fig_income, self.income_sizes, self.income_labels, self.total_income,
                                           self.income_title_var.get(), NEON_CYAN, 9.5, 0.16, theme=theme_choice)
            _, exp_ylim = create_smart_pie(self.fig_expense, self.expense_sizes, self.expense_labels, self.total_expenses,
                                           self.expense_title_var.get(), NEON_PINK, 9.5, 0.16, theme=theme_choice)

            shared_bottom = min(inc_ylim, exp_ylim)
            if self.fig_income.axes:
                self.fig_income.axes[0].set_ylim(shared_bottom, 1.48)
            if self.fig_expense.axes:
                self.fig_expense.axes[0].set_ylim(shared_bottom, 1.48)

            self.fig_income.savefig(inc_path, dpi=300, transparent=is_trans,
                                    facecolor=self.fig_income.get_facecolor(), bbox_inches='tight')
            self.fig_expense.savefig(exp_path, dpi=300, transparent=is_trans,
                                     facecolor=self.fig_expense.get_facecolor(), bbox_inches='tight')
            self.current_width = 0
            self.on_resize()
            messagebox.showinfo("Success",
                                f"Saved successfully to your Desktop:\nincome_budget.png\nexpenses_budget.png")
        except Exception as e:
            self.current_width = 0
            self.on_resize()
            messagebox.showerror("Error", f"Could not save charts:\n{str(e)}")

    def save_to_csv(self):
        """Secure saving routine that routes dataset files directly into the last
        imported Excel directory source folder, falling back to the Desktop natively.
        """

        # DYNAMIC PATH ROUTING ENGINE
        # Check if an Excel directory or startup directory has been registered during this session
        if hasattr(self, 'last_import_dir') and self.last_import_dir:
            target_dir = self.last_import_dir
            location_description = f"Current Session Target Folder:\n{target_dir}"
        else:
            # Fall back directly to the running executable's parent application folder
            target_dir = os.getcwd()
            location_description = f"Local Application Executable Folder:\n{target_dir}"

        csv_filename = os.path.join(target_dir, "budget_data.csv")

        try:
            with open(csv_filename, mode='w', newline='', encoding='utf-8-sig') as f:
                fieldnames = ['Type', 'Category', 'Amount', 'Title text']
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()

                # 1. Save global dashboard configurations and chart title states
                writer.writerow({'Type': 'Income', 'Category': 'Income Title', 'Amount': '', 'Title text': self.income_title_var.get()})
                writer.writerow({'Type': 'Expense', 'Category': 'Expense Title', 'Amount': '', 'Title text': self.expense_title_var.get()})

                # 2. Save locked overall summary totals configurations securely
                writer.writerow({'Type': 'Income', 'Category': 'Total Income Limit', 'Amount': float(self.inc_total_val.get() or 0.0), 'Title text': ''})
                writer.writerow({'Type': 'Expense', 'Category': 'Total Expenses Target', 'Amount': float(self.exp_total_val.get() or 0.0), 'Title text': ''})

                # Create a smart dictionary translation map to re-attach full raw keys if text is hidden
                raw_key_map = {}
                for frame in [self.inc_frame, self.exp_frame]:
                    for row_frame in frame.winfo_children():
                        if isinstance(row_frame, tk.Frame):
                            for child in row_frame.winfo_children():
                                if isinstance(child, tk.Entry) and hasattr(child, 'raw_data_key'):
                                    # Cross-reference display variations back to their true full account text codes
                                    raw_key_map[child.get().strip()] = child.raw_data_key.strip()
                                    raw_key_map[self.clean_label_text(child.raw_data_key)] = child.raw_data_key.strip()
                                    raw_key_map[child.raw_data_key.strip()] = child.raw_data_key.strip()

                # 3. Streamlined Ingestion: Read values directly from model input structures
                for lbl_var, val_var in self.income_inputs:
                    current_lbl = lbl_var.get().strip()
                    true_raw_key = raw_key_map.get(current_lbl, current_lbl)
                    try:
                        val_num = float(val_var.get() or 0.0)
                    except ValueError:
                        val_num = 0.0
                    writer.writerow({'Type': 'Income', 'Category': true_raw_key, 'Amount': val_num, 'Title text': ''})

                for lbl_var, val_var in self.expense_inputs:
                    current_lbl = lbl_var.get().strip()
                    true_raw_key = raw_key_map.get(current_lbl, current_lbl)
                    try:
                        val_num = float(val_var.get() or 0.0)
                    except ValueError:
                        val_num = 0.0
                    writer.writerow({'Type': 'Expense', 'Category': true_raw_key, 'Amount': val_num, 'Title text': ''})

                # 4. Export deep-dive subcategories relational ledgers accurately
                for parent_cat, sub_items in self.subcategories.items():
                    true_parent_key = raw_key_map.get(parent_cat, parent_cat)
                    for sub_lbl, sub_val in sub_items:
                        compound_key = f"{true_parent_key}::{sub_lbl}"
                        writer.writerow({'Type': 'Subcategory', 'Category': compound_key, 'Amount': float(sub_val), 'Title text': ''})

            # Dynamically flip the label to "Update" right as the file writes successfully
            if hasattr(self, 'btn_save') and self.btn_save:
                self.btn_save.config(text="Update CSV File")

            # Inform the user explicitly of the folder location where the file compiled
            messagebox.showinfo("Success",
                                f"Budget dataset modifications saved successfully to:\n\n{location_description}\n\nFile Name: budget_data.csv")
        except Exception as e:
            messagebox.showerror("Save Error", f"Could not compile local file storage paths:\n{str(e)}")
