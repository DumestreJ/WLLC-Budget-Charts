from tkinter import messagebox
from budget_view import BudgetView
from monthly_financials import MonthlyFinancialsView
from utility_methods import *  # Imports cleanly from your support module


class ChurchFinanceApp:
    """Lightweight top-level shell managing the shared PanedWindow and mode switcher."""

    def __init__(self, root):
        self.root = root
        self.root.withdraw()  # Keep window hidden off-screen until initial layout & pie charts finish rendering
        self.root.title("West Linn Lutheran Church - Financial & Budget Dashboard")
        win_w, win_h = 1280, 800
        scr_w = self.root.winfo_screenwidth()
        scr_h = self.root.winfo_screenheight()
        pos_x = max(0, (scr_w - win_w) // 2)
        pos_y = max(0, (scr_h - win_h) // 2)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.minsize(920, 600)
        self.root.configure(bg=DARK_BG)

        self.active_mode_var = tk.StringVar(value="Budget")
        self.ledger_sort_mode = "acct"  # Shared session sort state: "acct" (account #) or "amount" (high -> low)
        self.zoom_manual_size = None    # Shared (width, height) when user drags Sanctuary Zoom corner grip

        self.paned_window = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, bg=GRID_SLATE, sashwidth=4, bd=0)
        self.paned_window.pack(fill="both", expand=True)

        # Shared Left Panel Container with Top Mode Switcher Bar
        self.left_panel = tk.Frame(self.paned_window, bg=DARK_BG)
        self.paned_window.add(self.left_panel, minsize=220)

        mode_bar = tk.Frame(self.left_panel, bg=CHARCOAL_TEXT, pady=4, padx=6)
        mode_bar.pack(side="top", fill="x")

        self.btn_mode_budget = tk.Button(
            mode_bar, text="Budget", bg=NEON_CYAN, fg='black',
            font=('Arial', 9, 'bold'), bd=0, pady=4, cursor="hand2",
            command=lambda: self.switch_mode("Budget")
        )
        self.btn_mode_budget.pack(side="left", fill="x", expand=True, padx=(0, 2))

        self.btn_mode_fin = tk.Button(
            mode_bar, text="Monthly Financials", bg=GRID_SLATE, fg=SOFT_GRAY,
            font=('Arial', 9, 'bold'), bd=0, pady=4, cursor="hand2",
            command=lambda: self.switch_mode("Financials")
        )
        self.btn_mode_fin.pack(side="left", fill="x", expand=True, padx=(2, 0))

        # Container below mode_bar so both left views stay mapped and switch via .lift() instantaneously
        self.left_content = tk.Frame(self.left_panel, bg=DARK_BG)
        self.left_content.pack(side="top", fill="both", expand=True)

        self.budget_left_frame = tk.Frame(self.left_content, bg=DARK_BG)
        self.budget_left_frame.place(x=0, y=0, relwidth=1, relheight=1)

        self.fin_left_frame = tk.Frame(self.left_content, bg=DARK_BG)
        self.fin_left_frame.place(x=0, y=0, relwidth=1, relheight=1)

        self.budget_left_frame.lift()

        # Shared Right Panel Container
        self.right_panel = tk.Frame(self.paned_window, bg=DARK_BG)
        self.paned_window.add(self.right_panel, minsize=400)
        self.right_panel.rowconfigure(0, weight=1)
        self.right_panel.columnconfigure(0, weight=1)

        self.budget_right_frame = tk.Frame(self.right_panel, bg=DARK_BG)
        self.budget_right_frame.grid(row=0, column=0, sticky="nsew")
        self.fin_right_frame = tk.Frame(self.right_panel, bg=DARK_BG)

        # Instantiate both self-contained views
        self.budget_view = BudgetView(self, self.budget_left_frame, self.budget_right_frame)
        self.monthly_view = MonthlyFinancialsView(self, self.fin_left_frame, self.fin_right_frame)

        # Map and maximize invisibly (alpha=0) so Windows never flashes a white frame
        self.root.attributes("-alpha", 0.0)
        self.root.deiconify()
        self.budget_view.force_full_maximize()
        self.root.update_idletasks()
        self.budget_view.on_resize(forced=True)
        self.root.update()
        self.root.attributes("-alpha", 1.0)
        self.root.lift()
        self.root.focus_force()

        if getattr(self.budget_view, "_pending_startup_notice", None):
            n_title, n_msg = self.budget_view._pending_startup_notice
            self.budget_view._pending_startup_notice = None
            self.root.after(50, lambda t=n_title, m=n_msg: messagebox.showinfo(t, m, parent=self.root))

        if getattr(self, 'monthly_view', None):
            self.root.after(400, lambda: self.monthly_view.ensure_initialized(silent=True))


    @property
    def last_import_dir(self):
        return getattr(self.budget_view, 'last_import_dir', get_user_desktop())

    @last_import_dir.setter
    def last_import_dir(self, value):
        if hasattr(self, 'budget_view'):
            self.budget_view.last_import_dir = value
    @property
    def income_inputs(self): return self.budget_view.income_inputs
    @property
    def expense_inputs(self): return self.budget_view.expense_inputs
    @property
    def subcategories(self): return self.budget_view.subcategories
    def clean_label_text(self, txt): return self.budget_view.clean_label_text(txt)

    def dismiss_all_tooltips(self):
        """Destroys any active or pinned tooltip across both views when switching tabs."""
        for view in (getattr(self, 'budget_view', None), getattr(self, 'monthly_view', None)):
            if view is not None:
                view.tooltip_frozen = False
                if getattr(view, 'tooltip', None):
                    try:
                        view.tooltip.destroy()
                    except Exception:
                        pass
                    view.tooltip = None

    def switch_mode(self, mode):
        if self.active_mode_var.get() == mode:
            return

        if mode != "Budget":
            if not self.monthly_view.ensure_initialized():
                return

        self.dismiss_all_tooltips()
        self.active_mode_var.set(mode)

        self.tooltip_frozen = False

        if mode == "Budget":
            self.btn_mode_budget.config(bg=NEON_CYAN, fg='black')
            self.btn_mode_fin.config(bg=GRID_SLATE, fg=SOFT_GRAY)
            self.budget_left_frame.lift()
            self.fin_right_frame.grid_forget()
            self.budget_right_frame.grid(row=0, column=0, sticky="nsew")
            self.budget_view.on_resize(forced=True)
        else:
            self.btn_mode_budget.config(bg=GRID_SLATE, fg=SOFT_GRAY)
            self.btn_mode_fin.config(bg=NEON_PINK, fg='black')
            self.budget_right_frame.grid_forget()

            first_show = not getattr(self, "_fin_shown_once", False)
            needs_render = (
                first_show
                or getattr(self.monthly_view, "_last_render_sig", None)
                != self.monthly_view._compute_render_signature("dark")
            )

            busy_right = tk.Frame(self.right_panel, bg=DARK_BG)
            busy_right.grid(row=0, column=0, sticky="nsew")
            busy_right.lift()

            if needs_render:
                self.root.config(cursor="watch")
                tk.Label(
                    busy_right,
                    text="Rendering Monthly Financials...\nPlease wait",
                    bg=ZOOM_BG, fg=NEON_CYAN,
                    font=('Arial', 13, 'bold'),
                    padx=30, pady=20,
                    highlightbackground=NEON_CYAN, highlightthickness=1
                ).place(relx=0.5, rely=0.5, anchor="center")
                self.root.update()

            try:
                # 2. Bring Monthly Financials left panel to front instantly and mount right chart
                self.fin_left_frame.lift()
                self.fin_right_frame.grid(row=0, column=0, sticky="nsew")
                busy_right.lift()

                # 3. Force Tkinter to finish stretching the canvas & bottom controls before revealing
                self.root.update_idletasks()
                if needs_render:
                    self.monthly_view.redraw_chart(force=True)
                    self.root.update_idletasks()
                self._fin_shown_once = True
            finally:
                busy_right.destroy()
                if needs_render:
                    self.root.config(cursor="")


if __name__ == "__main__":
    root = tk.Tk()
    app = ChurchFinanceApp(root)
    root.mainloop()
