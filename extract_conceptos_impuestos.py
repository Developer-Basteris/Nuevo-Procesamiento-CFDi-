from pathlib import Path
import sqlite3
import csv
from lxml import etree
from tqdm import tqdm
import argparse

NS = {
    "cfdi": "http://www.sat.gob.mx/cfd/4",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
}

def get_paths():
    ap = argparse.ArgumentParser(description="Extrae Conceptos e Impuestos por Concepto desde index.db (solo PR<->PR).")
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

def safe_get(node, attr: str) -> str:
    if node is None:
        return ""
    v = node.get(attr)
    return v if v is not None else ""

def iter_pr_pr_rows(conn):
    # PR↔PR según tabla rfcs_relatedparties
    sql = """
    SELECT uuid, tipo, file_path
    FROM cfdi_index i
    WHERE EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_emisor)
      AND EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_receptor)
    """
    return conn.execute(sql)

def extract_from_xml(uuid: str, tipo: str, file_path: str):
    """
    Devuelve:
      - lista de conceptos
      - lista de impuestos por concepto (traslados y retenciones)
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True)
    root = etree.parse(file_path, parser).getroot()

    conceptos_out = []
    impuestos_out = []

    conceptos = root.find("cfdi:Conceptos", namespaces=NS)
    if conceptos is None:
        return conceptos_out, impuestos_out

    # Recorremos cada Concepto
    for idx, c in enumerate(conceptos.findall("cfdi:Concepto", namespaces=NS), start=1):
        clave = safe_get(c, "ClaveProdServ")
        no_ident = safe_get(c, "NoIdentificacion")
        cantidad = safe_get(c, "Cantidad")
        clave_unidad = safe_get(c, "ClaveUnidad")
        unidad = safe_get(c, "Unidad")
        descripcion = safe_get(c, "Descripcion")
        valor_unitario = safe_get(c, "ValorUnitario")
        importe = safe_get(c, "Importe")
        descuento = safe_get(c, "Descuento")
        objeto_imp = safe_get(c, "ObjetoImp")

        conceptos_out.append({
            "UUID": uuid,
            "TipoDeComprobante": tipo,
            "NumConcepto": idx,
            "ClaveProdServ": clave,
            "NoIdentificacion": no_ident,
            "Cantidad": cantidad,
            "ClaveUnidad": clave_unidad,
            "Unidad": unidad,
            "Descripcion": descripcion,
            "ValorUnitario": valor_unitario,
            "Importe": importe,
            "Descuento": descuento,
            "ObjetoImp": objeto_imp,
            "FilePath": file_path
        })

        # Impuestos a nivel Concepto (si existen)
        imp = c.find("cfdi:Impuestos", namespaces=NS)
        if imp is None:
            continue

        # Traslados
        traslados = imp.find("cfdi:Traslados", namespaces=NS)
        if traslados is not None:
            for t in traslados.findall("cfdi:Traslado", namespaces=NS):
                impuestos_out.append({
                    "UUID": uuid,
                    "TipoDeComprobante": tipo,
                    "NumConcepto": idx,
                    "TipoImpuesto": "Traslado",
                    "Impuesto": safe_get(t, "Impuesto"),
                    "TipoFactor": safe_get(t, "TipoFactor"),
                    "TasaOCuota": safe_get(t, "TasaOCuota"),
                    "Base": safe_get(t, "Base"),
                    "Importe": safe_get(t, "Importe"),
                    "FilePath": file_path
                })

        # Retenciones
        retenciones = imp.find("cfdi:Retenciones", namespaces=NS)
        if retenciones is not None:
            for r in retenciones.findall("cfdi:Retencion", namespaces=NS):
                impuestos_out.append({
                    "UUID": uuid,
                    "TipoDeComprobante": tipo,
                    "NumConcepto": idx,
                    "TipoImpuesto": "Retencion",
                    "Impuesto": safe_get(r, "Impuesto"),
                    "TipoFactor": safe_get(r, "TipoFactor"),  # a veces no viene; dejamos vacío si no existe
                    "TasaOCuota": safe_get(r, "TasaOCuota"),
                    "Base": safe_get(r, "Base"),
                    "Importe": safe_get(r, "Importe"),
                    "FilePath": file_path
                })

    return conceptos_out, impuestos_out

def main():
    project, out_dir, db_path = get_paths()

    if not db_path.exists():
        raise FileNotFoundError(f"No existe DB: {db_path.resolve()}")

    out_dir.mkdir(parents=True, exist_ok=True)

    out_conceptos = out_dir / "cfdi_conceptos.csv"
    out_impuestos = out_dir / "cfdi_impuestos_concepto.csv"

    conn = sqlite3.connect(str(db_path))

    conceptos_fields = [
        "UUID","TipoDeComprobante","NumConcepto",
        "ClaveProdServ","NoIdentificacion","Cantidad","ClaveUnidad","Unidad",
        "Descripcion","ValorUnitario","Importe","Descuento","ObjetoImp",
        "FilePath"
    ]

    impuestos_fields = [
        "UUID","TipoDeComprobante","NumConcepto",
        "TipoImpuesto","Impuesto","TipoFactor","TasaOCuota","Base","Importe",
        "FilePath"
    ]

    rows = list(iter_pr_pr_rows(conn))
    total = len(rows)
    print(f"Proyecto: {project}")
    print(f"UUID PR<->PR a procesar: {total}")

    ok = 0
    err = 0
    conceptos_count = 0
    impuestos_count = 0

    with out_conceptos.open("w", newline="", encoding="utf-8-sig") as f_c, \
         out_impuestos.open("w", newline="", encoding="utf-8-sig") as f_i:

        wc = csv.DictWriter(f_c, fieldnames=conceptos_fields)
        wi = csv.DictWriter(f_i, fieldnames=impuestos_fields)
        wc.writeheader()
        wi.writeheader()

        for (uuid, tipo, file_path) in tqdm(rows, desc="Extrayendo Conceptos/Impuestos"):
            try:
                conceptos, impuestos = extract_from_xml(uuid, tipo, file_path)

                for r in conceptos:
                    wc.writerow(r)
                for r in impuestos:
                    wi.writerow(r)

                conceptos_count += len(conceptos)
                impuestos_count += len(impuestos)
                ok += 1

            except Exception as e:
                err += 1
                print(f"ERROR {uuid} ({Path(file_path).name}): {e}")

    conn.close()

    print("----- RESUMEN -----")
    print(f"Procesados OK: {ok}")
    print(f"Errores: {err}")
    print(f"Filas Conceptos: {conceptos_count}")
    print(f"Filas Impuestos: {impuestos_count}")
    print(f"CSV Conceptos: {out_conceptos.resolve()}")
    print(f"CSV Impuestos: {out_impuestos.resolve()}")

if __name__ == "__main__":
    main()
