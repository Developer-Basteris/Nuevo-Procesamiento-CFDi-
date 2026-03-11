from pathlib import Path
import argparse
import pandas as pd
import zipfile
import shutil
import os

EXPECTED_TXT_COLS = [
    "Uuid", "RfcEmisor", "NombreEmisor", "RfcReceptor", "NombreReceptor", "RfcPac",
    "FechaEmision", "FechaCertificacionSat", "Monto", "EfectoComprobante",
    "Estatus", "FechaCancelacion"
]

def get_paths():
    ap = argparse.ArgumentParser(
        description="Descomprime ZIPs en metadata (profundo), junta TXTs, y consolida CSVs+TXT a Excel."
    )
    ap.add_argument(
        "--project",
        default=".",
        help="Carpeta raíz del proyecto (contiene input/ y output/ y metadata/). Default: ."
    )
    args = ap.parse_args()

    project = Path(args.project).resolve()
    out_dir = project / "output"
    metadata_dir = project / "metadata"
    return project, out_dir, metadata_dir


def read_csv_smart(path: Path) -> pd.DataFrame:
    """Lee CSV intentando combinaciones comunes de encoding/separador."""
    if not path.exists():
        raise FileNotFoundError(f"No existe el CSV: {path.resolve()}")

    encodings = ["utf-8-sig", "utf-8", "latin-1"]
    seps = [",", ";"]

    last_err = None
    for enc in encodings:
        for sep in seps:
            try:
                return pd.read_csv(path, encoding=enc, sep=sep, dtype=str)
            except Exception as e:
                last_err = e

    raise RuntimeError(f"No pude leer el CSV {path.name}. Último error: {last_err}")


def unzip_deep(metadata_dir: Path):
    """
    Descomprime ZIPs dentro de metadata (recursivo) y vuelve a buscar ZIPs nuevos
    hasta que ya no haya más ZIPs por extraer.
    """
    extracted_total = 0
    round_n = 0

    while True:
        round_n += 1
        zips = sorted(metadata_dir.rglob("*.zip"))

        extracted_this_round = 0
        for z in zips:
            target_dir = z.with_suffix("")  # quita .zip
            if target_dir.exists():
                continue

            try:
                target_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(z, "r") as zip_ref:
                    zip_ref.extractall(target_dir)
                extracted_this_round += 1
                extracted_total += 1
                print(f"[ZIP] Extraído: {z.name} -> {target_dir}")
            except Exception as e:
                print(f"[ZIP] ERROR con {z}: {e}")

        if extracted_this_round == 0:
            print(f"[ZIP] Listo. Rondas: {round_n-1}. ZIPs extraídos total: {extracted_total}")
            break


def gather_txts_to_folder(metadata_dir: Path) -> Path:
    """
    Junta todos los .txt encontrados recursivamente en metadata en:
      metadata/TXT
    Renombra con contador para evitar sobreescritura.
    Excluye metadata/TXT para no autocopiarse.
    """
    txt_folder = metadata_dir / "TXT"
    txt_folder.mkdir(parents=True, exist_ok=True)

    contador = 0
    for root, dirs, files in os.walk(metadata_dir):
        root_path = Path(root)

        # Evitar entrar a metadata/TXT
        if root_path == txt_folder or txt_folder in root_path.parents:
            continue

        for file in files:
            if file.lower().endswith(".txt"):
                src = root_path / file
                nuevo_nombre = f"{contador}_{file}"
                dst = txt_folder / nuevo_nombre
                shutil.copy2(src, dst)
                contador += 1

    print(f"[TXT] Copiados a {txt_folder}: {contador}")
    return txt_folder


def read_txt_by_position(path: Path, expected_cols=EXPECTED_TXT_COLS):
    """
    Lee TXT separado por ~ y asigna columnas por POSICIÓN a expected_cols:
    - si hay más columnas, se ignoran
    - si hay menos, se rellena con ""
    Además compara el header real vs expected_cols para reportar mismatch.
    """
    encodings = ["utf-8-sig", "utf-8", "latin-1"]
    last_err = None

    for enc in encodings:
        try:
            # header real (para detectar mismatch)
            with open(path, "r", encoding=enc, errors="strict") as f:
                header_line = f.readline().strip("\n").strip("\r")
            actual_cols = [c.strip() for c in header_line.split("~")] if header_line else []

            # leer todo
            df = pd.read_csv(
                path,
                sep="~",
                dtype=str,
                encoding=enc,
                engine="python",
                keep_default_na=False,
            )

            out = pd.DataFrame()
            n_actual = df.shape[1]

            for i, col_name in enumerate(expected_cols):
                if i < n_actual:
                    out[col_name] = df.iloc[:, i]
                else:
                    out[col_name] = ""

            out["SourceFile"] = str(path.resolve())

            mismatch = (actual_cols != expected_cols)
            return out, mismatch, actual_cols, enc

        except Exception as e:
            last_err = e

    raise RuntimeError(f"No pude leer TXT {path.name}. Último error: {last_err}")


def build_metadata_df_from_txt_folder(txt_folder: Path, metadata_dir: Path):
    """
    Lee TODOS los TXT dentro de metadata/TXT (no recursivo),
    concatena asignando por POSICIÓN bajo headers estándar.
    Genera lista de alertas con rutas relativas a /metadata para headers distintos.
    """
    txt_files = sorted(txt_folder.glob("*.txt"))
    if not txt_files:
        return pd.DataFrame({"Info": [f"No hay .txt en: {txt_folder}"]}), []

    dfs = []
    mismatches = []

    for p in txt_files:
        df_one, mismatch, actual_cols, enc = read_txt_by_position(p)

        if mismatch:
            rel = p.resolve().relative_to(metadata_dir.resolve())
            mismatches.append(str(rel).replace("\\", "/"))

        dfs.append(df_one)

    df_metadata = pd.concat(dfs, ignore_index=True, sort=False) if dfs else pd.DataFrame()
    return df_metadata, mismatches


def main():
    project, out_dir, metadata_dir = get_paths()

    ######################################################
    # ESTO QUITARLO LUEGO Y DESCOMENTAR LO DE ARRIBA
    #project = Path(r"C:\Users\CesarOrlandoCorreaCa\Documents\.A Javier\BR\CLIENTES BR\DELLI\PT 2025\DELLI_EPT_2025").resolve()
    #out_dir = project / "output"
    #metadata_dir = project / "metadata"
    ######################################################

    out_dir.mkdir(parents=True, exist_ok=True)

    if not metadata_dir.exists():
        print(f"[INIT] No existe metadata: {metadata_dir}")
        return

    # 1) Descomprimir ZIPs en metadata (profundo)
    print(f"[INIT] metadata: {metadata_dir}")
    unzip_deep(metadata_dir)

    # 2) Juntar todos los TXT en metadata/TXT
    txt_folder = gather_txts_to_folder(metadata_dir)

    # 3) Leer CSVs de output (cada uno a su hoja)
    paths = {
        "matches_pr_pr": out_dir / "matches_pr_pr.csv",
        "cfdi_conceptos": out_dir / "cfdi_conceptos.csv",
        "cfdi_impuestos_concepto": out_dir / "cfdi_impuestos_concepto.csv",
    }

    dfs = {}
    for key, p in paths.items():
        dfs[key] = read_csv_smart(p)

    # 4) Consolidar TXT (por posición) + detectar headers distintos
    df_metadata, mismatches = build_metadata_df_from_txt_folder(txt_folder, metadata_dir)

    # 5) Exportar Excel final
    out_xlsx = out_dir / "consolidacion_info.xlsx"
    with pd.ExcelWriter(out_xlsx, engine="openpyxl") as writer:
        dfs["matches_pr_pr"].to_excel(writer, sheet_name="matches_pr_pr", index=False)
        dfs["cfdi_conceptos"].to_excel(writer, sheet_name="cfdi_conceptos", index=False)
        dfs["cfdi_impuestos_concepto"].to_excel(writer, sheet_name="cfdi_impuestos_concepto", index=False)
        df_metadata.to_excel(writer, sheet_name="metadata", index=False)

    # 6) Exportar TXT con llamada de atención (rutas relativas a metadata)
    alert_txt = metadata_dir / "txt_headers_distintos.txt"
    with open(alert_txt, "w", encoding="utf-8") as f:
        f.write("TXT con header distinto a EXPECTED_TXT_COLS (ruta relativa a /metadata):\n")
        f.write("-" * 80 + "\n")
        if mismatches:
            for r in mismatches:
                f.write(r + "\n")
        else:
            f.write("NINGUNO\n")

    print(f"\n[OK] Proyecto: {project}")
    print(f"[OK] Excel: {out_xlsx.resolve()}")
    print(f"[OK] TXT folder: {txt_folder.resolve()}")
    print(f"[OK] Alerta headers: {alert_txt.resolve()}")
    if mismatches:
        print(f"[WARN] Headers distintos detectados: {len(mismatches)}")
    


if __name__ == "__main__":
    main()