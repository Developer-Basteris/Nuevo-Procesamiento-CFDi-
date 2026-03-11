import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from pathlib import Path
import subprocess
import threading
import sys
import os

SCRIPTS = {
    "unzip": "prepare_input_unzip.py",
    "scan": "scanner_sqlite.py",
    "export": "export_query.py",
    "conceptos": "extract_conceptos_impuestos.py",
    "pagos": "extract_pagos20.py",  # opcional
    # NUEVOS
    "consolidacion": "consolidacion_info.py",
    "filtros": "filtros.py",
}

# --- Blindaje de encoding para subprocesos desde GUI (pythonw) ---
BASE_ENV = os.environ.copy()
BASE_ENV["PYTHONUTF8"] = "1"
BASE_ENV["PYTHONIOENCODING"] = "utf-8"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CFDI Scanner - Flujo de Trabajo")
        self.geometry("900x520")

        # Por defecto: carpeta del motor (pueden elegir proyecto con botón)
        self.project_dir = tk.StringVar(value=str(Path(".").resolve()))

        top = tk.Frame(self)
        top.pack(fill="x", padx=10, pady=10)

        tk.Label(top, text="Carpeta de proyecto:").pack(side="left")
        self.project_entry = tk.Entry(top, textvariable=self.project_dir, width=80)
        self.project_entry.pack(side="left", padx=8)

        tk.Button(top, text="Elegir...", command=self.pick_project).pack(side="left")

        # Botones principales
        btns = tk.Frame(self)
        btns.pack(fill="x", padx=10, pady=(0, 10))

        tk.Button(
            btns,
            text="0) Crear Proyecto (Plantilla)",
            command=self.create_project_template
        ).pack(side="left", padx=5)

        tk.Button(btns, text="Paso 1: Descomprimir ZIPs", command=lambda: self.run_step("unzip")).pack(side="left", padx=5)
        tk.Button(btns, text="Paso 2: Scanner (SQLite)", command=lambda: self.run_step("scan")).pack(side="left", padx=5)
        tk.Button(btns, text="Paso 3: Export PR<->PR", command=lambda: self.run_step("export")).pack(side="left", padx=5)
        tk.Button(btns, text="Paso 4: Extraer Conceptos/Impuestos", command=lambda: self.run_step("conceptos")).pack(side="left", padx=5)

        btns_mid = tk.Frame(self)
        btns_mid.pack(fill="x", padx=10, pady=(0, 10))

        tk.Button(btns_mid, text="Paso 5: Consolidación Info", command=lambda: self.run_step("consolidacion")).pack(side="left", padx=5)
        tk.Button(btns_mid, text="Paso 6: Filtros", command=lambda: self.run_step("filtros")).pack(side="left", padx=5)
        tk.Button(btns_mid, text="Paso 7: Extraer Pagos 2.0", command=lambda: self.run_step("pagos")).pack(side="left", padx=5)

        btns2 = tk.Frame(self)
        btns2.pack(fill="x", padx=10, pady=(0, 10))
        tk.Button(btns2, text="Run All (1->6)", command=self.run_all).pack(side="left", padx=5)
        tk.Button(btns2, text="Abrir output/", command=self.open_output).pack(side="left", padx=5)
        tk.Button(btns2, text="Limpiar log", command=self.clear_log).pack(side="left", padx=5)

        log_frame = tk.Frame(self)
        log_frame.pack(fill="both", expand=True, padx=10, pady=10)

        self.log = tk.Text(log_frame, wrap="word")
        self.log.pack(side="left", fill="both", expand=True)

        scroll = tk.Scrollbar(log_frame, command=self.log.yview)
        scroll.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=scroll.set)

        self.write("Listo. Elige una carpeta de proyecto y corre los pasos.\n")

    # -------------------------
    # Utilidades GUI
    # -------------------------
    def write(self, s: str):
        # Tkinter no es thread-safe: agendamos la escritura en el hilo de UI
        def _do():
            self.log.insert("end", s)
            self.log.see("end")
        self.after(0, _do)

    def clear_log(self):
        self.log.delete("1.0", "end")

    def pick_project(self):
        d = filedialog.askdirectory(title="Selecciona carpeta de proyecto")
        if d:
            self.project_dir.set(str(Path(d).resolve()))
            self.write(f"\nProyecto seleccionado: {self.project_dir.get()}\n")

    # -------------------------
    # Crear estructura de proyecto
    # -------------------------
    def create_project_template(self):
        base_dir = filedialog.askdirectory(
            title="Selecciona la carpeta BASE (ej. C:\\CFDI_Proyectos)"
        )
        if not base_dir:
            self.write("Plantilla: cancelado (no se seleccionó carpeta base).\n")
            return

        project_name = simpledialog.askstring(
            "Nombre del proyecto",
            "Escribe el nombre del proyecto (ej. Cliente_A_2024):"
        )
        if not project_name:
            self.write("Plantilla: cancelado (no se escribió nombre).\n")
            return

        project_name = project_name.strip().strip("\\/")

        project_path = Path(base_dir) / project_name
        input_path = project_path / "input"
        output_path = project_path / "output"
        metadata_path = project_path / "metadata"
        rp_file = project_path / "rfcs_relatedparties.txt"
        readme_file = project_path / "README.txt"

        if project_path.exists():
            messagebox.showerror("Ya existe", f"El proyecto ya existe:\n{project_path}")
            self.write(f"Plantilla: ya existe -> {project_path}\n")
            return

        input_path.mkdir(parents=True, exist_ok=True)
        output_path.mkdir(parents=True, exist_ok=True)
        metadata_path.mkdir(parents=True, exist_ok=True)

        rp_file.write_text(
            "Pega aquí los RFCs de partes relacionadas, UNO por línea\n"
            "Ejemplo:\n"
            "ABC010101AAA\n"
            "XYZ020202BBB\n",
            encoding="utf-8"
        )

        readme_file.write_text(
            "CFDI Scanner - Proyecto\n\n"
            "Estructura:\n"
            "- input: aquí van los ZIP/XML a procesar\n"
            "- output: aquí se generan SQLite y exports\n"
            "- metadata: aquí van los ZIP/TXT de metadata (status/cancelados/etc)\n"
            "- rfcs_relatedparties.txt: RFCs PR, uno por línea\n\n"
            "Flujo sugerido:\n"
            "1) Descomprimir\n"
            "2) Scanner SQLite\n"
            "3) Export PR<->PR\n"
            "4) Conceptos/Impuestos\n"
            "5) Consolidación info (CSVs + TXT metadata)\n"
            "6) Filtros (Aceptados/Eliminados)\n"
            "7) Pagos (opcional)\n",
            encoding="utf-8"
        )

        self.project_dir.set(str(project_path.resolve()))
        self.write(f"\n✅ Proyecto creado y seleccionado: {project_path}\n")
        messagebox.showinfo("Listo", f"Proyecto creado:\n{project_path}\n\nSe seleccionó como carpeta activa.")

    def open_output(self):
        out_dir = Path(self.project_dir.get()) / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            subprocess.run(["explorer", str(out_dir)])
        else:
            messagebox.showinfo("Info", f"Output: {out_dir}")

    # -------------------------
    # Ejecución de scripts
    # -------------------------
    def script_path(self, key: str) -> Path:
        # scripts se asumen junto a gui_app.py (carpeta del motor)
        p = Path(SCRIPTS[key])
        return p.resolve()

    def run_step(self, key: str):
        script = self.script_path(key)
        if not script.exists():
            messagebox.showerror(
                "Error",
                f"No encuentro el script: {script.name}\nColócalo junto a gui_app.py"
            )
            return

        project = self.project_dir.get().strip()
        if not project:
            messagebox.showerror("Error", "Selecciona carpeta de proyecto.")
            return

        cmd = [sys.executable, str(script), "--project", project]

        # Si es filtros, pedir FY y pasarlo como argumento
        if key == "filtros":
            fy = simpledialog.askstring("Año Fiscal", "Ingresa el año fiscal (ej. 2025):")
            if not fy:
                self.write("Paso 6 (Filtros) cancelado: no se ingresó FY.\n")
                return
            fy = fy.strip()
            if not (len(fy) == 4 and fy.isdigit() and fy.startswith("202")):
                messagebox.showerror("FY inválido", "Ingresa un año válido (4 dígitos, empieza con 202). Ej: 2025")
                return
            cmd += ["--fy", fy]
            
        self.write(f"\n>>> Ejecutando: {' '.join(cmd)}\n")

        t = threading.Thread(target=self._run_cmd_stream, args=(cmd,), daemon=True)
        t.start()

    def _run_cmd_stream(self, cmd):
        try:
            p = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=BASE_ENV,
            )
            assert p.stdout is not None
            for line in p.stdout:
                self.write(line)
            rc = p.wait()
            self.write(f"--- terminado (code={rc}) ---\n")
        except Exception as e:
            self.write(f"ERROR ejecutando comando: {e}\n")

    def run_all(self):
        steps = ["unzip", "scan", "export", "conceptos","consolidacion","filtros"]

        def runner():
            project = self.project_dir.get().strip()
            if not project:
                self.write("Selecciona carpeta de proyecto antes de Run All.\n")
                return

            # Pedir FY una sola vez (para usarlo solo en filtros)
            fy = simpledialog.askstring("Año Fiscal", "Ingresa el año fiscal para RUN ALL (ej. 2025):")
            if not fy:
                self.write("Run All cancelado: no se ingresó FY.\n")
                return

            fy = fy.strip()
            if not (len(fy) == 4 and fy.isdigit() and fy.startswith("202")):
                self.write("Run All cancelado: FY inválido.\n")
                messagebox.showerror("FY inválido", "Ingresa un año válido (4 dígitos, empieza con 202). Ej: 2025")
                return

            for key in steps:
                script = self.script_path(key)
                if not script.exists():
                    self.write(f"Falta script {script.name}. Se detiene Run All.\n")
                    return

                cmd = [sys.executable, str(script), "--project", project]

                # Pasar FY solo al script filtros
                if key == "filtros":
                    cmd += ["--fy", fy]

                self.write(f"\n>>> Ejecutando: {' '.join(cmd)}\n")

                try:
                    out = subprocess.check_output(
                        cmd,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=BASE_ENV,
                    )
                    self.write(out)
                    self.write("--- OK ---\n")
                except subprocess.CalledProcessError as e:
                    self.write(e.output if e.output else "(sin salida)\n")
                    self.write("--- ERROR (se detuvo Run All) ---\n")
                    return
                except Exception as e:
                    self.write(f"ERROR ejecutando comando: {e}\n")
                    self.write("--- ERROR (se detuvo Run All) ---\n")
                    return

            self.write("\n✅ Run All terminado.\n")

        threading.Thread(target=runner, daemon=True).start()


if __name__ == "__main__":
    App().mainloop()
