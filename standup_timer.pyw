import ctypes
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from typing import Optional


DEFAULT_WORK_MINUTES = 30
DEFAULT_WALK_MINUTES = 10
POPUP_WIDTH = 300
POPUP_HEIGHT = 170
STATE_FILE = Path(__file__).with_name("standup_timer_state.json")

IS_WINDOWS = sys.platform.startswith("win")
if IS_WINDOWS:
    # 启用系统高 DPI 适配，防止在高缩放屏幕下界面模糊或排版混乱
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    USER32 = ctypes.windll.user32
    HWND_TOPMOST = -1
    HWND_NOTOPMOST = -2
    SW_RESTORE = 9
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040

PHASE_COLORS = {
    "work": {
        "bg": "#dcebff",
        "phase_fg": "#204a87",
        "time_fg": "#17355f",
        "info_fg": "#3f5f85",
        "action_fg": "#17355f",
        "action_hover": "#0f274a",
    },
    "walk": {
        "bg": "#dff5e4",
        "phase_fg": "#256642",
        "time_fg": "#1e5133",
        "info_fg": "#4f7a5d",
        "action_fg": "#1e5133",
        "action_hover": "#163d27",
    },
}


class StandUpTimerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        
        # 获取系统 DPI 缩放比例
        try:
            dpi = self.root.winfo_fpixels('1i')
            self.scale = dpi / 96.0
        except Exception:
            self.scale = 1.0

        self.root.title("久坐提醒")
        
        # 根据 DPI 缩放主窗口大小和最小尺寸
        base_width = 136
        base_height = 124
        width = int(base_width * self.scale)
        height = int(base_height * self.scale)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(int(128 * self.scale), int(120 * self.scale))
        
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)

        self.work_minutes = DEFAULT_WORK_MINUTES
        self.walk_minutes = DEFAULT_WALK_MINUTES
        self.phase = "work"
        self.remaining_seconds = self.work_minutes * 60
        self.running = True
        self.completed_cycles = 0
        self.total_walk_count = 0
        self.coins = 0
        self._load_state()
        self.current_walk_counted = False
        self.walk_skipped = False
        self.active_popup: Optional[tk.Toplevel] = None
        self.action_labels: list[tk.Label] = []
        self.drag_start_x = 0
        self.drag_start_y = 0
        self.minimize_label: Optional[tk.Label] = None
        self.close_label: Optional[tk.Label] = None

        self._configure_style()
        self._build_ui()
        self._update_display()
        self._configure_floating_window()
        self._schedule_tick()

    def _configure_style(self) -> None:
        self.style = ttk.Style()
        if "clam" in self.style.theme_names():
            self.style.theme_use("clam")

        self.style.configure("Root.TFrame", background=PHASE_COLORS["work"]["bg"])
        self.style.configure(
            "Phase.TLabel",
            background=PHASE_COLORS["work"]["bg"],
            foreground=PHASE_COLORS["work"]["phase_fg"],
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        self.style.configure(
            "Time.TLabel",
            background=PHASE_COLORS["work"]["bg"],
            foreground=PHASE_COLORS["work"]["time_fg"],
            font=("Consolas", 22, "bold"),
        )
        self.style.configure(
            "Info.TLabel",
            background=PHASE_COLORS["work"]["bg"],
            foreground=PHASE_COLORS["work"]["info_fg"],
            font=("Microsoft YaHei UI", 8),
        )

    def _build_ui(self) -> None:
        shell = tk.Frame(self.root, bg="#1f2c6c", padx=1, pady=1)
        shell.pack(fill="both", expand=True)

        title_bar = tk.Frame(shell, bg="#1f2c6c", height=int(24 * self.scale))
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)

        title_label = tk.Label(
            title_bar,
            text="久坐提醒",
            bg="#1f2c6c",
            fg="white",
            font=("Microsoft YaHei UI", 8, "bold"),
            padx=int(6 * self.scale),
            pady=0,
        )
        title_label.pack(side="left", fill="y")

        self.close_label = tk.Label(
            title_bar,
            text="✕",
            bg="#1f2c6c",
            fg="white",
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
            padx=int(8 * self.scale),
            pady=0,
        )
        self.close_label.pack(side="right", fill="y")
        self.close_label.bind("<Button-1>", lambda _event: self.root.destroy())
        self.close_label.bind("<Enter>", lambda _event: self.close_label.configure(bg="#b64040"))
        self.close_label.bind("<Leave>", lambda _event: self.close_label.configure(bg="#1f2c6c"))

        self.minimize_label = tk.Label(
            title_bar,
            text="—",
            bg="#1f2c6c",
            fg="white",
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
            padx=int(8 * self.scale),
            pady=0,
        )
        self.minimize_label.pack(side="right", fill="y")
        self.minimize_label.bind("<Button-1>", lambda _event: self._minimize_window())
        self.minimize_label.bind("<Enter>", lambda _event: self.minimize_label.configure(bg="#31448f"))
        self.minimize_label.bind("<Leave>", lambda _event: self.minimize_label.configure(bg="#1f2c6c"))

        title_bar.bind("<ButtonPress-1>", self._start_window_drag)
        title_bar.bind("<B1-Motion>", self._drag_window)
        title_label.bind("<ButtonPress-1>", self._start_window_drag)
        title_label.bind("<B1-Motion>", self._drag_window)

        p_x = int(6 * self.scale)
        p_y = int(2 * self.scale)
        container = ttk.Frame(shell, style="Root.TFrame", padding=(p_x, p_y, p_x, p_y))
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)

        self.phase_label = ttk.Label(container, style="Phase.TLabel")
        self.phase_label.pack(pady=(int(2 * self.scale), 0))

        self.time_label = ttk.Label(container, style="Time.TLabel")
        self.time_label.pack(pady=(0, int(2 * self.scale)))

        footer_row = ttk.Frame(container, style="Root.TFrame")
        footer_row.pack(fill="x", side="bottom", pady=(int(1 * self.scale), 0))
        footer_row.columnconfigure(0, weight=1)
        footer_row.columnconfigure(1, weight=1)
        self.current_label = ttk.Label(footer_row, style="Info.TLabel", anchor="w")
        self.current_label.grid(row=0, column=0, sticky="sw")
        self.total_label = ttk.Label(footer_row, style="Info.TLabel", anchor="e")
        self.total_label.grid(row=0, column=1, sticky="se")

        action_row = ttk.Frame(container, style="Root.TFrame")
        action_row.pack(fill="x", side="bottom", pady=(int(2 * self.scale), int(1 * self.scale)))
        for index in range(4):
            action_row.columnconfigure(index, weight=1)
        action_row.rowconfigure(0, weight=1)

        btn_padx = int(1 * self.scale)
        btn_pady = (0, int(1 * self.scale))

        self.toggle_button = self._create_action_label(action_row, "暂停", self.toggle_running)
        self.toggle_button.grid(row=0, column=0, padx=btn_padx, pady=btn_pady, sticky="ew")

        reset_label = self._create_action_label(action_row, "重置", self.reset_timer)
        reset_label.grid(row=0, column=1, padx=btn_padx, pady=btn_pady, sticky="ew")

        settings_label = self._create_action_label(action_row, "设置", self.open_settings)
        settings_label.grid(row=0, column=2, padx=btn_padx, pady=btn_pady, sticky="ew")

        skip_label = self._create_action_label(action_row, "跳过", self.skip_phase)
        skip_label.grid(row=0, column=3, padx=btn_padx, pady=btn_pady, sticky="ew")

    def _create_action_label(self, parent: tk.Frame, text: str, command) -> tk.Label:
        label = tk.Label(
            parent,
            text=text,
            bg=PHASE_COLORS["work"]["bg"],
            fg=PHASE_COLORS["work"]["action_fg"],
            font=("Microsoft YaHei UI", 8),
            cursor="hand2",
            padx=int(2 * self.scale),
            pady=int(1 * self.scale),
            anchor="center",
        )
        label.bind("<Button-1>", lambda _event: command())
        label.bind("<Enter>", lambda _event, current_label=label: self._set_action_hover(current_label, True))
        label.bind("<Leave>", lambda _event, current_label=label: self._set_action_hover(current_label, False))
        self.action_labels.append(label)
        return label

    def _set_action_hover(self, label: tk.Label, hovered: bool) -> None:
        colors = PHASE_COLORS[self.phase]
        label.configure(fg=colors["action_hover"] if hovered else colors["action_fg"])

    def _start_window_drag(self, event: tk.Event) -> None:
        self.drag_start_x = event.x_root - self.root.winfo_x()
        self.drag_start_y = event.y_root - self.root.winfo_y()

    def _drag_window(self, event: tk.Event) -> None:
        new_x = event.x_root - self.drag_start_x
        new_y = event.y_root - self.drag_start_y
        self.root.geometry(f"+{new_x}+{new_y}")

    def _stop_window_drag(self, _event: tk.Event) -> None:
        self.drag_start_x = 0
        self.drag_start_y = 0

    def _minimize_window(self) -> None:
        self.root.overrideredirect(False)
        self.root.iconify()

    def _schedule_tick(self) -> None:
        self.root.after(1000, self._tick)

    def _tick(self) -> None:
        if self.running:
            self.remaining_seconds -= 1
            if self.remaining_seconds <= 0:
                self._switch_phase()
        self._update_display()
        self._schedule_tick()

    def _switch_phase(self, count_walk_start: bool = True) -> None:
        if self.phase == "work":
            self.phase = "walk"
            self.remaining_seconds = self.walk_minutes * 60
            if count_walk_start:
                self.completed_cycles += 1
                self.total_walk_count += 1
                self._save_state()
                self.current_walk_counted = True
            else:
                self.current_walk_counted = False
            self.walk_skipped = False
            self._show_popup(
                title="该起来走动了",
                message=f"你已经连续工作了 {self.work_minutes} 分钟。\n现在起来走动 {self.walk_minutes} 分钟吧。",
                accent="#b85c38",
            )
        else:
            self.phase = "work"
            self.remaining_seconds = self.work_minutes * 60
            self.current_walk_counted = False

            walk_skipped = getattr(self, "walk_skipped", False)
            if not walk_skipped:
                msg = f"{self.walk_minutes} 分钟到了。\n现在可以回来开始下一轮工作了。\n(获得奖励: +1 $)"
                def award_coin():
                    self.coins += 1
                    self._save_state()
                on_dismiss = award_coin
            else:
                msg = f"{self.walk_minutes} 分钟到了。\n现在可以回来开始下一轮工作了。"
                on_dismiss = None

            self._show_popup(
                title="走动时间结束",
                message=msg,
                accent="#2c6e63",
                on_dismiss=on_dismiss,
            )

    def _show_popup(self, title: str, message: str, accent: str, on_dismiss=None) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("提醒")
        popup.transient(self.root)
        popup.withdraw()
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        popup.configure(bg="#ffffff")

        frame = tk.Frame(popup, bg="#ffffff", padx=int(20 * self.scale), pady=int(18 * self.scale))
        frame.pack(fill="both", expand=True)

        banner = tk.Frame(frame, bg=accent, height=int(6 * self.scale))
        banner.pack(fill="x", pady=(0, int(12 * self.scale)))

        title_label = tk.Label(
            frame,
            text=title,
            bg="#ffffff",
            fg="#1d2731",
            font=("Microsoft YaHei UI", 12, "bold"),
        )
        title_label.pack(pady=(0, int(6 * self.scale)))

        message_label = tk.Label(
            frame,
            text=message,
            bg="#ffffff",
            fg="#4a5568",
            justify="center",
            font=("Microsoft YaHei UI", 10),
            wraplength=int(250 * self.scale),
        )
        message_label.pack(pady=(0, int(14 * self.scale)))

        def handle_dismiss() -> None:
            if on_dismiss:
                on_dismiss()
            self._close_popup(popup)

        dismiss_button = tk.Button(
            frame,
            text="知道了",
            command=handle_dismiss,
            bg=accent,
            fg="white",
            activebackground=accent,
            activeforeground="white",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=int(18 * self.scale),
            pady=int(6 * self.scale),
            font=("Microsoft YaHei UI", 9, "bold"),
            cursor="hand2",
        )
        dismiss_button.pack(ipadx=int(10 * self.scale), ipady=int(1 * self.scale))
        
        # 悬浮态深色化过渡
        accent_hovers = {"#b85c38": "#9d4b2b", "#2c6e63": "#205249"}
        hover_bg = accent_hovers.get(accent, accent)
        dismiss_button.bind("<Enter>", lambda _e: dismiss_button.configure(bg=hover_bg))
        dismiss_button.bind("<Leave>", lambda _e: dismiss_button.configure(bg=accent))

        self._present_window(popup, int(300 * self.scale), int(200 * self.scale))
        dismiss_button.focus_set()

        popup.protocol("WM_DELETE_WINDOW", handle_dismiss)
        popup.bind("<Escape>", lambda _event: handle_dismiss())

    def _center_popup(self, popup: tk.Toplevel, width: int, height: int) -> None:
        popup.update_idletasks()
        root_x = self.root.winfo_x()
        root_y = self.root.winfo_y()
        root_width = self.root.winfo_width()
        root_height = self.root.winfo_height()
        x = root_x + max((root_width - width) // 2, 0)
        y = root_y + max((root_height - height) // 2, 0)
        popup.geometry(f"{width}x{height}+{x}+{y}")

    def _present_window(self, window: tk.Toplevel, width: int, height: int) -> None:
        self.active_popup = window
        self._yield_root_to_popup()
        self._center_popup(window, width, height)
        window.deiconify()
        self._enforce_foreground(window)
        for delay in (80, 180, 320, 500):
            window.after(delay, lambda current_window=window: self._enforce_foreground(current_window))

    def _configure_floating_window(self) -> None:
        self.root.bind("<Map>", self._handle_root_map)
        self.root.bind("<Configure>", self._update_rounded_corners)
        self._last_rounded_size = None
        self.root.after(1200, self._schedule_root_topmost_refresh)
        self._keep_root_topmost()

    def _handle_root_map(self, _event: tk.Event) -> None:
        self.root.after(10, self._restore_borderless_state)
        self._keep_root_topmost()

    def _restore_borderless_state(self) -> None:
        if self.root.state() == "normal":
            self.root.overrideredirect(True)
            self._last_rounded_size = None
            self._update_rounded_corners()

    def _update_rounded_corners(self, event=None) -> None:
        if not IS_WINDOWS:
            return
        
        try:
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            
            if w <= 1 or h <= 1:
                return
                
            current_size = (w, h)
            if getattr(self, "_last_rounded_size", None) == current_size:
                return
                
            self._last_rounded_size = current_size
            hwnd = self.root.winfo_id()
            radius = int(8 * self.scale)
            
            rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w, h, radius, radius)
            ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    def _schedule_root_topmost_refresh(self) -> None:
        self._keep_root_topmost()
        self.root.after(4000, self._schedule_root_topmost_refresh)

    def _keep_root_topmost(self) -> None:
        if self.active_popup is not None and self.active_popup.winfo_exists():
            return

        try:
            self.root.attributes("-topmost", True)
        except tk.TclError:
            return

        if not IS_WINDOWS:
            return

        try:
            root_handle = self.root.winfo_id()
            USER32.SetWindowPos(
                root_handle,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def _yield_root_to_popup(self) -> None:
        try:
            self.root.attributes("-topmost", False)
        except tk.TclError:
            return

        if not IS_WINDOWS:
            return

        try:
            root_handle = self.root.winfo_id()
            USER32.SetWindowPos(
                root_handle,
                HWND_NOTOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def _close_popup(self, popup: tk.Toplevel) -> None:
        if popup.winfo_exists():
            popup.destroy()

        if self.active_popup is popup:
            self.active_popup = None

        self.root.after(50, self._keep_root_topmost)

    def _enforce_foreground(self, window: tk.Toplevel) -> None:
        if not window.winfo_exists():
            return

        try:
            window.lift()
            window.attributes("-topmost", True)
            window.focus_force()
        except tk.TclError:
            return

        if not IS_WINDOWS:
            return

        try:
            self.root.update_idletasks()
            window.update_idletasks()
            root_handle = self.root.winfo_id()
            window_handle = window.winfo_id()
            USER32.ShowWindow(root_handle, SW_RESTORE)
            USER32.ShowWindow(window_handle, SW_RESTORE)
            USER32.BringWindowToTop(root_handle)
            USER32.SetWindowPos(
                window_handle,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
            )
            USER32.BringWindowToTop(window_handle)
            USER32.SetForegroundWindow(window_handle)
            USER32.SetActiveWindow(window_handle)
        except Exception:
            pass

    def _update_display(self) -> None:
        self._apply_phase_theme()
        phase_text = (
            f"工作 {self.work_minutes} 分钟"
            if self.phase == "work"
            else f"走动 {self.walk_minutes} 分钟"
        )
        minutes, seconds = divmod(max(self.remaining_seconds, 0), 60)
        self.phase_label.config(text=phase_text)
        self.time_label.config(text=f"{minutes:02d}:{seconds:02d}")

        self.current_label.config(text=f"本次走动:{self.completed_cycles}")
        self.total_label.config(text=f"总走动:{self.total_walk_count}")
        self.toggle_button.config(text="暂停" if self.running else "开始")

    def _apply_phase_theme(self) -> None:
        colors = PHASE_COLORS[self.phase]
        self.root.configure(bg=colors["bg"])
        self.style.configure("Root.TFrame", background=colors["bg"])
        self.style.configure(
            "Phase.TLabel",
            background=colors["bg"],
            foreground=colors["phase_fg"],
        )
        self.style.configure(
            "Time.TLabel",
            background=colors["bg"],
            foreground=colors["time_fg"],
        )
        self.style.configure(
            "Info.TLabel",
            background=colors["bg"],
            foreground=colors["info_fg"],
        )
        for label in self.action_labels:
            label.configure(bg=colors["bg"], fg=colors["action_fg"])

    def toggle_running(self) -> None:
        self.running = not self.running
        self._update_display()

    def reset_timer(self) -> None:
        was_running = self.running
        self.phase = "work"
        self.remaining_seconds = self.work_minutes * 60
        self.running = was_running
        self.current_walk_counted = False
        self._update_display()

    def skip_phase(self) -> None:
        if self.phase == "work":
            self._switch_phase(count_walk_start=True)
            self._update_display()
            return

        if self.current_walk_counted:
            self.completed_cycles = max(0, self.completed_cycles - 1)
            self.total_walk_count = max(0, self.total_walk_count - 1)
            # 走动被跳过，由于本轮走动没能自然结束所以原本就没得到金币奖励，因此在这里不需要扣除金币（避免倒扣之前合法赚取的余额）
            self._save_state()

        self.walk_skipped = True
        self._switch_phase(count_walk_start=False)
        self._update_display()

    def _load_state(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except (OSError, json.JSONDecodeError):
            data = {}

        total_walk_count = data.get("total_walk_count", 0)
        self.total_walk_count = total_walk_count if isinstance(total_walk_count, int) and total_walk_count >= 0 else 0
        
        if "coins" in data:
            coins = data.get("coins", 0)
            self.coins = coins if isinstance(coins, int) and coins >= 0 else 0
        else:
            self.coins = self.total_walk_count
            self._save_state()

    def _save_state(self) -> None:
        data = {
            "total_walk_count": self.total_walk_count,
            "coins": self.coins
        }
        try:
            STATE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def open_shop(self) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("商店")
        popup.transient(self.root)
        popup.withdraw()
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        popup.configure(bg="#ffffff")

        frame = tk.Frame(popup, bg="#ffffff", padx=int(18 * self.scale), pady=int(16 * self.scale))
        frame.pack(fill="both", expand=True)

        title_label = tk.Label(
            frame,
            text="能量商店",
            bg="#ffffff",
            fg="#1d2731",
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        title_label.pack(pady=(0, int(4 * self.scale)))

        balance_var = tk.StringVar(value=f"我的余额: {self.coins} $")
        balance_label = tk.Label(
            frame,
            textvariable=balance_var,
            bg="#ffffff",
            fg="#d99b26",
            font=("Microsoft YaHei UI", 11, "bold"),
        )
        balance_label.pack(pady=(0, int(12 * self.scale)))

        # 道具列表
        items_frame = tk.Frame(frame, bg="#ffffff")
        items_frame.pack(fill="both", expand=True)

        status_var = tk.StringVar(value="")
        status_label = tk.Label(
            frame,
            textvariable=status_var,
            bg="#ffffff",
            fg="#2c6e63",
            font=("Microsoft YaHei UI", 9),
        )
        status_label.pack(pady=(int(6 * self.scale), 0))

        items = [
            {"name": "一杯咖啡", "desc": "工作必备热咖啡", "cost": 5},
            {"name": "偷懒 10 分钟", "desc": "理直气壮地休息一下", "cost": 10},
            {"name": "极简黑色皮肤", "desc": "解锁专属尊贵黑主题", "cost": 20},
        ]

        def redeem(item_name: str, cost: int) -> None:
            if self.coins < cost:
                status_label.configure(fg="#b64040")
                status_var.set(f"余额不足！兑换 {item_name} 需要 {cost} $")
                return

            self.coins -= cost
            self._save_state()
            balance_var.set(f"我的余额: {self.coins} $")
            status_label.configure(fg="#2c6e63")
            status_var.set(f"兑换成功！已获得 {item_name} (-{cost} $)")

        for index, item in enumerate(items):
            row_frame = tk.Frame(items_frame, bg="#ffffff")
            row_frame.pack(fill="x", pady=int(6 * self.scale))
            row_frame.columnconfigure(0, weight=1)

            # 左侧：名称与介绍
            info_frame = tk.Frame(row_frame, bg="#ffffff")
            info_frame.grid(row=0, column=0, sticky="w")

            name_lbl = tk.Label(
                info_frame,
                text=item["name"],
                bg="#ffffff",
                fg="#2d3748",
                font=("Microsoft YaHei UI", 9, "bold"),
            )
            name_lbl.pack(anchor="w")

            desc_lbl = tk.Label(
                info_frame,
                text=item["desc"],
                bg="#ffffff",
                fg="#718096",
                font=("Microsoft YaHei UI", 8),
            )
            desc_lbl.pack(anchor="w")

            # 右侧：费用与按钮
            btn_frame = tk.Frame(row_frame, bg="#ffffff")
            btn_frame.grid(row=0, column=1, sticky="e")

            cost_lbl = tk.Label(
                btn_frame,
                text=f"{item['cost']} $",
                bg="#ffffff",
                fg="#d99b26",
                font=("Microsoft YaHei UI", 9, "bold"),
                padx=int(6 * self.scale),
            )
            cost_lbl.pack(side="left")

            btn = tk.Button(
                btn_frame,
                text="兑换",
                bg="#2c6e63",
                fg="white",
                activebackground="#205249",
                activeforeground="white",
                relief="flat",
                bd=0,
                highlightthickness=0,
                padx=int(10 * self.scale),
                pady=int(4 * self.scale),
                font=("Microsoft YaHei UI", 8, "bold"),
                cursor="hand2",
                command=lambda name=item["name"], cost=item["cost"]: redeem(name, cost),
            )
            btn.pack(side="left")
            btn.bind("<Enter>", lambda _e, b=btn: b.configure(bg="#205249"))
            btn.bind("<Leave>", lambda _e, b=btn: b.configure(bg="#2c6e63"))

        close_btn = tk.Button(
            frame,
            text="关闭",
            command=lambda: self._close_popup(popup),
            bg="#e7e0d4",
            fg="#1d2731",
            activebackground="#ddd3c2",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=int(18 * self.scale),
            pady=int(6 * self.scale),
            font=("Microsoft YaHei UI", 9),
            cursor="hand2",
        )
        close_btn.pack(pady=(int(10 * self.scale), 0))
        close_btn.bind("<Enter>", lambda _e: close_btn.configure(bg="#ddd3c2"))
        close_btn.bind("<Leave>", lambda _e: close_btn.configure(bg="#e7e0d4"))

        self._present_window(popup, int(300 * self.scale), int(290 * self.scale))

        popup.protocol("WM_DELETE_WINDOW", lambda: self._close_popup(popup))
        popup.bind("<Escape>", lambda _event: self._close_popup(popup))

    def open_settings(self) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("设置时间")
        popup.transient(self.root)
        popup.withdraw()
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        popup.configure(bg="#ffffff")

        frame = tk.Frame(popup, bg="#ffffff", padx=int(22 * self.scale), pady=int(18 * self.scale))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        title_label = tk.Label(
            frame,
            text="设置每轮时长",
            bg="#ffffff",
            fg="#1d2731",
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, int(14 * self.scale)))

        work_var = tk.StringVar(value=str(self.work_minutes))
        walk_var = tk.StringVar(value=str(self.walk_minutes))
        error_var = tk.StringVar(value="")

        work_label = tk.Label(
            frame,
            text="工作时间（分钟）",
            bg="#ffffff",
            fg="#4a5568",
            font=("Microsoft YaHei UI", 10),
        )
        work_label.grid(row=1, column=0, sticky="w", pady=int(6 * self.scale))

        work_spinbox = tk.Spinbox(
            frame,
            from_=1,
            to=180,
            textvariable=work_var,
            width=8,
            font=("Microsoft YaHei UI", 10),
            justify="center",
            bd=1,
            relief="solid",
            bg="white",
            buttonbackground="white",
            buttoncursor="hand2",
        )
        work_spinbox.grid(row=1, column=1, sticky="e", pady=int(6 * self.scale))

        walk_label = tk.Label(
            frame,
            text="走动时间（分钟）",
            bg="#ffffff",
            fg="#4a5568",
            font=("Microsoft YaHei UI", 10),
        )
        walk_label.grid(row=2, column=0, sticky="w", pady=int(6 * self.scale))

        walk_spinbox = tk.Spinbox(
            frame,
            from_=1,
            to=180,
            textvariable=walk_var,
            width=8,
            font=("Microsoft YaHei UI", 10),
            justify="center",
            bd=1,
            relief="solid",
            bg="white",
            buttonbackground="white",
            buttoncursor="hand2",
        )
        walk_spinbox.grid(row=2, column=1, sticky="e", pady=int(6 * self.scale))

        error_label = tk.Label(
            frame,
            textvariable=error_var,
            bg="#ffffff",
            fg="#b64040",
            font=("Microsoft YaHei UI", 9),
        )
        error_label.grid(row=3, column=0, columnspan=2, pady=(int(6 * self.scale), int(6 * self.scale)))

        button_row = tk.Frame(frame, bg="#ffffff")
        button_row.grid(row=4, column=0, columnspan=2, pady=(int(8 * self.scale), 0))

        def save_settings() -> None:
            try:
                new_work_minutes = int(work_var.get())
                new_walk_minutes = int(walk_var.get())
            except ValueError:
                error_var.set("请输入有效的整数分钟数。")
                return

            if new_work_minutes <= 0 or new_walk_minutes <= 0:
                error_var.set("时间必须大于 0 分钟。")
                return

            was_running = self.running
            self.work_minutes = new_work_minutes
            self.walk_minutes = new_walk_minutes
            self.remaining_seconds = (
                self.work_minutes * 60 if self.phase == "work" else self.walk_minutes * 60
            )
            self.running = was_running
            self._update_display()
            self._close_popup(popup)

        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(1, weight=1)
        button_row.columnconfigure(2, weight=1)

        cancel_button = tk.Button(
            button_row,
            text="取消",
            command=lambda: self._close_popup(popup),
            bg="#e7e0d4",
            fg="#1d2731",
            activebackground="#ddd3c2",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=int(18 * self.scale),
            pady=int(8 * self.scale),
            font=("Microsoft YaHei UI", 10),
            cursor="hand2",
        )
        cancel_button.grid(row=0, column=0, padx=int(6 * self.scale))
        cancel_button.bind("<Enter>", lambda _e: cancel_button.configure(bg="#ddd3c2"))
        cancel_button.bind("<Leave>", lambda _e: cancel_button.configure(bg="#e7e0d4"))

        shop_button = tk.Button(
            button_row,
            text="商店",
            command=self.open_shop,
            bg="#d99b26",
            fg="white",
            activebackground="#be831b",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=int(18 * self.scale),
            pady=int(8 * self.scale),
            font=("Microsoft YaHei UI", 10, "bold"),
            cursor="hand2",
        )
        shop_button.grid(row=0, column=1, padx=int(6 * self.scale))
        shop_button.bind("<Enter>", lambda _e: shop_button.configure(bg="#be831b"))
        shop_button.bind("<Leave>", lambda _e: shop_button.configure(bg="#d99b26"))

        save_button = tk.Button(
            button_row,
            text="保存",
            command=save_settings,
            bg="#2c6e63",
            fg="white",
            activebackground="#205249",
            activeforeground="white",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=int(18 * self.scale),
            pady=int(8 * self.scale),
            font=("Microsoft YaHei UI", 10, "bold"),
            cursor="hand2",
        )
        save_button.grid(row=0, column=2, padx=int(6 * self.scale))
        save_button.bind("<Enter>", lambda _e: save_button.configure(bg="#205249"))
        save_button.bind("<Leave>", lambda _e: save_button.configure(bg="#2c6e63"))

        self._present_window(popup, int(340 * self.scale), int(240 * self.scale))
        work_spinbox.focus_set()
        popup.bind("<Return>", lambda _event: save_settings())
        popup.protocol("WM_DELETE_WINDOW", lambda: self._close_popup(popup))
        popup.bind("<Escape>", lambda _event: self._close_popup(popup))


def main() -> None:
    root = tk.Tk()
    app = StandUpTimerApp(root)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
