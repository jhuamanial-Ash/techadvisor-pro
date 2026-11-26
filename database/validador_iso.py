import os
os.environ["DISABLE_PANDERA_IMPORT_WARNING"] = "True"

import pandas as pd
import pandera.pandas as pa
from pandera import Column, Check, DataFrameSchema
from pandera.errors import SchemaErrors

# Definir esquema Pandera para validación ISO/IEC 25012
inventario_schema = DataFrameSchema({
    "id_producto": Column(str, checks=[Check.str_matches(r"^REM-\d+$")], nullable=False, unique=True, coerce=True),
    "nombre": Column(str, nullable=False),
    "categoria": Column(str, nullable=False),
    "marca": Column(str, nullable=True, coerce=True),
    "precio_soles": Column(float, checks=[Check.gt(0)], nullable=False, coerce=True),
    "stock_actual": Column(int, checks=[Check.ge(0)], nullable=False, coerce=True),
    "stock_minimo": Column(int, checks=[Check.ge(0)], nullable=False, coerce=True),
    "imagen_url": Column(str, nullable=True, coerce=True),
}, strict=False)

def normalizar_datos(df_crudo: pd.DataFrame) -> pd.DataFrame:
    """
    Normaliza previamente el DataFrame crudo con Pandas:
    - Limpia espacios y símbolos en precios (S/, comas).
    - Convierte stock con valores como '>10' a enteros (ej. 12).
    - Asegura tipos de datos básicos y preserva 'fila_origen'.
    """
    df = df_crudo.copy()
    
    # Preservar fila de origen (1-based index excluyendo cabecera)
    if "fila_origen" not in df.columns:
        df["fila_origen"] = range(1, len(df) + 1)
        
    # Limpiar columnas de texto
    for col in ["id_producto", "nombre", "categoria", "marca", "imagen_url"]:
        if col in df.columns:
            s = df[col].astype(str).str.strip()
            s[s.isin(["nan", "None", "nat", ""])] = None
            df[col] = s

    # Normalizar precio_soles
    if "precio_soles" in df.columns:
        if df["precio_soles"].dtype == object:
            df["precio_soles"] = (
                df["precio_soles"]
                .astype(str)
                .str.replace("S/", "", regex=False)
                .str.replace("s/", "", regex=False)
                .str.replace(",", "", regex=False)
                .str.strip()
            )
        df["precio_soles"] = pd.to_numeric(df["precio_soles"], errors="coerce")

    # Normalizar stock_actual (manejo especial para '>10' o similares)
    if "stock_actual" in df.columns:
        if df["stock_actual"].dtype == object:
            df["stock_actual"] = (
                df["stock_actual"]
                .astype(str)
                .str.strip()
            )
            # Reemplazar formatos especiales como '>10' por 12
            df.loc[df["stock_actual"].str.contains(r">", na=False), "stock_actual"] = "12"
        df["stock_actual"] = pd.to_numeric(df["stock_actual"], errors="coerce").fillna(0).astype(int)

    # Normalizar stock_minimo
    if "stock_minimo" in df.columns:
        df["stock_minimo"] = pd.to_numeric(df["stock_minimo"], errors="coerce").fillna(2).astype(int)

    return df

def validar_inventario(df_crudo: pd.DataFrame) -> dict:
    """
    Ejecuta la validación de calidad de datos bajo ISO/IEC 25012.
    Retorna un diccionario con:
    - 'base_apta': DataFrame con registros correctos.
    - 'bitacora_iso': DataFrame con registros observados y motivo.
    - 'aptitud_archivo_pct': float con el porcentaje de aptitud.
    """
    if df_crudo.empty:
        return {
            "base_apta": pd.DataFrame(columns=df_crudo.columns),
            "bitacora_iso": pd.DataFrame(columns=["fila_origen", "id_producto", "regla_incumplida", "accion_tomada"]),
            "aptitud_archivo_pct": 0.0
        }

    df_norm = normalizar_datos(df_crudo)
    
    indices_invalidos = set()
    registros_bitacora = []

    # Validar con Pandera (lazy=True)
    try:
        inventario_schema.validate(df_norm, lazy=True)
    except SchemaErrors as err:
        failure_cases = err.failure_cases
        for _, row in failure_cases.iterrows():
            idx = row.get("index")
            col = row.get("column")
            check = row.get("check")
            failure_val = row.get("failure_case")
            
            if idx is not None and pd.notna(idx):
                try:
                    idx_int = int(idx)
                    indices_invalidos.add(idx_int)
                    
                    if idx_int < len(df_norm):
                        fila_orig = df_norm.loc[idx_int, "fila_origen"]
                        prod_id = df_norm.loc[idx_int, "id_producto"] if "id_producto" in df_norm.columns else "N/A"
                        
                        regla = f"Columna '{col}' falló validación [{check}]: valor '{failure_val}'"
                        registros_bitacora.append({
                            "fila_origen": fila_orig,
                            "id_producto": prod_id if pd.notna(prod_id) else "N/A",
                            "regla_incumplida": regla,
                            "accion_tomada": "Excluido de base apta y registrado en Bitácora ISO 25012"
                        })
                except (ValueError, KeyError):
                    continue

    # Verificar también duplicados explícitos en id_producto si los hubiera
    if "id_producto" in df_norm.columns:
        duplicados = df_norm[df_norm.duplicated(subset=["id_producto"], keep=False)]
        for idx_dup, row_dup in duplicados.iterrows():
            if idx_dup not in indices_invalidos:
                indices_invalidos.add(idx_dup)
                registros_bitacora.append({
                    "fila_origen": row_dup["fila_origen"],
                    "id_producto": row_dup["id_producto"],
                    "regla_incumplida": f"id_producto duplicado: '{row_dup['id_producto']}'",
                    "accion_tomada": "Excluido de base apta por duplicidad"
                })

    # Separar base apta y bitácora
    base_apta = df_norm.drop(index=list(indices_invalidos), errors="ignore").reset_index(drop=True)
    
    # Crear DataFrame de bitácora
    if registros_bitacora:
        bitacora_iso = pd.DataFrame(registros_bitacora)
        bitacora_iso = bitacora_iso.drop_duplicates(subset=["fila_origen", "regla_incumplida"]).reset_index(drop=True)
    else:
        bitacora_iso = pd.DataFrame(columns=["fila_origen", "id_producto", "regla_incumplida", "accion_tomada"])

    total_crudo = len(df_crudo)
    total_aptos = len(base_apta)
    aptitud_archivo_pct = (total_aptos / total_crudo * 100) if total_crudo > 0 else 0.0

    return {
        "base_apta": base_apta,
        "bitacora_iso": bitacora_iso,
        "aptitud_archivo_pct": round(aptitud_archivo_pct, 2)
    }
