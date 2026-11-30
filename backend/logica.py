import pandas as pd
from database.excel_db import (
    obtener_productos,
    obtener_stock_sedes,
    obtener_bitacora_iso,
    obtener_movimientos,
    registrar_movimiento
)

def filtrar_productos_por_presupuesto_y_sede(
    presupuesto_max: float = None, 
    categoria: str = None, 
    sede: str = None
) -> pd.DataFrame:
    """
    Filtra los productos limpios (Base Apta) cruzando información con stock multisede
    por presupuesto máximo en Soles (S/), categoría y disponibilidad en la sede indicada.
    Sedes válidas: 'Arequipa', 'Lima', 'Juliaca', 'Tacna'.
    """
    df_prod = obtener_productos()
    df_sedes = obtener_stock_sedes()

    if df_prod.empty:
        return pd.DataFrame()

    # Si tenemos stock de sedes, fusionar para tener visibilidad multisede
    if not df_sedes.empty and "id_producto" in df_sedes.columns and "id_producto" in df_prod.columns:
        # Evitar duplicar columnas comunes excepto id_producto
        cols_to_use = [c for c in df_sedes.columns if c not in ["nombre", "categoria"]]
        df_merged = pd.merge(df_prod, df_sedes[cols_to_use], on="id_producto", how="left")
    else:
        df_merged = df_prod.copy()

    # Filtrar por presupuesto máximo en soles
    if presupuesto_max is not None and presupuesto_max > 0:
        if "precio_soles" in df_merged.columns:
            df_merged = df_merged[df_merged["precio_soles"] <= float(presupuesto_max)]

    # Filtrar por categoría (si se especifica y no es 'Todas' o vacía)
    if categoria and categoria.strip().lower() not in ["todos", "todas", ""]:
        if "categoria" in df_merged.columns:
            df_merged = df_merged[df_merged["categoria"].str.lower() == categoria.strip().lower()]

    # Filtrar por sede y stock disponible > 0
    if sede and sede.strip():
        sede_clean = sede.strip().capitalize()
        if sede_clean in ["Arequipa", "Lima", "Juliaca", "Tacna"]:
            if sede_clean in df_merged.columns:
                df_merged = df_merged[df_merged[sede_clean] > 0]
        else:
            # Si se pasa una sede general o stock_actual global
            if "stock_actual" in df_merged.columns:
                df_merged = df_merged[df_merged["stock_actual"] > 0]

    return df_merged

def calcular_metricas_iso25012() -> dict:
    """
    Calcula el resumen de métricas de calidad de datos bajo ISO/IEC 25012:
    - Total de productos válidos (Base Apta)
    - Total de rechazos registrados en bitácora
    - Porcentaje de aptitud de datos
    """
    df_prod = obtener_productos()
    df_bitacora = obtener_bitacora_iso()

    total_validos = int(len(df_prod))
    total_rechazados = int(len(df_bitacora))
    total_registros = total_validos + total_rechazados

    porcentaje_aptitud = (
        (total_validos / total_registros) * 100.0 if total_registros > 0 else 0.0
    )

    return {
        "total_validos": total_validos,
        "total_rechazados": total_rechazados,
        "total_registros": total_registros,
        "porcentaje_aptitud": round(porcentaje_aptitud, 2)
    }

def registrar_cotizacion_o_reserva(
    id_producto: str, 
    sede: str, 
    tipo: str = "Reserva", 
    cantidad: int = 1, 
    usuario: str = "cliente_web"
) -> bool:
    """
    Registra una cotización o reserva de cliente en la hoja 'Movimientos',
    actualizando el stock correspondiente mediante registrar_movimiento.
    """
    return registrar_movimiento(
        id_producto=id_producto,
        sede=sede,
        tipo=tipo,
        cantidad=cantidad,
        usuario=usuario
    )
