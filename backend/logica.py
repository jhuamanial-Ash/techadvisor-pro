import os
import sqlite3
import urllib.parse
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
    id_producto, codigo, producto, categoria, precio_soles, producto_url, sede, stock, punto_reposicion.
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
            p.producto_url,
            s.nombre AS sede,
            i.stock,
            i.punto_reposicion
        FROM productos p
        INNER JOIN categorias c ON p.id_categoria = c.id_categoria
        INNER JOIN inventario_sede i ON p.id_producto = i.id_producto
        INNER JOIN sedes s ON i.id_sede = s.id_sede
        WHERE p.activo = 1 AND p.precio_soles > 0 AND p.precio_soles < 99999 AND UPPER(p.nombre) NOT LIKE '%PC COMPLETA%'
    """
    params = []
    
    if presupuesto_max is not None and str(presupuesto_max).strip() != "" and float(presupuesto_max) > 0:
        query += " AND p.precio_soles <= ?"
        params.append(float(presupuesto_max))
        
    if sede and sede.strip().lower() not in ["todas", "todos", ""]:
        sede_val = sede.strip()
        if sede_val.lower() in ["arequipa", "lima", "juliaca", "tacna", "cusco", "chiclayo"]:
            sede_val = sede_val.capitalize()
        query += " AND s.nombre = ? AND i.stock > 0"
        params.append(sede_val)
            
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
            "precio_soles", "producto_url", "sede", "stock", "punto_reposicion"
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

def registrar_lote_cotizacion_o_reserva(
    items: list, 
    sede: str, 
    tipo_operacion: str = "Reserva", 
    cliente: str = "Cliente General"
) -> tuple[bool, str]:
    """
    Registra múltiples ítems del carrito en la tabla movimientos dentro de una sola transacción atómica,
    actualizando el stock si es 'Reserva' o 'Salida'.
    """
    if not items:
        return (False, "El carrito de proforma está vacío.")
        
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    try:
        with conn:
            cursor = conn.cursor()
            
            # Buscar id_sede
            cursor.execute("SELECT id_sede FROM sedes WHERE nombre = ?;", (str(sede),))
            row_sede = cursor.fetchone()
            if not row_sede:
                return (False, f"Sede no encontrada: {sede}")
            id_sede = row_sede[0]
            
            tipo_op_clean = str(tipo_operacion).strip().capitalize()
            if tipo_op_clean in ['Cotización proforma', 'Cotizacion']:
                tipo_op_clean = 'Cotizacion'
            elif tipo_op_clean not in ['Entrada', 'Salida', 'Reserva', 'Cotizacion']:
                tipo_op_clean = 'Reserva'
                
            fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            for item in items:
                id_prod = item.get("id_producto")
                qty = int(item.get("cantidad", 1))
                if qty <= 0:
                    raise ValueError(f"Cantidad inválida para producto {item.get('codigo')}")
                    
                # Verificar stock si es reserva o salida
                if tipo_op_clean in ['Salida', 'Reserva']:
                    cursor.execute("""
                    UPDATE inventario_sede 
                    SET stock = stock - ? 
                    WHERE id_producto = ? AND id_sede = ? AND stock >= ?;
                    """, (qty, id_prod, id_sede, qty))
                    
                    if cursor.rowcount != 1:
                        raise ValueError(f"Stock insuficiente en la sede {sede} para el producto {item.get('codigo')} - {item.get('producto')}")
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
                        
                cursor.execute("""
                INSERT INTO movimientos (id_producto, id_sede, fecha, tipo, cantidad, cliente)
                VALUES (?, ?, ?, ?, ?, ?);
                """, (id_prod, id_sede, fecha_actual, tipo_op_clean, qty, str(cliente)))
                
        return (True, f"¡Solicitud registrada exitosamente para {cliente} ({len(items)} ítems)!")
    except Exception as e:
        return (False, f"Error en transacción de lote: {e}")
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

def registrar_movimientos_lote(
    items: list, 
    tipo_solicitud: str = "Reserva", 
    sede_nombre: str = "Arequipa", 
    cliente: str = "Cliente General"
) -> tuple[bool, str]:
    """
    Recibe una lista de diccionarios (codigo, cantidad, precio_soles, [sede]), abre una sola conexión SQLite
    y registra todos los ítems en la tabla movimientos dentro de una única transacción.
    Soporta carritos multisede: cada ítem puede especificar su propia 'sede' (si no, usa sede_nombre).
    Descuenta stock en inventario_sede solo si tipo_solicitud == 'Reserva' y valida stock suficiente.
    Si es 'Cotización', solo registra el movimiento sin descontar stock.
    Devuelve un mensaje detallando las sedes involucradas si hay más de una.
    """
    if not items:
        return (False, "La lista de ítems está vacía.")
        
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    sedes_involucradas = set()
    
    try:
        with conn:
            cursor = conn.cursor()
            
            # Normalizar tipo_solicitud
            tipo_op_clean = str(tipo_solicitud).strip().capitalize()
            if tipo_op_clean in ['Cotización proforma', 'Cotizacion', 'Cotización']:
                tipo_op_clean = 'Cotizacion'
            elif tipo_op_clean not in ['Entrada', 'Salida', 'Reserva', 'Cotizacion']:
                tipo_op_clean = 'Reserva'
                
            fecha_actual = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            for item in items:
                codigo = item.get("codigo")
                if not codigo:
                    raise ValueError("Cada ítem debe incluir el campo 'codigo'.")
                    
                qty = int(item.get("cantidad", 1))
                if qty <= 0:
                    raise ValueError(f"Cantidad inválida para el producto con código {codigo}")
                    
                # Determinar sede del ítem (respaldo sede_nombre)
                item_sede = item.get("sede", sede_nombre)
                if not item_sede or str(item_sede).strip() == "":
                    item_sede = sede_nombre
                
                sede_val = str(item_sede).strip()
                if sede_val.lower() in ["arequipa", "lima", "juliaca", "tacna", "cusco", "chiclayo"]:
                    sede_val = sede_val.capitalize()
                
                sedes_involucradas.add(sede_val)
                
                # Buscar id_sede
                cursor.execute("SELECT id_sede FROM sedes WHERE nombre = ?;", (sede_val,))
                row_sede = cursor.fetchone()
                if not row_sede:
                    raise ValueError(f"Sede no encontrada: {sede_val}")
                id_sede = row_sede[0]
                
                # Buscar id_producto por código
                cursor.execute("SELECT id_producto FROM productos WHERE codigo = ?;", (str(codigo),))
                row_prod = cursor.fetchone()
                if not row_prod:
                    raise ValueError(f"Producto con código {codigo} no encontrado en la base de datos.")
                id_prod = row_prod[0]
                
                # Descontar stock solo si tipo_solicitud == 'Reserva'
                if tipo_op_clean == 'Reserva':
                    cursor.execute("""
                    UPDATE inventario_sede 
                    SET stock = stock - ? 
                    WHERE id_producto = ? AND id_sede = ? AND stock >= ?;
                    """, (qty, id_prod, id_sede, qty))
                    
                    if cursor.rowcount != 1:
                        raise ValueError(f"Stock insuficiente en la sede {sede_val} para el producto {codigo}")
                
                # Registrar movimiento
                cursor.execute("""
                INSERT INTO movimientos (id_producto, id_sede, fecha, tipo, cantidad, cliente)
                VALUES (?, ?, ?, ?, ?, ?);
                """, (id_prod, id_sede, fecha_actual, tipo_op_clean, qty, str(cliente)))
                
        # Construir mensaje indicando sedes involucradas
        lista_sedes_str = ", ".join(sorted(list(sedes_involucradas)))
        msg_sede_info = f" (Sedes involucradas: {lista_sedes_str})" if len(sedes_involucradas) > 1 else f" (Sede: {list(sedes_involucradas)[0]})"
        
        return (True, f"Operación '{tipo_op_clean}' registrada exitosamente para {cliente} ({len(items)} ítems){msg_sede_info}.")
    except Exception as e:
        return (False, f"Error en transacción de movimientos por lote: {e}")
    finally:
        conn.close()

def anular_movimiento(id_movimiento: int) -> tuple[bool, str]:
    """
    Abre la conexión a data/rematazo.db con PRAGMA foreign_keys = ON; y dentro de una transacción atómica:
    - Consulta id_producto, id_sede, tipo, cantidad en movimientos para ese id_movimiento. Si no existe, retorna (False, "Movimiento no encontrado.").
    - Si el tipo es 'Reserva' (insensible a mayúsculas), suma la cantidad de vuelta al inventario de esa sede.
    - Elimina la fila de movimientos.
    - Retorna (True, mensaje_confirmacion) indicando si se restauró el stock o si solo se anuló la cotización.
    """
    _asegurar_db()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    try:
        with conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id_producto, id_sede, tipo, cantidad FROM movimientos WHERE id_movimiento = ?;",
                (int(id_movimiento),)
            )
            row = cursor.fetchone()
            if not row:
                return (False, "Movimiento no encontrado.")
                
            id_prod, id_sede, tipo_op, cantidad = row
            
            restaurado = False
            if str(tipo_op).strip().lower() == 'reserva':
                cursor.execute("""
                UPDATE inventario_sede 
                SET stock = stock + ? 
                WHERE id_producto = ? AND id_sede = ?;
                """, (cantidad, id_prod, id_sede))
                restaurado = True
                
            cursor.execute(
                "DELETE FROM movimientos WHERE id_movimiento = ?;",
                (int(id_movimiento),)
            )
            
            if restaurado:
                msg = f"Movimiento #{id_movimiento} anulado correctamente. Se restauraron {cantidad} unidades al inventario."
            else:
                msg = f"Movimiento #{id_movimiento} anulado correctamente (cotización)."
                
        return (True, msg)
    except Exception as e:
        return (False, f"Error en anulación de movimiento: {e}")
    finally:
        conn.close()

def generar_enlace_whatsapp(
    telefono_cliente: str, 
    cliente: str, 
    vendedor: str, 
    sede: str, 
    tipo_operacion: str, 
    items: list[dict], 
    total: float
) -> str:
    """
    Genera un enlace de WhatsApp con una plantilla profesional y cálida para Reserva o Cotización de Rematazo.pe,
    integrando Google Gemini (gemini-2.5-flash) y carga de .env.
    """
    from dotenv import load_dotenv
    load_dotenv()

    def limpiar_mojibake(texto: str) -> str:
        if not isinstance(texto, str):
            return texto
        try:
            return texto.encode("latin1").decode("utf-8")
        except Exception:
            return texto

    cliente = limpiar_mojibake(cliente)
    vendedor = limpiar_mojibake(vendedor)
    sede = limpiar_mojibake(sede)

    telefono_limpio = "".join(filter(str.isdigit, str(telefono_cliente)))
    if len(telefono_limpio) == 9:
        telefono_limpio = "51" + telefono_limpio
    elif not telefono_limpio:
        telefono_limpio = "51999999999"

    tipo_op_clean = str(tipo_operacion).strip().capitalize()
    if tipo_op_clean in ['Cotización proforma', 'Cotizacion', 'Cotización']:
        tipo_op_clean = 'Cotización'
    else:
        tipo_op_clean = 'Reserva'

    detalle_items = ""
    for idx, item in enumerate(items, 1):
        codigo = item.get("codigo", "N/D")
        sku_val = item.get("sku", item.get("id_producto", codigo))
        producto = limpiar_mojibake(item.get("producto", "Producto"))
        cantidad = item.get("cantidad", 1)
        precio = item.get("precio_soles", 0.0)
        subtotal = cantidad * precio
        detalle_items += f"\u25b8 {cantidad}x {producto} ([SKU: {sku_val}] - Cód: {codigo}) - S/ {subtotal:.2f}\n"

    # Plantilla de respaldo con símbolos BMP de 3 bytes permitidos: \u2728, \u2705, \u25b8, \u26a1, \u2714
    if tipo_op_clean == 'Reserva':
        texto_base = (
            f"\u2728 _¡Hola, *{cliente}*_!\n\n"
            f"Te saluda *{vendedor}* de \u26a1 *Rematazo.pe*.\n\n"
            f"\u2705 ¡Excelente noticia! Hemos registrado exitosamente tu *Reserva* en nuestra sede de \u25b8 *{sede}*.\n\n"
            f"\u2714 *Detalle de tus productos separados:*\n"
            f"{detalle_items}\n"
            f"\u2728 *Monto Total:* *S/ {total:.2f}*\n\n"
            f"\u26a1 *Importante:* Tus equipos ya están apartados esperándote. Acércate por tienda para realizar el pago y recogerlos.\n\n"
            f"\u2705 ¡Quedamos a tu entera disposición y muchas gracias por confiar en nosotros!"
        )
    else:
        texto_base = (
            f"\u2728 _¡Hola, *{cliente}*_!\n\n"
            f"Te saluda *{vendedor}* de \u26a1 *Rematazo.pe*.\n\n"
            f"\u2705 Aquí tienes el detalle de tu *Cotización* solicitada para la sede de \u25b8 *{sede}*:\n\n"
            f"\u2714 *Detalle de productos cotizados:*\n"
            f"{detalle_items}\n"
            f"\u2728 *Total Estimado:* *S/ {total:.2f}*\n\n"
            f"\u26a1 *Nota:* Esta proforma es sin compromiso y los precios/stock están sujetos a disponibilidad al concretar.\n\n"
            f"\u2705 ¡Escríbenos si tienes cualquier duda o consulta!"
        )

    texto_final = texto_base

    try:
        from google import genai
        client = genai.Client()
        
        prompt = (
            "Eres un Asesor Comercial cálido, cercano, amigable y experto de Rematazo.pe S.A.C. "
            "Redacta un mensaje de WhatsApp cálido y cercano de máximo 12 líneas para el cliente de parte del vendedor, basándote estrictamente en los siguientes datos:\n"
            f"- Tipo de operación: {tipo_op_clean}\n"
            f"- Cliente: {cliente}\n"
            f"- Vendedor: {vendedor}\n"
            f"- Sede: {sede}\n"
            f"- Monto Total: S/ {total:.2f}\n"
            f"- Detalle de productos:\n{detalle_items}\n\n"
            "Instrucciones obligatorias:\n"
            "- Máximo 12 líneas de extensión.\n"
            "- PROHIBIDO usar emojis de 4 bytes. Usa ÚNICAMENTE símbolos BMP permitidos como \\u2728, \\u2705, \\u25b8, \\u26a1, \\u2714.\n"
            "- Usa formato nativo (*negrita*, _cursiva_).\n"
            "- Si es Reserva: menciona que su stock ya está separado y apartado para su pago y recojo en la tienda de esa sede.\n"
            "- Si es Cotización: menciona que es una cotización/proforma sin compromiso.\n"
            "- Devuelve ÚNICAMENTE el texto final del mensaje, sin explicaciones ni introducciones adicionales."
        )

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )
        if response and response.text:
            texto_final = response.text.strip()
    except Exception:
        pass

    mensaje_final = texto_final.replace("\\n", "\n")
    mensaje_final = "".join(c for c in mensaje_final if ord(c) <= 0xFFFF)
    texto_codificado = urllib.parse.quote(mensaje_final, encoding="utf-8", safe="")
    return f"https://api.whatsapp.com/send?phone={telefono_limpio}&text={texto_codificado}"


def generar_pdf_proforma(tipo_solicitud: str, sede: str, cliente: str, vendedor: str, items: list, total: float) -> bytes:
    """
    Genera un documento PDF profesional de cotización o reserva usando fpdf2.
    Diseño corporativo Rematazo.pe S.A.C.
    Retorna los bytes del PDF.
    """
    from fpdf import FPDF
    import os

    def limpiar_mojibake(texto: str) -> str:
        if not isinstance(texto, str):
            texto = str(texto) if texto is not None else ""
        try:
            texto = texto.encode("latin1").decode("utf-8")
        except Exception:
            pass
        return texto.encode("latin-1", "replace").decode("latin-1")

    tipo_op = limpiar_mojibake(tipo_solicitud).strip().upper()
    if "RESERVA" in tipo_op:
        titulo_doc = "CONSTANCIA DE RESERVA"
    else:
        titulo_doc = "PROFORMA COMERCIAL"

    sede_clean = limpiar_mojibake(sede)
    cliente_clean = limpiar_mojibake(cliente)
    vendedor_clean = limpiar_mojibake(vendedor)
    fecha_actual = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    codigo_operacion = f"REM-{datetime.now().strftime('%Y%m%d%H%M%S')[-8:]}"

    pdf = FPDF(orientation='P', unit='mm', format='A4')
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    # 1. Cabecera superior: Fondo azul marino oscuro (#0D1B2A), línea inferior verde esmeralda (#10B981) de 4px
    pdf.set_fill_color(13, 27, 42)
    pdf.rect(0, 0, 210, 36, style='F')

    pdf.set_fill_color(16, 185, 129)
    pdf.rect(0, 36, 210, 4, style='F')

    # Logo a la izquierda junto al nombre y subtítulo
    logo_path = "frontend/assets/logo.png"
    if os.path.exists(logo_path):
        try:
            pdf.image(logo_path, x=10, y=6, w=14)
            text_x = 28
        except Exception:
            text_x = 15
    else:
        text_x = 15

    pdf.set_xy(text_x, 8)
    pdf.set_font("helvetica", "B", 13)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(100, 6, limpiar_mojibake("REMATAZO.PE S.A.C."), align="L")

    pdf.set_xy(text_x, 15)
    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(200, 215, 230)
    pdf.cell(100, 5, limpiar_mojibake("TechAdvisor Pro | Gestión de Hardware & Armado de PCs"), align="L")

    # Recuadro arriba a la derecha con código de operación y fecha
    pdf.set_fill_color(27, 59, 72)
    pdf.set_draw_color(16, 185, 129)
    pdf.rect(130, 6, 70, 24, style='DF')

    pdf.set_xy(132, 8)
    pdf.set_font("helvetica", "B", 8)
    pdf.set_text_color(16, 185, 129)
    pdf.cell(66, 4, limpiar_mojibake(f"N° OP: {codigo_operacion}"), align="R")

    pdf.set_xy(132, 14)
    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(240, 245, 250)
    pdf.cell(66, 4, limpiar_mojibake(f"Fecha: {fecha_actual}"), align="R")

    pdf.set_xy(132, 20)
    pdf.set_font("helvetica", "I", 7)
    pdf.set_text_color(180, 200, 215)
    pdf.cell(66, 4, limpiar_mojibake(f"Sede: {sede_clean}"), align="R")

    # Título grande en blanco / marino oscuro según tipo ("CONSTANCIA DE RESERVA" o "PROFORMA COMERCIAL")
    pdf.set_xy(15, 45)
    pdf.set_font("helvetica", "B", 14)
    pdf.set_text_color(13, 27, 42)
    pdf.cell(180, 8, limpiar_mojibake(titulo_doc), align="L")

    # 2. Dos tarjetas paralelas (Fondo #F4F7FA, bordes redondeados/rectangulares y cintillo superior verde)
    card_y = 56
    card_w = 87
    card_h = 32

    # Tarjeta Izquierda: DATOS DEL CLIENTE
    pdf.set_fill_color(244, 247, 250)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(15, card_y, card_w, card_h, style='DF')

    pdf.set_fill_color(15, 81, 50) # Cintillo verde oscuro/esmeralda
    pdf.rect(15, card_y, card_w, 7, style='F')
    pdf.set_xy(18, card_y + 1)
    pdf.set_font("helvetica", "B", 8)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(card_w - 6, 5, limpiar_mojibake("DATOS DEL CLIENTE"), align="L")

    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(50, 60, 70)
    pdf.set_xy(18, card_y + 9)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Cliente: {cliente_clean}"), align="L")
    pdf.set_xy(18, card_y + 15)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Sede Asignada: {sede_clean}"), align="L")
    pdf.set_xy(18, card_y + 21)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Asesor: {vendedor_clean}"), align="L")

    # Tarjeta Derecha: DETALLES DE OPERACIÓN
    right_x = 108
    pdf.set_fill_color(244, 247, 250)
    pdf.set_draw_color(203, 213, 225)
    pdf.rect(right_x, card_y, card_w, card_h, style='DF')

    pdf.set_fill_color(16, 185, 129) # Cintillo verde esmeralda
    pdf.rect(right_x, card_y, card_w, 7, style='F')
    pdf.set_xy(right_x + 3, card_y + 1)
    pdf.set_font("helvetica", "B", 8)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(card_w - 6, 5, limpiar_mojibake("DETALLES DE OPERACIÓN"), align="L")

    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(50, 60, 70)
    pdf.set_xy(right_x + 3, card_y + 9)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Solicitud: {titulo_doc}"), align="L")
    pdf.set_xy(right_x + 3, card_y + 15)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Código OP: {codigo_operacion}"), align="L")
    pdf.set_xy(right_x + 3, card_y + 21)
    pdf.cell(card_w - 6, 5, limpiar_mojibake(f"• Fecha Emisión: {fecha_actual.split()[0]}"), align="L")

    # 3. Tabla de productos (Encabezado azul marino #0D1B2A con texto blanco, bordes #CBD5E1)
    table_y = card_y + card_h + 10
    pdf.set_xy(15, table_y)

    pdf.set_font("helvetica", "B", 9)
    pdf.set_fill_color(13, 27, 42)
    pdf.set_text_color(255, 255, 255)
    pdf.set_draw_color(203, 213, 225)

    col_w = [25, 90, 15, 25, 25]
    headers = ["Código", "Producto / Componente / Servicio", "Cant.", "P. Unitario", "Subtotal"]

    for i, h in enumerate(headers):
        pdf.cell(col_w[i], 8, limpiar_mojibake(h), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font("helvetica", "", 8.5)
    pdf.set_text_color(40, 45, 55)

    fill = False
    for item in items:
        codigo = limpiar_mojibake(item.get("codigo", "N/D"))
        sku_val = item.get("sku", item.get("id_producto", ""))
        sku_prefix = f"[SKU: {sku_val}] " if sku_val else ""
        producto_raw = item.get("producto", "Producto")
        producto = limpiar_mojibake(f"{sku_prefix}{producto_raw}")
        cantidad = int(item.get("cantidad", 1))
        p_unit = float(item.get("precio_soles", 0.0))
        subtotal = cantidad * p_unit

        pdf.set_fill_color(248, 250, 252) if fill else pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(203, 213, 225)

        pdf.cell(col_w[0], 7, codigo, border=1, align="C", fill=True)
        pdf.cell(col_w[1], 7, producto[:50], border=1, align="L", fill=True)
        pdf.cell(col_w[2], 7, str(cantidad), border=1, align="C", fill=True)
        pdf.cell(col_w[3], 7, f"{p_unit:.2f}", border=1, align="R", fill=True)
        pdf.cell(col_w[4], 7, f"{subtotal:.2f}", border=1, align="R", fill=True)
        pdf.ln()
        fill = not fill

    pdf.ln(5)

    # 4. Bloque de Total (Alineado a la derecha, fondo #0D1B2A, etiqueta blanca, monto en #10B981, sin IGV)
    total_w = 80
    total_x = 195 - total_w
    pdf.set_x(total_x)

    pdf.set_fill_color(13, 27, 42)
    pdf.set_draw_color(16, 185, 129)
    pdf.rect(total_x, pdf.get_y(), total_w, 10, style='DF')

    pdf.set_xy(total_x + 5, pdf.get_y() + 2)
    pdf.set_font("helvetica", "B", 10)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(40, 6, limpiar_mojibake("TOTAL GENERAL:"), align="L")

    pdf.set_font("helvetica", "B", 11)
    pdf.set_text_color(16, 185, 129)
    pdf.cell(35, 6, f"S/ {float(total):.2f}", align="R")
    pdf.ln(16)

    # 5. Notas y Pie de página
    pdf.set_font("helvetica", "B", 8.5)
    pdf.set_text_color(13, 27, 42)
    pdf.cell(0, 5, limpiar_mojibake("Condiciones Comerciales y Notas:"), align="L", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("helvetica", "", 8)
    pdf.set_text_color(80, 90, 100)
    notas_texto = (
        "• Validez de la reserva / proforma: 48 horas a partir de la emisión del presente documento.\n"
        "• Garantía de hardware: De 1 a 3 años según fabricante (consultar políticas de garantía).\n"
        "• Precios y stock sujetos a disponibilidad al momento de concretar la operación en caja."
    )
    pdf.multi_cell(180, 4.5, limpiar_mojibake(notas_texto))

    footer_y = 275
    pdf.set_fill_color(16, 185, 129)
    pdf.rect(0, footer_y - 2, 210, 2, style='F')

    pdf.set_fill_color(13, 27, 42)
    pdf.rect(0, footer_y, 210, 22, style='F')

    pdf.set_xy(10, footer_y + 4)
    pdf.set_font("helvetica", "B", 8)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(190, 5, limpiar_mojibake("REMATAZO.PE S.A.C. - Gestión de Hardware & Armado de PCs"), align="C", new_x="LMARGIN", new_y="NEXT")

    pdf.set_xy(10, footer_y + 10)
    pdf.set_font("helvetica", "", 7.5)
    pdf.set_text_color(180, 200, 215)
    pdf.cell(190, 4, limpiar_mojibake("Sedes: Arequipa (Principal) | Lima | Juliaca | Tacna  |  Web: www.rematazo.pe"), align="C")

    return bytes(pdf.output())


CODIGOS_SUPERVISORES = {
    "SUP-2026": "Supervisor General",
    "SUP-AQP": "Supervisor Arequipa",
}
try:
    import streamlit as st
    if "CODIGOS_SUPERVISORES" in st.secrets:
        CODIGOS_SUPERVISORES = st.secrets["CODIGOS_SUPERVISORES"]
    elif "CODIGOS_SUPERVISOR" in st.secrets:
        CODIGOS_SUPERVISORES = st.secrets["CODIGOS_SUPERVISOR"]
except Exception:
    pass

CODIGOS_ASESORES = {
    "ASE-01": "Carlos Mendoza (Arequipa)",
    "ASE-02": "Lucia Torres (Lima)",
    "ASE-03": "Asesor Rematazo",
}
try:
    import streamlit as st
    if "CODIGOS_ASESORES" in st.secrets:
        CODIGOS_ASESORES = st.secrets["CODIGOS_ASESORES"]
    elif "CODIGOS_ASESOR" in st.secrets:
        CODIGOS_ASESORES = st.secrets["CODIGOS_ASESOR"]
except Exception:
    pass

CODIGOS_PERSONAL = {
    **{k: {"nombre": v, "rol": "supervisor"} for k, v in CODIGOS_SUPERVISORES.items()},
    **{k: {"nombre": v, "rol": "asesor"} for k, v in CODIGOS_ASESORES.items()}
}

def validar_acceso_personal(codigo: str) -> dict:
    """
    Limpia espacios y mayúsculas (codigo.strip().upper()), busca en los diccionarios de personal
    y retorna {"valido": True, "rol": "supervisor" | "asesor", "nombre": ...} o {"valido": False, "rol": None, "nombre": ""}.
    """
    if not codigo:
        return {"valido": False, "rol": None, "nombre": ""}
    
    codigo_limpio = str(codigo).strip().upper()
    
    if codigo_limpio in CODIGOS_SUPERVISORES:
        return {
            "valido": True,
            "rol": "supervisor",
            "nombre": CODIGOS_SUPERVISORES[codigo_limpio]
        }
    elif codigo_limpio in CODIGOS_ASESORES:
        return {
            "valido": True,
            "rol": "asesor",
            "nombre": CODIGOS_ASESORES[codigo_limpio]
        }
        
    return {
        "valido": False,
        "rol": None,
        "nombre": ""
    }




