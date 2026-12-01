import csv
import os
import re
import tkinter as tk
from tkinter import messagebox, ttk
import numpy as np
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from monthly_importer import import_financial_spreadsheet
from utility_methods import *  # Imports cleanly from your support module

ALL_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class MonthlyFinancialsView:
    """Self-contained Monthly Financials view (Left Input Table + Right Dual-Line Chart)."""

    def __init__(self, app, left_container, right_container):
        self.app = app
        self.left_container = left_container
        self.right_container = right_container

        self.initialized = False
        self._last_render_sig = None
        self.tooltip = None
        self.tooltip_frozen = False
        self.tooltip_hint_lbl = None
        self._tip_pointer_artists = []
        self._pending_tip_anchor = None
        self.modal_active = False
        self.zoom_modal = None
        self.zoom_font_size = 14

        self.ax_top = None
        self.ax_bot = None
        self.hover_vline_top = None
        self.hover_vline_bot = None
        self.hover_dot_top = None
        self.hover_dot_bot = None

        self.title_var = tk.StringVar(value="2026 Monthly Financial Results")
        self.data_source_var = tk.StringVar(value="Source: Default")
        self.include_surplus_var = tk.BooleanVar(value=True)
        self.show_forecast_var = tk.BooleanVar(value=True)
        self.chart_mode_var = tk.StringVar(value="Cumulative")
        self.view_profile_var = tk.StringVar(value="Bookkeeper Mode (Full Details)")
        self.show_acct_nums_var = tk.BooleanVar(value=False)
        self.show_ytd_note_var = tk.BooleanVar(value=True)

        self.records = []
        self.row_widgets = []

        self.fig = Figure(figsize=(8, 5), dpi=100, facecolor=DARK_BG)
        self.canvas = None

        self.build_ui()

    def _extract_year(self, text):
        m = re.search(r'\b(20\d{2})\b', str(text or ""))
        return m.group(1) if m else None

    def _peek_csv_year(self, csv_path):
        try:
            with open(csv_path, mode='r', newline='', encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    if row.get('RowType', '').strip() == 'Meta' and row.get('Category', '').strip() == 'Title':
                        return self._extract_year(row.get('TitleText', ''))
        except Exception:
            pass
        return None

    def _sub_norm_key(self, s_lbl):
        txt = re.sub(r'^\d+-', '', str(s_lbl).strip())
        acct_m = re.match(r'^(\d{4}(?:\.\d+)?)\b', txt)
        if acct_m:
            return f"SUB_{acct_m.group(1)}"
        txt = re.sub(r'^\d{4}(?:\.\d+)?\s*[·\-–]?\s*', '', txt)
        return txt.strip().upper()

    def _build_filtered_series(self, active_recs, is_cumulative, keep_individual=False):
        """Builds filtered series list, monthly budget benchmark, and selection nature ('income', 'expense', or 'mixed')."""
        if not getattr(self, 'selected_filter_items', None):
            return None, 0.0, None

        palette = [NEON_CYAN, NEON_PINK, NEON_GREEN, NEON_AMBER, NEON_VIOLET, NEON_ORANGE, NEON_SKY, NEON_ROSE]
        raw_series = []
        has_inc, has_exp = False, False

        base = self.get_budget_monthly_baseline()

        for idx, (target_nk, target_sub) in enumerate(self.selected_filter_items):
            mo_vals = []
            disp_label = target_sub or target_nk
            item_is_exp = False
            for r in active_recs:
                val_sum = 0.0
                for b_key, is_inc_bucket in (("inc_cats", True), ("other_cats", True), ("exp_cats", False)):
                    for raw_cat, sub_items in r.get(b_key, {}).items():
                        if self._category_norm_key(raw_cat) == target_nk:
                            if is_inc_bucket:
                                has_inc = True
                            else:
                                has_exp = True
                                item_is_exp = True
                            if target_sub is None:
                                disp_label = self.clean_label(raw_cat)
                                val_sum += sum(v for _, v in sub_items)
                            else:
                                for s_lbl, s_val in sub_items:
                                    if self._sub_norm_key(s_lbl) == target_sub:
                                        disp_label = self.clean_label(s_lbl)
                                        val_sum += s_val
                mo_vals.append(val_sum)

            item_bud_mo = 0.0
            for b_key in ("inc_cats", "other_cats", "exp_cats"):
                for raw_cat, sub_items in base.get(b_key, {}).items():
                    if self._category_norm_key(raw_cat) == target_nk:
                        if target_sub is None:
                            item_bud_mo += sum(v for _, v in sub_items)
                        else:
                            for s_lbl, s_val in sub_items:
                                if self._sub_norm_key(s_lbl) == target_sub:
                                    item_bud_mo += s_val

            arr = np.cumsum(mo_vals) if is_cumulative else np.array(mo_vals, dtype=float)
            item_col = (NEON_PINK if item_is_exp else NEON_CYAN) if len(self.selected_filter_items) == 1 else palette[idx % len(palette)]
            raw_series.append({"label": disp_label, "values": arr, "color": item_col, "is_exp": item_is_exp, "bud_mo": item_bud_mo})

        sel_kind = "mixed" if (has_inc and has_exp) else ("expense" if has_exp else "income")

        # Compute signed/unsigned monthly budget benchmark matching sel_kind
        base = self.get_budget_monthly_baseline()
        bud_mo_sum = 0.0
        for target_nk, target_sub in self.selected_filter_items:
            for b_key, is_inc_bucket in (("inc_cats", True), ("other_cats", True), ("exp_cats", False)):
                sign = (-1.0 if (sel_kind == "mixed" and not is_inc_bucket) else 1.0)
                for raw_cat, sub_items in base.get(b_key, {}).items():
                    if self._category_norm_key(raw_cat) == target_nk:
                        if target_sub is None:
                            bud_mo_sum += sign * sum(v for _, v in sub_items)
                        else:
                            for s_lbl, s_val in sub_items:
                                if self._sub_norm_key(s_lbl) == target_sub:
                                    bud_mo_sum += sign * s_val

        # In Mixed + Combined mode, negate expenses so combined total = Net Cash Impact (Income - Expenses)
        if sel_kind == "mixed" and self.filter_combine_mode == "combined":
            for s in raw_series:
                if s["is_exp"]:
                    s["values"] = -s["values"]

        if not keep_individual and self.filter_combine_mode == "combined" and len(raw_series) > 1:
            comb_col = NEON_CYAN if sel_kind == "income" else (NEON_PINK if sel_kind == "expense" else NEON_AMBER)
            comb_lbl = f"Net Combined ({len(raw_series)} items)" if sel_kind == "mixed" else f"Combined ({len(raw_series)} items)"
            combined_arr = np.sum([s["values"] for s in raw_series], axis=0)
            return [{"label": comb_lbl, "values": combined_arr, "color": comb_col, "is_exp": (sel_kind == "expense")}], bud_mo_sum, sel_kind

        return raw_series, bud_mo_sum, sel_kind

    def _compute_render_signature(self, theme="dark"):
        """Builds a lightweight immutable fingerprint of all data and controls affecting the chart."""
        rec_sig = tuple(
            (r["month"], round(r["income"], 2), round(r["expense"], 2), round(r["other_income"], 2), r["is_forecast"])
            for r in self.records
        )
        base = self.get_budget_monthly_baseline()
        cat_snap = tuple(
            (b_key, k, tuple((sl, round(sv, 2)) for sl, sv in subs))
            for b_key in ("inc_cats", "other_cats", "exp_cats")
            for k, subs in sorted(base[b_key].items())
        )
        bud_sig = (round(base["income"], 2), round(base["expense"], 2), round(base["other_income"], 2), cat_snap)
        filt_sig = (
            tuple(sorted(getattr(self, 'selected_filter_items', []))),
            getattr(self, 'filter_combine_mode', 'combined'),
            getattr(self, 'show_filtered_budgets', True),
        )
        return (
            theme,
            self.title_var.get(),
            self.chart_mode_var.get(),
            self.include_surplus_var.get(),
            self.show_forecast_var.get(),
            self.show_ytd_note_var.get(),
            rec_sig,
            bud_sig,
            filt_sig,
        )

    def redraw_chart(self, theme="dark", force=False):
        self._clear_tooltip_pointer()
        if not self.initialized or not self.records:
            return
        sig = self._compute_render_signature(theme)
        if not force and getattr(self, '_last_render_sig', None) == sig:
            return
        self._last_render_sig = sig

        active_recs, months, inc_arr, exp_arr, is_fc_flags = self.get_active_series()
        is_cumulative = self.chart_mode_var.get() == "Cumulative"
        mode_tag = "Cumulative YTD" if is_cumulative else "Monthly"
        surplus_tag = "Incl. PY Surplus" if self.include_surplus_var.get() else "Operating Only"

        custom_series, filtered_bud_mo, sel_kind = self._build_filtered_series(active_recs, is_cumulative)
        if custom_series:
            monthly_budget_exp = filtered_bud_mo if (len(custom_series) == 1 or sel_kind in ("income", "expense")) else 0.0
            monthly_budget_inc = 0.0
        else:
            base = self.get_budget_monthly_baseline()
            monthly_budget_exp = base["expense"]
            monthly_budget_inc = base["income"] + (base["other_income"] if self.include_surplus_var.get() else 0.0)

        (self.ax_top, self.ax_bot, self.hover_vline_top, self.hover_vline_bot,
         self.hover_dot_top, self.hover_dot_bot) = create_monthly_line_chart(
            self.fig, months, inc_arr, exp_arr, is_fc_flags,
            self.title_var.get(), mode_tag, surplus_tag,
            theme=theme, monthly_budget=monthly_budget_exp,
            monthly_budget_inc=monthly_budget_inc, is_cumulative=is_cumulative,
            custom_series=custom_series, sel_kind=sel_kind,
            show_filtered_budgets=getattr(self, 'show_filtered_budgets', True),
            show_ytd_note=self.show_ytd_note_var.get()
        )
        if theme == "dark":
            self.canvas.draw()

    def ensure_initialized(self, silent=False):
        inc_t = getattr(self.app, 'income_title_var', getattr(self.app.budget_view, 'income_title_var', tk.StringVar())).get()
        exp_t = getattr(self.app, 'expense_title_var', getattr(self.app.budget_view, 'expense_title_var', tk.StringVar())).get()
        budget_yr = self._extract_year(inc_t) or self._extract_year(exp_t)

        # Case 1: Already initialized earlier in this session — check if Budget year changed
        if self.initialized:
            cur_fin_yr = self._extract_year(self.title_var.get())
            if budget_yr and cur_fin_yr and budget_yr != cur_fin_yr:
                if silent:
                    return False
                proceed = messagebox.askyesno(
                    "Budget Year Changed",
                    f"Active Budget is now {budget_yr} (Monthly Financials is showing {cur_fin_yr}).\n\n"
                    f"Click 'Yes' to reset Monthly Financials to {budget_yr} Budget Forecast data.\n"
                    f"Click 'No' to cancel and stay on the Budget tab."
                )
                if not proceed:
                    return False
                self._pending_source_notice = None
                self.title_var.set(f"{budget_yr} Monthly Financial Results")
                self.seed_from_active_budget()
                if hasattr(self, 'data_source_var'):
                    self.data_source_var.set("Source: Budget Forecast")
                self.rebuild_left_table()

            if not silent and getattr(self, '_pending_source_notice', None):
                n_title, n_msg = self._pending_source_notice
                self._pending_source_notice = None
                self.app.root.after(100, lambda t=n_title, m=n_msg: messagebox.showinfo(
                    t, m, parent=self.app.root
                ))
            self.redraw_chart()
            return True

        # Case 2: First-time initialization in this session
        csv_path = os.path.join(getattr(self.app, 'last_import_dir', os.getcwd()) or os.getcwd(),
                                "monthly_financials.csv")
        if not os.path.exists(csv_path):
            csv_path = os.path.join(os.getcwd(), "monthly_financials.csv")

        loaded_from_csv = False
        if os.path.exists(csv_path) and not getattr(self, 'force_forecast_reset', False):
            csv_yr = self._peek_csv_year(csv_path)
            if budget_yr and csv_yr and budget_yr != csv_yr:
                if silent:
                    return False
                messagebox.showinfo(
                    "Fiscal Year Mismatch",
                    f"Saved monthly_financials.csv is for {csv_yr}, while the active Budget is for {budget_yr}.\n\n"
                    f"Skipping the {csv_yr} CSV and seeding the chart with {budget_yr} Budget Forecast data instead."
                )
            else:
                self.load_from_csv(csv_path)
                loaded_from_csv = True

        self.initialized = True
        self.force_forecast_reset = False
        if not loaded_from_csv:
            if budget_yr:
                self.title_var.set(f"{budget_yr} Monthly Financial Results")
            self.seed_from_active_budget()

        if hasattr(self, 'data_source_var'):
            self.data_source_var.set("Source: CSV File" if loaded_from_csv else "Source: Budget Forecast")
        if hasattr(self, 'btn_save_csv'):
            self.btn_save_csv.config(text="Update CSV File" if loaded_from_csv else "Create CSV File")

        self.rebuild_left_table()
        self.redraw_chart()
        if loaded_from_csv:
            abs_fin_csv = os.path.abspath(csv_path)
            notice = (
                "Saved Monthly Financials Loaded",
                f"Loaded saved Monthly Financials data from:\n\n{abs_fin_csv}"
            )
        else:
            notice = (
                "Default Budget Forecast Loaded",
                "No saved 'monthly_financials.csv' file was found.\n\n"
                "Seeded all 12 months with prorated Budget Forecast figures from the active Budget tab."
            )

        if silent:
            self._pending_source_notice = notice
        else:
            self.app.root.after(100, lambda t=notice, m=notice: messagebox.showinfo(
                t, m, parent=self.app.root
            ))
        return True

    def clean_label(self, raw_text):
        txt = str(raw_text).strip()
        # Strip QuickBooks report-ordering prefixes like "1-", "2-", "9-"
        txt = re.sub(r'^\d+-', '', txt).strip()
        if getattr(self, 'show_acct_nums_var', None) and self.show_acct_nums_var.get():
            return txt
        # Strip standard 4-digit account numbers (e.g., "6402 ", "6402 · ", "6050.05 ")
        return re.sub(r'^\d{4}(?:\.\d+)?\s*[·\-–]?\s*', '', txt).strip()

    def open_filter_dialog(self):
        """Opens a modeless, persistent checkbox tree dialog to select categories/subcategories
        and immediately update the chart on each 'Apply Filter' click until closed.
        """
        if getattr(self, 'filter_dlg', None) and self.filter_dlg.winfo_exists():
            self.filter_dlg.lift()
            self.filter_dlg.focus_force()
            return

        dlg = tk.Toplevel(self.app.root)
        self.filter_dlg = dlg
        dlg.title("Filter Chart Categories & Subcategories")
        dlg.configure(bg=MODAL_BG, highlightbackground=NEON_CYAN, highlightthickness=1)
        dlg.geometry("410x500")
        dlg.transient(self.app.root)

        mx = self.app.root.winfo_x() + (self.app.root.winfo_width() // 2) - 245
        my = self.app.root.winfo_y() + (self.app.root.winfo_height() // 2) - 250
        dlg.geometry(f"+{max(20, mx)}+{max(20, my)}")

        tk.Label(dlg, text="SELECT CATEGORIES OR SUBCATEGORIES TO PLOT", bg=MODAL_BG, fg=NEON_CYAN,
                 font=('Arial', 10, 'bold')).pack(pady=(12, 6))

        mode_var = tk.StringVar(value=self.filter_combine_mode)
        mode_bar = tk.Frame(dlg, bg=RECESSED_BG, highlightbackground=BORDER_GRAY, highlightthickness=1)
        mode_bar.pack(fill="x", padx=18, pady=(0, 8))

        def sync_and_redraw():
            self.selected_filter_items = list(checked_set)
            self.filter_combine_mode = mode_var.get()
            self.show_filtered_budgets = show_bud_var.get()
            cnt = len(self.selected_filter_items)
            self.filter_btn_var.set("Filter Lines: All ▾" if cnt == 0 else f"Filter Lines: {cnt} Selected ▾")
            self.redraw_chart()

        tk.Radiobutton(mode_bar, text="Combined Total", variable=mode_var, value="combined",
                       bg=RECESSED_BG, fg='white', selectcolor=AXIS_GRAY, font=('Arial', 8, 'bold'),
                       activebackground=RECESSED_BG, activeforeground=NEON_CYAN, command=sync_and_redraw).pack(
            side="left", padx=0, pady=5)
        tk.Radiobutton(mode_bar, text="Separate Lines", variable=mode_var, value="separate",
                       bg=RECESSED_BG, fg='white', selectcolor=AXIS_GRAY, font=('Arial', 8, 'bold'),
                       activebackground=RECESSED_BG, activeforeground=NEON_CYAN, command=sync_and_redraw).pack(
            side="left", padx=0, pady=5)

        show_bud_var = tk.BooleanVar(value=self.show_filtered_budgets)
        tk.Checkbutton(
            mode_bar, text="Budget Lines", variable=show_bud_var,
            bg=RECESSED_BG, fg=NEON_AMBER, selectcolor=AXIS_GRAY,
            activebackground=RECESSED_BG, activeforeground='white',
            font=('Arial', 8, 'bold'), cursor="hand2",
            command=sync_and_redraw
        ).pack(side="right", padx=10, pady=5)

        tree_frame = tk.Frame(dlg, bg=RECESSED_BG, highlightbackground=BORDER_GRAY, highlightthickness=1)
        tree_frame.pack(fill="both", expand=True, padx=18, pady=4)

        style = ttk.Style()
        style.configure("Filter.Treeview", background=RECESSED_BG, foreground=SILVER_TEXT,
                        fieldbackground=RECESSED_BG, rowheight=24, font=('Arial', 9))
        style.map("Filter.Treeview", background=[('selected', SELECT_TEAL_BG)], foreground=[('selected', NEON_CYAN)])

        tree = ttk.Treeview(tree_frame, style="Filter.Treeview", show="tree")
        v_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview, style="Dark.Vertical.TScrollbar")
        tree.configure(yscrollcommand=v_scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        v_scroll.pack(side="right", fill="y")
        v_scroll.pack(side="right", fill="y")

        # Gather unique categories and subcategories across all 12 months using normalized keys
        hierarchy = {}  # norm_cat_key -> {"label": str, "is_inc": bool, "subs": {sub_norm: sub_lbl}}
        for r in self.records:
            for b_key, is_inc in (("inc_cats", True), ("other_cats", True), ("exp_cats", False)):
                for raw_cat, sub_items in r.get(b_key, {}).items():
                    nk = self._category_norm_key(raw_cat)
                    cat_entry = hierarchy.setdefault(nk, {"label": self.clean_label(raw_cat), "is_inc": is_inc, "subs": {}})
                    for s_lbl, _ in sub_items:
                        s_norm = self._sub_norm_key(s_lbl)
                        cat_entry["subs"].setdefault(s_norm, self.clean_label(s_lbl))

        checked_set = set(self.selected_filter_items)
        node_meta = {}       # tree_iid -> (norm_cat_key, sub_norm_or_None, display_label)
        parent_children = {} # parent_iid -> list of child_iids
        child_parent = {}    # child_iid -> parent_iid

        inc_root = tree.insert("", "end", text="INCOME CATEGORIES", open=True)
        exp_root = tree.insert("", "end", text="EXPENSE CATEGORIES", open=True)

        for nk, info in hierarchy.items():
            parent_root = inc_root if info["is_inc"] else exp_root
            c_iid = tree.insert(parent_root, "end", text="☐  " + info["label"], open=False)
            node_meta[c_iid] = (nk, None, info["label"])
            parent_children[c_iid] = []

            valid_subs = [(sn, sl) for sn, sl in info["subs"].items() if sl.upper() != info["label"].upper()]
            # Migrate legacy parent tuple (nk, None) to all children if category has children
            if valid_subs and (nk, None) in checked_set:
                checked_set.discard((nk, None))
                for sn, _ in valid_subs:
                    checked_set.add((nk, sn))

            for s_norm, s_lbl in valid_subs:
                s_iid = tree.insert(c_iid, "end", text="☐  " + s_lbl)
                node_meta[s_iid] = (nk, s_norm, s_lbl)
                parent_children[c_iid].append(s_iid)
                child_parent[s_iid] = c_iid

        def refresh_tree_icons():
            for c_iid, kids in parent_children.items():
                nk, _, c_lbl = node_meta[c_iid]
                if not kids:
                    icon = "☑  " if (nk, None) in checked_set else "☐  "
                    tree.item(c_iid, text=icon + c_lbl)
                else:
                    n_checked = sum(1 for k_iid in kids if (node_meta[k_iid][0], node_meta[k_iid][1]) in checked_set)
                    for k_iid in kids:
                        k_nk, k_sn, k_lbl = node_meta[k_iid]
                        tree.item(k_iid, text=("☑  " if (k_nk, k_sn) in checked_set else "☐  ") + k_lbl)
                    icon = "☑  " if n_checked == len(kids) else ("▣  " if n_checked > 0 else "☐  ")
                    tree.item(c_iid, text=icon + c_lbl)

        refresh_tree_icons()

        def sync_and_redraw():
            self.selected_filter_items = list(checked_set)
            self.filter_combine_mode = mode_var.get()
            cnt = len(self.selected_filter_items)
            self.filter_btn_var.set("Filter Lines: All ▾" if cnt == 0 else f"Filter Lines: {cnt} Selected ▾")
            self.redraw_chart()

        def on_tree_click(event):
            if tree.identify_element(event.x, event.y) == "Treeitem.indicator":
                return
            iid = tree.identify_row(event.y)
            if not iid or iid not in node_meta:
                return
            nk, s_norm, _ = node_meta[iid]
            if iid in parent_children:
                kids = parent_children[iid]
                if not kids:
                    key_tup = (nk, None)
                    checked_set.remove(key_tup) if key_tup in checked_set else checked_set.add(key_tup)
                else:
                    all_checked = all((node_meta[k][0], node_meta[k][1]) in checked_set for k in kids)
                    for k in kids:
                        k_tup = (node_meta[k][0], node_meta[k][1])
                        checked_set.discard(k_tup) if all_checked else checked_set.add(k_tup)
            else:
                key_tup = (nk, s_norm)
                checked_set.remove(key_tup) if key_tup in checked_set else checked_set.add(key_tup)
            refresh_tree_icons()
            sync_and_redraw()

        tree.bind("<Button-1>", on_tree_click)

        def clear_filter():
            checked_set.clear()
            refresh_tree_icons()
            sync_and_redraw()

        def close_dialog():
            self.filter_dlg = None
            if dlg.winfo_exists():
                dlg.destroy()

        btn_bar = tk.Frame(dlg, bg=MODAL_BG)
        btn_bar.pack(side="bottom", pady=12)
        tk.Button(btn_bar, text="Clear All", command=clear_filter, bg=BUTTON_BG, fg=NEON_AMBER,
                  font=('Arial', 9, 'bold'), padx=14, pady=4, bd=0, cursor="hand2").pack(side="left", padx=8)
        tk.Button(btn_bar, text="Close", command=close_dialog, bg=NEON_CYAN, fg='black',
                  font=('Arial', 9, 'bold'), padx=16, pady=4, bd=0, cursor="hand2").pack(side="left", padx=8)

        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        dlg.bind("<Escape>", lambda e: close_dialog())

    def build_ui(self):
        # ---------------- LEFT PANEL ----------------
        # Data Source Indicator Banner (Top of Left Panel)
        src_bar = tk.Frame(self.left_container, bg=CHARCOAL_TEXT, highlightbackground=BORDER_GRAY, highlightthickness=1)
        src_bar.pack(side="top", fill="x", padx=11, pady=(8, 2))
        tk.Label(src_bar, textvariable=self.data_source_var, bg=CHARCOAL_TEXT, fg=NEON_CYAN,
                 font=('Arial', 8, 'bold'), anchor="w", padx=0, pady=3).pack(fill="x")

        title_box = tk.Frame(self.left_container, bg=DARK_BG)
        title_box.pack(side="top", fill="x", padx=12, pady=(8, 4))
        tk.Label(title_box, text="FINANCIAL CHART TITLE:", fg=NEON_CYAN, bg=DARK_BG,
                 font=('Arial', 8, 'bold')).pack(anchor="w")
        title_ent = tk.Entry(title_box, textvariable=self.title_var, bg=AXIS_GRAY, fg='white',
                             insertbackground='white', bd=1, relief="solid", font=('Arial', 9, 'bold'))
        title_ent.pack(fill="x", pady=(2, 4))
        self._title_debounce_id = None

        def on_title_change(*args):
            if self._title_debounce_id:
                self.app.root.after_cancel(self._title_debounce_id)
            self._title_debounce_id = self.app.root.after(250, self.redraw_chart)

        self.title_var.trace_add("write", on_title_change)

        # Table Column Headers (Grid-aligned with data rows below)
        hdr_frame = tk.Frame(self.left_container, bg=CHARCOAL_TEXT)
        hdr_frame.pack(side="top", fill="x", padx=8, pady=(4, 0))
        hdr_frame.columnconfigure(0, minsize=38)
        hdr_frame.columnconfigure(1, weight=1)
        hdr_frame.columnconfigure(2, weight=1)
        hdr_frame.columnconfigure(3, minsize=36)

        tk.Label(hdr_frame, text="Mo", bg=CHARCOAL_TEXT, fg=SOFT_GRAY, font=('Arial', 8, 'bold'), anchor="w").grid(row=0, column=0, sticky="w", padx=3, pady=2)
        tk.Label(hdr_frame, text="Income", bg=CHARCOAL_TEXT, fg=NEON_CYAN, font=('Arial', 8, 'bold'), anchor="e").grid(row=0, column=1, sticky="e", padx=0, pady=2)
        tk.Label(hdr_frame, text="Expense", bg=CHARCOAL_TEXT, fg=NEON_PINK, font=('Arial', 8, 'bold'), anchor="e").grid(row=0, column=2, sticky="e", padx=0, pady=2)
        tk.Label(hdr_frame, text="Type", bg=CHARCOAL_TEXT, fg=MUTED_GRAY, font=('Arial', 8, 'bold'), anchor="center").grid(row=0, column=3, sticky="ew", padx=2, pady=2)

        self.scroll_outer = tk.Frame(self.left_container, bg=DARK_BG)
        self.scroll_outer.pack(side="top", fill="x", expand=False, padx=8, pady=(2, 4))

        self.scroll_canvas = tk.Canvas(self.scroll_outer, bg=DARK_BG, bd=0, highlightthickness=0, width=180)
        self.scroll_canvas.pack(side="left", fill="both", expand=True)

        self.v_scrollbar = ttk.Scrollbar(self.scroll_outer, orient="vertical", command=self.scroll_canvas.yview,
                                         style="Dark.Vertical.TScrollbar")
        self.scroll_canvas.configure(yscrollcommand=self.v_scrollbar.set)

        self.rows_inner_frame = tk.Frame(self.scroll_canvas, bg=DARK_BG)
        self.canvas_win_id = self.scroll_canvas.create_window((0, 0), window=self.rows_inner_frame, anchor="nw")

        self.rows_inner_frame.bind("<Configure>", self.sync_left_scroll_height)
        self.left_container.bind("<Configure>", self.sync_left_scroll_height)
        self.scroll_canvas.bind("<Configure>", lambda e: self.scroll_canvas.itemconfig(self.canvas_win_id, width=e.width))
        summary_frame = tk.Frame(self.left_container, bg=DARK_BG)
        summary_frame.pack(side="top", fill="x", padx=12, pady=(4, 4))

        tk.Frame(summary_frame, height=1, bg=BORDER_GRAY).pack(fill="x", pady=(0, 4))
        self.tot_inc_lbl = tk.Label(summary_frame, text="Total Income: $0", fg=NEON_CYAN, bg=DARK_BG,
                                    font=('Arial', 9, 'bold'), anchor="w")
        self.tot_inc_lbl.pack(fill="x")
        self.tot_exp_lbl = tk.Label(summary_frame, text="Total Expenses: $0", fg=NEON_PINK, bg=DARK_BG,
                                    font=('Arial', 9, 'bold'), anchor="w")
        self.tot_exp_lbl.pack(fill="x")
        self.net_pos_lbl = tk.Label(summary_frame, text="Net Position: $0", fg='white', bg=DARK_BG,
                                    font=('Arial', 10, 'bold'), anchor="w")
        self.net_pos_lbl.pack(fill="x", pady=(2, 0))
        tk.Frame(summary_frame, height=1, bg=BORDER_GRAY).pack(fill="x", pady=(4, 6))

        tk.Button(
            summary_frame, text="Reset to Budget Forecast",
            command=self.reset_to_budget_forecast,
            bg=DARK_EDGE, fg=NEON_CYAN, activebackground=BORDER_GRAY, activeforeground='white',
            font=('Arial', 8, 'bold'), bd=1, relief="solid", pady=3, cursor="hand2"
        ).pack(fill="x", pady=(2, 2))

        actions_frame = tk.Frame(self.left_container, bg=DARK_BG)
        actions_frame.pack(side="bottom", fill="x", padx=15, pady=(5, 15))

        tk.Button(actions_frame, text="Import Financial Spreadsheet",
                  command=lambda: import_financial_spreadsheet(self),
                  bg=NEON_MAGENTA, fg='black', activebackground=HOVER_MAGENTA, activeforeground='black',
                  font=('Arial', 9, 'bold'), bd=0, height=2, cursor="hand2").pack(fill="x", pady=4)

        self.btn_save_csv = tk.Button(actions_frame, text="Create CSV File", command=self.save_to_csv,
                                      bg=NEON_GOLD, fg='black', activebackground=HOVER_GOLD, activeforeground='black',
                                      font=('Arial', 9, 'bold'), bd=0, height=2, cursor="hand2")
        self.btn_save_csv.pack(fill="x", pady=4)

        tk.Button(actions_frame, text="Save Charts to Desktop", command=self.prompt_and_export_chart,
                  bg=NEON_GREEN, fg='black', activebackground=HOVER_GREEN, activeforeground='black',
                  font=('Arial', 9, 'bold'), bd=0, height=2, cursor="hand2").pack(fill="x", pady=4)

        # ---------------- RIGHT PANEL ----------------
        self.right_container.rowconfigure(0, weight=1)
        self.right_container.columnconfigure(0, weight=1)

        chart_holder = tk.Frame(self.right_container, bg=DARK_BG)
        chart_holder.grid(row=0, column=0, sticky="nsew", padx=15, pady=5)
        chart_holder.rowconfigure(0, weight=1)
        chart_holder.columnconfigure(0, weight=1)

        self.canvas = FigureCanvasTkAgg(self.fig, master=chart_holder)
        self.canvas.get_tk_widget().grid(row=0, column=0, sticky="nsew")

        ctrl_bar = tk.Frame(self.right_container, bg=DARK_BG)
        ctrl_bar.grid(row=1, column=0, sticky="ew", padx=20, pady=10)

        tk.Checkbutton(
            ctrl_bar, text="Include PY Surplus", variable=self.include_surplus_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=self.on_surplus_toggle
        ).pack(side="left", padx=(0, 10))

        tk.Checkbutton(
            ctrl_bar, text="Show 12-Mo Forecast", variable=self.show_forecast_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=self.redraw_chart
        ).pack(side="left", padx=(0, 10))

        tk.Checkbutton(
            ctrl_bar, text="Acct #s", variable=self.show_acct_nums_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=self.redraw_chart
        ).pack(side="left", padx=(0, 10))

        tk.Checkbutton(
            ctrl_bar, text="YTD P&L Note", variable=self.show_ytd_note_var,
            bg=DARK_BG, fg=SOFT_GRAY, selectcolor=AXIS_GRAY,
            activebackground=DARK_BG, activeforeground='white',
            font=('Arial', 9, 'bold'), command=self.redraw_chart
        ).pack(side="left", padx=(0, 12))

        profile_combo = ttk.Combobox(
            ctrl_bar, textvariable=self.view_profile_var,
            values=["Bookkeeper Mode (Full Details)", "Public Mode (Hide Salaries)", "Silence All Tooltips"],
            state="readonly", font=('Arial', 9), width=22
        )
        profile_combo.pack(side="left", padx=(0, 12))

        self.selected_filter_items = []
        self.filter_combine_mode = "combined"
        self.show_filtered_budgets = True
        self.filter_btn_var = tk.StringVar(value="Filter Lines: All ▾")

        self.filter_btn = tk.Button(
            ctrl_bar, textvariable=self.filter_btn_var,
            command=self.open_filter_dialog,
            bg=DARK_EDGE, fg=NEON_CYAN, activebackground=BORDER_GRAY, activeforeground='white',
            font=('Arial', 8, 'bold'), bd=1, relief="solid", padx=8, pady=2, cursor="hand2"
        )
        self.filter_btn.pack(side="left", padx=(0, 10))

        mode_frame = tk.Frame(ctrl_bar, bg=DARK_BG)
        mode_frame.pack(side="right")
        for lbl, val in [("Monthly", "Monthly"), ("Cumulative YTD", "Cumulative")]:
            tk.Radiobutton(
                mode_frame, text=lbl, variable=self.chart_mode_var, value=val,
                bg=DARK_BG, fg=NEON_CYAN if val == "Cumulative" else 'white',
                selectcolor=AXIS_GRAY, activebackground=DARK_BG, activeforeground='white',
                font=('Arial', 9, 'bold'), cursor="hand2", command=self.redraw_chart
            ).pack(side="left", padx=4)

        self.canvas.mpl_connect("motion_notify_event", self.handle_hover)
        self.canvas.mpl_connect("button_press_event", self.handle_click)
        self.right_container.bind("<Configure>", lambda e: self.redraw_chart())

    def sync_left_scroll_height(self, event=None):
        panel_h = self.left_container.winfo_height()
        if panel_h < 80:
            return
        content_h = self.rows_inner_frame.winfo_reqheight()
        state_sig = (panel_h, content_h)
        if getattr(self, "_last_left_scroll_sig", None) == state_sig:
            return
        self._last_left_scroll_sig = state_sig

        self.scroll_canvas.configure(scrollregion=self.scroll_canvas.bbox("all"))
        max_canvas_h = max(90, panel_h - 365)
        if content_h <= max_canvas_h:
            self.scroll_canvas.configure(height=content_h)
            self.v_scrollbar.pack_forget()
            self.scroll_canvas.yview_moveto(0)
        else:
            self.scroll_canvas.configure(height=max_canvas_h)
            if not self.v_scrollbar.winfo_ismapped():
                self.v_scrollbar.pack(side="right", fill="y")
    def load_initial_financial_data(self):
        exec_dir = os.getcwd()
        cwd_csv = os.path.join(exec_dir, "monthly_financials.csv")
        desktop_csv = os.path.join(get_user_desktop(), "monthly_financials.csv")

        if os.path.exists(cwd_csv):
            self.load_from_csv(cwd_csv)
            self.btn_save_csv.config(text="Update CSV File")
        elif os.path.exists(desktop_csv):
            self.load_from_csv(desktop_csv)
            self.btn_save_csv.config(text="Update CSV File")
        else:
            self.seed_from_active_budget()
            self.btn_save_csv.config(text="Create CSV File")

        self.rebuild_left_table()
        self.redraw_chart()

    def get_budget_monthly_baseline(self):
        """Calculates monthly average Income, Other Income (PY Surplus), and Expenses from active Budget tab,
        preserving raw account-numbered category keys from self.app.subcategories when available.
        """
        inc_operating, other_surplus = 0.0, 0.0
        inc_cats, other_cats = {}, {}

        for lbl_var, val_var in self.app.income_inputs:
            raw_lbl = lbl_var.get().strip()
            try:
                monthly_val = float(val_var.get() or 0.0) / 12.0
            except ValueError:
                monthly_val = 0.0

            cat_key = raw_lbl
            subs = []
            for k, items in self.app.subcategories.items():
                if raw_lbl == k or raw_lbl == self.app.clean_label_text(k):
                    cat_key = k
                    subs = [(s_l, s_v / 12.0) for s_l, s_v in items]
                    break
            if not subs and monthly_val != 0:
                subs = [(cat_key, monthly_val)]

            if "surplus" in cat_key.lower():
                other_surplus += monthly_val
                other_cats[cat_key] = subs
            else:
                inc_operating += monthly_val
                inc_cats[cat_key] = subs

        # Include implied "Other" income if Budget Total Income exceeds sum of entered income categories
        budget_tot_inc_mo = float(getattr(self.app.budget_view, 'total_income', 0.0)) / 12.0
        inc_other_rem = round(budget_tot_inc_mo - (inc_operating + other_surplus), 2)
        if inc_other_rem > 0.01:
            inc_operating += inc_other_rem
            inc_cats["Other Income (Implied)"] = [("Other", inc_other_rem)]

        exp_total, exp_cats = 0.0, {}
        for lbl_var, val_var in self.app.expense_inputs:
            raw_lbl = lbl_var.get().strip()
            try:
                monthly_val = float(val_var.get() or 0.0) / 12.0
            except ValueError:
                monthly_val = 0.0
            exp_total += monthly_val

            cat_key = raw_lbl
            subs = []
            for k, items in self.app.subcategories.items():
                if raw_lbl == k or raw_lbl == self.app.clean_label_text(k):
                    cat_key = k
                    subs = [(s_l, s_v / 12.0) for s_l, s_v in items]
                    break
            if not subs and monthly_val != 0:
                subs = [(cat_key, monthly_val)]
            exp_cats[cat_key] = subs

        # Include implied "Other" expense if Budget Total Expenses exceeds sum of entered expense categories
        budget_tot_exp_mo = float(getattr(self.app.budget_view, 'total_expenses', 0.0)) / 12.0
        exp_other_rem = round(budget_tot_exp_mo - exp_total, 2)
        if exp_other_rem > 0.01:
            exp_total += exp_other_rem
            exp_cats["Other Expenses (Implied)"] = [("Other", exp_other_rem)]

        return {
            "income": inc_operating, "other_income": other_surplus, "expense": exp_total,
            "inc_cats": inc_cats, "other_cats": other_cats, "exp_cats": exp_cats
        }

    def seed_from_active_budget(self):
        base = self.get_budget_monthly_baseline()
        self.records = []
        for m in ALL_MONTHS:
            self.records.append({
                "month": m, "income": round(base["income"], 2), "expense": round(base["expense"], 2),
                "other_income": round(base["other_income"], 2), "is_forecast": True,
                "inc_cats": {k: list(v) for k, v in base["inc_cats"].items()},
                "exp_cats": {k: list(v) for k, v in base["exp_cats"].items()},
                "other_cats": {k: list(v) for k, v in base["other_cats"].items()}
            })

    def reset_to_budget_forecast(self):
        """Prompts for confirmation and resets all 12 months to the active Budget's monthly forecast."""
        if not messagebox.askyesno(
            "Reset to Budget Forecast",
            "Reset all 12 months to the active Budget Forecast?\n\n"
            "Any imported Actuals or manual table edits on this screen will be replaced "
            "(your saved CSV file will not be changed unless you click Create / Update CSV File)."
        ):
            return

        budget_yr = (self._extract_year(getattr(self.app.budget_view, 'income_title_var', tk.StringVar()).get()) or
                     self._extract_year(getattr(self.app.budget_view, 'expense_title_var', tk.StringVar()).get()))
        if budget_yr:
            self.title_var.set(f"{budget_yr} Monthly Financial Results")

        self.seed_from_active_budget()
        self.data_source_var.set("Source: Budget Forecast")
        self.rebuild_left_table()
        self.selected_filter_items = []
        self.filter_combine_mode = "combined"
        self.filter_btn_var.set("Filter Lines: All ▾")
        self.redraw_chart()

    def apply_imported_financials(self, actuals_data, excel_budget_data, imported_year=None):
        imp_yr = imported_year or self._extract_year(str(actuals_data.get("title", "")))
        budget_yr = (self._extract_year(getattr(self.app.budget_view, 'income_title_var', tk.StringVar()).get()) or
                     self._extract_year(getattr(self.app.budget_view, 'expense_title_var', tk.StringVar()).get()))

        if imp_yr and budget_yr and imp_yr != budget_yr:
            proceed = messagebox.askyesno(
                "Fiscal Year Mismatch Warning",
                f"The Financial spreadsheet you are importing is for {imp_yr}, while the active Budget tab is for {budget_yr}.\n\n"
                f"Because Monthly Financials uses the active Budget tab for its dashed Budget target lines, "
                f"comparing {imp_yr} actuals against {budget_yr} budget targets may be misleading.\n\n"
                f"Do you still want to load the {imp_yr} Financial data now?\n"
                f"(Tip: Import or load the {imp_yr} Budget on the Budget tab first for accurate {imp_yr} variance tracking.)"
            )
            if not proceed:
                return

        if imp_yr:
            self.title_var.set(f"{imp_yr} Monthly Financial Results")

        budget_tab_base = self.get_budget_monthly_baseline()

        if excel_budget_data and excel_budget_data["ordered_months"]:
            b_months = excel_budget_data["ordered_months"]
            n_b = len(b_months)
            xl_avg_inc = sum(excel_budget_data["months"][m]["income"] + excel_budget_data["months"][m]["other_income"] for m in b_months) / n_b
            xl_avg_exp = sum(excel_budget_data["months"][m]["expense"] for m in b_months) / n_b
            app_avg_inc = budget_tab_base["income"] + budget_tab_base["other_income"]
            app_avg_exp = budget_tab_base["expense"]

            if abs(xl_avg_inc - app_avg_inc) > 1.0 or abs(xl_avg_exp - app_avg_exp) > 1.0:
                messagebox.showinfo(
                    "Budget Comparison Notice",
                    "The monthly budget averages in the Financial spreadsheet differ from the active Budget tab:\n\n"
                    f"Monthly Budgeted Income:\n  • Financial Excel Tab:  ${xl_avg_inc:,.2f}\n  • App Budget Tab:       ${app_avg_inc:,.2f}\n\n"
                    f"Monthly Budgeted Expenses:\n  • Financial Excel Tab:  ${xl_avg_exp:,.2f}\n  • App Budget Tab:       ${app_avg_exp:,.2f}\n\n"
                    "Proceeding with the imported financial data."
                )

        actual_months_set = set(actuals_data["ordered_months"])
        if excel_budget_data and excel_budget_data["ordered_months"]:
            b_m_list = excel_budget_data["ordered_months"]
            n_bm = len(b_m_list)
            fallback_forecast = {
                "income": sum(excel_budget_data["months"][m]["income"] for m in b_m_list) / n_bm,
                "other_income": sum(excel_budget_data["months"][m]["other_income"] for m in b_m_list) / n_bm,
                "expense": sum(excel_budget_data["months"][m]["expense"] for m in b_m_list) / n_bm,
                "inc_cats": excel_budget_data["months"][b_m_list[-1]]["inc_cats"],
                "other_cats": excel_budget_data["months"][b_m_list[-1]]["other_cats"],
                "exp_cats": excel_budget_data["months"][b_m_list[-1]]["exp_cats"],
            }
        else:
            fallback_forecast = budget_tab_base

        new_records = []
        for m in ALL_MONTHS:
            if m in actual_months_set:
                m_obj = actuals_data["months"][m]
                new_records.append({
                    "month": m, "income": round(m_obj["income"], 2), "expense": round(m_obj["expense"], 2),
                    "other_income": round(m_obj["other_income"], 2), "is_forecast": False,
                    "inc_cats": m_obj["inc_cats"], "exp_cats": m_obj["exp_cats"], "other_cats": m_obj["other_cats"]
                })
            else:
                src = excel_budget_data["months"][m] if (excel_budget_data and m in excel_budget_data["months"]) else fallback_forecast
                new_records.append({
                    "month": m, "income": round(src["income"], 2), "expense": round(src["expense"], 2),
                    "other_income": round(src["other_income"], 2), "is_forecast": True,
                    "inc_cats": {k: list(v) for k, v in src["inc_cats"].items()},
                    "exp_cats": {k: list(v) for k, v in src["exp_cats"].items()},
                    "other_cats": {k: list(v) for k, v in src["other_cats"].items()}
                })

        self.records = new_records
        self.rebuild_left_table()
        self._last_render_sig = None
        self.redraw_chart()

    def on_surplus_toggle(self):
        """Updates displayed monthly Income entries in the left table and redraws the chart."""
        self._suppress_live_trace = True
        inc_surplus = self.include_surplus_var.get()
        for idx, row_t in enumerate(self.row_widgets):
            mo_v, inc_v, exp_v, fc_v = row_t[:4]
            if idx >= len(self.records):
                break
            rec = self.records[idx]
            disp_inc = rec["income"] + (rec["other_income"] if inc_surplus else 0.0)
            inc_v.set(f"{disp_inc:.0f}")
        self._suppress_live_trace = False
        self.redraw_chart()

    def rebuild_left_table(self):
        self._suppress_live_trace = True
        inc_surplus = self.include_surplus_var.get()

        # Save a complete snapshot of each row's values (including other_income / PY Surplus)
        for rec in self.records:
            if "_orig_snapshot" not in rec:
                rec["_orig_snapshot"] = {
                    "month": rec["month"],
                    "income": rec["income"],
                    "other_income": rec.get("other_income", 0.0),
                    "expense": rec["expense"],
                    "is_forecast": rec["is_forecast"]
                }

        # Fast-path: update existing row widgets in-place whenever row count matches
        if getattr(self, 'row_widgets', None) and len(self.row_widgets) == len(self.records):
            for idx, rec in enumerate(self.records):
                mo_var, inc_var, exp_var, fc_var, ent_mo, type_btn = self.row_widgets[idx]
                disp_inc = rec["income"] + (rec["other_income"] if inc_surplus else 0.0)
                mo_var.set(rec["month"])
                inc_var.set(f"{disp_inc:.0f}")
                exp_var.set(f"{rec['expense']:.0f}")
                fc_var.set(rec["is_forecast"])
                ent_mo.config(fg=MUTED_GRAY if rec["is_forecast"] else 'white')
                type_btn.config(
                    text="Fcst" if rec["is_forecast"] else "Act",
                    fg=NEON_GOLD if rec["is_forecast"] else NEON_GREEN
                )
            self._suppress_live_trace = False
            self.sync_left_scroll_height()
            return

        for w in self.rows_inner_frame.winfo_children():
            w.destroy()
        self.row_widgets = []

        def show_row_context_menu(event, r_idx):
            menu = tk.Menu(self.app.root, tearoff=0, bg=AXIS_GRAY, fg='white',
                           activebackground=NEON_CYAN, activeforeground='black', font=('Arial', 9, 'bold'))
            mo_name = self.records[r_idx]["month"]
            menu.add_command(label=f"Clear '{mo_name}' ($0)", command=lambda: clear_row(r_idx))
            menu.add_command(label=f"Restore '{mo_name}'", command=lambda: restore_row(r_idx))
            menu.tk_popup(event.x_root, event.y_root)

        def clear_row(r_idx):
            if 0 <= r_idx < len(self.records):
                self._suppress_live_trace = True
                self.records[r_idx]["income"] = 0.0
                self.records[r_idx]["other_income"] = 0.0
                self.records[r_idx]["expense"] = 0.0
                _, inc_v, exp_v, _, _, _ = self.row_widgets[r_idx]
                inc_v.set("0")
                exp_v.set("0")
                self._suppress_live_trace = False
                self.redraw_chart()

        def restore_row(r_idx):
            if 0 <= r_idx < len(self.records) and "_orig_snapshot" in self.records[r_idx]:
                snap = self.records[r_idx]["_orig_snapshot"]
                self._suppress_live_trace = True
                self.records[r_idx]["month"] = snap["month"]
                self.records[r_idx]["income"] = snap["income"]
                self.records[r_idx]["other_income"] = snap.get("other_income", 0.0)
                self.records[r_idx]["expense"] = snap["expense"]
                self.records[r_idx]["is_forecast"] = snap["is_forecast"]
                mo_v, inc_v, exp_v, fc_v, ent_mo, type_btn = self.row_widgets[r_idx]
                disp_i = snap["income"] + (snap.get("other_income", 0.0) if self.include_surplus_var.get() else 0.0)
                mo_v.set(snap["month"])
                inc_v.set(f"{disp_i:.0f}")
                exp_v.set(f"{snap['expense']:.0f}")
                fc_v.set(snap["is_forecast"])
                ent_mo.config(fg=MUTED_GRAY if snap["is_forecast"] else 'white')
                type_btn.config(text="Fcst" if snap["is_forecast"] else "Act", fg=NEON_GOLD if snap["is_forecast"] else NEON_GREEN)
                self._suppress_live_trace = False
                self.redraw_chart()

        def on_live_edit(r_idx):
            if getattr(self, '_suppress_live_trace', False) or r_idx >= len(self.records):
                return
            rec = self.records[r_idx]
            mo_v, inc_v, exp_v, _, _, _ = self.row_widgets[r_idx]
            rec["month"] = mo_v.get().strip() or rec["month"]
            try:
                typed_inc = float(inc_v.get().replace(',', '') or 0.0)
                if self.include_surplus_var.get():
                    rec["income"] = typed_inc - rec.get("other_income", 0.0)
                else:
                    rec["income"] = typed_inc
            except ValueError:
                pass
            try:
                rec["expense"] = float(exp_v.get().replace(',', '') or 0.0)
            except ValueError:
                pass
            self.redraw_chart()

        for idx, rec in enumerate(self.records):
            row_f = tk.Frame(self.rows_inner_frame, bg=DARK_BG)
            row_f.pack(fill="x", pady=1)
            row_f.columnconfigure(0, minsize=38)
            row_f.columnconfigure(1, weight=1)
            row_f.columnconfigure(2, weight=1)
            row_f.columnconfigure(3, minsize=36)

            disp_inc = rec["income"] + (rec["other_income"] if inc_surplus else 0.0)
            mo_var = tk.StringVar(value=rec["month"])
            inc_var = tk.StringVar(value=f"{disp_inc:.0f}")
            exp_var = tk.StringVar(value=f"{rec['expense']:.0f}")
            fc_var = tk.BooleanVar(value=rec["is_forecast"])

            fg_tint = MUTED_GRAY if rec["is_forecast"] else 'white'
            ent_mo = tk.Entry(row_f, textvariable=mo_var, bg=CHARCOAL_TEXT, fg=fg_tint, insertbackground='white',
                              bd=1, relief="solid", font=('Arial', 8, 'bold'), width=4)
            ent_mo.grid(row=0, column=0, sticky="ew", padx=2)

            ent_inc = tk.Entry(row_f, textvariable=inc_var, bg=CHARCOAL_TEXT, fg=NEON_CYAN, insertbackground='white',
                               bd=1, relief="solid", font=('Arial', 8, 'bold'), width=5, justify="right")
            ent_inc.grid(row=0, column=1, sticky="ew", padx=6)

            ent_exp = tk.Entry(row_f, textvariable=exp_var, bg=CHARCOAL_TEXT, fg=NEON_PINK, insertbackground='white',
                               bd=1, relief="solid", font=('Arial', 8, 'bold'), width=5, justify="right")
            ent_exp.grid(row=0, column=2, sticky="ew", padx=4)

            def toggle_forecast_flag(r_idx=idx, var=fc_var, btn=None, m_ent=None):
                new_state = not var.get()
                var.set(new_state)
                self.records[r_idx]["is_forecast"] = new_state
                if btn:
                    btn.config(text="Fcst" if new_state else "Act", fg=NEON_GOLD if new_state else NEON_GREEN)
                if m_ent:
                    m_ent.config(fg=MUTED_GRAY if new_state else 'white')
                self.redraw_chart()

            type_btn = tk.Button(row_f, text="Fcst" if rec["is_forecast"] else "Act", bg=AXIS_GRAY,
                                 fg=NEON_GOLD if rec["is_forecast"] else NEON_GREEN,
                                 font=('Arial', 7, 'bold'), bd=0, width=4, cursor="hand2")
            type_btn.config(command=lambda i=idx, v=fc_var, b=type_btn, m=ent_mo: toggle_forecast_flag(i, v, b, m))
            type_btn.grid(row=0, column=3, sticky="ew", padx=2)

            for w in (row_f, ent_mo, ent_inc, ent_exp, type_btn):
                w.bind("<Button-3>", lambda e, i=idx: show_row_context_menu(e, i))

            mo_var.trace_add("write", lambda *args, i=idx: on_live_edit(i))
            inc_var.trace_add("write", lambda *args, i=idx: on_live_edit(i))
            exp_var.trace_add("write", lambda *args, i=idx: on_live_edit(i))

            self.row_widgets.append((mo_var, inc_var, exp_var, fc_var, ent_mo, type_btn))

        self._suppress_live_trace = False
        self.sync_left_scroll_height()

    def sync_from_entries_and_redraw(self):
        inc_surplus = self.include_surplus_var.get()
        for idx, row_t in enumerate(self.row_widgets):
            mo_v, inc_v, exp_v, fc_v = row_t[:4]
            if idx >= len(self.records):
                break
            rec = self.records[idx]
            rec["month"] = mo_v.get().strip() or rec["month"]
            try:
                typed_inc = float(inc_v.get().replace(',', '') or 0.0)
                # Keep operating income and other_income cleanly separated without double-counting
                if inc_surplus:
                    rec["income"] = max(0.0, typed_inc - rec.get("other_income", 0.0))
                else:
                    rec["income"] = typed_inc
            except ValueError:
                pass
            try:
                rec["expense"] = float(exp_v.get().replace(',', '') or 0.0)
            except ValueError:
                pass
            rec["is_forecast"] = fc_v.get()
        self.redraw_chart()

    def save_to_csv(self):
        # Do NOT call sync_from_entries_and_redraw() here — live edits already update self.records,
        # and skipping re-parse preserves exact decimal precision and prevents double-counting PY Surplus.
        target_dir = getattr(self.app, 'last_import_dir', os.getcwd()) or os.getcwd()
        csv_path = os.path.join(target_dir, "monthly_financials.csv")

        try:
            with open(csv_path, mode='w', newline='', encoding='utf-8-sig') as f:
                fieldnames = ['RowType', 'Month', 'Category', 'Subcategory', 'Amount', 'IsForecast', 'TitleText']
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerow({'RowType': 'Meta', 'Month': '', 'Category': 'Title', 'Subcategory': '',
                                 'Amount': '', 'IsForecast': '', 'TitleText': self.title_var.get()})
                for rec in self.records:
                    writer.writerow({
                        'RowType': 'MonthSummary', 'Month': rec['month'], 'Category': '', 'Subcategory': '',
                        'Amount': f"{rec['income']}|{rec['expense']}|{rec['other_income']}",
                        'IsForecast': '1' if rec['is_forecast'] else '0', 'TitleText': ''
                    })
                    for bucket_name, b_key in [('IncCat', 'inc_cats'), ('ExpCat', 'exp_cats'), ('OtherCat', 'other_cats')]:
                        for cat_lbl, sub_list in rec.get(b_key, {}).items():
                            for s_lbl, s_val in sub_list:
                                writer.writerow({
                                    'RowType': bucket_name, 'Month': rec['month'], 'Category': cat_lbl,
                                    'Subcategory': s_lbl, 'Amount': float(s_val),
                                    'IsForecast': '1' if rec['is_forecast'] else '0', 'TitleText': ''
                                })
            self.btn_save_csv.config(text="Update CSV File")
            messagebox.showinfo("Saved", f"Monthly financials saved to:\n\n{csv_path}")
        except Exception as e:
            messagebox.showerror("Save Error", f"Could not write monthly_financials.csv:\n{str(e)}")

    def load_from_csv(self, csv_path):
        try:
            rec_map, ordered_mos = {}, []
            with open(csv_path, mode='r', newline='', encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    rtype = row.get('RowType', '').strip()
                    if rtype == 'Meta' and row.get('Category') == 'Title':
                        self.title_var.set(row.get('TitleText', '2026 Monthly Financial Results'))
                    elif rtype == 'MonthSummary':
                        mo = row['Month'].strip()
                        parts = row['Amount'].split('|')
                        rec_map[mo] = {
                            'month': mo,
                            'income': float(parts[0]) if len(parts) > 0 else 0.0,
                            'expense': float(parts[1]) if len(parts) > 1 else 0.0,
                            'other_income': float(parts[2]) if len(parts) > 2 else 0.0,
                            'is_forecast': row.get('IsForecast', '0') == '1',
                            'inc_cats': {}, 'exp_cats': {}, 'other_cats': {}
                        }
                        ordered_mos.append(mo)
                    elif rtype in ('IncCat', 'ExpCat', 'OtherCat'):
                        mo = row['Month'].strip()
                        if mo in rec_map:
                            b_key = 'inc_cats' if rtype == 'IncCat' else ('exp_cats' if rtype == 'ExpCat' else 'other_cats')
                            rec_map[mo][b_key].setdefault(row['Category'], []).append((row['Subcategory'], float(row['Amount'] or 0.0)))
            if ordered_mos:
                self.records = [rec_map[m] for m in ordered_mos]
            self.data_source_var.set("Source: CSV File")
        except Exception as e:
            messagebox.showerror("Load Error", f"Could not load monthly_financials.csv:\n{str(e)}")
            self.seed_from_active_budget()

    def get_active_series(self):
        include_surplus = self.include_surplus_var.get()
        show_forecast = self.show_forecast_var.get()
        is_cumulative = self.chart_mode_var.get() == "Cumulative"

        active_recs = [r for r in self.records if show_forecast or not r["is_forecast"]]
        if not active_recs:
            active_recs = self.records[:1]

        months = [r["month"] for r in active_recs]
        inc_vals, exp_vals, is_fc_flags = [], [], []
        run_inc, run_exp = 0.0, 0.0

        for r in active_recs:
            m_inc = r["income"] + (r["other_income"] if include_surplus else 0.0)
            m_exp = r["expense"]
            if is_cumulative:
                run_inc += m_inc
                run_exp += m_exp
                inc_vals.append(run_inc)
                exp_vals.append(run_exp)
            else:
                inc_vals.append(m_inc)
                exp_vals.append(m_exp)
            is_fc_flags.append(r["is_forecast"])

        tot_i = sum(r["income"] + (r["other_income"] if include_surplus else 0.0) for r in active_recs)
        tot_e = sum(r["expense"] for r in active_recs)
        net = tot_i - tot_e
        self.tot_inc_lbl.config(text=f"Total Income: ${tot_i:,.0f}")
        self.tot_exp_lbl.config(text=f"Total Expenses: ${tot_e:,.0f}")
        # Use white when balanced within $1.00 so tiny rounding fractions never flash red
        if abs(net) < 1.0:
            net_txt = "Net Position: $0"
            net_fg = PURE_WHITE
        elif net > 0:
            net_txt = f"Net Position: +${net:,.0f}"
            net_fg = NEON_GREEN
        else:
            net_txt = f"Net Position: -${abs(net):,.0f}"
            net_fg = NEON_RED

        self.net_pos_lbl.config(text=net_txt, fg=net_fg)
        return active_recs, months, np.array(inc_vals), np.array(exp_vals), is_fc_flags

    def resolve_hovered_target(self, event):
        if not event.inaxes or not self.records or event.xdata is None or event.ydata is None:
            return None
        active_recs, _, inc_arr, exp_arr, _ = self.get_active_series()
        idx = int(round(event.xdata))
        if idx < 0 or idx >= len(active_recs):
            return None

        is_cum = self.chart_mode_var.get() == "Cumulative"
        custom_series, bud_mo, sel_kind = self._build_filtered_series(active_recs, is_cum)
        if custom_series:
            if event.inaxes == self.ax_bot:
                self.hovered_filtered_series = custom_series
                if sel_kind == "mixed" and len(custom_series) > 1:
                    bot_y = sum((-float(s["values"][idx]) if s.get("is_exp") else float(s["values"][idx])) for s in custom_series)
                elif sel_kind in ("income", "expense"):
                    bud_val = bud_mo * (idx + 1) if is_cum else bud_mo
                    act_val = sum(float(s["values"][idx]) for s in custom_series)
                    bot_y = (bud_val - act_val) if sel_kind == "expense" else (act_val - bud_val)
                else:
                    bot_y = sum(float(s["values"][idx]) for s in custom_series)
                return idx, active_recs[idx], "Net", bot_y

            nearest = min(custom_series, key=lambda s: abs(event.ydata - float(s["values"][idx])))
            self.hovered_filtered_series = nearest
            return idx, active_recs[idx], "Filtered", float(nearest["values"][idx])

        # Bottom Net Profit/Loss Strip hovered (Default Composite / "All" mode)
        if event.inaxes == self.ax_bot:
            net_y = float(inc_arr[idx] - exp_arr[idx])
            return idx, active_recs[idx], "Net", net_y

        # Top Gross Income vs. Expenses Panel hovered (Default Composite / "All" mode)
        inc_y, exp_y, cursor_y = inc_arr[idx], exp_arr[idx], event.ydata
        dist_inc, dist_exp = abs(cursor_y - inc_y), abs(cursor_y - exp_y)
        if abs(inc_y - exp_y) < 1.0 or abs(dist_inc - dist_exp) < 1.0:
            line_type = "Income" if cursor_y >= inc_y else "Expense"
        else:
            line_type = "Income" if dist_inc < dist_exp else "Expense"
        return idx, active_recs[idx], line_type, (inc_y if line_type == "Income" else exp_y)

    def _category_norm_key(self, raw_key):
        stripped = re.sub(r'^\d+-', '', str(raw_key).strip())
        u_txt = stripped.upper()

        # 1. Unified Income Buckets (Surplus & Congregational/Other Resources)
        if "SURPLUS" in u_txt:
            return "UNIFIED_SURPLUS"
        if "CONGREGATIONAL SUPPORT" in u_txt:
            return "UNIFIED_CONG_SUPPORT"
        if any(tok in u_txt for tok in ["MISC INCOME", "OTHER RESOURCES", "OTHER INCOME"]):
            return "UNIFIED_OTHER_RESOURCES"

        # 2. Match strictly by 4-digit account number when available
        acct_m = re.match(r'^(\d{4})\b', stripped)
        if acct_m:
            return f"ACCT_{acct_m.group(1)}"

        # 3. Fallback to cleaned uppercase label only when no account number exists
        return re.sub(r'^\d{4}(?:\.\d+)?\s*[·\-–]?\s*', '', u_txt).strip()

    def _acct_sort_key(self, raw_str):
        """Extracts leading account number (e.g. 4101 or 5210.2) for true ascending account-number sorting."""
        s = re.sub(r'^\d+-', '', str(raw_str).strip())
        m = re.match(r'^(\d+(?:\.\d+)?)', s)
        if m:
            return (0, float(m.group(1)), s.upper())
        return (1, 0.0, self.clean_label(s).upper())

    def get_aggregated_categories(self, target_idx, line_type):
        """Returns ordered list of category dicts for target month or Cumulative YTD,
        supporting 'Income', 'Expense', and the bottom strip 'Net' P&L summary.
        """
        profile = self.view_profile_var.get()
        is_cumulative = self.chart_mode_var.get() == "Cumulative"
        active_recs, _, inc_arr, exp_arr, _ = self.get_active_series()

        if getattr(self, 'selected_filter_items', None):
            indiv_series, bud_mo, sel_kind = self._build_filtered_series(active_recs, is_cumulative, keep_individual=True)
            period_lbl = f"YTD thru {active_recs[target_idx]['month']}" if is_cumulative else active_recs[target_idx]['month']
            recs_slice = active_recs[:target_idx + 1] if is_cumulative else [active_recs[target_idx]]

            def _gather_subs(target_nk, target_sub, fallback_lbl, fallback_val):
                subs_map = {}
                if target_sub is None:
                    for r in recs_slice:
                        for b_key in ("inc_cats", "other_cats", "exp_cats"):
                            for raw_cat, sub_items in r.get(b_key, {}).items():
                                if self._category_norm_key(raw_cat) == target_nk:
                                    for sl, sv in sub_items:
                                        sc = self.clean_label(sl)
                                        subs_map[sc] = subs_map.get(sc, 0.0) + sv
                return subs_map if subs_map else {fallback_lbl: fallback_val}

            if line_type == "Net":
                if sel_kind == "mixed" and self.filter_combine_mode == "separate":
                    net_val = sum((-float(s["values"][target_idx]) if s.get("is_exp") else float(s["values"][target_idx])) for s in indiv_series)
                    rows = [(s["label"], (-float(s["values"][target_idx]) if s.get("is_exp") else float(s["values"][target_idx]))) for s in indiv_series]
                    cats = [{"raw_key": l, "label": l, "total": v, "subs": {l: v}, "locked": False} for l, v in rows]
                    return cats, f"Net Impact ({period_lbl})", net_val
                act_val = sum(float(s["values"][target_idx]) for s in indiv_series)
                mult = (target_idx + 1) if is_cumulative else 1
                bud_val = bud_mo * mult
                var_val = (bud_val - act_val) if sel_kind == "expense" else (act_val - bud_val)
                rows = [("Filtered Actual", act_val), ("Budgeted Target", bud_val), ("Favorable / (Unfavorable)", var_val)]
                cats = [{"raw_key": l, "label": l, "total": v, "subs": {l: v}, "locked": False} for l, v in rows]
                return cats, f"Variance ({period_lbl})", var_val

            if self.filter_combine_mode == "separate" and getattr(self, 'hovered_filtered_series', None):
                hov = self.hovered_filtered_series
                v = float(hov["values"][target_idx])
                match_pair = next(((nk, sn) for s, (nk, sn) in zip(indiv_series, self.selected_filter_items) if s["label"] == hov["label"]), (None, None))
                subs_map = _gather_subs(match_pair[0], match_pair[1], hov["label"], v) if match_pair[0] else {hov["label"]: v}
                cats = [{"raw_key": hov["label"], "label": hov["label"], "total": v, "subs": subs_map, "locked": False}]
                return cats, f"Total ({period_lbl})", v

            cats = []
            tot_val = 0.0
            for s, (target_nk, target_sub) in zip(indiv_series, self.selected_filter_items):
                v = float(s["values"][target_idx])
                tot_val += v
                subs_map = _gather_subs(target_nk, target_sub, s["label"], v)
                cats.append({"raw_key": s["label"], "label": s["label"], "total": v, "subs": subs_map, "locked": False})
            tot_lbl = f"Combined ({period_lbl})" if len(cats) > 1 else f"Total ({period_lbl})"
            return cats, tot_lbl, tot_val

        # Dedicated Net Profit/Loss & Budget Variance Breakdown for Bottom Strip
        if line_type == "Net":
            tot_inc = float(inc_arr[target_idx])
            tot_exp = float(exp_arr[target_idx])
            net_actual = tot_inc - tot_exp
            mult = (target_idx + 1) if is_cumulative else 1
            base = self.get_budget_monthly_baseline()
            bud_inc = (base["income"] + (base["other_income"] if self.include_surplus_var.get() else 0.0)) * mult
            bud_exp = base["expense"] * mult
            bud_net = bud_inc - bud_exp
            variance = net_actual - bud_net
            period_lbl = f"YTD thru {active_recs[target_idx]['month']}" if is_cumulative else active_recs[target_idx]['month']

            summary_items = [
                ("Total Income", tot_inc),
                ("Total Expenses", -tot_exp),
                ("Budgeted Net", bud_net),
                ("Variance vs. Budget", variance),
            ]
            cats = [{"raw_key": lbl, "label": lbl, "total": val, "subs": {lbl: val}, "locked": False} for lbl, val in summary_items]
            return cats, f"Net Surplus/(Deficit) ({period_lbl})", net_actual

        # Build a consistent display label map preferring Actual months' terminology across all 12 months
        preferred_labels = {}
        for r in active_recs:
            for b in (r.get("inc_cats", {}), r.get("other_cats", {}), r.get("exp_cats", {})):
                for raw_k in b.keys():
                    nk = self._category_norm_key(raw_k)
                    if nk not in preferred_labels:
                        preferred_labels[nk] = self.clean_label(raw_k)

        # Standard Gross Income or Expense Category Aggregation
        recs_to_sum = active_recs[:target_idx + 1] if is_cumulative else [active_recs[target_idx]]
        ordered_cats = []
        cat_map = {}
        total_val = 0.0

        for r in recs_to_sum:
            if line_type == "Income":
                raw_buckets = [r.get("inc_cats", {})] + ([r.get("other_cats", {})] if self.include_surplus_var.get() else [])
                total_val += r["income"] + (r["other_income"] if self.include_surplus_var.get() else 0.0)
            else:
                raw_buckets = [r.get("exp_cats", {})]
                total_val += r["expense"]

            seen_ids = set()
            for bucket in raw_buckets:
                if id(bucket) in seen_ids:
                    continue
                seen_ids.add(id(bucket))
                for cat_key, sub_items in bucket.items():
                    norm_key = self._category_norm_key(cat_key)

                    if norm_key not in cat_map:
                        display_lbl = preferred_labels.get(norm_key, self.clean_label(cat_key))
                        is_sens = any(tok in cat_key.upper() for tok in ["SALARY", "BENEFIT", "CLERGY", "LAY MIN", "PASTOR", "DEACON"])
                        cat_obj = {
                            "raw_key": norm_key,
                            "acct_key": self._acct_sort_key(cat_key),
                            "label": display_lbl,
                            "total": 0.0,
                            "subs": {},
                            "sub_acct_keys": {},
                            "locked": (profile == "Public Mode (Hide Salaries)" and is_sens),
                        }
                        cat_map[norm_key] = cat_obj
                        ordered_cats.append(cat_obj)

                    c_obj = cat_map[norm_key]
                    for s_lbl, s_val in sub_items:
                        norm_sub = self.clean_label(s_lbl)
                        c_obj["total"] += s_val
                        c_obj["subs"][norm_sub] = c_obj["subs"].get(norm_sub, 0.0) + s_val
                        if norm_sub not in c_obj["sub_acct_keys"]:
                            c_obj["sub_acct_keys"][norm_sub] = self._acct_sort_key(s_lbl)

        tot_label = f"YTD {line_type} thru {active_recs[target_idx]['month']}" if is_cumulative else f"Total {line_type}"
        return ordered_cats, tot_label, total_val

    def _clear_tooltip_pointer(self):
        for artist in getattr(self, '_tip_pointer_artists', []):
            try:
                artist.remove()
            except Exception:
                pass
        self._tip_pointer_artists = []
        try:
            if getattr(self, 'canvas', None):
                self.canvas.draw_idle()
        except Exception:
            pass

    def _update_tooltip_pointer(self, ax, anchor_xy, color):
        self._clear_tooltip_pointer()
        if not self.tooltip or not self.tooltip.winfo_exists() or ax is None:
            return
        canvas_w = self.canvas.get_tk_widget()
        cw_x, cw_y = canvas_w.winfo_rootx(), canvas_w.winfo_rooty()
        cw_h = canvas_w.winfo_height()

        tx = self.tooltip.winfo_x() - cw_x
        ty = self.tooltip.winfo_y() - cw_y
        tw = max(1, self.tooltip.winfo_width() or self.tooltip.winfo_reqwidth())
        th = max(1, self.tooltip.winfo_height() or self.tooltip.winfo_reqheight())

        anc_disp_x, anc_disp_y = ax.transData.transform(anchor_xy)
        anc_tk_x = anc_disp_x
        anc_tk_y = cw_h - anc_disp_y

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
        self.canvas.draw_idle()

    def handle_hover(self, event):
        if self.modal_active or self.tooltip_frozen:
            return
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None
            self._clear_tooltip_pointer()
        if self.view_profile_var.get() == "Silence All Tooltips":
            return

        hit = self.resolve_hovered_target(event)
        if not hit:
            if (self.hover_vline_top and self.hover_vline_top.get_visible()) or (self.hover_vline_bot and self.hover_vline_bot.get_visible()):
                self.hover_vline_top.set_visible(False)
                self.hover_vline_bot.set_visible(False)
                self.hover_dot_top.set_visible(False)
                self.hover_dot_bot.set_visible(False)
                self.canvas.draw_idle()
            return

        idx, rec, line_type, target_y = hit
        if line_type == "Net":
            border_color = NEON_GREEN if target_y >= 0 else NEON_RED
        elif line_type == "Filtered" and getattr(self, 'hovered_filtered_series', None):
            border_color = self.hovered_filtered_series.get("color", NEON_CYAN)
        else:
            border_color = NEON_CYAN if line_type == "Income" else NEON_PINK

        if self.hover_vline_top and self.hover_vline_bot:
            self.hover_vline_top.set_xdata([idx, idx]); self.hover_vline_top.set_visible(True)
            self.hover_vline_bot.set_xdata([idx, idx]); self.hover_vline_bot.set_visible(True)
            if line_type == "Net":
                self.hover_dot_top.set_visible(False)
                self.hover_dot_bot.set_data([idx], [target_y])
                self.hover_dot_bot.set_markeredgecolor(border_color)
                self.hover_dot_bot.set_visible(True)
            else:
                self.hover_dot_bot.set_visible(False)
                self.hover_dot_top.set_data([idx], [target_y])
                self.hover_dot_top.set_markeredgecolor(border_color)
                self.hover_dot_top.set_visible(True)
            self.canvas.draw_idle()

        cats, tot_label, total_val = self.get_aggregated_categories(idx, line_type)
        base_rows = [(c["label"], c["total"]) for c in cats] + [(tot_label, total_val)]
        max_lbl_len = max(len(r[0]) for r in base_rows)
        max_val_len = max(len(f"${r[1]:,.0f}") for r in base_rows)
        total_w = max_lbl_len + max_val_len + 8
        master_grid = (" ." * ((total_w // 2) + 2))[:total_w]

        can_sort = (line_type != "Net") and (len(cats) > 1)

        def build_sorted_tip_body():
            sort_mode = getattr(self.app, "ledger_sort_mode", "acct")
            if can_sort and sort_mode == "amount":
                ordered_cats = sorted(cats, key=lambda c: c["total"], reverse=True)
            elif can_sort:
                ordered_cats = sorted(cats, key=lambda c: c.get("acct_key", (1, 0.0, c["label"])))
            else:
                ordered_cats = cats
            rows = [(c["label"], c["total"]) for c in ordered_cats] + [(tot_label, total_val)]
            lines = [f"{lbl} {master_grid[len(lbl)+1:total_w-len(f'${val:,.0f}')-1]} ${val:,.0f}" for lbl, val in rows]
            return "\n".join(lines)

        def get_tip_sort_text():
            return "Sort: Amount ↓ ⇅" if getattr(self.app, "ledger_sort_mode", "acct") == "amount" else "Sort: Acct # ⇅"

        tag_suffix = " (Forecast)" if rec["is_forecast"] else " (Actual)"
        scope_prefix = "YTD thru " if self.chart_mode_var.get() == "Cumulative" else ""

        self.tooltip = tk.Toplevel(self.app.root)
        self.tooltip.wm_overrideredirect(True)
        self.tooltip.configure(bg=SILVER_TEXT, highlightbackground=border_color, highlightcolor=border_color,
                               highlightthickness=2, bd=0)
        hdr_lbl = tk.Label(self.tooltip, text=f"--- {scope_prefix}{rec['month']} {line_type}{tag_suffix} ---", bg=SILVER_TEXT, fg=CHARCOAL_TEXT, font=('Arial', 10, 'bold'), padx=10)
        hdr_lbl.pack(fill="x", pady=(8, 2))

        sort_pill = None
        if can_sort:
            def on_toggle_tip_sort():
                cur = getattr(self.app, "ledger_sort_mode", "acct")
                self.app.ledger_sort_mode = "amount" if cur == "acct" else "acct"
                if not self.tooltip_frozen:
                    self.toggle_tooltip_freeze()
                sort_pill.config(text=get_tip_sort_text())
                body_lbl.config(text=build_sorted_tip_body())
                if getattr(self, '_pending_tip_anchor', None):
                    self.tooltip.update_idletasks()
                    self._update_tooltip_pointer(*self._pending_tip_anchor)

            sort_pill = tk.Button(
                self.tooltip, text=get_tip_sort_text(), command=on_toggle_tip_sort,
                bg=CHARCOAL_TEXT, fg=border_color, activebackground=AXIS_GRAY, activeforeground='white',
                font=('Arial', 8, 'bold'), bd=0, padx=8, pady=1, cursor="hand2"
            )
            sort_pill.pack(pady=(0, 4))

        body_lbl = tk.Label(self.tooltip, text=build_sorted_tip_body(), bg=SILVER_TEXT, fg=CHARCOAL_TEXT, font=('Consolas', 9, 'bold'), justify="left", padx=10)
        body_lbl.pack(fill="x", pady=(0, 4))
        self.tooltip_hint_lbl = tk.Label(self.tooltip, text="[Left-Click to Pin | Right-Click to Zoom]", bg=SILVER_TEXT, fg=AXIS_GRAY, font=('Arial', 8, 'italic'), padx=10)
        self.tooltip_hint_lbl.pack(fill="x", pady=(0, 8))

        # Allow dragging a frozen tooltip card to reposition it, or clicking to unpin
        drag_state = {"x": 0, "y": 0, "moved": False}

        def on_tip_press(e):
            if e.widget == sort_pill:
                return
            drag_state["x"] = e.x_root - self.tooltip.winfo_x()
            drag_state["y"] = e.y_root - self.tooltip.winfo_y()
            drag_state["moved"] = False

        def on_tip_drag(e):
            if not self.tooltip_frozen:
                return
            drag_state["moved"] = True
            nx = e.x_root - drag_state["x"]
            ny = e.y_root - drag_state["y"]
            self.tooltip.wm_geometry(f"+{nx}+{ny}")
            if getattr(self, '_pending_tip_anchor', None):
                self.tooltip.update_idletasks()
                self._update_tooltip_pointer(*self._pending_tip_anchor)

        def on_tip_release(e):
            if e.widget == sort_pill:
                return
            if not drag_state["moved"]:
                self.toggle_tooltip_freeze()

        def force_zoom_from_tip(e):
            if self.tooltip_frozen:
                self.tooltip_frozen = False
                self._clear_tooltip_pointer()
            if self.tooltip:
                self.tooltip.destroy()
                self.tooltip = None
            self.open_sanctuary_zoom(idx, rec, line_type)

        for w in [self.tooltip, hdr_lbl, body_lbl, self.tooltip_hint_lbl]:
            w.bind("<ButtonPress-1>", on_tip_press)
            w.bind("<B1-Motion>", on_tip_drag)
            w.bind("<ButtonRelease-1>", on_tip_release)
            w.bind("<Button-3>", force_zoom_from_tip)
            w.bind("<Button-2>", force_zoom_from_tip)

        self.tooltip.update_idletasks()
        tip_w, tip_h = self.tooltip.winfo_reqwidth(), self.tooltip.winfo_reqheight()
        px, py = self.app.root.winfo_pointerx(), self.app.root.winfo_pointery()
        sw, sh = self.app.root.winfo_screenwidth(), self.app.root.winfo_screenheight()

        pos_x = px + 15 if (px + 15 + tip_w <= sw) else max(10, px - tip_w - 15)
        pos_y = py + 15 if (py + 15 + tip_h <= sh) else max(10, py - tip_h - 15)
        self.tooltip.wm_geometry(f"+{pos_x}+{pos_y}")
        target_ax = self.ax_bot if line_type == "Net" else self.ax_top
        self._pending_tip_anchor = (target_ax, (idx, target_y), border_color)
        self._pinned_target = (idx, rec, line_type)

    def toggle_tooltip_freeze(self):
        if self.tooltip_frozen:
            self.tooltip_frozen = False
            if self.tooltip:
                self.tooltip.destroy()
                self.tooltip = None
                self._clear_tooltip_pointer()
        elif self.tooltip:
            self.tooltip_frozen = True
            if self.tooltip_hint_lbl and self.tooltip_hint_lbl.winfo_exists():
                self.tooltip_hint_lbl.config(text="[Pinned — Drag to Move | Click to Unpin | Right-Click to Zoom]",
                                             fg=PINNED_TEAL)
            if getattr(self, '_pending_tip_anchor', None):
                self.tooltip.update_idletasks()
                self._update_tooltip_pointer(*self._pending_tip_anchor)

    def handle_click(self, event):
        if self.modal_active or self.view_profile_var.get() == "Silence All Tooltips":
            return
        if event.button == 1:
            self.toggle_tooltip_freeze()
        elif event.button == 3:
            was_frozen = self.tooltip_frozen
            pinned_hit = getattr(self, '_pinned_target', None)
            if self.tooltip_frozen:
                self.tooltip_frozen = False
                self._clear_tooltip_pointer()
            if self.tooltip:
                self.tooltip.destroy()
                self.tooltip = None
            hit = self.resolve_hovered_target(event)
            if hit:
                idx, rec, line_type, _ = hit
                self.open_sanctuary_zoom(idx, rec, line_type)
            elif was_frozen and pinned_hit:
                idx, rec, line_type = pinned_hit
                self.open_sanctuary_zoom(idx, rec, line_type)

    def open_sanctuary_zoom(self, idx, rec, line_type):
        if self.modal_active:
            return
        self.modal_active = True
        if self.tooltip:
            self.tooltip.destroy()
            self.tooltip = None

        cats, tot_label, total_val = self.get_aggregated_categories(idx, line_type)
        expanded_keys = set()
        saved_size = getattr(self.app, "zoom_manual_size", None)
        manual_sized = {"active": saved_size is not None, "size": saved_size}

        if line_type == "Net":
            border_color = NEON_GREEN if total_val >= 0 else NEON_RED
        else:
            border_color = NEON_CYAN if line_type == "Income" else NEON_PINK

        scope_prefix = "YTD THRU " if self.chart_mode_var.get() == "Cumulative" else ""
        tag_suffix = "(FORECAST)" if rec["is_forecast"] else "(ACTUAL)"
        modal_title = f" {scope_prefix}{rec['month'].upper()} {line_type.upper()} {tag_suffix} "

        self.zoom_modal = tk.Toplevel(self.app.root)
        self.zoom_modal.configure(bg=ZOOM_BG, highlightbackground=border_color, highlightthickness=2, bd=0)
        self.zoom_modal.wm_overrideredirect(True)

        tk.Frame(self.zoom_modal, bg=ZOOM_BG, height=18).pack(side="top")
        title_lbl = tk.Label(self.zoom_modal, text=modal_title, bg=ZOOM_BG, fg='white', font=('Arial', 16, 'bold'))
        title_lbl.pack(side="top", fill="x", padx=30, pady=4)
        tk.Frame(self.zoom_modal, height=2, bg=border_color).pack(side="top", fill="x", padx=35, pady=(2, 8))

        can_sort = (line_type != "Net") and (len(cats) > 1)

        def get_zoom_sort_text():
            return "Sort: Amount ↓ ⇅" if getattr(self.app, "ledger_sort_mode", "acct") == "amount" else "Sort: Acct # ⇅"

        zoom_sort_btn = None
        if can_sort:
            def toggle_zoom_sort():
                cur = getattr(self.app, "ledger_sort_mode", "acct")
                self.app.ledger_sort_mode = "amount" if cur == "acct" else "acct"
                zoom_sort_btn.config(text=get_zoom_sort_text())
                render_accordion_rows()

            zoom_sort_btn = tk.Button(
                self.zoom_modal, text=get_zoom_sort_text(), command=toggle_zoom_sort,
                bg=CHARCOAL_TEXT, fg=border_color, activebackground=AXIS_GRAY, activeforeground='white',
                font=('Arial', 9, 'bold'), bd=1, relief="solid", padx=10, pady=2, cursor="hand2"
            )
            zoom_sort_btn.pack(side="top", pady=(0, 6))

        def close_modal(*args):
            if self.zoom_modal:
                self.zoom_modal.grab_release()
                self.zoom_modal.destroy()
                self.zoom_modal = None
            self.modal_active = False

        footer = tk.Frame(self.zoom_modal, bg=ZOOM_BG)
        footer.pack(side="bottom", fill="x", pady=(6, 10))

        grip = tk.Label(footer, text="◢", bg=ZOOM_BG, fg=border_color, font=('Arial', 10, 'bold'), cursor="size_nw_se")
        grip.pack(side="right", anchor="se", padx=(0, 6))

        drag_resize = {"x": 0, "y": 0, "w": 0, "h": 0}
        def on_grip_press(e):
            drag_resize["x"], drag_resize["y"] = e.x_root, e.y_root
            drag_resize["w"], drag_resize["h"] = self.zoom_modal.winfo_width(), self.zoom_modal.winfo_height()

        def on_grip_drag(e):
            aw, ah = self.app.root.winfo_width(), self.app.root.winfo_height()
            cx = self.app.root.winfo_rootx() + (aw // 2)
            cy = self.app.root.winfo_rooty() + (ah // 2)
            nw = min(max(340, drag_resize["w"] + (e.x_root - drag_resize["x"]) * 2), max(360, aw - 20))
            nh = min(max(220, drag_resize["h"] + (e.y_root - drag_resize["y"]) * 2), max(240, ah - 20))
            manual_sized["active"] = True
            manual_sized["size"] = (nw, nh)
            self.app.zoom_manual_size = (nw, nh)
            self.zoom_modal.geometry(f"{nw}x{nh}+{cx - (nw // 2)}+{cy - (nh // 2)}")
            sync_vp()

        grip.bind("<ButtonPress-1>", on_grip_press)
        grip.bind("<B1-Motion>", on_grip_drag)

        hint_lbl = tk.Label(footer, text="Click Category to Expand  |  Wheel or ↑/↓ Resize Text  |  Drag ◢ Corner  |  ESC to Close",
                            bg=ZOOM_BG, fg=HINT_GRAY, font=('Arial', 9, 'italic'))
        hint_lbl.pack(side="top", pady=(0, 6))
        tk.Button(footer, text="[ Close Ledger View ]", command=close_modal, bg=ZOOM_BG, fg=SOFT_GRAY,
                  font=('Arial', 12, 'bold'), bd=0, cursor="hand2").pack(side="top")

        vp = tk.Frame(self.zoom_modal, bg=ZOOM_BG)
        vp.pack(side="top", fill="both", expand=True, padx=25, pady=5)
        z_can = tk.Canvas(vp, bg=ZOOM_BG, bd=0, highlightthickness=0)
        h_sb, v_sb = tk.Scrollbar(vp, orient="horizontal", command=z_can.xview), tk.Scrollbar(vp, orient="vertical", command=z_can.yview)
        z_can.configure(xscrollcommand=h_sb.set, yscrollcommand=v_sb.set)
        inner_f = tk.Frame(z_canvas := z_can, bg=ZOOM_BG)
        win_id = z_can.create_window((0, 0), window=inner_f, anchor="nw")

        def sync_vp(e=None):
            inner_f.update_idletasks(); z_can.update_idletasks()
            z_can.configure(scrollregion=z_can.bbox("all"))
            cw, ch = z_can.winfo_width(), z_can.winfo_height()
            if cw <= 1 or ch <= 1: return
            rw, rh = inner_f.winfo_reqwidth(), inner_f.winfo_reqheight()
            h_sb.pack(side="bottom", fill="x", before=z_can) if rw > cw + 4 else h_sb.pack_forget()
            v_sb.pack(side="right", fill="y", before=z_can) if rh > ch + 4 else v_sb.pack_forget()
            z_can.coords(win_id, max(0, (cw - rw) // 2) if rw <= cw + 4 else 0, 0)

        def resize_modal():
            if manual_sized["active"] and manual_sized["size"]:
                aw, ah = self.app.root.winfo_width(), self.app.root.winfo_height()
                ax, ay = self.app.root.winfo_x(), self.app.root.winfo_y()
                nw = min(manual_sized["size"][0], max(360, aw - 20))
                nh = min(manual_sized["size"][1], max(240, ah - 20))
                self.zoom_modal.geometry(f"{nw}x{nh}+{ax + (aw - nw) // 2}+{ay + (ah - nh) // 2}")
                self.zoom_modal.update_idletasks(); sync_vp()
                return
            self.zoom_modal.update_idletasks(); inner_f.update_idletasks()
            aw, ah, ax, ay = self.app.root.winfo_width(), self.app.root.winfo_height(), self.app.root.winfo_x(), self.app.root.winfo_y()
            fw = min(max(inner_f.winfo_reqwidth() + 70, title_lbl.winfo_reqwidth() + 80, hint_lbl.winfo_reqwidth() + 60, 360), max(340, aw - 40))
            fh = min(18 + title_lbl.winfo_reqheight() + 20 + inner_f.winfo_reqheight() + footer.winfo_reqheight() + 35, max(240, ah - 40))
            self.zoom_modal.geometry(f"{fw}x{fh}+{ax + (aw - fw) // 2}+{ay + (ah - fh) // 2}")
            self.zoom_modal.update_idletasks(); sync_vp()

        def render_accordion_rows():
            for w in inner_f.winfo_children():
                w.destroy()

            sort_mode = getattr(self.app, "ledger_sort_mode", "acct")
            if can_sort and sort_mode == "amount":
                ordered_cats = sorted(cats, key=lambda c: c["total"], reverse=True)
            elif can_sort:
                ordered_cats = sorted(cats, key=lambda c: c.get("acct_key", (1, 0.0, c["label"])))
            else:
                ordered_cats = cats

            display_rows = []
            for c in ordered_cats:
                sub_keys = list(c["subs"].keys())
                has_subs = len(sub_keys) > 1 or (
                    len(sub_keys) == 1 and self.clean_label(sub_keys[0]).strip().upper() != c["label"].strip().upper()
                )
                is_exp = c["raw_key"] in expanded_keys
                prefix = "🔒 " if c["locked"] else (("▼ " if is_exp else "▶ ") if has_subs else "  ")
                display_rows.append((f"{prefix}{c['label']}", c["total"], True, c["raw_key"], has_subs and not c["locked"]))
                if is_exp and not c["locked"]:
                    sub_items = list(c["subs"].items())
                    sub_ak = c.get("sub_acct_keys", {})
                    if sort_mode == "amount":
                        sub_items = sorted(sub_items, key=lambda item: item[1], reverse=True)
                    else:
                        sub_items = sorted(sub_items, key=lambda item: sub_ak.get(item[0], (1, 0.0, item[0].upper())))
                    for s_raw, s_val in sub_items:
                        display_rows.append((f"    • {self.clean_label(s_raw)}", s_val, False, None, False))

            display_rows.append((f"  {tot_label}", total_val, True, None, False))
            max_l = max(len(r[0]) for r in display_rows)
            max_v = max(len(f"${r[1]:,.0f}") for r in display_rows)
            grid_w = max_l + max_v + 10
            m_grid = (" ." * ((grid_w // 2) + 2))[:grid_w]

            for r_lbl, r_val, is_hdr, c_key, can_click in display_rows:
                v_str = f"${r_val:,.0f}"
                dots = m_grid[len(r_lbl)+1:grid_w-len(v_str)-1]
                line_txt = f" {r_lbl} {dots} {v_str} "
                fg_c = "white" if is_hdr else SUBITEM_GRAY
                lbl_w = tk.Label(inner_f, text=line_txt, bg=ZOOM_BG, fg=fg_c,
                                 font=('Consolas', self.zoom_font_size, 'bold' if is_hdr else 'normal'),
                                 anchor="w", cursor="hand2" if can_click else "")
                lbl_w.pack(fill="x", padx=6, pady=1)
                if can_click:
                    lbl_w.bind("<Enter>", lambda e, w=lbl_w: w.config(bg=ROW_HOVER_BG, fg=border_color))
                    lbl_w.bind("<Leave>", lambda e, w=lbl_w: w.config(bg=ZOOM_BG, fg='white'))
                    lbl_w.bind("<Button-1>", lambda e, k=c_key: toggle_cat(k))

            resize_modal()

        def toggle_cat(c_key):
            if c_key in expanded_keys:
                expanded_keys.remove(c_key)
            else:
                expanded_keys.add(c_key)
            render_accordion_rows()

        def step_font(d):
            self.zoom_font_size = min(32, max(10, self.zoom_font_size + d))
            render_accordion_rows()

        z_can.pack(side="left", fill="both", expand=True)
        z_can.bind("<Configure>", sync_vp); inner_f.bind("<Configure>", sync_vp)
        self.zoom_modal.bind("<MouseWheel>", lambda e: step_font(1 if e.delta > 0 else -1))
        self.zoom_modal.bind("<Button-4>", lambda e: step_font(1)); self.zoom_modal.bind("<Button-5>", lambda e: step_font(-1))
        self.zoom_modal.bind("<Up>", lambda e: step_font(1)); self.zoom_modal.bind("<Down>", lambda e: step_font(-1))
        self.zoom_modal.bind("<Escape>", close_modal)

        render_accordion_rows()

        def on_outside_click(event):
            if not self.zoom_modal or not self.zoom_modal.winfo_exists():
                return
            mx, my = self.zoom_modal.winfo_rootx(), self.zoom_modal.winfo_rooty()
            mw, mh = self.zoom_modal.winfo_width(), self.zoom_modal.winfo_height()
            if not (mx <= event.x_root <= mx + mw and my <= event.y_root <= my + mh):
                close_modal()

        self.zoom_modal.bind("<Button-1>", on_outside_click)
        self.zoom_modal.transient(self.app.root)
        self.zoom_modal.attributes('-topmost', True)
        self.zoom_modal.lift()
        self.zoom_modal.grab_set()
        self.zoom_modal.focus_force()

    def prompt_and_export_chart(self):
        dlg = tk.Toplevel(self.app.root)
        dlg.title("Export Chart Background")
        dlg.configure(bg=MODAL_BG, highlightbackground=NEON_GREEN, highlightthickness=1)
        dlg.geometry(f"370x265+{self.app.root.winfo_x() + (self.app.root.winfo_width()//2) - 185}+{self.app.root.winfo_y() + (self.app.root.winfo_height()//2) - 132}")
        dlg.transient(self.app.root); dlg.grab_set()

        tk.Label(dlg, text="CHOOSE CHARTS TO EXPORT", bg=MODAL_BG, fg=NEON_CYAN, font=('Arial', 9, 'bold')).pack(pady=(12, 4))
        scope_var = tk.StringVar(value="both")
        scope_frame = tk.Frame(dlg, bg=MODAL_BG)
        scope_frame.pack(pady=(0, 8))
        for r_lbl, r_val in [("Both", "both"), ("Top Chart", "top"), ("Bottom Chart", "bottom")]:
            tk.Radiobutton(
                scope_frame, text=r_lbl, variable=scope_var, value=r_val,
                bg=MODAL_BG, fg="white", selectcolor=AXIS_GRAY,
                activebackground=MODAL_BG, activeforeground=NEON_CYAN,
                font=('Arial', 9, 'bold'), cursor="hand2"
            ).pack(side="left", padx=8)

        tk.Label(dlg, text="CHOOSE EXPORT BACKGROUND STYLE", bg=MODAL_BG, fg=NEON_GREEN, font=('Arial', 10, 'bold')).pack(pady=(4, 6))
        chosen = {"theme": None, "scope": "both"}
        def pick(t):
            chosen["theme"] = t
            chosen["scope"] = scope_var.get()
            dlg.grab_release()
            dlg.destroy()

        for lbl, val, bg, fg in [("Dark Theme (Black)", "dark", DARK_BG, NEON_CYAN), ("White Background (Newsletter / Print)", "white", PURE_WHITE, CHARCOAL_TEXT), ("Transparent Background", "transparent", BUTTON_BG, "white")]:
            tk.Button(dlg, text=lbl, command=lambda v=val: pick(v), bg=bg, fg=fg, font=('Arial', 9, 'bold'), pady=5, cursor="hand2").pack(fill="x", padx=25, pady=3)
        dlg.bind("<Escape>", lambda e: pick(None)); self.app.root.wait_window(dlg)
        if not chosen["theme"]: return
        scope = chosen["scope"]
        fname_map = {
            "both": "monthly_financials_chart.png",
            "top": "monthly_financials_top.png",
            "bottom": "monthly_financials_bottom.png",
        }
        out_path = os.path.join(get_user_desktop(), fname_map.get(scope, "monthly_financials_chart.png"))

        try:
            self.redraw_chart(theme=chosen["theme"], force=True)

            save_kwargs = {
                "dpi": 200,
                "transparent": (chosen["theme"] == "transparent"),
                "facecolor": self.fig.get_facecolor(),
            }

            if scope == "top" and self.ax_top is not None and self.ax_bot is not None:
                self.ax_bot.set_visible(False)
                self.ax_top.tick_params(axis='x', labelbottom=True)
                self.ax_top.set_xticklabels([t.get_text() for t in self.ax_bot.get_xticklabels()],
                                            color=self.ax_top.title.get_color(), fontweight='bold', fontsize=9)
                save_kwargs["bbox_inches"] = "tight"
                save_kwargs["pad_inches"] = 0.18
            elif scope == "bottom" and self.ax_top is not None and self.ax_bot is not None:
                title_txt = self.ax_top.get_title()
                title_col = self.ax_top.title.get_color()
                self.ax_top.set_visible(False)
                self.ax_bot.set_title(title_txt, color=title_col, fontsize=13.5, fontweight='bold', pad=12)
                save_kwargs["bbox_inches"] = "tight"
                save_kwargs["pad_inches"] = 0.18

            self.fig.savefig(out_path, **save_kwargs)

            if scope != "both":
                # Rebuild axes cleanly so visibility and shared x-tick states reset completely
                self.fig.clf()
            self.redraw_chart(theme="dark", force=True)
            messagebox.showinfo("Exported", f"Chart saved to Desktop:\n\n{out_path}")
        except Exception as e:
            self.fig.clf()
            self.redraw_chart(theme="dark", force=True)
            messagebox.showerror("Export Error", str(e))
