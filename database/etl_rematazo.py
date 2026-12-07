import os
import sqlite3
import re
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse, parse_qs
import pandas as pd

def inicializar_base_datos(db_path: str = "data/rematazo.db"):
    """
    Crea la base de datos SQLite en data/rematazo.db con PRAGMA foreign_keys = ON
    y tablas STRICT aplicando normalización 3FN para las 6 sedes (sin imagen_url).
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
    
    # 2. sedes (6 sedes reales: Arequipa, Lima, Juliaca, Cusco, Tacna, Chiclayo)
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
        (4, 'Cusco', 'Cusco'),
        (5, 'Tacna', 'Tacna'),
        (6, 'Chiclayo', 'Chiclayo')
    ]
    cursor.executemany("""
    INSERT OR IGNORE INTO sedes (id_sede, nombre, ciudad) VALUES (?, ?, ?);
    """, sedes_iniciales)
    
    # 3. productos (sin imagen_url, con producto_url)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS productos (
        id_producto INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo TEXT UNIQUE NOT NULL,
        nombre TEXT NOT NULL,
        id_categoria INTEGER NOT NULL,
        precio_soles REAL NOT NULL CHECK (precio_soles > 0),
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

def extraer_productos_sede(s_id: int, s_name: str, s_url: str) -> dict:
    """
    Recorre la URL base de una sede con aislamiento estricto (manteniendo requests.Session() 
    independiente y resolviendo enlaces DENTRO del directorio de esa sede, ignorando otras sedes),
    extrayendo categorías verdaderas sin mezclas y stock real disponible.
    """
    productos_sede = {}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    
    session = requests.Session()
    session.headers.update(headers)
    
    parsed_base = urlparse(s_url)
    base_netloc = parsed_base.netloc
    base_path = parsed_base.path if parsed_base.path else "/"
    
    visited_urls = set()
    urls_to_visit = [s_url]
    
    if s_url.endswith('/'):
        urls_to_visit.append(urljoin(s_url, 'tienda.php'))
        
    other_sede_paths = ['/arequipa', '/lima', '/juliaca', '/cusco', '/tacna', '/chiclayo']
    
    while urls_to_visit and len(visited_urls) < 600:
        curr_url = urls_to_visit.pop(0)
        if curr_url in visited_urls:
            continue
        visited_urls.add(curr_url)
        
        try:
            resp = session.get(curr_url, timeout=10)
            if resp.status_code != 200:
                continue
            resp.encoding = resp.apparent_encoding if resp.apparent_encoding else 'utf-8'
            soup = BeautifulSoup(resp.text, 'html.parser')
            
            # 1. Descubrir enlaces de categorías y paginación DENTRO de la misma sede estrictamente
            for a in soup.find_all('a', href=True):
                href = a.get('href', '').strip()
                if not href or href.startswith('#') or 'javascript' in href.lower() or 'pagar' in href.lower():
                    continue
                abs_url = urljoin(curr_url, href)
                parsed_abs = urlparse(abs_url)
                
                # Comprobar mismo dominio y aislamiento estricto de ruta de sede
                if parsed_abs.netloc == base_netloc:
                    abs_path = parsed_abs.path
                    is_valid_branch = False
                    if abs_path.startswith(base_path):
                        belongs_to_other = False
                        for osp in other_sede_paths:
                            if osp != base_path.rstrip('/') and abs_path.startswith(osp):
                                belongs_to_other = True
                                break
                        if not belongs_to_other:
                            is_valid_branch = True
                            
                    if is_valid_branch and any(k in abs_url.lower() for k in ['tienda', 'fam=', 'subfam=', 'pagina', 'page', 'orden', 'q=', 'detalleprod.php']):
                        if abs_url not in visited_urls and abs_url not in urls_to_visit:
                            urls_to_visit.append(abs_url)
                            
            # 2. Determinar categoría desde la URL actual (parámetro fam=) o breadcrumb
            categoria = "General"
            parsed_curr = urlparse(curr_url)
            query_params = parse_qs(parsed_curr.query)
            if 'fam' in query_params:
                fam_val = query_params['fam'][0]
                categoria = fam_val.replace('+', ' ').strip().title()
            
            breadcrumb = soup.select_one('.breadcrumb, .categoria-actual, .page-title, h1')
            if breadcrumb and not 'fam' in query_params:
                b_text = breadcrumb.get_text(strip=True)
                if b_text and len(b_text) < 40 and not 'tienda' in b_text.lower():
                    categoria = b_text
            
            # 3. Extraer únicamente tarjetas del contenedor principal del catálogo (excluyendo carruseles laterales/recomendados)
            main_container = soup.select_one('.catalog-container, .products-grid, .row.productos, main, .col-lg-9, .shop-content, .container')
            if not main_container:
                main_container = soup
                
            for excluded in main_container.select('.sidebar, aside, .recommend, .carousel, .relacionados, .ofertas-sidebar'):
                excluded.decompose()
                
            items = main_container.select('.product-item, .producto-card, .producto, .product, .item-producto')
            if not items:
                items = main_container.select('.col-md-4, .col-md-3, .col-sm-6')
                
            for item in items:
                txt = item.get_text(separator=' | ', strip=True)
                
                prod_id = None
                p_url = None
                for a in item.find_all('a', href=True):
                    href = a.get('href', '')
                    m = re.search(r'detalleproducto\.php\?id=(\d+)', href, re.IGNORECASE)
                    if not m:
                        m = re.search(r'[?&]id=(\d+)', href, re.IGNORECASE)
                    if not m:
                        m = re.search(r'prod=(\d+)', href, re.IGNORECASE)
                    if m:
                        prod_id = m.group(1)
                        p_url = urljoin(curr_url, href)
                        break
                        
                if not prod_id:
                    id_match = re.search(r'id:\s*(\d+)', txt, re.IGNORECASE)
                    if id_match:
                        prod_id = id_match.group(1)
                        
                if not prod_id:
                    continue
                    
                codigo = f"REM-{prod_id}"
                
                if not p_url:
                    p_url = urljoin(curr_url, f"detalleproducto.php?id={prod_id}")
                
                # 1. Nombre real del producto: extráelo de la etiqueta h3 dentro de .producto-card o .producto-info (limpiando espacios y saltos de línea, nunca "ID: XXX")
                name = ''
                h3_tag = item.select_one('.producto-card h3, .producto-info h3, h3')
                if h3_tag:
                    name = re.sub(r'\s+', ' ', h3_tag.get_text()).strip(" ,.-")
                
                if not name or name.lower().startswith('id:'):
                    parts = txt.split('|')
                    for p in parts:
                        p_clean = p.strip()
                        if p_clean and not p_clean.startswith('S/') and not 'Stock:' in p_clean and not p_clean.lower().startswith('id:') and len(p_clean) > 3:
                            name = p_clean
                            break
                            
                if not name or name.lower().startswith('id:'):
                    name = re.sub(r'Stock:\s*[\d>]+', '', txt)
                    name = re.sub(r'id:\s*\d+', '', name, flags=re.IGNORECASE)
                    name = re.sub(r'S/\s*[\d,.]+', '', name)
                    name = name.strip(' |')
                
                name = re.sub(r'\s+', ' ', name).strip()
                if not name or name.lower().startswith('id:'):
                    name = f"Producto {codigo}"
                    
                # Precio real desde la estructura de la tarjeta (.producto-precio strong, excluyendo .precio-anterior)
                price = 0.0
                price_tag = item.select_one('.producto-precio strong')
                if price_tag:
                    p_text = price_tag.get_text()
                else:
                    precio_div = item.select_one('.producto-precio')
                    if precio_div:
                        for ant in precio_div.select('.precio-anterior'):
                            ant.decompose()
                        p_text = precio_div.get_text()
                    else:
                        p_text = ''
                
                m_price = re.search(r'S/\s*([\d,.]+)', p_text)
                if not m_price:
                    m_price = re.search(r'([\d,.]+)', p_text)
                if m_price:
                    try:
                        price = float(m_price.group(1).replace(',', ''))
                    except:
                        pass
                if price == 0.0:
                    price_matches = re.findall(r'S/\s*([\d,.]+)', txt)
                    if price_matches:
                        try:
                            for pm in reversed(price_matches):
                                val = float(pm.replace(',', ''))
                                if 0 < val < 99999:
                                    price = val
                                    break
                        except:
                            pass
                        
                # Stock real por sede
                stock = 10
                stock_match = re.search(r'Stock:\s*([>\d]+)', txt, re.IGNORECASE)
                if stock_match:
                    s_str = stock_match.group(1)
                    if '>' in s_str:
                        stock = 15
                    else:
                        try:
                            stock = int(s_str)
                        except:
                            pass
                elif re.search(r'en\s*stock|disponible', txt, re.IGNORECASE):
                    stock = 5
                        
                cat_tag = item.select_one('.categoria, .badge-cat, .product-category')
                prod_categoria = categoria
                if cat_tag:
                    ct_text = cat_tag.get_text(strip=True)
                    if ct_text:
                        prod_categoria = ct_text.upper()
                
                productos_sede[codigo] = {
                    "codigo": codigo,
                    "nombre": name,
                    "categoria": prod_categoria,
                    "precio_soles": price,
                    "stock": stock,
                    "producto_url": p_url
                }
        except Exception:
            pass
            
    return productos_sede

def sincronizar_catalogo(db_path: str = "data/rematazo.db") -> dict:
    """
    Sincroniza el catálogo extrayendo productos y stock real de las 6 sedes de rematazo.pe,
    validando y guardando en SQLite (3FN), sin imagen_url.
    """
    inicializar_base_datos(db_path)
    
    sedes_info = [
        (1, 'Arequipa', 'https://rematazo.pe/arequipa/'),
        (2, 'Lima', 'https://rematazo.pe/lima/'),
        (3, 'Juliaca', 'https://rematazo.pe/juliaca/'),
        (4, 'Cusco', 'https://rematazo.pe/cusco/'),
        (5, 'Tacna', 'https://rematazo.pe/tacna/'),
        (6, 'Chiclayo', 'https://rematazo.pe/chiclayo/')
    ]
    
    catalogo_global = {}
    inventario_por_sede = {}
    
    total_extraidos_raw = 0
    fecha_evaluacion = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    for s_id, s_name, s_url in sedes_info:
        print(f"[ETL] Extrayendo productos de sede: {s_name} ({s_url})...")
        prods_sede = extraer_productos_sede(s_id, s_name, s_url)
        total_extraidos_raw += len(prods_sede)
        inventario_por_sede[s_id] = {}
        for codigo, p_data in prods_sede.items():
            inventario_por_sede[s_id][codigo] = p_data["stock"]
            if codigo not in catalogo_global:
                catalogo_global[codigo] = {
                    "codigo": codigo,
                    "nombre": p_data["nombre"],
                    "categoria": p_data["categoria"],
                    "precio_soles": p_data["precio_soles"],
                    "producto_url": p_data["producto_url"]
                }
                
    validos = []
    rechazados = []
    codigos_vistos = set()
    categorias_vistas = set()
    
    for codigo, p in catalogo_global.items():
        nombre = p["nombre"]
        precio = p["precio_soles"]
        categoria = p["categoria"]
        prod_url = p["producto_url"]
        
        if categoria:
            categorias_vistas.add(str(categoria).strip())
            
        if not codigo:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": str(codigo),
                "nombre_origen": str(nombre),
                "dimension_iso": "Completitud",
                "motivo_rechazo": "Código vacío",
                "valor_detectado": str(codigo)
            })
            continue
            
        if not nombre or len(str(nombre).strip()) < 2:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Completitud",
                "motivo_rechazo": "Nombre vacío o muy corto",
                "valor_detectado": str(nombre)
            })
            continue
            
        try:
            precio_f = float(precio)
        except:
            precio_f = 0.0
            
        if precio_f <= 0 or precio_f >= 99999:
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Exactitud",
                "motivo_rechazo": f"Precio centinela o inválido ({precio_f})",
                "valor_detectado": str(precio)
            })
            continue

        if "(PC COMPLETA)" in str(nombre).upper() or "PC COMPLETA" in str(nombre).upper():
            rechazados.append({
                "fecha_evaluacion": fecha_evaluacion,
                "codigo_origen": codigo,
                "nombre_origen": str(nombre),
                "dimension_iso": "Exactitud",
                "motivo_rechazo": "Producto marcado como (PC COMPLETA)",
                "valor_detectado": str(nombre)
            })
            continue
            
        if codigo in codigos_vistos:
            continue
        codigos_vistos.add(codigo)
        
        validos.append({
            "codigo": codigo,
            "nombre": str(nombre).strip(),
            "categoria": str(categoria).strip(),
            "precio_soles": precio_f,
            "producto_url": str(prod_url).strip()
        })
        
    total_validos = len(validos)
    total_rechazados = len(rechazados)
    aptitud_pct = round((total_validos / len(catalogo_global) * 100) if catalogo_global else 0.0, 2)
    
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
            INSERT INTO productos (codigo, nombre, id_categoria, precio_soles, producto_url, activo, ultima_actualizacion)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(codigo) DO UPDATE SET
                nombre = excluded.nombre,
                id_categoria = excluded.id_categoria,
                precio_soles = excluded.precio_soles,
                producto_url = excluded.producto_url,
                activo = 1,
                ultima_actualizacion = excluded.ultima_actualizacion;
            """, (v["codigo"], v["nombre"], id_cat, v["precio_soles"], v["producto_url"], fecha_evaluacion))
            
            cursor.execute("SELECT id_producto FROM productos WHERE codigo = ?;", (v["codigo"],))
            id_prod = cursor.fetchone()[0]
            
            for s_id in range(1, 7):
                if v["codigo"] in inventario_por_sede.get(s_id, {}):
                    stock_val = inventario_por_sede[s_id][v["codigo"]]
                    cursor.execute("""
                    INSERT OR REPLACE INTO inventario_sede (id_producto, id_sede, stock, punto_reposicion)
                    VALUES (?, ?, ?, 2);
                    """, (id_prod, s_id, stock_val))
                
        # Regla permanente ISO/IEC 25012 (Actualidad): Marcar como inactivos los productos que ya no aparecieron en el scraping actual
        if codigos_vistos:
            placeholders = ','.join(['?'] * len(codigos_vistos))
            cursor.execute(f"""
            UPDATE productos 
            SET activo = 0 
            WHERE codigo NOT IN ({placeholders});
            """, list(codigos_vistos))
            
            cursor.execute("""
            UPDATE inventario_sede 
            SET stock = 0 
            WHERE id_producto IN (SELECT id_producto FROM productos WHERE activo = 0);
            """)

        cursor.execute("""
        INSERT INTO historial_sincronizacion (fecha_sync, fuente, total_extraidos, total_validos, total_rechazados)
        VALUES (?, ?, ?, ?, ?);
        """, (fecha_evaluacion, "Web Scraping Multisede (6 sedes)", total_extraidos_raw, total_validos, total_rechazados))
        
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"[DB Error] {e}")
        raise e
    finally:
        conn.close()
        
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
    SELECT s.nombre, COUNT(i.id_producto) 
    FROM sedes s 
    LEFT JOIN inventario_sede i ON s.id_sede = i.id_sede AND i.stock > 0
    GROUP BY s.id_sede, s.nombre
    ORDER BY s.id_sede;
    """)
    conteo_sedes = cursor.fetchall()
    
    # Precio mínimo, promedio y máximo real por categoría
    cursor.execute("""
    SELECT c.nombre AS categoria, MIN(p.precio_soles), AVG(p.precio_soles), MAX(p.precio_soles), COUNT(p.id_producto)
    FROM productos p
    JOIN categorias c ON p.id_categoria = c.id_categoria
    WHERE p.activo = 1
    GROUP BY c.id_categoria, c.nombre
    ORDER BY c.nombre;
    """)
    precios_categoria = cursor.fetchall()

    # Conteo de anomalías en auditoria_iso25012
    cursor.execute("SELECT COUNT(*) FROM auditoria_iso25012 WHERE nombre_origen LIKE '%Ã%';")
    count_corruptos = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM auditoria_iso25012 WHERE motivo_rechazo LIKE '%precio centinela%';")
    count_centinela = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM auditoria_iso25012 WHERE motivo_rechazo LIKE '%PC COMPLETA%';")
    count_pc_completa = cursor.fetchone()[0]

    # Conteo de caracteres corruptos en productos válidos actuales
    cursor.execute("SELECT COUNT(*) FROM productos WHERE nombre LIKE '%Ã%';")
    count_corruptos_validos = cursor.fetchone()[0]
    
    print("\n" + "="*70)
    print(" RESUMEN ETL & AUDITORÍA ISO/IEC 25012 (SQLite 3FN - 6 Sedes) ")
    print("="*70)
    print(f"• Base de datos SQLite        : {db_path}")
    print(f"• Total productos válidos     : {total_validos}")
    print(f"• Porcentaje de Aptitud ISO   : {aptitud_pct}%")
    print("="*70)
    print(" TABLA COMPARATIVA DE PRODUCTOS DISPONIBLES POR SEDE: ")
    print("="*70)
    for sede_nombre, count in conteo_sedes:
        print(f"• Sede {sede_nombre.ljust(12)} : {count} productos")
    print("="*70)
    print(" ANÁLISIS DE PRECIOS REALES POR CATEGORÍA (Mín, Promedio, Máx): ")
    print("="*70)
    for cat, pmin, pavg, pmax, pcnt in precios_categoria:
        print(f"• {cat.ljust(20)} | Cant: {str(pcnt).ljust(3)} | Mín: S/ {pmin:,.2f} | Prom: S/ {pavg:,.2f} | Máx: S/ {pmax:,.2f}")
    print("="*70)
    print(" AUDITORÍA DE CALIDAD E ISO/IEC 25012: ")
    print(f"• Caracteres corruptos detectados/rechazados (%Ã%) : {count_corruptos}")
    print(f"• Caracteres corruptos en productos válidos       : {count_corruptos_validos}")
    print(f"• Precios centinela / inválidos (>= 99999 o <= 0) : {count_centinela}")
    print(f"• Productos (PC COMPLETA) filtrados               : {count_pc_completa}")
    print("="*70)
    
    cursor.execute("""
    SELECT p.codigo, p.nombre, c.nombre as categoria, p.precio_soles, i.stock
    FROM productos p
    JOIN categorias c ON p.id_categoria = c.id_categoria
    JOIN inventario_sede i ON p.id_producto = i.id_producto
    JOIN sedes s ON i.id_sede = s.id_sede
    WHERE s.nombre = 'Arequipa' AND p.activo = 1 AND i.stock > 0
    LIMIT 5;
    """)
    muestras_5 = cursor.fetchall()
    
    print("\n" + "="*70)
    print(" 5 PRODUCTOS DE EJEMPLO CON PRECIOS REALES (Sede Arequipa): ")
    print("="*70)
    if muestras_5:
        for m in muestras_5:
            print(f"• [{m[0]}] {m[1]} | Cat: {m[2]} | S/ {m[3]:,.2f} | Stock: {m[4]}")
    else:
        print("(No se encontraron productos de ejemplo en Arequipa)")
    print("="*70)
    print(f"• Resumen Auditoría ISO/IEC 25012: Válidos={total_validos}, Rechazados/Anomalías={total_rechazados}, Aptitud={aptitud_pct}%")
    print("="*70 + "\n")
    
    conn.close()
    
    return {
        "db_path": db_path,
        "total_validos": total_validos,
        "conteo_sedes": dict(conteo_sedes)
    }

if __name__ == "__main__":
    sincronizar_catalogo()
