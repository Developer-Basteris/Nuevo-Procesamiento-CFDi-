from pathlib import Path
import zipfile
import argparse

def get_input_dir() -> Path:
    ap = argparse.ArgumentParser(description="Descomprime ZIPs dentro de <project>/input (recursivo y profundo).")
    ap.add_argument(
        "--project",
        default=".",
        help="Carpeta raíz del proyecto (contiene input/ y output/). Default: ."
    )
    args = ap.parse_args()
    project = Path(args.project).resolve()
    return project / "input"

def unzip_all_deep(input_dir: Path):
    """
    Descomprime ZIPs en input_dir (recursivo) y vuelve a buscar ZIPs nuevos
    hasta que ya no existan ZIPs por extraer.
    """
    extracted_total = 0
    round_n = 0

    while True:
        round_n += 1
        zips = sorted(input_dir.rglob("*.zip"))
        print(f"[Ronda {round_n}] ZIP encontrados: {len(zips)}")

        extracted_this_round = 0

        for z in zips:
            target_dir = z.with_suffix("")  # quita .zip
            if target_dir.exists():
                continue

            print(f"Extrayendo: {z} -> {target_dir}")
            target_dir.mkdir(parents=True, exist_ok=True)

            try:
                with zipfile.ZipFile(z, "r") as zip_ref:
                    errores_en_zip = 0

                    for member in zip_ref.infolist():
                        try:
                            zip_ref.extract(member, target_dir)
                        except Exception as e_member:
                            errores_en_zip += 1
                            print(
                                f"  ⚠️ CORRUPTO (se ignora): "
                                f"{z.name} -> {member.filename} | {e_member}"
                            )

                extracted_this_round += 1
                extracted_total += 1

                if errores_en_zip > 0:
                    print(f"  ⚠️ {z.name}: {errores_en_zip} archivo(s) corrupto(s) ignorado(s).")

            except Exception as e:
                # Error grave: el ZIP completo no pudo abrirse
                print(f"ERROR con {z.name} (ZIP no se pudo abrir): {e}")

        if extracted_this_round == 0:
            print(f"Listo. Rondas ejecutadas: {round_n-1}. ZIPs extraídos total: {extracted_total}")
            break

def main():
    input_dir = get_input_dir()

    if not input_dir.exists():
        print(f"No existe: {input_dir}")
        return

    unzip_all_deep(input_dir)
    print("Preparación de input terminada.")

if __name__ == "__main__":
    main()