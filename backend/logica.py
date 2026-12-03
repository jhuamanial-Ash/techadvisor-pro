import os
import sqlite3
from datetime import datetime
import pandas as pd
from database.etl_rematazo import sincronizar_catalogo

DB_PATH = "data/rematazo.db"

def _asegurar_db():
    """Verifica si data/rematazo.db existe; si no, ejecuta la sincronización inicial."""
    if not os.path.exists(DB_PATH):
        sincronizar_catalogo(DB_PATH)

def filtrar_productos_por_presupuesto_y_sede(
    presupuesto_max: float = None, 
    sede: str = "Todas", 
    categoria: str = "Todas"
) -> pd.DataFrame:
    """
    Filtra productos realizando INNER JOIN entre productos, categorias, inventario_sede y sedes.
    Usa parámetros SQL (?) y devuelve las columnas requeridas:
    id_producto, codigo, producto, categoria, precio_soles, imagen_url, producto_url, sede, stock, punto_reposicion.
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    query = """
        SELECT 
            p.id_producto,
            p.codigo,
            p.nombre AS producto,
            c.nombre AS categoria,
            p.precio_soles,
            p.imagen_url,
            p.producto_url,
            s.nombre AS sede,
            i.stock,
            i.punto_reposicion
        FROM productos p
        INNER JOIN categorias c ON p.id_categoria = c.id_categoria
        INNER JOIN inventario_sede i ON p.id_producto = i.id_producto
        INNER JOIN sedes s ON i.id_sede = s.id_sede
        WHERE p.activo = 1
    """
    params = []
    
    if presupuesto_max is not None and str(presupuesto_max).strip() != "" and float(presupuesto_max) > 0:
        query += " AND p.precio_soles <= ?"
        params.append(float(presupuesto_max))
        
    if sede and sede.strip().lower() not in ["todas", "todos", ""]:
        sede_clean = sede.strip().capitalize()
        if sede_clean in ["Arequipa", "Lima", "Juliaca", "Tacna"]:
            query += " AND s.nombre = ?"
            params.append(sede_clean)
        else:
            query += " AND s.nombre = ?"
            params.append(sede.strip())
            
    if categoria and categoria.strip().lower() not in ["todas", "todos", ""]:
        query += " AND c.nombre = ?"
        params.append(categoria.strip())
        
    query += " ORDER BY p.precio_soles ASC;"
    
    try:
        df = pd.read_sql_query(query, conn, params=params)
    except Exception as e:
        print(f"[DB Error] filtrar_productos_por_presupuesto_y_sede: {e}")
        df = pd.DataFrame(columns=[
            "id_producto", "codigo", "producto", "categoria", 
            "precio_soles", "imagen_url", "producto_url", "sede", "stock", "punto_reposicion"
        ])
    finally:
        conn.close()
        
    return df

def calcular_metricas_iso25012() -> dict:
    """
    Consulta productos (válidos), auditoria_iso25012 (rechazados) e historial_sincronizacion (última ejecución).
    Devuelve un diccionario con: total_registros, validos, rechazados, porcentaje_aptitud, df_validos, df_rechazados, info_sync.
    (También incluye aliases total_validos y total_rechazados para compatibilidad).
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    
    try:
        df_validos = pd.read_sql_query("SELECT * FROM productos WHERE activo = 1;", conn)
        df_rechazados = pd.read_sql_query("SELECT * FROM auditoria_iso25012;", conn)
        df_sync = pd.read_sql_query("SELECT * FROM historial_sincronizacion ORDER BY id_sync DESC LIMIT 1;", conn)
    except Exception as e:
        print(f"[DB Error] calcular_metricas_iso25012: {e}")
        df_validos = pd.DataFrame()
        df_rechazados = pd.DataFrame()
        df_sync = pd.DataFrame()
    finally:
        conn.close()
        
    validos = int(len(df_validos))
    rechazados = int(len(df_rechazados))
    total_registros = validos + rechazados
    porcentaje_aptitud = round((validos / total_registros * 100.0) if total_registros > 0 else 0.0, 2)
    
    info_sync = df_sync.to_dict(orient="records")[0] if not df_sync.empty else {}
    
    return {
        "total_registros": total_registros,
        "validos": validos,
        "total_validos": validos,
        "rechazados": rechazados,
        "total_rechazados": rechazados,
        "porcentaje_aptitud": porcentaje_aptitud,
        "df_validos": df_validos,
        "df_rechazados": df_rechazados,
        "info_sync": info_sync
    }

def registrar_cotizacion_o_reserva(
    codigo_producto, 
    sede, 
    tipo_operacion: str = "Reserva", 
    cantidad: int = 1, 
    cliente: str = "Cliente General",
    **kwargs
) -> tuple[bool, str]:
    """
    Usa PRAGMA foreign_keys = ON y una transacción atómica (with conn:).
    Si tipo_operacion es 'Salida' o 'Reserva', ejecuta:
    UPDATE inventario_sede SET stock = stock - ? WHERE id_producto = ? AND id_sede = ? AND stock >= ?;
    si rowcount != 1, revierte y retorna (False, "Stock insuficiente en la sede seleccionada").
    Inserta el registro en movimientos con fecha actual y retorna (True, "Operación registrada correctamente").
    """
    _asegurar_db()
    
    # Soporte para argumentos alternativos (ej: id_producto en vez de codigo_producto, usuario en vez de cliente, tipo en vez de tipo_operacion)
    prod_ref = kwargs.get("id_producto", codigo_producto)
    tipo_op = kwargs.get("tipo", kwargs.get("tipo_operacion", tipo_operacion))
    cli = kwargs.get("usuario", kwargs.get("cliente", cliente))
    
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    try:
        with conn:
            cursor = conn.cursor()
            
            # Buscar producto por id_producto o por codigo
            cursor.execute(
                "SELECT id_producto FROM productos WHERE id_producto = ? OR codigo = ?;", 
                (str(prod_ref), str(prod_ref))
            )
            row_prod = cursor.fetchone()
            if not row_prod:
                return (False, f"Producto no encontrado: {prod_ref}")
            id_prod = row_prod[0]
            
            # Buscar sede por nombre o id_sede
            cursor.execute(
                "SELECT id_sede FROM sedes WHERE nombre = ? OR id_sede = ?;", 
                (str(sede), sede if isinstance(sede, int) else -1)
            )
            row_sede = cursor.fetchone()
            if not row_sede:
                return (False, f"Sede no encontrada: {sede}")
            id_sede = row_sede[0]
            
            tipo_op_clean = str(tipo_op).strip().capitalize()
            if tipo_op_clean in ['Cotización proforma', 'Cotizacion']:
                tipo_op_clean = 'Cotizacion'
            elif tipo_op_clean not in ['Entrada', 'Salida', 'Reserva', 'Cotizacion']:
                tipo_op_clean = 'Reserva'
                
            qty = int(cantidad)
            if qty <= 0:
                return (False, "La cantidad debe ser mayor a 0")
                
            # Si tipo_operacion es 'Salida' o 'Reserva', decrementar stock atómicamente
            if tipo_op_clean in ['Salida', 'Reserva']:
                cursor.execute("""
                UPDATE inventario_sede 
                SET stock = stock - ? 
                WHERE id_producto = ? AND id_sede = ? AND stock >= ?;
                """, (qty, id_prod, id_sede, qty))
                
                if cursor.rowcount != 1:
                    return (False, "Stock insuficiente en la sede seleccionada")
            elif tipo_op_clean == 'Entrada':
                cursor.execute("""
                UPDATE inventario_sede 
                SET stock = stock + ? 
                WHERE id_producto = ? AND id_sede = ?;
                """, (qty, id_prod, id_sede))
                if cursor.rowcount == 0:
                    cursor.execute("""
                    INSERT INTO inventario_sede (id_producto, id_sede, stock, punto_reposicion)
                    VALUES (?, ?, ?, 2);
                    """, (id_prod, id_sede, qty))
                    
            fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute("""
            INSERT INTO movimientos (id_producto, id_sede, fecha, tipo, cantidad, cliente)
            VALUES (?, ?, ?, ?, ?, ?);
            """, (id_prod, id_sede, fecha_actual, tipo_op_clean, qty, str(cli)))
            
        return (True, "Operación registrada correctamente")
    except Exception as e:
        return (False, f"Error en transacción: {e}")
    finally:
        conn.close()

def obtener_historial_movimientos() -> pd.DataFrame:
    """
    Consulta INNER JOIN entre movimientos, productos y sedes ordenado por m.id_movimiento DESC.
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    query = """
        SELECT 
            m.id_movimiento,
            p.codigo,
            p.nombre AS producto,
            s.nombre AS sede,
            m.fecha,
            m.tipo,
            m.cantidad,
            m.cliente
        FROM movimientos m
        INNER JOIN productos p ON m.id_producto = p.id_producto
        INNER JOIN sedes s ON m.id_sede = s.id_sede
        ORDER BY m.id_movimiento DESC;
    """
    try:
        df = pd.read_sql_query(query, conn)
    except Exception as e:
        print(f"[DB Error] obtener_historial_movimientos: {e}")
        df = pd.DataFrame(columns=[
            "id_movimiento", "codigo", "producto", "sede", "fecha", "tipo", "cantidad", "cliente"
        ])
    finally:
        conn.close()
    return df

def obtener_stock_sedes() -> pd.DataFrame:
    """
    Consulta distribución de stock multisede agrupado por producto y sedes desde SQLite 3FN.
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    query = """
        SELECT 
            p.codigo,
            p.nombre,
            c.nombre AS categoria,
            SUM(CASE WHEN s.nombre = 'Arequipa' THEN i.stock ELSE 0 END) AS Arequipa,
            SUM(CASE WHEN s.nombre = 'Lima' THEN i.stock ELSE 0 END) AS Lima,
            SUM(CASE WHEN s.nombre = 'Juliaca' THEN i.stock ELSE 0 END) AS Juliaca,
            SUM(CASE WHEN s.nombre = 'Tacna' THEN i.stock ELSE 0 END) AS Tacna,
            SUM(i.stock) AS Stock_Total
        FROM productos p
        INNER JOIN categorias c ON p.id_categoria = c.id_categoria
        INNER JOIN inventario_sede i ON p.id_producto = i.id_producto
        INNER JOIN sedes s ON i.id_sede = s.id_sede
        WHERE p.activo = 1
        GROUP BY p.id_producto, p.codigo, p.nombre, c.nombre
        ORDER BY p.codigo ASC;
    """
    try:
        df = pd.read_sql_query(query, conn)
    except Exception as e:
        print(f"[DB Error] obtener_stock_sedes: {e}")
        df = pd.DataFrame(columns=["codigo", "nombre", "categoria", "Arequipa", "Lima", "Juliaca", "Tacna", "Stock_Total"])
    finally:
        conn.close()
    return df

def obtener_alertas_reposicion() -> pd.DataFrame:
    """
    Consulta INNER JOIN donde i.stock < i.punto_reposicion, calculando deficit = (i.punto_reposicion - i.stock),
    ordenado por deficit DESC, p.codigo ASC.
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    query = """
        SELECT 
            p.codigo,
            p.nombre AS producto,
            c.nombre AS categoria,
            s.nombre AS sede,
            i.stock,
            i.punto_reposicion,
            (i.punto_reposicion - i.stock) AS deficit
        FROM inventario_sede i
        INNER JOIN productos p ON i.id_producto = p.id_producto
        INNER JOIN categorias c ON p.id_categoria = c.id_categoria
        INNER JOIN sedes s ON i.id_sede = s.id_sede
        WHERE i.stock < i.punto_reposicion AND p.activo = 1
        ORDER BY deficit DESC, p.codigo ASC;
    """
    try:
        df = pd.read_sql_query(query, conn)
    except Exception as e:
        print(f"[DB Error] obtener_alertas_reposicion: {e}")
        df = pd.DataFrame(columns=[
            "codigo", "producto", "categoria", "sede", "stock", "punto_reposicion", "deficit"
        ])
    finally:
        conn.close()
    return df

def sincronizar_con_web() -> dict:
    """
    Invoca sincronizar_catalogo() de database.etl_rematazo para actualizar precios, imágenes y nuevos productos desde rematazo.pe.
    """
    return sincronizar_catalogo(DB_PATH)
