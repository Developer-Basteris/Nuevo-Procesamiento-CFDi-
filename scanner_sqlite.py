from pathlib import Path
from lxml import etree
import sqlite3
from tqdm import tqdm
import argparse


NS = {
    "cfdi": "http://www.sat.gob.mx/cfd/4",
    "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital",
}


def get_paths():
    ap = argparse.ArgumentParser(description="Indexador CFDI -> SQLite (con exorcismo de rutas fantasmas).")
    ap.add_argument(
        "--project",
        default=".",
        help="Carpeta raíz del proyecto (contiene input/, output/ y rfcs_relatedparties.txt). Default: ."
    )
    args = ap.parse_args()

    project = Path(args.project).resolve()
    input_dir = project / "input"
    output_dir = project / "output"
    db_path = output_dir / "index.db"
    rfc_file = project / "rfcs_relatedparties.txt"
    return project, input_dir, output_dir, db_path, rfc_file


def load_rfcs(path: Path) -> set[str]:
    rfcs = set()
    if not path.exists():
        return rfcs
    for line in path.read_text(encoding="utf-8").splitlines():
        r = line.strip().upper()
        if r:
            rfcs.add(r)
    return rfcs


def safe_get(node, attr: str) -> str:
    if node is None:
        return ""
    v = node.get(attr)
    return v if v is not None else ""


def parse_min(xml_path: Path) -> dict:
    # Parser "seguro" (evita intentos de resolver entidades externas)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True, huge_tree=True)
    root = etree.parse(str(xml_path), parser).getroot()

    emisor = root.find("cfdi:Emisor", namespaces=NS)
    receptor = root.find("cfdi:Receptor", namespaces=NS)
    tfd = root.find(".//tfd:TimbreFiscalDigital", namespaces=NS)

    uuid = safe_get(tfd, "UUID").upper().strip()

    rfc_emisor = safe_get(emisor, "Rfc").upper().strip()
    nombre_emisor = safe_get(emisor, "Nombre").strip()

    rfc_receptor = safe_get(receptor, "Rfc").upper().strip()
    nombre_receptor = safe_get(receptor, "Nombre").strip()

    tipo = safe_get(root, "TipoDeComprobante").strip()
    fecha = safe_get(root, "Fecha").strip()
    moneda = safe_get(root, "Moneda").strip()

    # NUEVO: TipoCambio (atributo del Comprobante)
    tipo_cambio = safe_get(root, "TipoCambio").strip()

    subtotal = safe_get(root, "SubTotal").strip()
    total = safe_get(root, "Total").strip()

        # NUEVO: CfdiRelacionados (TODOS los TipoRelacion, consolidando por tipo, orden del XML)
    tipo_relacion_4 = ""
    num_relacionados_4 = ""
    uuids_relacionados_4 = ""

    rel_nodes = root.findall("cfdi:CfdiRelacionados", namespaces=NS)

    # Orden de aparición (primera vez que vemos cada tipo)
    tipo_order = []
    tipo_seen = set()

    # Para consolidar: tipo -> lista de UUIDs (deduplicados por tipo, manteniendo primer orden)
    tipo_to_uuids: dict[str, list[str]] = {}
    tipo_to_seen_uuid: dict[str, set[str]] = {}

    for rel in rel_nodes:
        tr_raw = safe_get(rel, "TipoRelacion").strip()

        if not tr_raw:
            continue

        # Normalizar: "04" -> "4", "01" -> "1"
        try:
            tr_norm = str(int(tr_raw))
        except Exception:
            # Si viene algo raro, lo ignoramos (no debería pasar en SAT)
            continue

        if tr_norm not in tipo_seen:
            tipo_seen.add(tr_norm)
            tipo_order.append(tr_norm)

        if tr_norm not in tipo_to_uuids:
            tipo_to_uuids[tr_norm] = []
            tipo_to_seen_uuid[tr_norm] = set()

        # Puede haber 1..n CfdiRelacionado por cada CfdiRelacionados
        for r in rel.findall("cfdi:CfdiRelacionado", namespaces=NS):
            u = safe_get(r, "UUID").upper().strip()
            if not u:
                continue
            if u not in tipo_to_seen_uuid[tr_norm]:
                tipo_to_seen_uuid[tr_norm].add(u)
                tipo_to_uuids[tr_norm].append(u)

    if len(tipo_order) > 0:
        # Columna 1: tipos por orden de aparición
        tipo_relacion_4 = "|".join(tipo_order)

        # Columna 2: conteos por tipo (mismo orden)
        counts = [str(len(tipo_to_uuids.get(t, []))) for t in tipo_order]
        num_relacionados_4 = "|".join(counts)

        # Columna 3: UUIDs en orden por grupo (tipo1 uuids..., luego tipo2...)
        flat_uuids = []
        for t in tipo_order:
            flat_uuids.extend(tipo_to_uuids.get(t, []))
        uuids_relacionados_4 = "|".join(flat_uuids) if len(flat_uuids) > 0 else ""

    return {
        "uuid": uuid,
        "tipo": tipo,
        "fecha": fecha,
        "moneda": moneda,
        "tipo_cambio": tipo_cambio,   # NUEVO
        "subtotal": subtotal,
        "total": total,
        "tipo_relacion_4": tipo_relacion_4,
        "num_relacionados_4": num_relacionados_4,
        "uuids_relacionados_4": uuids_relacionados_4,
        "rfc_emisor": rfc_emisor,
        "nombre_emisor": nombre_emisor,
        "rfc_receptor": rfc_receptor,
        "nombre_receptor": nombre_receptor,
        "file_name": xml_path.name,
        "file_path": str(xml_path.resolve()),
    }


def connect_fresh(db_path: Path) -> sqlite3.Connection:
    """
    Crea una base desde cero: si existe index.db, lo borra.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-200000;")  # ~200MB cache aprox (si se puede)

    conn.execute("""
    CREATE TABLE cfdi_index (
      uuid TEXT PRIMARY KEY,
      tipo TEXT,
      fecha TEXT,
      moneda TEXT,
      tipo_cambio TEXT,
      subtotal TEXT,
      total TEXT,
      rfc_emisor TEXT,
      nombre_emisor TEXT,
      rfc_receptor TEXT,
      nombre_receptor TEXT,
      tipo_relacion_4 TEXT,
      num_relacionados_4 TEXT,
      uuids_relacionados_4 TEXT,  
      file_name TEXT,
      file_path TEXT
    );
    """)

    conn.execute("""
    CREATE TABLE cfdi_errors (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      file_name TEXT,
      file_path TEXT,
      error TEXT
    );
    """)

    conn.execute("""
    CREATE TABLE rfcs_relatedparties (
      rfc TEXT PRIMARY KEY
    );
    """)

    return conn


def ensure_indexes(conn: sqlite3.Connection):
    conn.execute("CREATE INDEX IF NOT EXISTS idx_emisor ON cfdi_index(rfc_emisor);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_receptor ON cfdi_index(rfc_receptor);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tipo ON cfdi_index(tipo);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_fecha ON cfdi_index(fecha);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_path ON cfdi_index(file_path);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_moneda ON cfdi_index(moneda);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tipocambio ON cfdi_index(tipo_cambio);")


def upsert_rfcs(conn: sqlite3.Connection, rfcs: set[str]):
    conn.execute("DELETE FROM rfcs_relatedparties;")
    conn.executemany(
        "INSERT INTO rfcs_relatedparties(rfc) VALUES (?)",
        [(r,) for r in sorted(rfcs)]
    )


def main():
    project, input_dir, output_dir, db_path, rfc_file = get_paths()

    print("Scanner SQLite iniciado")
    print(f"Proyecto: {project}")

    if not input_dir.exists():
        print(f"ERROR: no existe {input_dir}")
        return

    rfcs = load_rfcs(rfc_file)
    print(f"RFCs en lista: {len(rfcs)}")

    # NUEVO: base desde cero
    conn = connect_fresh(db_path)
    upsert_rfcs(conn, rfcs)

    xml_files = list(input_dir.rglob("*.xml"))
    print(f"XML encontrados (subcarpetas incluidas): {len(xml_files)}")

    ok = 0
    errs = 0

    insert_sql = """
    INSERT OR REPLACE INTO cfdi_index
    (uuid, tipo, fecha, moneda, tipo_cambio, subtotal, total,
     rfc_emisor, nombre_emisor, rfc_receptor, nombre_receptor,
     tipo_relacion_4, num_relacionados_4, uuids_relacionados_4,
     file_name, file_path)
    VALUES
    (:uuid, :tipo, :fecha, :moneda, :tipo_cambio, :subtotal, :total,
     :rfc_emisor, :nombre_emisor, :rfc_receptor, :nombre_receptor,
     :tipo_relacion_4, :num_relacionados_4, :uuids_relacionados_4,
     :file_name, :file_path)
    """

    # --- EXORCISMO: registrar rutas presentes en ESTE scan ---
    conn.execute("DROP TABLE IF EXISTS scan_paths;")
    conn.execute("CREATE TEMP TABLE scan_paths (file_path TEXT PRIMARY KEY);")

    with conn:
        for xml_path in tqdm(xml_files, desc="Indexando"):
            try:
                row = parse_min(xml_path)
                if not row["uuid"]:
                    raise ValueError("SIN_UUID")

                conn.execute(insert_sql, row)

                conn.execute(
                    "INSERT OR IGNORE INTO scan_paths(file_path) VALUES (?);",
                    (row["file_path"],)
                )

                ok += 1
            except Exception as e:
                errs += 1
                conn.execute(
                    "INSERT INTO cfdi_errors(file_name, file_path, error) VALUES (?, ?, ?)",
                    (xml_path.name, str(xml_path.resolve()), str(e))
                )

        # --- EXORCISMO: borrar fantasmas (file_path que ya no existe en input actual) ---
        cur = conn.execute("""
        DELETE FROM cfdi_index
        WHERE NOT EXISTS (
          SELECT 1 FROM scan_paths s
          WHERE s.file_path = cfdi_index.file_path
        );
        """)
        deleted = cur.rowcount if cur.rowcount is not None else 0

    ensure_indexes(conn)

    # Conteo PR<->PR (sin export todavía)
    q = """
    SELECT COUNT(*)
    FROM cfdi_index i
    WHERE EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_emisor)
      AND EXISTS (SELECT 1 FROM rfcs_relatedparties r WHERE r.rfc = i.rfc_receptor)
    """
    matches = conn.execute(q).fetchone()[0]

    print("----- RESUMEN -----")
    print(f"Insertados/actualizados OK: {ok}")
    print(f"Errores: {errs}")
    print(f"Exorcismo (fantasmas eliminados): {deleted}")
    print(f"PR<->PR (según lista): {matches}")
    print(f"DB: {db_path.resolve()}")

    conn.close()


if __name__ == "__main__":
    main()

