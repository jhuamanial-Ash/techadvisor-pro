import os
import pandas as pd
from datetime import datetime

DEFAULT_DB_PATH = "data/inventario_rematazo.xlsx"

def obtener_productos(db_path: str = DEFAULT_DB_PATH) -> pd.DataFrame:
    """
    Lee y retorna el DataFrame de productos activos (Base Apta) desde la hoja 'Productos'.
    """
    if not os.path.exists(db_path):
        return pd.DataFrame(columns=[
            "id_producto", "nombre", "categoria", "marca", 
            "precio_soles", "stock_actual", "stock_minimo", "imagen_url"
        ])
    try:
        df = pd.read_excel(db_path, sheet_name="Productos")
        return df
    except Exception as e:
        print(f"[Error] Al leer la hoja 'Productos' de {db_path}: {e}")
        return pd.DataFrame()

def obtener_stock_sedes(db_path: str = DEFAULT_DB_PATH) -> pd.DataFrame:
    """
    Lee y retorna el DataFrame de distribución de stock multisede desde la hoja 'Stock_Sedes'.
    """
    if not os.path.exists(db_path):
        return pd.DataFrame(columns=[
            "id_producto", "nombre", "categoria", 
            "Arequipa", "Lima", "Juliaca", "Tacna", "Stock_Total"
        ])
    try:
        df = pd.read_excel(db_path, sheet_name="Stock_Sedes")
        return df
    except Exception as e:
        print(f"[Error] Al leer la hoja 'Stock_Sedes' de {db_path}: {e}")
        return pd.DataFrame()

def obtener_bitacora_iso(db_path: str = DEFAULT_DB_PATH) -> pd.DataFrame:
    """
    Lee y retorna el DataFrame de la bitácora de auditoría ISO/IEC 25012 desde la hoja 'Bitacora_ISO25012'.
    """
    if not os.path.exists(db_path):
        return pd.DataFrame(columns=[
            "fila_origen", "id_producto", "regla_incumplida", "accion_tomada"
        ])
    try:
        df = pd.read_excel(db_path, sheet_name="Bitacora_ISO25012")
        return df
    except Exception as e:
        print(f"[Error] Al leer la hoja 'Bitacora_ISO25012' de {db_path}: {e}")
        return pd.DataFrame()

def obtener_movimientos(db_path: str = DEFAULT_DB_PATH) -> pd.DataFrame:
    """
    Lee y retorna el DataFrame de movimientos de inventario desde la hoja 'Movimientos'.
    """
    if not os.path.exists(db_path):
        return pd.DataFrame(columns=[
            "fecha", "id_producto", "sede", "tipo", "cantidad", "usuario"
        ])
    try:
        df = pd.read_excel(db_path, sheet_name="Movimientos")
        return df
    except Exception as e:
        print(f"[Error] Al leer la hoja 'Movimientos' de {db_path}: {e}")
        return pd.DataFrame()

def registrar_movimiento(
    id_producto: str, 
    sede: str, 
    tipo: str, 
    cantidad: int, 
    usuario: str = "administrador", 
    db_path: str = DEFAULT_DB_PATH
) -> bool:
    """
    Registra un movimiento de inventario (Entrada/Salida/Venta), actualizando:
    1. La hoja 'Movimientos' (añadiendo el registro).
    2. La hoja 'Stock_Sedes' (ajustando el stock en la sede especificada y Stock_Total).
    3. La hoja 'Productos' (actualizando stock_actual).
    Retorna True si la operación es exitosa, False en caso contrario.
    """
    try:
        if not os.path.exists(db_path):
            print(f"[Error] El archivo de base de datos {db_path} no existe.")
            return False

        # Leer todas las hojas existentes para preservar la integridad de las 4 hojas
        with pd.ExcelFile(db_path) as xls:
            sheets = {sheet: pd.read_excel(xls, sheet_name=sheet) for sheet in xls.sheet_names}

        # Asegurar que existan las 4 hojas requeridas
        for required_sheet in ["Productos", "Bitacora_ISO25012", "Stock_Sedes", "Movimientos"]:
            if required_sheet not in sheets:
                if required_sheet == "Movimientos":
                    sheets[required_sheet] = pd.DataFrame(columns=["fecha", "id_producto", "sede", "tipo", "cantidad", "usuario"])
                elif required_sheet == "Stock_Sedes":
                    sheets[required_sheet] = pd.DataFrame(columns=["id_producto", "nombre", "categoria", "Arequipa", "Lima", "Juliaca", "Tacna", "Stock_Total"])
                elif required_sheet == "Productos":
                    sheets[required_sheet] = pd.DataFrame(columns=["id_producto", "nombre", "categoria", "marca", "precio_soles", "stock_actual", "stock_minimo", "imagen_url"])
                else:
                    sheets[required_sheet] = pd.DataFrame(columns=["fila_origen", "id_producto", "regla_incumplida", "accion_tomada"])

        df_prod = sheets["Productos"]
        df_sedes = sheets["Stock_Sedes"]
        df_movs = sheets["Movimientos"]

        # Verificar si el producto existe
        if id_producto not in df_prod["id_producto"].values:
            print(f"[Error] Producto {id_producto} no encontrado en la base de datos.")
            return False

        # Determinar signo del cambio (Entrada vs Salida/Venta)
        tipo_lower = tipo.lower()
        es_entrada = any(t in tipo_lower for t in ["entrada", "devolucion", "ingreso", "compra"])
        delta = cantidad if es_entrada else -abs(cantidad)

        # Actualizar stock en Stock_Sedes
        if sede in df_sedes.columns:
            mask_sede = df_sedes["id_producto"] == id_producto
            if mask_sede.any():
                stock_actual_sede = int(df_sedes.loc[mask_sede, sede].values[0])
                nuevo_stock_sede = max(0, stock_actual_sede + delta)
                df_sedes.loc[mask_sede, sede] = nuevo_stock_sede
                
                # Recalcular Stock_Total
                sedes_cols = [c for c in ["Arequipa", "Lima", "Juliaca", "Tacna"] if c in df_sedes.columns]
                df_sedes.loc[mask_sede, "Stock_Total"] = df_sedes.loc[mask_sede, sedes_cols].sum(axis=1)

        # Actualizar stock_actual en Productos
        mask_prod = df_prod["id_producto"] == id_producto
        if mask_prod.any():
            stock_actual_prod = int(df_prod.loc[mask_prod, "stock_actual"].values[0])
            nuevo_stock_prod = max(0, stock_actual_prod + delta)
            df_prod.loc[mask_prod, "stock_actual"] = nuevo_stock_prod

        # Añadir nuevo movimiento
        nuevo_movimiento = pd.DataFrame([{
            "fecha": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "id_producto": id_producto,
            "sede": sede,
            "tipo": tipo,
            "cantidad": abs(cantidad),
            "usuario": usuario
        }])
        df_movs = pd.concat([df_movs, nuevo_movimiento], ignore_index=True)
        sheets["Movimientos"] = df_movs
        sheets["Productos"] = df_prod
        sheets["Stock_Sedes"] = df_sedes

        # Escribir de vuelta a Excel preservando las 4 hojas
        with pd.ExcelWriter(db_path, engine="openpyxl") as writer:
            for sheet_name, df_data in sheets.items():
                df_data.to_excel(writer, sheet_name=sheet_name, index=False)

        print(f"[DB] Movimiento registrado exitosamente para {id_producto} ({tipo}, {cantidad} un. en {sede}).")
        return True

    except Exception as e:
        print(f"[Error] Al registrar movimiento para {id_producto}: {e}")
        return False
