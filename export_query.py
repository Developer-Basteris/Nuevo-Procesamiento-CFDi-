from pathlib import Path
import sqlite3
import csv
import argparse


def get_paths():
    ap = argparse.ArgumentParser(description="Exporta universo PR<->PR a CSV desde index.db.")
    ap.add_argument(
        "--project",
        default=".",
        help="Carpeta raíz del proyecto (contiene output/index.db). Default: ."
    )
    args = ap.parse_args()

    project = Path(args.project).resolve()
    out_dir = project / "output"
    db_path = out_dir / "index.db"
    return project, out_dir, db_path


def main():
    project, out_dir, db_path = get_paths()

    if not db_path.exists():
        raise FileNotFoundError(f"No existe DB: {db_path.resolve()}")

    out_dir.mkdir(parents=True, exist_ok=True)
    out_csv = out_dir / "matches_pr_pr.csv"

    conn = sqlite3.connect(str(db_path))

    sql = """
    SELECT
      uuid AS UUID,
      tipo AS TipoDeComprobante,
      fecha AS Fecha,
      moneda AS Moneda,
      tipo_cambio AS TipoCambio,
      subtotal AS SubTotal,
      total AS Total,
      rfc_emisor AS RFC_Emisor,
      nombre_emisor AS Nombre_Emisor,
      rfc_receptor AS RFC_Receptor,
      nombre_receptor AS Nombre_Receptor,
      tipo_relacion_4 AS TipoRelacion,
      num_relacionados_4 AS NumCfdisRelacionados,
      uuids_relacionados_4 AS UuidsRelacionados,
      file_name AS FileName,
      file_path AS FilePath
    FROM cfdi_index i
    WHERE EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_emisor)
      AND EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_receptor)
    ORDER BY fecha, uuid
    """

    cur = conn.execute(sql)

    fields = [d[0] for d in cur.description]
    with out_csv.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(fields)
        for row in cur:
            w.writerow(row)

    conn.close()
    print(f"Proyecto: {project}")
    print(f"Export listo: {out_csv.resolve()}")


if __name__ == "__main__":
    main()
