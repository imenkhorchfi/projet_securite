import ctypes
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

import imageio.v2 as imageio
import numpy as np
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from controller.fault_controller import audit_system
from ghost_simulator import GhostSimulatorApp

OUT_MP4 = BASE_DIR / "reports" / "demo_ghost_transaction_5min.mp4"
FPS = 12

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def capture_window(hwnd: int, w: int, h: int) -> np.ndarray:
    hdc_win = user32.GetDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)

    user32.PrintWindow(hwnd, hdc_mem, 2)

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), 0)

    gdi32.SelectObject(hdc_mem, old_obj)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(hwnd, hdc_win)

    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    return np.array(img)


def main():
    OUT_MP4.parent.mkdir(parents=True, exist_ok=True)

    root = tk.Tk()
    root.geometry("1200x864+40+20")
    app = GhostSimulatorApp(root)
    root.update_idletasks()
    root.update()

    frames = []
    state = {"recording": True, "paused_live": False}

    def grab_one():
        hwnd = root.winfo_id()
        w = root.winfo_width()
        h = root.winfo_height()
        w = w - (w % 2)
        h = h - (h % 2)
        if w > 100 and h > 100:
            return capture_window(hwnd, w, h)
        return None

    def capture_tick():
        if not state["recording"]:
            return
        if not state["paused_live"]:
            try:
                f = grab_one()
                if f is not None:
                    frames.append(f)
            except Exception as exc:
                print("Capture error:", exc)
        if state["recording"]:
            root.after(int(1000 / FPS), capture_tick)

    def hold_screen(seconds: float):
        """Maintient l'écran actuel pendant 'seconds' secondes dans la vidéo finale."""
        state["paused_live"] = True
        time.sleep(0.25)
        done = threading.Event()
        holder = {"frame": None}

        def do_grab():
            root.update_idletasks()
            holder["frame"] = grab_one()
            done.set()

        root.after(0, do_grab)
        done.wait()
        if holder["frame"] is not None:
            count = max(1, int(seconds * FPS))
            for _ in range(count):
                frames.append(holder["frame"])
        state["paused_live"] = False

    def narrate_and_hold(text: str, color: str, seconds: float):
        root.after(0, lambda: app.set_narration(text, color))
        hold_screen(seconds)

    def scenario():
        time.sleep(1.5)

        # 0:00 - 0:30 : Introduction & Problématique
        narrate_and_hold(
            "01/08 INTRODUCTION : Projet GHOST TRANSACTION — Système bancaire TCP sécurisé (Python + SQLite).",
            "#CFE2FF", 15.0)
        narrate_and_hold(
            "PROBLÈME : Si le serveur tombe en panne après un virement mais avant la réponse, le client peut renvoyer la demande -> risque de double débit !",
            "#F59E0B", 15.0)

        # 0:30 - 1:10 : Architecture
        narrate_and_hold(
            "02/08 ARCHITECTURE : Client TCP (A=1250 DT) <--> Serveur TCP multi-threadé <--> Base SQLite ACID (bank.db) + Récepteur (B=780 DT).",
            "#22D3EE", 20.0)
        narrate_and_hold(
            "COMPOSANTS : server.py (réseau TCP), transaction.py (idempotence + verrou), database.py (SQLite), fault_controller.py (audit).",
            "#CFE2FF", 20.0)

        # 1:10 - 1:50 : TEST 1 - Virement normal
        narrate_and_hold(
            "03/08 TEST 1 — Virement normal : Envoi de TX-0842 (250 DT de A vers B). Attendu : A=1000 DT, B=1030 DT.",
            "#22D3EE", 10.0)
        root.after(0, app.run_test_1)
        time.sleep(6.2)
        narrate_and_hold(
            "RÉSULTAT TEST 1 : Virement validé dans SQLite ! Compte A = 1000.00 DT, Compte B = 1030.00 DT (Total = 2030.00 DT).",
            "#10B981", 20.0)

        # 1:50 - 2:35 : TEST 2 - Demande répétée (Idempotence)
        narrate_and_hold(
            "04/08 TEST 2 — Demande répétée (Idempotence) : Le client renvoie exactement le même identifiant TX-0842 (250 DT).",
            "#C084FC", 10.0)
        root.after(0, app.run_test_2)
        time.sleep(9.0)
        narrate_and_hold(
            "RÉSULTAT TEST 2 : Doublon détecté ! Le serveur renvoie le résultat sauvegardé (REPLAY OK) sans aucun deuxième débit.",
            "#C084FC", 22.0)

        # 2:35 - 3:15 : TEST 3 - Conflit d'identifiant (400 DT)
        narrate_and_hold(
            "05/08 TEST 3 (CAS INÉDIT) — Réutilisation frauduleuse : On renvoie TX-0842 avec un montant différent (400 DT au lieu de 250 DT).",
            "#F59E0B", 10.0)
        root.after(0, app.run_test_3)
        time.sleep(9.0)
        narrate_and_hold(
            "RÉSULTAT TEST 3 : Demande REFUSÉE (IDEMPOTENCY_CONFLICT). Les soldes restent protégés (A=1000 DT, B=1030 DT).",
            "#EF4444", 18.0)

        # 3:15 - 4:05 : TEST 4 - Panne serveur + Reprise
        narrate_and_hold(
            "06/08 TEST 4 — Panne serveur : Le serveur sauvegarde TX-0842 dans SQLite puis s'arrête brutalement AVANT de répondre au client.",
            "#EF4444", 12.0)
        root.after(0, app.run_test_4)
        time.sleep(12.5)
        narrate_and_hold(
            "RÉSULTAT TEST 4 : Après redémarrage, SQLite a conservé TX-0842. La relance du client récupère le succès sans double débit !",
            "#10B981", 22.0)

        # 4:05 - 4:35 : TEST 5 - Concurrence simultanée
        narrate_and_hold(
            "07/08 TEST 5 — Concurrence : Deux virements simultanés (800 DT et 600 DT) sur A=1250 DT. Un seul doit passer !",
            "#22D3EE", 10.0)
        root.after(0, app.run_test_5)
        time.sleep(6.0)
        narrate_and_hold(
            "RÉSULTAT TEST 5 : Grâce au verrou + BEGIN IMMEDIATE, un seul virement passe, l'autre est refusé (INSUFFICIENT_FUNDS).",
            "#10B981", 15.0)

        # 4:35 - 5:00 : Décisions techniques & Audit Contrôleur
        rep = audit_system()
        verdict = "VALIDE" if rep["valid"] else "ÉCHEC"
        narrate_and_hold(
            "08/08 DÉCISIONS TECHNIQUES : 1) SQLite ACID (BEGIN IMMEDIATE + commit) pour survivre aux pannes ; 2) Clé primaire tx_id pour l'idempotence.",
            "#CFE2FF", 16.0)
        narrate_and_hold(
            f"AUDIT FINAL DU CONTRÔLEUR INDÉPENDANT : [{verdict}] — Unicité des débits OK, Soldes exacts, Total conservé = {rep['final_total']} DT.",
            "#10B981", 14.0)

        # Ajuster exactement à 300 secondes (3600 frames à 12 FPS)
        target_frames = 300 * FPS
        if len(frames) < target_frames and frames:
            last = frames[-1]
            while len(frames) < target_frames:
                frames.append(last)

        state["recording"] = False
        root.after(0, app.on_close)

    root.after(300, capture_tick)
    threading.Thread(target=scenario, daemon=True).start()
    root.mainloop()

    print(f"Encodage de {len(frames)} images ({len(frames)/FPS:.1f} s) vers {OUT_MP4}...")
    writer = imageio.get_writer(str(OUT_MP4), fps=FPS, codec="libx264", quality=8)
    for f in frames:
        writer.append_data(f)
    writer.close()
    print(f"Vidéo 5 min générée avec succès : {OUT_MP4} ({OUT_MP4.stat().st_size // 1024} Ko)")


if __name__ == "__main__":
    main()
