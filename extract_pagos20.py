from pathlib import Path
import sqlite3
import csv
from lxml import etree
from tqdm import tqdm
import argparse

NS = {
    "cfdi": "http://www.sat.gob.mx/cfd/4",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
    "pago20": "http://www.sat.gob.mx/Pagos20",
}

def get_paths():
    ap = argparse.ArgumentParser(description="Extrae Pagos 2.0 (PR<->PR) desde index.db.")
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

def iter_pr_pr_pagos(conn):
    """
    Solo CFDI tipo P dentro del universo PR↔PR.
    """
    sql = """
    SELECT uuid, tipo, file_path, rfc_emisor, rfc_receptor
    FROM cfdi_index i
    WHERE tipo = 'P'
      AND EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_emisor)
      AND EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_receptor)
    """
    return conn.execute(sql)

def extract_pagos20_from_xml(uuid_pago: str, tipo: str, file_path: str, rfc_emisor: str, rfc_receptor: str):
    """
    Devuelve:
      - lista pagos (nivel <pago20:Pago>)
      - lista doctos relacionados (nivel <pago20:DoctoRelacionado>)
      - lista impuestos DR (opcional)
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True)
    root = etree.parse(file_path, parser).getroot()

    pagos_out = []
    doctos_out = []
    impuestos_dr_out = []

    complemento = root.find("cfdi:Complemento", namespaces=NS)
    if complemento is None:
        return pagos_out, doctos_out, impuestos_dr_out

    pagos_node = complemento.find("pago20:Pagos", namespaces=NS)
    if pagos_node is None:
        return pagos_out, doctos_out, impuestos_dr_out

    for num_pago, p in enumerate(pagos_node.findall("pago20:Pago", namespaces=NS), start=1):
        pagos_out.append({
            "UUIDPago": uuid_pago,
            "TipoDeComprobante": tipo,
            "NumPago": num_pago,
            "FechaPago": safe_get(p, "FechaPago"),
            "FormaDePagoP": safe_get(p, "FormaDePagoP"),
            "MonedaP": safe_get(p, "MonedaP"),
            "TipoCambioP": safe_get(p, "TipoCambioP"),
            "Monto": safe_get(p, "Monto"),
            "RfcEmisor": rfc_emisor,
            "RfcReceptor": rfc_receptor,
            "FilePath": file_path,
        })

        for num_docto, dr in enumerate(p.findall("pago20:DoctoRelacionado", namespaces=NS), start=1):
            doctos_out.append({
                "UUIDPago": uuid_pago,
                "TipoDeComprobante": tipo,
                "NumPago": num_pago,
                "NumDocto": num_docto,
                "IdDocumento": safe_get(dr, "IdDocumento"),
                "Serie": safe_get(dr, "Serie"),
                "Folio": safe_get(dr, "Folio"),
                "MonedaDR": safe_get(dr, "MonedaDR"),
                "TipoCambioDR": safe_get(dr, "TipoCambioDR"),
                "MetodoDePagoDR": safe_get(dr, "MetodoDePagoDR"),
                "NumParcialidad": safe_get(dr, "NumParcialidad"),
                "ImpSaldoAnt": safe_get(dr, "ImpSaldoAnt"),
                "ImpPagado": safe_get(dr, "ImpPagado"),
                "ImpSaldoInsoluto": safe_get(dr, "ImpSaldoInsoluto"),
                "EquivalenciaDR": safe_get(dr, "EquivalenciaDR"),
                "ObjetoImpDR": safe_get(dr, "ObjetoImpDR"),
                "RfcEmisor": rfc_emisor,
                "RfcReceptor": rfc_receptor,
                "FilePath": file_path,
            })

            impdr = dr.find("pago20:ImpuestosDR", namespaces=NS)
            if impdr is not None:
                for r in impdr.findall(".//pago20:RetencionDR", namespaces=NS):
                    impuestos_dr_out.append({
                        "UUIDPago": uuid_pago,
                        "TipoDeComprobante": tipo,
                        "NumPago": num_pago,
                        "NumDocto": num_docto,
                        "TipoImpuesto": "Retencion",
                        "Impuesto": safe_get(r, "ImpuestoDR"),
                        "TipoFactor": safe_get(r, "TipoFactorDR"),
                        "TasaOCuota": safe_get(r, "TasaOCuotaDR"),
                        "Base": safe_get(r, "BaseDR"),
                        "Importe": safe_get(r, "ImporteDR"),
                        "FilePath": file_path,
                    })

                for t in impdr.findall(".//pago20:TrasladoDR", namespaces=NS):
                    impuestos_dr_out.append({
                        "UUIDPago": uuid_pago,
                        "TipoDeComprobante": tipo,
                        "NumPago": num_pago,
                        "NumDocto": num_docto,
                        "TipoImpuesto": "Traslado",
                        "Impuesto": safe_get(t, "ImpuestoDR"),
                        "TipoFactor": safe_get(t, "TipoFactorDR"),
                        "TasaOCuota": safe_get(t, "TasaOCuotaDR"),
                        "Base": safe_get(t, "BaseDR"),
                        "Importe": safe_get(t, "ImporteDR"),
                        "FilePath": file_path,
                    })

    return pagos_out, doctos_out, impuestos_dr_out

def main():
    project, out_dir, db_path = get_paths()

    if not db_path.exists():
        raise FileNotFoundError(f"No existe DB: {db_path.resolve()}")

    out_dir.mkdir(parents=True, exist_ok=True)

    out_pagos = out_dir / "cfdi_pagos.csv"
    out_doctos = out_dir / "cfdi_pagos_docto_relacionado.csv"
    out_impdr = out_dir / "cfdi_pagos_impuestos_dr.csv"

    conn = sqlite3.connect(str(db_path))

    pagos_fields = [
        "UUIDPago","TipoDeComprobante","NumPago",
        "FechaPago","FormaDePagoP","MonedaP","TipoCambioP","Monto",
        "RfcEmisor","RfcReceptor","FilePath"
    ]

    doctos_fields = [
        "UUIDPago","TipoDeComprobante","NumPago","NumDocto",
        "IdDocumento","Serie","Folio",
        "MonedaDR","TipoCambioDR","MetodoDePagoDR","NumParcialidad",
        "ImpSaldoAnt","ImpPagado","ImpSaldoInsoluto","EquivalenciaDR","ObjetoImpDR",
        "RfcEmisor","RfcReceptor","FilePath"
    ]

    impdr_fields = [
        "UUIDPago","TipoDeComprobante","NumPago","NumDocto",
        "TipoImpuesto","Impuesto","TipoFactor","TasaOCuota","Base","Importe",
        "FilePath"
    ]

    rows = list(iter_pr_pr_pagos(conn))
    print(f"Proyecto: {project}")
    print(f"UUID PR<->PR tipo P a procesar: {len(rows)}")

    ok = err = pagos_count = doctos_count = impdr_count = 0

    with out_pagos.open("w", newline="", encoding="utf-8-sig") as f_p, \
         out_doctos.open("w", newline="", encoding="utf-8-sig") as f_d, \
         out_impdr.open("w", newline="", encoding="utf-8-sig") as f_i:

        wp = csv.DictWriter(f_p, fieldnames=pagos_fields)
        wd = csv.DictWriter(f_d, fieldnames=doctos_fields)
        wi = csv.DictWriter(f_i, fieldnames=impdr_fields)

        wp.writeheader()
        wd.writeheader()
        wi.writeheader()

        for (uuid, tipo, file_path, rfc_emisor, rfc_receptor) in tqdm(rows, desc="Extrayendo Pagos 2.0"):
            try:
                pagos, doctos, impdr = extract_pagos20_from_xml(uuid, tipo, file_path, rfc_emisor, rfc_receptor)
                for r in pagos: wp.writerow(r)
                for r in doctos: wd.writerow(r)
                for r in impdr: wi.writerow(r)

                pagos_count += len(pagos)
                doctos_count += len(doctos)
                impdr_count += len(impdr)
                ok += 1
            except Exception as e:
                err += 1
                print(f"ERROR {uuid} ({Path(file_path).name}): {e}")

    conn.close()

    print("----- RESUMEN -----")
    print(f"Procesados OK: {ok}")
    print(f"Errores: {err}")
    print(f"Filas Pagos: {pagos_count}")
    print(f"Filas DoctoRelacionado: {doctos_count}")
    print(f"Filas ImpuestosDR: {impdr_count}")
    print(f"CSV Pagos: {out_pagos.resolve()}")
    print(f"CSV Doctos: {out_doctos.resolve()}")
    print(f"CSV ImpuestosDR: {out_impdr.resolve()}")

if __name__ == "__main__":
    main()

