# filtros.py
from pathlib import Path
import argparse
import pandas as pd

# =========================
# Helpers
# =========================

def get_paths():
    ap = argparse.ArgumentParser(
        description="Aplica filtros y xlookups al consolidacion_info.xlsx"
    )

    ap.add_argument(
        "--project",
        default=".",
        help="Carpeta raíz del proyecto (contiene output/ y metadata/). Default: ."
    )

    ap.add_argument(
        "--fy",
        required=True,
        help="Año fiscal (ej. 2025)"
    )

    args = ap.parse_args()

    project = Path(args.project).resolve()
    out_dir = project / "output"
    metadata_dir = project / "metadata"
    xlsx_path = out_dir / "consolidacion_info.xlsx"
    fy = args.fy

    return project, out_dir, metadata_dir, xlsx_path, fy




def ask_fy() -> int:
    while True:
        fy = input("Ingresa el año fiscal (4 dígitos, empieza con 202): ").strip()
        if len(fy) == 4 and fy.startswith("202") and fy.isdigit():
            return int(fy)
        print("❌ Año inválido. Ejemplo válido: 2025")


def to_num(s: pd.Series) -> pd.Series:
    # Convierte a numérico tolerando comas, vacíos, etc.
    return pd.to_numeric(
        s.astype(str).str.replace(",", "", regex=False).str.strip().replace({"": None, "None": None}),
        errors="coerce"
    )


def build_metadata_status_map(df_metadata: pd.DataFrame) -> pd.Series:
    """
    Consolidar metadata a 1 fila por Uuid con prioridad:
      1 > 0 > vacío/NaN
    Regresa una Serie indexada por Uuid con el Estatus definitivo (1, 0 o NaN).
    """
    if df_metadata.empty or "Uuid" not in df_metadata.columns:
        return pd.Series(dtype="float64")

    md = df_metadata.copy()

    # Normalizar Uuid
    md["Uuid"] = md["Uuid"].astype(str).str.strip()

    # Estatus numérico: 1/0, vacíos -> NaN
    if "Estatus" not in md.columns:
        md["Estatus"] = pd.NA

    md["Estatus_num"] = to_num(md["Estatus"])

    # Agregar prioridad (1>0>NaN)
    def pick_status(group: pd.Series):
        vals = group.dropna().astype(int).tolist()
        if 1 in vals:
            return 1
        if 0 in vals:
            return 0
        return pd.NA

    status_map = md.groupby("Uuid")["Estatus_num"].apply(pick_status)
    return status_map


def main():
    project, out_dir, metadata_dir, xlsx_path, fy = get_paths()
    fy_str = str(fy)
    ######################################################
    # ESTO QUITARLO LUEGO Y DESCOMENTAR LO DE ARRIBA
    #project = Path(r"C:\Users\CesarOrlandoCorreaCa\Documents\.A Javier\BR\CLIENTES BR\DELLI\PT 2025\DELLI_EPT_2025").resolve()
    #out_dir = project / "output"
    #metadata_dir = project / "metadata"
    #xlsx_path = out_dir / "consolidacion_info.xlsx"
    ######################################################

    fy_str = str(fy)

    if not xlsx_path.exists():
        raise FileNotFoundError(f"No existe el Excel esperado: {xlsx_path}")

    # =========================
    # 0) Cargar hojas (4 "DBs")
    # =========================
    xl = pd.ExcelFile(xlsx_path)

    df_matches = pd.read_excel(xl, sheet_name="matches_pr_pr", dtype=str)
    df_base = pd.read_excel(xl, sheet_name="cfdi_conceptos", dtype=str)  # DB base
    df_impuestos = pd.read_excel(xl, sheet_name="cfdi_impuestos_concepto", dtype=str)  # no se usa aún, pero se carga
    df_metadata = pd.read_excel(xl, sheet_name="metadata", dtype=str)

    # Copia para control de conteo final
    df_original = df_base.copy()

    # Normalizar UUID en ambas tablas
    for d in (df_base, df_matches):
        if "UUID" in d.columns:
            d["UUID"] = d["UUID"].astype(str).str.strip()
        else:
            raise KeyError("No encontré columna 'UUID' en una de las hojas (base o matches_pr_pr).")

    # Normalizar UUID en metadata
    if "Uuid" in df_metadata.columns:
        df_metadata["Uuid"] = df_metadata["Uuid"].astype(str).str.strip()

    # =========================
    # 1) XLOOKUP Fecha -> Anio (LEFT(...,4))
    # =========================
    # map Fecha por UUID
    fecha_map = df_matches.drop_duplicates("UUID").set_index("UUID")["Fecha"] if "Fecha" in df_matches.columns else pd.Series(dtype=str)
    df_base["Anio"] = df_base["UUID"].map(fecha_map).astype(str).str[:4]

    # =========================
    # 2) 4 XLOOKUPs: RFC/Nombre Emisor/Receptor
    # =========================
    def map_col(colname: str) -> pd.Series:
        if colname not in df_matches.columns:
            return pd.Series([""] * len(df_base))
        return df_base["UUID"].map(df_matches.drop_duplicates("UUID").set_index("UUID")[colname])

    df_base["RFC_Emisor"] = map_col("RFC_Emisor")
    df_base["Nombre_Emisor"] = map_col("Nombre_Emisor")
    df_base["RFC_Receptor"] = map_col("RFC_Receptor")
    df_base["Nombre_Receptor"] = map_col("Nombre_Receptor")

    # =========================
    # 3) SubTotalMXN = (IF TipoCambio vacío -> 1 else TipoCambio) * (Importe - Descuento)
    # =========================
    if "TipoCambio" in df_matches.columns:
        tc_map = df_matches.drop_duplicates("UUID").set_index("UUID")["TipoCambio"]
        tc_raw = df_base["UUID"].map(tc_map)
    else:
        tc_raw = pd.Series([""] * len(df_base))

    tc_num = to_num(tc_raw)
    tc_num = tc_num.fillna(1)

    if "Importe" not in df_base.columns or "Descuento" not in df_base.columns:
        raise KeyError("No encontré columnas 'Importe' y/o 'Descuento' en cfdi_conceptos.")

    imp_num = to_num(df_base["Importe"]).fillna(0)
    desc_num = to_num(df_base["Descuento"]).fillna(0)

    df_base["SubTotalMXN"] = (tc_num * (imp_num - desc_num)).astype(float)

    # =========================
    # 4) 3 XLOOKUPs: TipoRelacion, NumCfdisRelacionados, UuidsRelacionados
    # =========================
    df_base["TipoRelacion"] = map_col("TipoRelacion")
    df_base["NumCfdisRelacionados"] = map_col("NumCfdisRelacionados")
    df_base["UuidsRelacionados"] = map_col("UuidsRelacionados")

    # Asegurar string para splits
    df_base["UuidsRelacionados"] = df_base["UuidsRelacionados"].fillna("").astype(str)

    # Normalizar para lógica de sustitución (igual que debug)
    df_base["TipoRelacion"] = df_base["TipoRelacion"].fillna("").astype(str).str.strip()

    df_base["UuidsRelacionados"] = (
        df_base["UuidsRelacionados"]
        .fillna("")
        .astype(str)
        .str.replace(" ", "", regex=False)
        .str.replace("\t", "", regex=False)
    )

    df_eliminados = pd.DataFrame()

    # =========================
    # 5) Eliminar sustituidos
    # =========================

    # Normalización extra de seguridad
    df_base["TipoRelacion"] = df_base["TipoRelacion"].fillna("").astype(str).str.strip()
    df_base["UuidsRelacionados"] = (
        df_base["UuidsRelacionados"]
        .fillna("")
        .astype(str)
        .str.replace(" ", "", regex=False)
        .str.replace("\t", "", regex=False)
    )

    # 1️⃣ Filtrar TipoRelacion == 4
    rel4 = df_base[df_base["TipoRelacion"] == "4"].copy()

    # 2️⃣ Expandir UuidsRelacionados
    rel4_expanded = (
        rel4["UuidsRelacionados"]
        .str.split("|")
        .explode()
        .dropna()
        .astype(str)
        .str.strip()
    )

    rel4_expanded = [u for u in rel4_expanded.unique().tolist() if u]

    # 3️⃣ Detectar sustitutos
    df_base["Sustituto"] = (
        (df_base["Anio"].astype(str).str.strip() != fy_str) &
        (df_base["UUID"].isin(rel4_expanded))
    )

    df_true = df_base[df_base["Sustituto"]].copy()
    uuids_problematicos = df_true["UUID"].unique().tolist()

    # 4️⃣ Buscar relacionados que apuntan a esos UUID
    mask = df_base["UuidsRelacionados"].apply(
        lambda x: any(
            u in x.split("|")
            for u in uuids_problematicos
        )
    )

    df_relacionados = df_base[mask].copy()
    uuids_problematicos2 = df_relacionados["UUID"].unique().tolist()

    # 5️⃣ Marcar No Sustituto
    df_base["No Sustituto"] = ~df_base["UUID"].isin(uuids_problematicos2)

    df_sustitutos = df_base[~df_base["No Sustituto"]].copy()

    if not df_sustitutos.empty:
        df_sustitutos["MotivoEliminacion"] = "SUSTITUCION"
        df_eliminados = pd.concat([df_eliminados, df_sustitutos], ignore_index=True, sort=False)

    df_base = df_base[df_base["No Sustituto"]].copy()

    # =========================
    # 6) Eliminar cancelados / no encontrados en metadata
    # =========================

    status_map = build_metadata_status_map(df_metadata)

    df_base["Estatus_metadata"] = df_base["UUID"].map(status_map)

    def motivo_md(x):
        if pd.isna(x):
            return "NO ENCONTRADO EN METADATA"
        try:
            xi = int(x)
        except Exception:
            return "NO ENCONTRADO EN METADATA"
        if xi == 1:
            return ""
        if xi == 0:
            return "CANCELADO"
        return "NO ENCONTRADO EN METADATA"

    df_base["MotivoEliminacion"] = df_base["Estatus_metadata"].apply(motivo_md)

    df_cancelados = df_base[df_base["MotivoEliminacion"] != ""].copy()

    if not df_cancelados.empty:
        df_eliminados = pd.concat([df_eliminados, df_cancelados], ignore_index=True, sort=False)

    df_base = df_base[df_base["MotivoEliminacion"] == ""].copy()

    # =========================
    # 7) Eliminar fuera del FY (Anio != FY)
    # =========================
    df_fy = df_base[df_base["Anio"].astype(str).str.strip() != fy_str].copy()
    if not df_fy.empty:
        df_fy["MotivoEliminacion"] = "FY"
        df_eliminados = pd.concat([df_eliminados, df_fy], ignore_index=True, sort=False)

    df_base = df_base[df_base["Anio"].astype(str).str.strip() == fy_str].copy()

    # =========================
    # 8) Eliminar TipoDeComprobante no sea I/E/N
    # =========================
    if "TipoDeComprobante" not in df_base.columns:
        raise KeyError("No encontré columna 'TipoDeComprobante' en cfdi_conceptos.")

    tipo_ok = df_base["TipoDeComprobante"].astype(str).str.strip().isin(["I", "E", "N"])

    df_bad_comp = df_base[~tipo_ok].copy()
    if not df_bad_comp.empty:
        df_bad_comp["MotivoEliminacion"] = "COMPROBANTE"
        df_eliminados = pd.concat([df_eliminados, df_bad_comp], ignore_index=True, sort=False)

    df_base = df_base[tipo_ok].copy()

    # =========================
    # Exportar Aceptados / Eliminados
    # =========================
    aceptados_path = out_dir / "Aceptados.csv"
    eliminados_path = out_dir / "Eliminados.csv"

    df_base.to_csv(aceptados_path, index=False, encoding="utf-8-sig")
    df_eliminados.to_csv(eliminados_path, index=False, encoding="utf-8-sig")

    # Control: aceptados + eliminados == original
    total_ok = len(df_base) + len(df_eliminados)
    total_orig = len(df_original)

    print("\n=== RESULTADOS ===")
    print(f"Proyecto: {project}")
    print(f"FY: {fy_str}")
    print(f"Aceptados: {len(df_base)} -> {aceptados_path}")
    print(f"Eliminados: {len(df_eliminados)} -> {eliminados_path}")
    print(f"Total (A+E): {total_ok} | Total original base: {total_orig}")
    if total_ok != total_orig:
        print("⚠️ ALERTA: La suma Aceptados+Eliminados NO coincide con el total original.")
    else:
        print("✅ OK: Aceptados+Eliminados coincide con el total original.")


if __name__ == "__main__":
    main()