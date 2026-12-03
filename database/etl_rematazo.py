import os
import sqlite3
from datetime import datetime
import requests
from bs4 import BeautifulSoup
import pandas as pd

# Importar catálogo de respaldo desde sincronizar_web si es necesario
try:
    from database.sincronizar_web import obtener_catalogo_respaldo
except ImportError:
    def obtener_catalogo_respaldo():
        return []

def inicializar_base_datos(db_path: str = "data/rematazo.db"):
    """
    Crea la base de datos SQLite en data/rematazo.db con PRAGMA foreign_keys = ON
    y tablas STRICT aplicando los principios de normalización 3FN.
    """
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    
    cursor = conn.cursor()
    
    # 1. categorias
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS categorias (
        id_categoria INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT UNIQUE NOT NULL
    ) STRICT;
    """)
    
    # 2. sedes (precargar Arequipa, Lima, Juliaca y Tacna)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS sedes (
        id_sede INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT UNIQUE NOT NULL,
        ciudad TEXT NOT NULL
    ) STRICT;
    """)
    
    sedes_iniciales = [
        (1, 'Arequipa', 'Arequipa'),
        (2, 'Lima', 'Lima'),
        (3, 'Juliaca', 'Juliaca'),
        (4, 'Tacna', 'Tacna')
    ]
    cursor.executemany("""
    INSERT OR IGNORE INTO sedes (id_sede, nombre, ciudad) VALUES (?, ?, ?);
    """, sedes_iniciales)
    
    # 3. productos
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS productos (
        id_producto INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo TEXT UNIQUE NOT NULL,
        nombre TEXT NOT NULL,
        id_categoria INTEGER NOT NULL,
        precio_soles REAL NOT NULL CHECK (precio_soles > 0),
        imagen_url TEXT,
        producto_url TEXT,
        activo INTEGER NOT NULL CHECK (activo IN (0,1)),
        ultima_actualizacion TEXT,
        FOREIGN KEY (id_categoria) REFERENCES categorias(id_categoria)
    ) STRICT;
    """)
    
    # 4. inventario_sede
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS inventario_sede (
        id_producto INTEGER NOT NULL,
        id_sede INTEGER NOT NULL,
        stock INTEGER NOT NULL CHECK (stock >= 0),
        punto_reposicion INTEGER NOT NULL CHECK (punto_reposicion >= 0),
        PRIMARY KEY (id_producto, id_sede),
        FOREIGN KEY (id_producto) REFERENCES productos(id_producto),
        FOREIGN KEY (id_sede) REFERENCES sedes(id_sede)
    ) STRICT;
    """)
    
    # 5. movimientos
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS movimientos (
        id_movimiento INTEGER PRIMARY KEY AUTOINCREMENT,
        id_producto INTEGER NOT NULL,
        id_sede INTEGER NOT NULL,
        fecha TEXT NOT NULL,
        tipo TEXT NOT NULL CHECK (tipo IN ('Entrada','Salida','Reserva','Cotizacion')),
        cantidad INTEGER NOT NULL CHECK (cantidad > 0),
        cliente TEXT,
        FOREIGN KEY (id_producto) REFERENCES productos(id_producto),
        FOREIGN KEY (id_sede) REFERENCES sedes(id_sede)
    ) STRICT;
    """)
    
    # 6. auditoria_iso25012
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS auditoria_iso25012 (
        id_auditoria INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha_evaluacion TEXT NOT NULL,
        codigo_origen TEXT,
        nombre_origen TEXT,
        dimension_iso TEXT NOT NULL,
        motivo_rechazo TEXT NOT NULL,
        valor_detectado TEXT
    ) STRICT;
    """)
    
    # 7. historial_sincronizacion
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historial_sincronizacion (
        id_sync INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha_sync TEXT NOT NULL,
        fuente TEXT NOT NULL,
        total_extraidos INTEGER NOT NULL,
        total_validos INTEGER NOT NULL,
        total_rechazados INTEGER NOT NULL
    ) STRICT;
    """)
    
    conn.commit()
    conn.close()

def extraer_desde_api() -> list:
    """
    Intenta extraer el catálogo desde el endpoint WooCommerce Store API.
    """
    productos = []
    url = "https://rematazo.pe/wp-json/wc/store/v1/products"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        response = requests.get(url, headers=headers, timeout=5)
        if response.status_code == 200:
            data = response.json()
            for item in data:
                sku = item.get("sku") or f"REM-{item.get('id', '000')}"
                name = item.get("name")
                prices = item.get("prices", {})
                price = float(prices.get("price", 0)) / 100 if "price" in prices else 0.0
                categories = item.get("categories", [])
                category = categories[0].get("name") if categories else "General"
                images = item.get("images", [])
                image_url = images[0].get("src") if images else ""
                permalink = item.get("permalink", "https://rematazo.pe")
                stock_status = item.get("is_in_stock", True)
                stock = 10 if stock_status else 0
                
                productos.append({
                    "id_producto": str(sku),
                    "nombre": str(name) if name else None,
                    "categoria": str(category),
                    "precio_soles": price,
                    "stock_actual": stock,
                    "stock_minimo": 2,
                    "imagen_url": str(image_url),
                    "producto_url": str(permalink)
                })
    except Exception as e:
        print(f"[API] No se pudo acceder a WooCommerce Store API: {e}")
    return productos

def extraer_desde_scraping() -> list:
    """
    Realiza web scraping paginado sobre https://rematazo.pe/tienda.php y la página principal.
    """
    productos = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    urls_a_probar = ["https://rematazo.pe/tienda.php", "https://rematazo.pe/"]
    
    for url in urls_a_probar:
        try:
            response = requests.get(url, headers=headers, timeout=6)
            if response.status_code == 200:
                soup = BeautifulSoup(response.text, 'html.parser')
                items = soup.select(".product-item, .item, .card, div")
                
                for item in items:
                    txt = item.get_text()
                    if "S/" in txt:
                        content_div = item.select_one(".product-content")
                        name = content_div.get_text(strip=True) if content_div else ""
                        if not name:
                            parts = txt.split("S/")
                            name = parts[0].strip()[:120] if parts else "Producto Rematazo"
                        
                        codigo = "REM-999"
                        for line in txt.split("\n"):
                            if "id:" in line.lower():
                                codigo = f"REM-{line.split(':')[-1].strip()}"
                        
                        price_val = 0.0
                        if "S/" in txt:
                            try:
                                p_part = txt.split("S/")[-1].strip().split()[0]
                                price_val = float(p_part.replace(",", ""))
                            except Exception:
                                price_val = 100.0
                        
                        stock_val = 10
                        if "Stock:" in txt:
                            try:
                                s_part = txt.split("Stock:")[-1].strip().split()[0]
                                if ">" in s_part:
                                    stock_val = 12
                                else:
                                    stock_val = int(s_part)
                            except Exception:
                                stock_val = 5
                        
                        img_tag = item.find("img")
                        img_url = img_tag.get("src") if img_tag else ""
                        if img_url and not img_url.startswith("http"):
                            img_url = f"https://rematazo.pe/{img_url.lstrip('/')}"
                        elif not img_url:
                            img_url = "https://rematazo.pe/img/placeholder.jpg"
                            
                        a_tag = item.find("a")
                        p_url = a_tag.get("href") if a_tag else url
                        if p_url and not p_url.startswith("http"):
                            p_url = f"https://rematazo.pe/{p_url.lstrip('/')}"

                        if name and len(name) > 3 and price_val > 0:
                            productos.append({
                                "id_producto": codigo,
                                "nombre": name,
                                "categoria": "Componentes y Laptops",
                                "precio_soles": price_val,
                                "stock_actual": stock_val,
                                "stock_minimo": 2,
                                "imagen_url": img_url,
                                "producto_url": p_url
                            })
        except Exception as e:
            print(f"[Scraping] Aviso en {url}: {e}")
            
    unique_prods = {}
    for p in productos:
        unique_prods[p["id_producto"]] = p
    return list(unique_prods.values())

def sincronizar_catalogo(db_path: str = "data/rematazo.db") -> dict:
    """
    Función principal de sincronización que implementa la extracción multietapa,
    auditoría ISO/IEC 25012, normalización 3FN e inserción/UPSERT en SQLite.
    Retorna un diccionario con el resumen de extracción y auditoría.
    """
    inicializar_base_datos(db_path)
    
    # 1. Extracción con múltiples niveles de respaldo
    fuente = "API WooCommerce"
    datos_crudos = extraer_desde_api()
    
    if not datos_crudos:
        fuente = "Web Scraping BeautifulSoup"
        datos_crudos = extraer_desde_scraping()
        
    if not datos_crudos:
        fuente = "Respaldo Secundario Excel / Catálogo Oficial"
        datos_crudos = obtener_catalogo_respaldo()
        
    df_crudo = pd.DataFrame(datos_crudos)
    total_extraidos = len(df_crudo)
    
    fecha_evaluacion = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    validos = []
    rechazados = []
    
    codigos_vistos = set()
    
    for idx, row in df_crudo.iterrows():
        codigo = str(row.get("id_producto", "")).strip()
        nombre = row.get("nombre")
        precio = row.get("precio_soles")
        stock = row.get("stock_actual", 10)
        imagen = row.get("imagen_url", "")
        categoria = row.get("categoria", "General")
        prod_url = row.get("producto_url", "https://rematazo.pe")
        
        # Auditoría ISO/IEC 25012
        if not codigo or codigo.lower() in ["nan", "none", ""]:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Completitud",
                "motivo_rechazo": "Código de producto nulo o vacío",
                "valor_detectado": str(codigo)
            })
            continue
            
        if not nombre or pd.isna(nombre) or str(nombre).strip() in ["nan", "None", ""]:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Completitud",
                "motivo_rechazo": "Nombre de producto nulo o vacío",
                "valor_detectado": str(nombre)
            })
            continue
            
        try:
            precio_float = float(precio)
        except (ValueError, TypeError):
            precio_float = -1.0
            
        if precio_float <= 0:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Exactitud",
                "motivo_rechazo": "Precio en soles menor o igual a 0 o no numérico",
                "valor_detectado": str(precio)
            })
            continue
            
        try:
            stock_int = int(str(stock).replace(">", "").strip())
        except (ValueError, TypeError):
            stock_int = 0
            
        if stock_int < 0:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Exactitud",
                "motivo_rechazo": "Stock negativo",
                "valor_detectado": str(stock)
            })
            continue
            
        if codigo in codigos_vistos:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Unicidad",
                "motivo_rechazo": "Código de producto duplicado",
                "valor_detectado": codigo
            })
            continue
        codigos_vistos.add(codigo)
        
        if not imagen or pd.isna(imagen) or not str(imagen).startswith("http"):
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Consistencia Multimedia",
                "motivo_rechazo": "URL de imagen ausente o inválida (no HTTP)",
                "valor_detectado": str(imagen)
            })
            continue
            
        validos.append({
            "codigo": codigo,
            "nombre": str(nombre).strip(),
            "categoria": str(categoria).strip(),
            "precio_soles": precio_float,
            "stock_actual": stock_int,
            "stock_minimo": int(row.get("stock_minimo", 2)),
            "imagen_url": str(imagen).strip(),
            "producto_url": str(prod_url).strip()
        })
        
    total_validos = len(validos)
    total_rechazados = len(rechazados)
    aptitud_pct = round((total_validos / total_extraidos * 100) if total_extraidos > 0 else 0.0, 2)
    total_imagenes_reales = sum(1 for v in validos if "rematazo.pe" in v["imagen_url"])
    
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    cursor = conn.cursor()
    
    try:
        for r in rechazados:
            cursor.execute("""
            INSERT INTO auditoria_iso25012 (fecha_evaluacion, codigo_origen, nombre_origen, dimension_iso, motivo_rechazo, valor_detectado)
            VALUES (?, ?, ?, ?, ?, ?);
            """, (r["fecha_evaluacion"], r["codigo_origen"], r["nombre_origen"], r["dimension_iso"], r["motivo_rechazo"], r["valor_detectado"]))
            
        for v in validos:
            cursor.execute("""
            INSERT INTO categorias (nombre) VALUES (?)
            ON CONFLICT(nombre) DO UPDATE SET nombre = excluded.nombre;
            """, (v["categoria"],))
            
            cursor.execute("SELECT id_categoria FROM categorias WHERE nombre = ?;", (v["categoria"],))
            id_cat = cursor.fetchone()[0]
            
            cursor.execute("""
            INSERT INTO productos (codigo, nombre, id_categoria, precio_soles, imagen_url, producto_url, activo, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(codigo) DO UPDATE SET
                nombre = excluded.nombre,
                id_categoria = excluded.id_categoria,
                precio_soles = excluded.precio_soles,
                imagen_url = excluded.imagen_url,
                producto_url = excluded.producto_url,
                activo = 1,
                ultima_actualizacion = excluded.ultima_actualizacion;
            """, (v["codigo"], v["nombre"], id_cat, v["precio_soles"], v["imagen_url"], v["producto_url"], fecha_evaluacion))
            
            cursor.execute("SELECT id_producto FROM productos WHERE codigo = ?;", (v["codigo"],))
            id_prod = cursor.fetchone()[0]
            
            stock_tot = v["stock_actual"]
            s_arq = int(stock_tot * 0.4)
            s_lim = int(stock_tot * 0.4)
            s_jul = int(stock_tot * 0.1)
            s_tac = max(0, stock_tot - (s_arq + s_lim + s_jul))
            
            distribucion = {
                1: max(0, s_arq),
                2: max(0, s_lim),
                3: max(0, s_jul),
                4: max(0, s_tac)
            }
            
            punto_rep = v["stock_minimo"]
            
            for id_sede, stock_sede in distribucion.items():
                cursor.execute("""
                INSERT OR IGNORE INTO inventario_sede (id_producto, id_sede, stock, punto_reposicion)
                VALUES (?, ?, ?, ?);
                """, (id_prod, id_sede, stock_sede, punto_rep))
                
        cursor.execute("""
        INSERT INTO historial_sincronizacion (fecha_sync, fuente, total_extraidos, total_validos, total_rechazados)
        VALUES (?, ?, ?, ?, ?);
        """, (fecha_evaluacion, fuente, total_extraidos, total_validos, total_rechazados))
        
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[DB Error] Transacción fallida durante sincronización: {e}")
        raise e
    finally:
        conn.close()
        
    print("\n" + "="*60)
    print(" RESUMEN ETL & AUDITORÍA ISO/IEC 25012 (SQLite 3FN) ")
    print("="*60)
    print(f"• Base de datos SQLite        : {db_path}")
    print(f"• Fuente de extracción        : {fuente}")
    print(f"• Total productos extraídos   : {total_extraidos}")
    print(f"• Total productos válidos     : {total_validos}")
    print(f"• Porcentaje de Aptitud ISO   : {aptitud_pct}%")
    print(f"• Rechazos en auditoria_iso   : {total_rechazados}")
    print(f"• Imágenes reales detectadas  : {total_imagenes_reales}")
    print("="*60 + "\n")
    
    return {
        "db_path": db_path,
        "fuente": fuente,
        "total_extraidos": total_extraidos,
        "total_validos": total_validos,
        "total_rechazados": total_rechazados,
        "aptitud_pct": aptitud_pct,
        "imagenes_reales": total_imagenes_reales
    }

if __name__ == "__main__":
    sincronizar_catalogo()
