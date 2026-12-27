import math
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from client.client import BankClient
from controller.fault_controller import audit_system
from server.database import DEFAULT_DB_PATH, get_all_accounts

# Palette sobre de planche technique
BG = "#050A14"
CARD_BG = "#0B1426"
CARD_BORDER = "#1B2E4B"
ICE_BLUE = "#CFE2FF"
CYAN = "#22D3EE"
AMBER = "#F59E0B"
VIOLET = "#A855F7"
VIOLET_LIGHT = "#C084FC"
GREEN = "#10B981"
RED = "#EF4444"
MUTED = "#7C93B0"


def iso(x: float, y: float, z: float, ox=575, oy=190, scale=30.0):
    """Projection isométrique 3D (angle 30°)."""
    sx = ox + (x - z) * 0.866 * scale
    sy = oy + (x + z) * 0.5 * scale - y * scale
    return sx, sy


def draw_iso_box(c, cx, cy, cz, dx, dy, dz, top_col, left_col, right_col, outline="#25426B", ox=575, oy=190):
    hx, hy, hz = dx / 2, dy / 2, dz / 2
    p = {
        "tfl": iso(cx - hx, cy + hy, cz + hz, ox, oy),
        "tfr": iso(cx + hx, cy + hy, cz + hz, ox, oy),
        "tbr": iso(cx + hx, cy + hy, cz - hz, ox, oy),
        "tbl": iso(cx - hx, cy + hy, cz - hz, ox, oy),
        "bfl": iso(cx - hx, cy - hy, cz + hz, ox, oy),
        "bfr": iso(cx + hx, cy - hy, cz + hz, ox, oy),
        "bbr": iso(cx + hx, cy - hy, cz - hz, ox, oy),
        "bbl": iso(cx - hx, cy - hy, cz - hz, ox, oy),
    }
    c.create_polygon(*p["tfl"], *p["tfr"], *p["bfr"], *p["bfl"], fill=left_col, outline=outline, width=1)
    c.create_polygon(*p["tfr"], *p["tbr"], *p["bbr"], *p["bfr"], fill=right_col, outline=outline, width=1)
    c.create_polygon(*p["tbl"], *p["tbr"], *p["tfr"], *p["tfl"], fill=top_col, outline=outline, width=1)


def draw_iso_cylinder_stack(c, cx, cy, cz, r, h, layers, top_col, side_col, outline=VIOLET_LIGHT, ox=575, oy=190):
    segs = 24
    for layer in range(layers):
        ly = cy + layer * (h + 0.10)
        for s in range(segs):
            a1 = 2 * math.pi * s / segs
            a2 = 2 * math.pi * (s + 1) / segs
            x1, z1 = cx + r * math.cos(a1), cz + r * math.sin(a1)
            x2, z2 = cx + r * math.cos(a2), cz + r * math.sin(a2)
            if (x1 + z1) >= (cx + cz - 0.15) or (x2 + z2) >= (cx + cz - 0.15):
                p1 = iso(x1, ly, z1, ox, oy)
                p2 = iso(x2, ly, z2, ox, oy)
                p3 = iso(x2, ly + h, z2, ox, oy)
                p4 = iso(x1, ly + h, z1, ox, oy)
                c.create_polygon(*p1, *p2, *p3, *p4, fill=side_col, outline="")
        top_pts = []
        for s in range(segs):
            a = 2 * math.pi * s / segs
            pt = iso(cx + r * math.cos(a), ly + h, cz + r * math.sin(a), ox, oy)
            top_pts.extend(pt)
        c.create_polygon(*top_pts, fill=top_col, outline=outline, width=1.2)


class GhostManualApp:
    """
    Interface de contrôle 100% MANUEL pour GHOST TRANSACTION.
    Aucun bouton de test automatique, aucune animation fictive :
    l'utilisateur démarre/arrête le serveur, saisit lui-même chaque virement,
    observe les vraies réponses TCP, l'état réel de SQLite et les vrais logs.
    """

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("GHOST TRANSACTION — Contrôle Manuel (Serveur TCP + Client + SQLite)")
        self.root.geometry("1200x905")
        self.root.configure(bg=BG)

        self.server_proc = None
        self.client = BankClient(timeout=10.0)
        self.trap_crash_var = tk.BooleanVar(value=False)

        self.bal_a = 1250.0
        self.bal_b = 780.0
        self.tx_count = 0
        self.srv_state = "OFFLINE"
        self.srv_color = RED

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_all_views()

    def _build_ui(self):
        top = tk.Frame(self.root, bg=BG, padx=26, pady=8)
        top.pack(fill="x")

        meta_row = tk.Frame(top, bg=BG)
        meta_row.pack(fill="x")
        tk.Label(meta_row, text="GHOST TRANSACTION   /   MODE MANUEL INTERACTIF",
                 fg=AMBER, bg=BG, font=("Consolas", 9, "bold")).pack(side="left")
        tk.Label(meta_row, text="TCP 127.0.0.1:5000   •   SQLite bank.db",
                 fg=MUTED, bg=BG, font=("Consolas", 9, "bold")).pack(side="right")

        title_row = tk.Frame(top, bg=BG)
        title_row.pack(fill="x", pady=(2, 0))
        left_title = tk.Frame(title_row, bg=BG)
        left_title.pack(side="left")
        tk.Label(left_title, text="GHOST TRANSACTION",
                 fg=ICE_BLUE, bg=BG, font=("Segoe UI", 24, "bold")).pack(anchor="w")
        tk.Label(left_title, text="Manipulations manuelles réelles : aucune simulation ni résultat prédéfini",
                 fg=MUTED, bg=BG, font=("Segoe UI", 10)).pack(anchor="w")

        self.status_badge = tk.Label(
            title_row, text="● SERVEUR ARRÊTÉ (OFFLINE)", fg=RED, bg=CARD_BG,
            font=("Consolas", 10, "bold"), padx=10, pady=4, bd=1, relief="solid"
        )
        self.status_badge.pack(side="right", pady=(8, 0))

        # Vue statique de l'architecture (reflet exact de SQLite + état serveur)
        self.canvas = tk.Canvas(self.root, width=1150, height=345, bg=BG, highlightthickness=0)
        self.canvas.pack(padx=25, pady=(0, 6))

        # Panneau de saisie manuelle (Client + Serveur)
        ctrl = tk.Frame(self.root, bg=CARD_BG, padx=14, pady=10,
                        highlightthickness=1, highlightbackground=CARD_BORDER)
        ctrl.pack(fill="x", padx=26, pady=(0, 8))

        # Ligne 1 : Contrôle manuel du Serveur TCP
        srv_row = tk.Frame(ctrl, bg=CARD_BG)
        srv_row.pack(fill="x", pady=(0, 8))
        tk.Label(srv_row, text="SERVEUR TCP :", fg=CYAN, bg=CARD_BG, font=("Consolas", 9, "bold")).pack(side="left", padx=(0, 8))
        self._btn(srv_row, "Démarrer Serveur", "#059669", self.start_server).pack(side="left", padx=3)
        self._btn(srv_row, "Arrêter Serveur (Ctrl+C)", "#DC2626", self.stop_server_manual).pack(side="left", padx=3)

        tk.Checkbutton(
            srv_row, text="Panne après commit :", variable=self.trap_crash_var,
            fg=AMBER, bg=CARD_BG, selectcolor=BG, activebackground=CARD_BG,
            font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(10, 2))
        self.trap_partial_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            srv_row, text="Panne partielle (A débité, B non crédité) sur ID :", variable=self.trap_partial_var,
            fg=RED, bg=CARD_BG, selectcolor=BG, activebackground=CARD_BG,
            font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(6, 4))
        self.crash_id_var = tk.StringVar(value="TX-0842")
        tk.Entry(srv_row, textvariable=self.crash_id_var, width=9, bg=BG, fg="white",
                 insertbackground="white", font=("Consolas", 9)).pack(side="left", padx=(0, 8))

        self.slow_mode_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            srv_row, text="Délai 4s (pour couper en cours)", variable=self.slow_mode_var,
            fg=CYAN, bg=CARD_BG, selectcolor=BG, activebackground=CARD_BG,
            font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(6, 4))

        self._btn(srv_row, "Audit Contrôleur", "#475569", self.action_audit).pack(side="right", padx=3)
        self._btn(srv_row, "Réinitialiser Base (A=1250, B=780)", "#991B1B", self.action_reset).pack(side="right", padx=3)

        # Ligne 2 : Saisie manuelle d'une demande client
        cli_row = tk.Frame(ctrl, bg=CARD_BG)
        cli_row.pack(fill="x")
        tk.Label(cli_row, text="CLIENT TCP  :", fg=AMBER, bg=CARD_BG, font=("Consolas", 9, "bold")).pack(side="left", padx=(0, 8))

        tk.Label(cli_row, text="ID:", fg=ICE_BLUE, bg=CARD_BG, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.tx_id_var = tk.StringVar(value="")
        tk.Entry(cli_row, textvariable=self.tx_id_var, width=12, bg=BG, fg="white",
                 insertbackground="white", font=("Consolas", 9)).pack(side="left", padx=(3, 10))

        tk.Label(cli_row, text="Source:", fg=ICE_BLUE, bg=CARD_BG, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.src_var = tk.StringVar(value="")
        tk.Entry(cli_row, textvariable=self.src_var, width=5, bg=BG, fg="white",
                 insertbackground="white", font=("Consolas", 9)).pack(side="left", padx=(3, 10))

        tk.Label(cli_row, text="Destination:", fg=ICE_BLUE, bg=CARD_BG, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.dst_var = tk.StringVar(value="")
        tk.Entry(cli_row, textvariable=self.dst_var, width=5, bg=BG, fg="white",
                 insertbackground="white", font=("Consolas", 9)).pack(side="left", padx=(3, 10))

        tk.Label(cli_row, text="Montant (DT):", fg=ICE_BLUE, bg=CARD_BG, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.amt_var = tk.StringVar(value="")
        tk.Entry(cli_row, textvariable=self.amt_var, width=8, bg=BG, fg="white",
                 insertbackground="white", font=("Consolas", 9)).pack(side="left", padx=(3, 12))

        self._btn(cli_row, "Envoyer Virement (TCP)", "#0284C7", self.action_send_manual).pack(side="left", padx=3)
        self._btn(cli_row, "Consulter Soldes (SQLite)", "#0D9488", self.action_query_accounts).pack(side="left", padx=3)

        # Ligne 3 : Un seul bouton pour exécuter les 5 tests obligatoires l'un après l'autre
        tests_row = tk.Frame(ctrl, bg=CARD_BG)
        tests_row.pack(fill="x", pady=(8, 0))
        self._btn(tests_row, "▶ Exécuter tous les tests (1 à 5)", "#0284C7", self.run_all_tests).pack(side="left", padx=3)

        # Zone basse : Réponses Client à gauche | Vrai journal serveur (logs/transactions.log) à droite
        logs_pane = tk.Frame(self.root, bg=BG, padx=26)
        logs_pane.pack(fill="both", expand=True, pady=(0, 12))

        left_box = tk.Frame(logs_pane, bg=CARD_BG, padx=8, pady=6,
                            highlightthickness=1, highlightbackground=CARD_BORDER)
        left_box.pack(side="left", expand=True, fill="both", padx=(0, 6))
        tk.Label(left_box, text="RÉPONSES RÉELLES DU SERVEUR AU CLIENT", fg=CYAN, bg=CARD_BG,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        self.client_log = tk.Text(left_box, height=11, bg="#050A14", fg=ICE_BLUE,
                                  font=("Consolas", 9), bd=0)
        self.client_log.pack(fill="both", expand=True, pady=(4, 0))

        right_box = tk.Frame(logs_pane, bg=CARD_BG, padx=8, pady=6,
                             highlightthickness=1, highlightbackground=CARD_BORDER)
        right_box.pack(side="left", expand=True, fill="both", padx=(6, 0))
        tk.Label(right_box, text="JOURNAL RÉEL DU SERVEUR (logs/transactions.log)", fg=GREEN, bg=CARD_BG,
                 font=("Consolas", 9, "bold")).pack(anchor="w")
        self.server_log = tk.Text(right_box, height=11, bg="#050A14", fg="#86EFAC",
                                  font=("Consolas", 9), bd=0)
        self.server_log.pack(fill="both", expand=True, pady=(4, 0))

        self.draw_scene()

    def _btn(self, parent, text, bg, cmd):
        return tk.Button(
            parent, text=text, bg=bg, fg="white", activebackground=bg, activeforeground="white",
            font=("Segoe UI", 9, "bold"), padx=10, pady=4, bd=0, cursor="hand2", command=cmd
        )

    def draw_scene(self):
        c = self.canvas
        c.delete("all")
        ox, oy = 575, 185

        ax, az = -5.5, 5.5
        bx, bz = 5.5, -5.5
        dbx, dbz = 3.0, 1.8

        plat_pts = [
            iso(-8.2, -1.25, 2.2, ox, oy),
            iso(2.5, -1.25, -8.5, ox, oy),
            iso(8.5, -1.25, -7.2, ox, oy),
            iso(8.5, -1.25, -1.5, ox, oy),
            iso(4.8, -1.25, 4.2, ox, oy),
            iso(-3.2, -1.25, 8.2, ox, oy),
            iso(-8.2, -1.25, 6.8, ox, oy),
        ]
        c.create_polygon(*[v for pt in plat_pts for v in pt], fill="#091326", outline="#1E3A5F", width=2)

        # Liaisons réseau
        c.create_line(*iso(ax + 1.2, -1.22, az - 1.2, ox, oy), *iso(-1.3, -1.22, 1.3, ox, oy), fill=CYAN, width=3, arrow="last")
        c.create_line(*iso(1.3, -1.22, -1.3, ox, oy), *iso(bx - 1.2, -1.22, bz + 1.2, ox, oy), fill=CYAN, width=3, arrow="last")
        c.create_line(*iso(0.8, -1.22, 0.8, ox, oy), *iso(dbx - 0.8, -1.22, dbz - 0.4, ox, oy), fill=VIOLET, width=3, arrow="last")

        # Poste A
        draw_iso_box(c, ax, -1.08, az, 2.1, 0.22, 1.7, "#1E293B", "#0F172A", "#16243E", "#2C4C7A", ox, oy)
        draw_iso_box(c, ax - 0.25, -0.15, az - 0.25, 1.7, 1.25, 0.22, "#38BDF8", "#0F2942", "#164E63", CYAN, ox, oy)
        scr_a = iso(ax - 0.25, -0.12, az - 0.08, ox, oy)
        c.create_text(scr_a[0] + 6, scr_a[1] - 12, text="COMPTE A", fill=CYAN, font=("Consolas", 8, "bold"))
        c.create_text(scr_a[0] + 6, scr_a[1] + 5, text=f"{self.bal_a:g} DT", fill="white", font=("Segoe UI", 11, "bold"))

        # Serveur Central
        draw_iso_box(c, 0.0, -1.08, 0.0, 2.4, 0.22, 2.4, "#1E293B", "#0F172A", "#16243E", "#2C4C7A", ox, oy)
        for blade in range(4):
            by = -0.62 + blade * 0.66
            draw_iso_box(c, 0.0, by, 0.0, 1.85, 0.52, 1.85, "#1E3A5F", "#0D1B30", "#13294B", self.srv_color, ox, oy)

        # Pile SQLite
        draw_iso_box(c, dbx, -1.10, dbz, 1.7, 0.16, 1.7, "#2E1065", "#1E1B4B", "#170B3B", VIOLET, ox, oy)
        draw_iso_cylinder_stack(c, dbx, -0.95, dbz, 0.65, 0.18, 3, "#A855F7", "#581C87", "#E9D5FF", ox, oy)

        # Poste B
        draw_iso_box(c, bx, -1.08, bz, 2.1, 0.22, 1.7, "#1E293B", "#0F172A", "#16243E", "#2C4C7A", ox, oy)
        draw_iso_box(c, bx - 0.25, -0.15, bz - 0.25, 1.7, 1.25, 0.22, "#10B981", "#064E3B", "#0F2942", GREEN, ox, oy)
        scr_b = iso(bx - 0.25, -0.12, bz - 0.08, ox, oy)
        c.create_text(scr_b[0] + 6, scr_b[1] - 12, text="COMPTE B", fill=CYAN, font=("Consolas", 8, "bold"))
        c.create_text(scr_b[0] + 6, scr_b[1] + 5, text=f"{self.bal_b:g} DT", fill="white", font=("Segoe UI", 11, "bold"))

        # Légendes
        la = iso(ax - 0.3, 0.70, az - 0.3, ox, oy)
        c.create_text(la[0] - 15, la[1] - 48, text="CLIENT A (Source)", fill=AMBER, font=("Consolas", 9, "bold"), anchor="w")
        c.create_text(la[0] - 15, la[1] - 30, text=f"Solde SQLite : {self.bal_a:.2f} DT", fill="white", font=("Segoe UI", 11, "bold"), anchor="w")

        ls = iso(0.9, 1.50, -0.3, ox, oy)
        c.create_text(ls[0] + 35, ls[1] - 32, text="SERVEUR TCP", fill=CYAN, font=("Consolas", 9, "bold"), anchor="w")
        c.create_text(ls[0] + 35, ls[1] - 14, text=f"État : {self.srv_state}", fill=self.srv_color, font=("Segoe UI", 11, "bold"), anchor="w")

        lb = iso(bx - 0.3, 0.70, bz - 0.3, ox, oy)
        c.create_text(lb[0] - 15, lb[1] - 48, text="CLIENT B (Destinataire)", fill=GREEN, font=("Consolas", 9, "bold"), anchor="w")
        c.create_text(lb[0] - 15, lb[1] - 30, text=f"Solde SQLite : {self.bal_b:.2f} DT", fill="white", font=("Segoe UI", 11, "bold"), anchor="w")

        ldb = iso(dbx + 0.7, -0.4, dbz + 0.7, ox, oy)
        c.create_text(ldb[0] + 45, ldb[1] + 5, text="BASE SQLite (bank.db)", fill=VIOLET_LIGHT, font=("Consolas", 9, "bold"), anchor="w")
        c.create_text(ldb[0] + 45, ldb[1] + 23, text=f"Transactions : {self.tx_count} | Total : {self.bal_a + self.bal_b:.2f} DT", fill="white", font=("Consolas", 9), anchor="w")

    def log_client(self, text: str):
        self.client_log.insert("end", text + "\n")
        self.client_log.see("end")

    def refresh_all_views(self):
        # 1. État réel du processus serveur
        alive = self.server_proc is not None and self.server_proc.poll() is None
        if not alive:
            self.srv_state = "OFFLINE"
            self.srv_color = RED
            self.status_badge.configure(text="● SERVEUR ARRÊTÉ (OFFLINE)", fg=RED)

        # 2. Vrais soldes depuis database/bank.db
        if DEFAULT_DB_PATH.exists():
            try:
                accs = get_all_accounts(DEFAULT_DB_PATH)
                self.bal_a = accs.get("A", 1250.0)
                self.bal_b = accs.get("B", 780.0)
                conn = sqlite3.connect(str(DEFAULT_DB_PATH))
                self.tx_count = conn.execute("SELECT COUNT(*) FROM transactions;").fetchone()[0]
                conn.close()
            except Exception:
                pass
        else:
            self.bal_a = 1250.0
            self.bal_b = 780.0
            self.tx_count = 0

        # 3. Vrai journal logs/transactions.log
        log_path = BASE_DIR / "logs" / "transactions.log"
        if log_path.exists():
            try:
                self.server_log.delete("1.0", "end")
                self.server_log.insert("end", log_path.read_text(encoding="utf-8"))
                self.server_log.see("end")
            except Exception:
                pass
        else:
            self.server_log.delete("1.0", "end")

        self.draw_scene()

    def start_server(self):
        self.stop_server()
        cmd = [sys.executable, str(BASE_DIR / "server" / "server.py")]
        crash_id = self.crash_id_var.get().strip()
        if self.trap_partial_var.get() and crash_id:
            cmd += ["--crash-partial", crash_id]
        elif self.trap_crash_var.get() and crash_id:
            cmd += ["--crash-after-commit", crash_id]
        if self.slow_mode_var.get():
            cmd += ["--slow-sec", "4"]

        self.server_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            try:
                with socket.create_connection(("127.0.0.1", 5000), timeout=0.3):
                    if self.trap_partial_var.get() and crash_id:
                        self.srv_state = f"PARTIAL TRAP ({crash_id})"
                        self.srv_color = RED
                        self.status_badge.configure(text=f"● EN LIGNE (Panne partielle sur {crash_id})", fg=RED)
                    elif self.trap_crash_var.get() and crash_id:
                        self.srv_state = f"PIÉGÉ ({crash_id})"
                        self.srv_color = AMBER
                        self.status_badge.configure(text=f"● EN LIGNE (Piégé sur {crash_id})", fg=AMBER)
                    else:
                        self.srv_state = "ONLINE"
                        self.srv_color = GREEN
                        self.status_badge.configure(text="● SERVEUR EN LIGNE (127.0.0.1:5000)", fg=GREEN)
                    self.refresh_all_views()
                    return
            except OSError:
                time.sleep(0.1)
        messagebox.showerror("Erreur", "Impossible de démarrer le serveur sur le port 5000.")

    def stop_server(self):
        if self.server_proc and self.server_proc.poll() is None:
            self.server_proc.terminate()
            try:
                self.server_proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.server_proc.kill()

    def stop_server_manual(self):
        if self.server_proc and self.server_proc.poll() is None:
            self.server_proc.kill()
            self.server_proc.wait(timeout=2)
        self.log_client("[Serveur] Arrêt manuel brutal effectué !")
        self.refresh_all_views()

    def action_send_manual(self):
        tx_id = self.tx_id_var.get().strip()
        src = self.src_var.get().strip().upper()
        dst = self.dst_var.get().strip().upper()
        amt_str = self.amt_var.get().strip()

        if not tx_id or not src or not dst or not amt_str:
            messagebox.showwarning("Champs requis", "Veuillez saisir vous-même l'ID, la Source, la Destination et le Montant.")
            return
        try:
            amt = float(amt_str)
        except ValueError:
            messagebox.showerror("Montant invalide", "Le montant doit être un nombre.")
            return

        self.log_client(f">>> Envoi : id={tx_id}, {src} -> {dst}, montant={amt:g} DT")
        # Rafraîchit la vue pendant le délai de 4s pour montrer A débité avant B
        if self.slow_mode_var.get():
            self.root.after(700, self.refresh_all_views)

        def worker():
            try:
                resp = self.client.send_transfer(tx_id, src, dst, amt)
                self.root.after(0, lambda: self.log_client(f"<<< Réponse : {resp}"))
            except Exception as exc:
                self.root.after(0, lambda: self.log_client(f"<<< ERREUR / AUCUNE RÉPONSE : {exc}"))
            finally:
                self.root.after(0, self.refresh_all_views)

        threading.Thread(target=worker, daemon=True).start()

    def action_query_accounts(self):
        def worker():
            try:
                resp = self.client.get_accounts()
                self.root.after(0, lambda: self.log_client(f"<<< Soldes SQLite : {resp}"))
            except Exception as exc:
                self.root.after(0, lambda: self.log_client(f"<<< Serveur injoignable : {exc}"))
            finally:
                self.root.after(0, self.refresh_all_views)

        threading.Thread(target=worker, daemon=True).start()

    def action_audit(self):
        rep = audit_system()
        verdict = "VALIDE" if rep["valid"] else "ÉCHEC"
        msg = (
            f"VERDICT : [{verdict}]\n"
            f"Transactions validées : {rep['committed_transactions']}\n"
            f"Transactions refusées : {rep['rejected_transactions']}\n"
            f"Conflits bloqués      : {rep['conflicts_blocked']}\n"
            f"Pannes récupérées     : {rep['no_response_recovered']}\n"
            f"Soldes en base SQLite : {rep['db_balances']}\n"
            f"Total conservé        : {rep['final_total']} DT (Initial = {rep['initial_total']} DT)"
        )
        self.log_client(f"[Audit] VERDICT={verdict} | Soldes={rep['db_balances']}")
        messagebox.showinfo("Rapport du Contrôleur Indépendant", msg)

    def _reset_db_sync(self):
        self.stop_server()
        for pattern in ("bank.db", "bank.db-wal", "bank.db-shm"):
            p = BASE_DIR / "database" / pattern
            if p.exists():
                p.unlink()
        for log_name in ("client_history.jsonl", "transactions.log"):
            p = BASE_DIR / "logs" / log_name
            if p.exists():
                try:
                    p.unlink()
                except PermissionError:
                    p.write_text("", encoding="utf-8")
        self.root.after(0, lambda: self.trap_crash_var.set(False))
        self.root.after(0, lambda: self.trap_partial_var.set(False))
        self.root.after(0, lambda: self.client_log.delete("1.0", "end"))

    def _start_server_sync(self, crash_tx=None):
        self.stop_server()
        cmd = [sys.executable, str(BASE_DIR / "server" / "server.py")]
        if crash_tx:
            cmd += ["--crash-after-commit", crash_tx]
        self.server_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            try:
                with socket.create_connection(("127.0.0.1", 5000), timeout=0.3):
                    self.root.after(0, self.refresh_all_views)
                    return True
            except OSError:
                time.sleep(0.1)
        return False

    def run_all_tests(self):
        """Exécute séquentiellement les 5 tests obligatoires puis l'audit final."""
        def worker():
            # TEST 1
            self._reset_db_sync()
            self._start_server_sync(None)
            self.root.after(0, lambda: self.log_client("=== TEST 1 : Virement normal TX-0842 (A -> B, 250 DT) ==="))
            r1 = self.client.send_transfer("TX-0842", "A", "B", 250.0)
            self.root.after(0, lambda: self.log_client(f"<<< {r1}"))
            self.root.after(0, self.refresh_all_views)
            time.sleep(1.0)

            # TEST 2
            self.root.after(0, lambda: self.log_client("\n=== TEST 2 : Doublon TX-0842 (relance identique 250 DT) ==="))
            r2 = self.client.send_transfer("TX-0842", "A", "B", 250.0)
            self.root.after(0, lambda: self.log_client(f"<<< Replay : {r2}"))
            self.root.after(0, self.refresh_all_views)
            time.sleep(1.0)

            # TEST 3
            self.root.after(0, lambda: self.log_client("\n=== TEST 3 : Conflit TX-0842 (réutilisation avec 400 DT) ==="))
            r3 = self.client.send_transfer("TX-0842", "A", "B", 400.0)
            self.root.after(0, lambda: self.log_client(f"<<< Conflit : {r3}"))
            self.root.after(0, self.refresh_all_views)
            time.sleep(1.0)

            # TEST 4
            self._reset_db_sync()
            self._start_server_sync("TX-0842")
            self.root.after(0, lambda: self.log_client("\n=== TEST 4 : Panne serveur après commit TX-0842 + Reprise ==="))
            try:
                self.client.send_transfer("TX-0842", "A", "B", 250.0)
            except Exception as exc:
                self.root.after(0, lambda: self.log_client(f"<<< Panne simulée : {exc}"))
            if self.server_proc:
                self.server_proc.wait(timeout=5)
            self.root.after(0, self.refresh_all_views)
            time.sleep(1.0)
            self._start_server_sync(None)
            r4 = self.client.send_transfer("TX-0842", "A", "B", 250.0)
            self.root.after(0, lambda: self.log_client(f"<<< Relance après reprise : {r4}"))
            self.root.after(0, self.refresh_all_views)
            time.sleep(1.0)

            # TEST 5
            self._reset_db_sync()
            self._start_server_sync(None)
            self.root.after(0, lambda: self.log_client("\n=== TEST 5 : Concurrence simultanée (800 DT vs 600 DT sur A=1250 DT) ==="))
            results = {}
            barrier = threading.Barrier(2)

            def send_one(tx_id, amt):
                barrier.wait()
                results[tx_id] = self.client.send_transfer(tx_id, "A", "B", amt)

            t1 = threading.Thread(target=send_one, args=("TX-CONC-1", 800.0))
            t2 = threading.Thread(target=send_one, args=("TX-CONC-2", 600.0))
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            self.root.after(0, lambda: self.log_client(f"<<< TX-CONC-1 (800 DT) : {results['TX-CONC-1']}"))
            self.root.after(0, lambda: self.log_client(f"<<< TX-CONC-2 (600 DT) : {results['TX-CONC-2']}"))
            self.root.after(0, self.refresh_all_views)
            time.sleep(0.5)

            # Audit final
            rep = audit_system()
            verdict = "VALIDE" if rep["valid"] else "ÉCHEC"
            self.root.after(0, lambda: self.log_client(f"\n=== AUDIT FINAL : [{verdict}] Total={rep['final_total']} DT ==="))

        threading.Thread(target=worker, daemon=True).start()

    def action_reset(self):
        self.stop_server()
        for pattern in ("bank.db", "bank.db-wal", "bank.db-shm"):
            p = BASE_DIR / "database" / pattern
            if p.exists():
                p.unlink()
        for log_name in ("client_history.jsonl", "transactions.log"):
            p = BASE_DIR / "logs" / log_name
            if p.exists():
                try:
                    p.unlink()
                except PermissionError:
                    p.write_text("", encoding="utf-8")
        self.trap_crash_var.set(False)
        self.trap_partial_var.set(False)
        self.client_log.delete("1.0", "end")
        self.refresh_all_views()

    def on_close(self):
        self.stop_server()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = GhostManualApp(root)
    root.mainloop()
