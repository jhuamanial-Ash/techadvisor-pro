import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import os
import base64
import io
import re
import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
from PIL import Image
from backend.logica import (
    filtrar_productos_por_presupuesto_y_sede,
    calcular_metricas_iso25012,
    registrar_cotizacion_o_reserva,
    registrar_lote_cotizacion_o_reserva,
    registrar_movimientos_lote,
    obtener_historial_movimientos,
    obtener_stock_sedes,
    obtener_alertas_reposicion,
    sincronizar_con_web,
    anular_movimiento,
    generar_enlace_whatsapp,
    generar_pdf_proforma,
    validar_acceso_personal
)
from backend.ia_asesor import recomendar_hardware


def limpiar_utf8(df):
    if df is None or df.empty:
        return df
    df = df.copy()
    reemplazos = {
        "Ã³": "ó",
        "Ã¡": "á",
        "Ã©": "é",
        "Ã­": "í",
        "Ãº": "ú",
        "Ã±": "ñ",
        "Ã“N": "ÓN"
    }
    columnas_texto = ["nombre", "producto", "categoria"]
    for col in columnas_texto:
        if col in df.columns:
            for k, v in reemplazos.items():
                df[col] = df[col].astype(str).str.replace(k, v, regex=False)
    return df


# Cargar icono de página
logo_path = "frontend/assets/logo.png"
if os.path.exists(logo_path):
    icono_pagina = Image.open(logo_path)
else:
    icono_pagina = "🟢"

# Configuración de la página
st.set_page_config(
    page_title="TechAdvisor Pro - Rematazo.pe S.A.C.",
    page_icon=icono_pagina,
    layout="wide",
    initial_sidebar_state="expanded"
)

# Inicializar control de acceso por perfil en session_state
st.session_state.setdefault("perfil_acceso", None)

# Si no ha iniciado sesión, mostrar pantalla de bienvenida / login centrada
if st.session_state["perfil_acceso"] is None:
    fondo_login_path = "frontend/assets/fondo_login.png"
    if os.path.exists(fondo_login_path):
        with open(fondo_login_path, "rb") as f:
            login_b64 = base64.b64encode(f.read()).decode("utf-8")
        login_css = f"""
            <style>
            [data-testid="stAppViewContainer"] {{
                background-image: linear-gradient(rgba(10,17,24,0.5), rgba(10,17,24,0.7)), url("data:image/png;base64,{login_b64}");
                background-size: cover;
                background-position: center;
                background-attachment: fixed;
            }}
            [data-testid="stHeader"] {{
                background: transparent;
            }}
            [data-testid="stVerticalBlockBorderWrapper"] {{
                background-color: rgba(13,23,33,0.82);
                backdrop-filter: blur(8px);
                border-radius: 12px;
            }}
            </style>
        """
        st.markdown(login_css, unsafe_allow_html=True)

    st.markdown("""
        <div style="background: linear-gradient(115deg, rgba(10, 22, 34, 0.55) 0%, rgba(0, 180, 216, 0.16) 48%, rgba(16, 185, 129, 0.18) 78%, rgba(10, 22, 34, 0.62) 100%); backdrop-filter: blur(8px); border: 1px solid rgba(34, 211, 238, 0.42); box-shadow: 0 0 28px rgba(16, 185, 129, 0.16), inset 0 0 24px rgba(34, 211, 238, 0.12); border-radius: 14px; padding: 28px 24px; margin-bottom: 24px; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;">
            <h1 style="margin:0; font-size:30px; font-weight:800; color:#FFFFFF; letter-spacing:-0.5px;">TechAdvisor Pro - Rematazo.pe SAC</h1>
            <p style="margin:6px 0 0 0; font-size:15px; color:#34D399; font-weight:500;">Selecciona tu perfil de acceso para ingresar al sistema</p>
        </div>
    """, unsafe_allow_html=True)
    
    col_cli, col_staff = st.columns(2, gap="large")
    
    with col_cli:
        with st.container(border=True):
            st.markdown("### 🛒 Soy Cliente")
            st.markdown("Accede al catálogo de hardware, cotizador inteligente, recomendador con IA y genera tus proformas de manera rápida y sin compromiso.")
            st.markdown("")
            st.markdown("")
            if st.button("Ingresar como Cliente", use_container_width=True, key="btn_login_cliente"):
                st.session_state["perfil_acceso"] = {"rol": "cliente", "nombre": "Cliente Web"}
                st.rerun()
                
    with col_staff:
        with st.container(border=True):
            st.markdown("### 👨‍💼 Soy Asesor / Supervisor")
            st.markdown("Acceso exclusivo para el personal comercial y administrativo de Rematazo.pe (gestión de stock, auditoría ISO y sincronización).")
            codigo_ingresado = st.text_input("Código único de personal", type="password", key="input_codigo_personal_login")
            if st.button("Ingresar al Panel Comercial", use_container_width=True, key="btn_login_staff"):
                res_val = validar_acceso_personal(codigo_ingresado)
                if res_val.get("valido"):
                    st.session_state["perfil_acceso"] = {
                        "rol": res_val.get("rol"),
                        "nombre": res_val.get("nombre")
                    }
                    st.rerun()
                else:
                    st.error("Código inválido")
                    
    st.stop()

# Obtener perfil actual logueado
perfil_actual = st.session_state["perfil_acceso"]
rol = perfil_actual.get("rol")
nombre_usuario = perfil_actual.get("nombre")

fondo_app_path = "frontend/assets/fondo_app.png"
if os.path.exists(fondo_app_path):
    with open(fondo_app_path, "rb") as f:
        app_b64 = base64.b64encode(f.read()).decode("utf-8")
    app_css = f"""
        <style>
        [data-testid="stAppViewContainer"], .stApp {{
            background-image: linear-gradient(rgba(10, 17, 24, 0.45), rgba(10, 17, 24, 0.62)), url("data:image/png;base64,{app_b64}") !important;
            background-size: cover !important;
            background-position: center !important;
            background-attachment: fixed !important;
        }}
        [data-testid="stHeader"] {{
            background: transparent !important;
        }}
        [data-testid="stVerticalBlockBorderWrapper"] {{
            background-color: rgba(13, 23, 33, 0.84) !important;
            backdrop-filter: blur(6px);
            border-radius: 12px;
        }}
        </style>
    """
    st.markdown(app_css, unsafe_allow_html=True)

# Estilos CSS personalizados para diseño moderno y tarjetas visuales
st.markdown("""
    <style>
    [data-testid="stAppViewContainer"] {
        background: radial-gradient(circle at top right, #0D2B36 0%, #061116 65%);
        color: #F8FAFC;
    }
    [data-testid="stHeader"] {
        background: transparent;
    }
    [data-testid="stSidebar"] {
        background-color: #050E12;
        border-right: 1px solid #164E63;
        color: #F8FAFC !important;
    }
    [data-testid="stSidebar"] input, [data-testid="stSidebar"] [data-baseweb="select"] > div {
        background-color: #0D222B !important;
        color: #F1F5F9 !important;
        border-color: #1E4E5F !important;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: rgba(13, 34, 43, 0.8);
        border: 1px solid #1E4E5F;
        border-radius: 20px;
        padding: 6px 16px;
        color: #CBD5E1;
    }
    .stTabs [aria-selected="true"] {
        border-color: #10B981 !important;
        color: #10B981 !important;
        box-shadow: 0 0 10px rgba(16, 185, 129, 0.25);
    }
    .sub-header {
        font-size: 1.1rem;
        color: #34D399;
        margin-bottom: 1.5rem;
    }
    .product-card {
        background-color: #0D222B;
        border: 1px solid rgba(45, 212, 191, 0.35);
        border-radius: 0.75rem;
        padding: 1rem;
        margin-bottom: 1rem;
        box-shadow: 0 1px 3px rgba(0,0,0,0.3);
        text-align: center;
        height: 100%;
        color: #F8FAFC;
    }
    .product-title {
        font-weight: 600;
        font-size: 0.95rem;
        color: #F8FAFC;
        margin-top: 0.5rem;
        margin-bottom: 0.5rem;
        min-height: 2.5rem;
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
    }
    .metric-card {
        background-color: #0B1F28;
        padding: 1rem;
        border-radius: 0.5rem;
        border-left: 4px solid #10B981;
        color: #F8FAFC;
    }
    button[kind="primary"] {
        background: linear-gradient(135deg, #10B981 0%, #059669 100%) !important;
        color: #FFFFFF !important;
        border: none !important;
        box-shadow: 0 4px 12px rgba(16, 185, 129, 0.3) !important;
        border-radius: 8px !important;
    }
    button[kind="primary"]:hover {
        background: linear-gradient(135deg, #059669 0%, #047857 100%) !important;
        box-shadow: 0 6px 16px rgba(16, 185, 129, 0.5) !important;
    }
    </style>
""", unsafe_allow_html=True)

# Título principal con cabecera personalizada
st.markdown("""
    <div style="background: linear-gradient(115deg, rgba(10, 22, 34, 0.55) 0%, rgba(0, 180, 216, 0.16) 48%, rgba(16, 185, 129, 0.18) 78%, rgba(10, 22, 34, 0.62) 100%); backdrop-filter: blur(8px); border: 1px solid rgba(34, 211, 238, 0.42); box-shadow: 0 0 28px rgba(16, 185, 129, 0.16), inset 0 0 24px rgba(34, 211, 238, 0.12); border-radius: 14px; padding: 24px 36px; margin-bottom: 18px; display: flex; align-items: center; gap: 32px;">
        <div style="border: 2.5px solid #22C55E; border-radius: 12px; padding: 8px 16px; background: rgba(5, 25, 18, 0.85); box-shadow: 0 0 18px rgba(34, 197, 94, 0.55); line-height: 1.05; font-weight: 900; font-size: 24px; color: #22C55E; letter-spacing: 1px;">
            REMA<br>TAZO<span style="background:#22C55E; color:#04120B; font-size:10px; padding:1px 4px; border-radius:3px; margin-left:3px; vertical-align:bottom;">.PE</span>
        </div>
        <div>
            <h1 style="margin:0; font-size:30px; font-weight:800; color:#FFFFFF; letter-spacing:-0.5px;">TechAdvisor Pro - Rematazo.pe SAC</h1>
            <p style="margin:6px 0 0 0; font-size:15px; color:#34D399; font-weight:500;">Tu asistente experto en hardware, cotizaciones rápidas y armado de PCs a medida</p>
        </div>
    </div>
""", unsafe_allow_html=True)

# ==========================================
# 1. BARRA LATERAL (SIDEBAR)
# ==========================================
if rol != "cliente":
    st.sidebar.header("🔄 Sincronización en Vivo")
    if st.sidebar.button("🔄 Sincronizar catálogo con Rematazo.pe", type="primary", disabled=(rol != "supervisor")):
        with st.spinner("⏳ Extrayendo datos de Rematazo.pe, ejecutando ETL y auditando calidad ISO..."):
            try:
                res_sync = sincronizar_con_web()
                st.sidebar.success(
                    f"✅ Sincronización exitosa!\n\n"
                    f"• Extraídos: {res_sync.get('total_extraidos', 0)}\n"
                    f"• Válidos: {res_sync.get('total_validos', 0)}\n"
                    f"• Rechazados: {res_sync.get('total_rechazados', 0)}\n"
                    f"• Aptitud ISO: {res_sync.get('aptitud_pct', 0)}%"
                )
            except Exception as e:
                st.sidebar.error(f"❌ Error en sincronización: {e}")
    st.sidebar.markdown("---")

st.sidebar.header("🎛️ Filtros de Búsqueda")

if rol == "cliente":
    vendedor_nombre = "Autoservicio Cliente"
else:
    default_vendedor = nombre_usuario if nombre_usuario else "Asesor Rematazo"
    vendedor_nombre = st.sidebar.text_input("👤 Asesor / Vendedor", value=default_vendedor)

# Selector de Sede Comercial (6 sedes reales: Arequipa, Lima, Juliaca, Tacna, Cusco, Chiclayo)
sedes_disponibles = ["Todas", "Arequipa", "Lima", "Juliaca", "Tacna", "Cusco", "Chiclayo"]
sede_seleccionada = st.sidebar.selectbox("📍 Sede Comercial", sedes_disponibles, index=1) # Por defecto Arequipa

# Obtener categorías dinámicas desde la BD
df_all_prod = filtrar_productos_por_presupuesto_y_sede(sede="Todas", categoria="Todas")
categorias_base = ["Todas"]
if not df_all_prod.empty and "categoria" in df_all_prod.columns:
    cat_db = sorted(df_all_prod["categoria"].dropna().unique().tolist())
    for c in cat_db:
        if c not in categorias_base:
            categorias_base.append(c)

categoria_seleccionada = st.sidebar.selectbox("🏷️ Categoría de Hardware", categorias_base, index=0)

# Presupuesto Máximo (S/)
presupuesto_max = st.sidebar.number_input(
    "Presupuesto Máximo (S/)",
    min_value=0.0,
    value=0.0,
    step=50.0,
    format="%.2f",
    help="Escribe el presupuesto máximo en soles. Deja en 0 para mostrar todos los precios."
)

# Mostrar última actualización en la barra lateral
metricas_sidebar = calcular_metricas_iso25012()
info_s = metricas_sidebar.get("info_sync", {})
if info_s and "fecha_sync" in info_s:
    st.sidebar.markdown("---")
    st.sidebar.caption(f"🕒 Última Sincronización:\n`{info_s.get('fecha_sync')}`\nFuente: `{info_s.get('fuente', 'Rematazo.pe')}`")

st.sidebar.markdown("---")
with st.sidebar.expander("ℹ️ Detalles Técnicos del Sistema"):
    st.markdown(
        "**Rematazo.pe S.A.C. (Arequipa)**\n\n"
        "• Moneda: Soles peruanos (S/)\n"
        "• Arquitectura: SQLite 3FN\n"
        "• Calidad: ISO/IEC 25012\n"
        "• IA: Google Gemini API"
    )

st.sidebar.markdown("---")
if st.sidebar.button("Cerrar sesión / Cambiar perfil", use_container_width=True):
    st.session_state["perfil_acceso"] = None
    st.rerun()

# ==========================================
# PESTAÑAS PRINCIPALES
# ==========================================
class DummyTab:
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        pass

if rol == "cliente":
    tab1, = st.tabs([
        "🤖 Asesor Comercial IA & Catálogo"
    ])
    tab2 = DummyTab()
    tab3 = DummyTab()
else:
    tab1, tab2, tab3 = st.tabs([
        "🤖 Asesor Comercial IA & Catálogo", 
        "📊 Auditoría de Calidad ISO/IEC 25012",
        "📦 Inventario Multisede, Alertas y Movimientos"
    ])

# ------------------------------------------
# PESTAÑA 1: ASESOR COMERCIAL IA & CATÁLOGO
# ------------------------------------------
with tab1:
    sede_filtro = None if sede_seleccionada == "Todas" else sede_seleccionada
    cat_filtro = None if categoria_seleccionada == "Todas" else categoria_seleccionada
    p_max = presupuesto_max if presupuesto_max > 0 else None

    df_filtrado = filtrar_productos_por_presupuesto_y_sede(
        presupuesto_max=p_max,
        categoria=cat_filtro,
        sede=sede_filtro
    )

    # 1. ASESOR COMERCIAL IA EN PRIMER PLANO (2 Columnas Arriba: 1.55 / 1)
    st.markdown("### 🤖 Asesor Comercial Inteligente (Gemini)")
    col_chat, col_form = st.columns([1.55, 1], gap="medium")

    with col_chat:
        with st.container(border=True):
            st.markdown("#### 💬 Chat Interactivo y Recomendaciones IA")
            consulta_usuario = st.text_area(
                "¿Qué PC, componente o laptop necesitas?",
                placeholder="Ej: Necesito una PC para gaming y renderizado con presupuesto equilibrado...",
                height=90,
                key="consulta_ia_input"
            )
            if st.button("🚀 Consultar Asesor IA", type="primary", use_container_width=True):
                if not consulta_usuario.strip():
                    st.warning("Por favor ingrese una consulta para el Asesor IA.")
                else:
                    with st.spinner("🤖 Analizando inventario real en SQLite 3FN y consultando a Google Gemini..."):
                        sede_actual = sede_seleccionada if sede_seleccionada != "Todas" else "Arequipa"
                        respuesta_ia = recomendar_hardware(
                            consulta_usuario=consulta_usuario,
                            presupuesto_soles=p_max,
                            sede=sede_actual
                        )
                        st.session_state.respuesta_ia = respuesta_ia
                        
                        rem_codes = [c.upper() for c in re.findall(r'REM-\d+', respuesta_ia, re.IGNORECASE)]
                        df_sede_inv = filtrar_productos_por_presupuesto_y_sede(sede=sede_actual)
                        
                        sugerencias_lista = []
                        seen_ids = set()
                        if not df_sede_inv.empty:
                            for _, row in df_sede_inv.iterrows():
                                cod = str(row.get("codigo", "")).strip().upper()
                                if cod in rem_codes and row.get("id_producto") not in seen_ids:
                                    if int(row.get("stock", 0)) > 0:
                                        seen_ids.add(row.get("id_producto"))
                                        sugerencias_lista.append({
                                            "id_producto": row.get("id_producto"),
                                            "codigo": row.get("codigo"),
                                            "producto": row.get("producto"),
                                            "precio_soles": float(row.get("precio_soles", 0.0)),
                                            "stock": int(row.get("stock", 0)),
                                            "sede": row.get("sede", sede_actual)
                                        })
                        st.session_state.sugerencia_ia_proforma = sugerencias_lista
                        st.rerun()

            st.markdown("#### 💡 Respuesta del Asesor:")
            respuesta_actual = st.session_state.get("respuesta_ia", "")
            st.markdown(respuesta_actual if respuesta_actual else "*Realice una consulta al Asesor IA para obtener recomendaciones personalizadas.*")
            
            filtro_activo = bool(respuesta_actual)
            if st.button("🧹 Limpiar Recomendación IA", disabled=not filtro_activo, key="btn_limpiar_ia"):
                st.session_state.respuesta_ia = ""
                st.session_state.sugerencia_ia_proforma = []
                st.rerun()

    with col_form:
        with st.container(border=True):
            st.markdown("#### 🛒 Carrito de Proforma / Solicitud")
            
            # Inicializar en st.session_state
            if "carrito_cotizacion" not in st.session_state:
                st.session_state.carrito_cotizacion = []
            if "sugerencia_ia_proforma" not in st.session_state:
                st.session_state.sugerencia_ia_proforma = []

            # Parámetros generales de la solicitud
            if rol == "cliente":
                tipo_operacion = "Cotización"
                st.selectbox("Tipo de Solicitud", ["Cotización"], index=0, disabled=True, key="tipo_op_cart_cliente")
            else:
                tipo_operacion = st.selectbox("Tipo de Solicitud", ["Reserva", "Cotización"], key="tipo_op_cart")
            
            sedes_atencion = ["Arequipa", "Lima", "Juliaca", "Tacna", "Cusco", "Chiclayo"]
            default_sede_idx = sedes_atencion.index(sede_seleccionada) if sede_seleccionada in sedes_atencion else 0
            sede_op = st.selectbox("Sede de Atención", sedes_atencion, index=default_sede_idx, key="sede_op_cart")
            
            cliente_nombre = st.text_input("Nombre del Cliente / Empresa", "Cliente Rematazo", key="cliente_nombre_cart")
            telefono_cliente = st.text_input("📱 WhatsApp del Cliente", placeholder="987654321", key="wa_cliente_input")

            st.markdown("---")

            with st.container(key="contenedor_sugerencia_ia"):
                if st.session_state.sugerencia_ia_proforma:
                    st.markdown("##### ✨ Cotización Sugerida por IA")
                    total_combo_ia = sum(item['precio_soles'] for item in st.session_state.sugerencia_ia_proforma)
                    
                    for item_sug in st.session_state.sugerencia_ia_proforma:
                        nom_corta = item_sug['producto'][:26] + "..." if len(item_sug['producto']) > 26 else item_sug['producto']
                        st.markdown(f"- `{item_sug['codigo']}` | {nom_corta} | `S/ {item_sug['precio_soles']:.2f}`")
                    
                    st.markdown(f"**Total Estimado del Combo: S/ {total_combo_ia:.2f}**")
                    
                    col_cargar_ia, col_ignorar_ia = st.columns(2)
                    with col_cargar_ia:
                        if st.button("📥 Cargar sugerencia a la proforma", key="btn_cargar_sugerencia_ia", use_container_width=True):
                            agregados_count = 0
                            for item_sug in st.session_state.sugerencia_ia_proforma:
                                id_p = item_sug['id_producto']
                                cod_p = item_sug['codigo']
                                nom_p = item_sug['producto']
                                precio_p = item_sug['precio_soles']
                                stock_p = item_sug['stock']
                                sede_item = item_sug.get('sede', sede_op)
                                
                                item_existente = next((i for i in st.session_state.carrito_cotizacion if i['id_producto'] == id_p and i.get('sede', sede_op) == sede_op), None)
                                if item_existente:
                                    nueva_cantidad = item_existente['cantidad'] + 1
                                    if nueva_cantidad <= stock_p:
                                        item_existente['cantidad'] = nueva_cantidad
                                        agregados_count += 1
                                else:
                                    if stock_p > 0:
                                        st.session_state.carrito_cotizacion.append({
                                            "id_producto": id_p,
                                            "codigo": cod_p,
                                            "producto": nom_p,
                                            "precio_soles": precio_p,
                                            "stock": stock_p,
                                            "cantidad": 1,
                                            "sede": sede_item
                                        })
                                        agregados_count += 1
                            if agregados_count > 0:
                                st.success("✅ Sugerencia cargada a la proforma.")
                            else:
                                st.info("ℹ️ Los productos sugeridos ya están en el carrito o sin stock.")
                            st.session_state.sugerencia_ia_proforma = []
                            st.rerun()
                    with col_ignorar_ia:
                        if st.button("✖ Ignorar", key="btn_ignorar_sugerencia_ia", use_container_width=True):
                            st.session_state.sugerencia_ia_proforma = []
                            st.rerun()
                    st.markdown("---")

            st.markdown("##### ➕ Agregar Producto")

            if not df_filtrado.empty:
                opciones_prod = {f"{row['codigo']} - {row['producto']} (S/ {row['precio_soles']}) [Stock: {row['stock']}]": row for _, row in df_filtrado.iterrows()}
                prod_label_sel = st.selectbox("Seleccionar Producto", list(opciones_prod.keys()), key="prod_select_cart")
                row_sel = opciones_prod[prod_label_sel] if prod_label_sel else None
                stock_disp = int(row_sel['stock']) if row_sel is not None else 1

                cantidad_add = st.number_input("Cantidad", min_value=1, max_value=max(1, stock_disp), value=1, key="qty_add_cart")

                if st.button("➕ Agregar a la proforma", use_container_width=True):
                    if row_sel is not None:
                        id_p = row_sel['id_producto']
                        cod_p = row_sel['codigo']
                        nom_p = row_sel['producto']
                        precio_p = float(row_sel['precio_soles'])
                        
                        # Buscar si ya existe en el carrito para el mismo producto y sede
                        item_existente = None
                        for item in st.session_state.carrito_cotizacion:
                            if item['id_producto'] == id_p and item.get('sede', sede_op) == sede_op:
                                item_existente = item
                                break
                        
                        if item_existente:
                            nueva_cantidad = item_existente['cantidad'] + int(cantidad_add)
                            if nueva_cantidad <= stock_disp:
                                item_existente['cantidad'] = nueva_cantidad
                                st.success(f"✅ Se actualizó la cantidad de {cod_p} ({sede_op}) a {nueva_cantidad}.")
                                st.rerun()
                            else:
                                st.warning(f"⚠️ La cantidad total ({nueva_cantidad}) excede el stock disponible ({stock_disp}) en la sede {sede_op}.")
                        else:
                            if int(cantidad_add) <= stock_disp:
                                st.session_state.carrito_cotizacion.append({
                                    "id_producto": id_p,
                                    "codigo": cod_p,
                                    "producto": nom_p,
                                    "precio_soles": precio_p,
                                    "stock": stock_disp,
                                    "cantidad": int(cantidad_add),
                                    "sede": sede_op
                                })
                                st.success(f"✅ Producto {cod_p} agregado al carrito (Sede: {sede_op}).")
                                st.rerun()
                            else:
                                st.warning("⚠️ La cantidad excede el stock disponible.")
            else:
                st.info("No hay productos disponibles para agregar con los filtros actuales.")

            # Atajo con Asesor IA (si hay productos detectados de la última recomendación)
            if "respuesta_ia" in st.session_state and st.session_state.respuesta_ia:
                if st.button("⚡ Cargar combo IA", use_container_width=True):
                    respuesta_actual_ia = st.session_state.respuesta_ia
                    rem_codes = [c.upper() for c in re.findall(r'REM-\d+', respuesta_actual_ia, re.IGNORECASE)]
                    
                    def coincide_ia(row):
                        return str(row.get("codigo", "")).strip().upper() in rem_codes or str(row.get("producto", "")).lower() in respuesta_actual_ia.lower()
                    
                    df_ia_match = df_filtrado[df_filtrado.apply(coincide_ia, axis=1)] if not df_filtrado.empty else pd.DataFrame()
                    if not df_ia_match.empty:
                        agregados_count = 0
                        for _, row in df_ia_match.iterrows():
                            id_p = row['id_producto']
                            cod_p = row['codigo']
                            nom_p = row['producto']
                            precio_p = float(row['precio_soles'])
                            stock_p = int(row['stock'])
                            
                            if stock_p > 0:
                                item_existente = next((i for i in st.session_state.carrito_cotizacion if i['id_producto'] == id_p and i.get('sede', sede_op) == sede_op), None)
                                if not item_existente:
                                    st.session_state.carrito_cotizacion.append({
                                        "id_producto": id_p,
                                        "codigo": cod_p,
                                        "producto": nom_p,
                                        "precio_soles": precio_p,
                                        "stock": stock_p,
                                        "cantidad": 1,
                                        "sede": sede_op
                                    })
                                    agregados_count += 1
                        if agregados_count > 0:
                            st.success(f"✅ Se cargaron {agregados_count} productos recomendados por la IA al carrito (Sede: {sede_op}).")
                            st.rerun()
                        else:
                            st.info("ℹ️ Los productos recomendados por la IA ya están en el carrito para esta sede o no tienen stock disponible.")
                    else:
                        st.warning("⚠️ No se encontraron productos recomendados por la IA en el stock filtrado actual.")

            st.markdown("---")
            st.markdown("##### 📋 Detalle de la Proforma")

            with st.container(key="contenedor_detalle_proforma"):
                if not st.session_state.carrito_cotizacion:
                    st.caption("🛒 El carrito de proforma está vacío. Agregue productos arriba.")
                else:
                    sedes_en_carrito = sorted(list(set(item.get('sede', 'Arequipa') for item in st.session_state.carrito_cotizacion)))
                    
                    for sede_nombre in sedes_en_carrito:
                        with st.container(key=f"grupo_sede_{sede_nombre}"):
                            items_sede = [item for item in st.session_state.carrito_cotizacion if item.get('sede', 'Arequipa') == sede_nombre]
                            subtotal_sede = sum(item['cantidad'] * item['precio_soles'] for item in items_sede)
                            
                            st.markdown(f"**📍 Sede: {sede_nombre}** (Subtotal: S/ {subtotal_sede:.2f})")
                            
                            for item in items_sede:
                                codigo_item = item['codigo']
                                id_prod_item = item['id_producto']
                                with st.container(key=f"fila_{sede_nombre}_{codigo_item}_{id_prod_item}"):
                                    subtotal_item = item['cantidad'] * item['precio_soles']
                                    col_info, col_btn = st.columns([0.85, 0.15])
                                    with col_info:
                                        nombre_corto = item['producto'][:22] + "..." if len(item['producto']) > 22 else item['producto']
                                        st.markdown(f"SKU: `{codigo_item}` | {nombre_corto} | `{item['cantidad']} x S/ {item['precio_soles']:.2f} = S/ {subtotal_item:.2f}`")
                                    with col_btn:
                                        if st.button("✕", key=f"btn_del_{sede_nombre}_{codigo_item}_{id_prod_item}", help="Quitar ítem"):
                                            st.session_state.carrito_cotizacion = [
                                                i for i in st.session_state.carrito_cotizacion 
                                                if not (i['id_producto'] == id_prod_item and i.get('sede', 'Arequipa') == sede_nombre)
                                            ]
                                            st.rerun()
                            st.markdown("---")

                    total_carrito = sum(item['cantidad'] * item['precio_soles'] for item in st.session_state.carrito_cotizacion)

                    st.markdown(f"### **Total a Pagar (S/): S/ {total_carrito:.2f}**")
                    st.markdown("<p style='font-size: 0.85rem; color: #6B7280; margin-top: -0.5rem;'>* Precios finales incluyen IGV</p>", unsafe_allow_html=True)

                    digitos = "".join(filter(str.isdigit, telefono_cliente))
                    enlace_directo = None
                    if len(digitos) == 9 and st.session_state.carrito_cotizacion:
                        enlace_directo = generar_enlace_whatsapp(
                            telefono_cliente,
                            cliente_nombre,
                            vendedor_nombre,
                            sede_op,
                            tipo_operacion,
                            st.session_state.carrito_cotizacion,
                            total_carrito
                        )

                    col_vaciar, col_reg = st.columns(2)
                    with col_vaciar:
                        if st.button("🗑️ Vaciar lista", key="btn_vaciar_carrito", use_container_width=True):
                            st.session_state.carrito_cotizacion = []
                            st.rerun()
                    with col_reg:
                        if st.button("💾 Registrar Solicitud", key="btn_registrar_solicitud", type="primary", use_container_width=True):
                            exito, mensaje = registrar_movimientos_lote(
                                items=st.session_state.carrito_cotizacion,
                                tipo_solicitud=tipo_operacion,
                                sede_nombre=sede_op,
                                cliente=cliente_nombre
                            )
                            if exito:
                                st.success(f"✅ ¡{tipo_operacion} registrada con éxito para {cliente_nombre}! Total registrado: S/ {total_carrito:.2f}")
                                st.balloons()
                                if len(digitos) == 9 and enlace_directo:
                                    st.session_state["abrir_wa_auto"] = enlace_directo
                                st.session_state.carrito_cotizacion = []
                                st.rerun()
                            else:
                                st.error(f"❌ {mensaje}")

                    if enlace_directo:
                        st.link_button("📲 Enviar Proforma por WhatsApp", enlace_directo, type="primary", use_container_width=True)

                    if st.session_state.carrito_cotizacion:
                        tipo_solicitud = tipo_operacion
                        sede_carrito = sede_op
                        asesor_nombre = vendedor_nombre
                        st.session_state["carrito"] = st.session_state.carrito_cotizacion
                        pdf_bytes = generar_pdf_proforma(tipo_solicitud, sede_carrito, cliente_nombre, asesor_nombre, st.session_state["carrito"], total_carrito)
                        st.download_button("📄 Descargar Proforma PDF", data=pdf_bytes, file_name=f"{tipo_solicitud.lower()}_{cliente_nombre.replace(' ', '_')}.pdf", mime="application/pdf", use_container_width=True)

                    st.link_button("🛒 Ver tienda oficial en rematazo.pe", "https://rematazo.pe", use_container_width=True)

                    if st.session_state.get("abrir_wa_auto"):
                        url_auto = st.session_state.pop("abrir_wa_auto")
                        components.html(f"<script>window.open('{url_auto}', '_blank');</script>", height=0)

    st.markdown("---")

    # 2. CATÁLOGO / TABLA DETALLADA
    st.subheader("🛒 Catálogo de Productos - Tabla Detallada")

    df_tabla = df_filtrado
    mensaje_banner = "Se encontraron productos disponibles bajo los criterios seleccionados."

    if "respuesta_ia" in st.session_state and st.session_state.respuesta_ia:
        respuesta_actual_ia = st.session_state.respuesta_ia
        rem_codes = [c.upper() for c in re.findall(r'REM-\d+', respuesta_actual_ia, re.IGNORECASE)]
        
        def coincide_producto_ia(row):
            codigo_row = str(row.get("codigo", "")).strip().upper()
            producto_row = str(row.get("producto", "")).strip().lower()
            resp_lower = respuesta_actual_ia.lower()
            
            match_code = codigo_row in rem_codes
            match_name = bool(producto_row) and (producto_row in resp_lower)
            return match_code or match_name

        df_filtrado_ia = df_filtrado[df_filtrado.apply(coincide_producto_ia, axis=1)]
        if not df_filtrado_ia.empty:
            df_tabla = df_filtrado_ia
            mensaje_banner = "🔍 Tabla Detallada filtrada automáticamente a los productos recomendados por el Asesor IA."
        else:
            mensaje_banner = "⚠️ No se encontraron coincidencias exactas por código REM o nombre de producto en la respuesta de la IA. Mostrando catálogo filtrado general."

    if df_tabla.empty:
        mensaje_banner = "⚠️ No se encontraron productos con los filtros seleccionados. Intente ajustar el presupuesto, la categoría o la sede."
    else:
        total_prods = len(df_tabla)
        if not ("respuesta_ia" in st.session_state and st.session_state.respuesta_ia and 'df_filtrado_ia' in locals() and not df_filtrado_ia.empty):
            mensaje_banner = f"Se encontraron **{total_prods}** productos disponibles bajo los criterios seleccionados."
        else:
            mensaje_banner = f"🔍 Tabla Detallada filtrada por Asesor IA. Se muestran **{total_prods}** productos recomendados."

    st.success(mensaje_banner)

    busqueda = st.text_input("🔍 Buscar por nombre, marca o código...", placeholder="Ej. Ryzen, DDR4, Kingston...")
    if busqueda and not df_tabla.empty:
        q = busqueda.strip().lower()
        def coincide_busqueda(row):
            cod = str(row.get("codigo", "")).lower()
            prod = str(row.get("producto", "")).lower()
            cat = str(row.get("categoria", "")).lower()
            return q in cod or q in prod or q in cat
        df_tabla = df_tabla[df_tabla.apply(coincide_busqueda, axis=1)]

    df_tabla = df_tabla.copy()
    if "producto" in df_tabla.columns:
        reemplazos_tildes = {
            "Ã³": "ó",
            "Ã¡": "á",
            "Ã©": "é",
            "Ã­": "í",
            "Ãº": "ú",
            "Ã±": "ñ"
        }
        for k, v in reemplazos_tildes.items():
            df_tabla["producto"] = df_tabla["producto"].astype(str).str.replace(k, v, regex=False)

    cols_mostrar = [c for c in ["codigo", "producto", "categoria", "precio_soles", "stock", "sede", "producto_url"] if c in df_tabla.columns]
    st.dataframe(
        df_tabla[cols_mostrar],
        column_order=[
            "codigo",
            "producto",
            "categoria",
            "precio_soles",
            "stock",
            "sede",
            "producto_url"
        ],
        column_config={
            "codigo": st.column_config.TextColumn("Código"),
            "producto": st.column_config.TextColumn("Producto"),
            "categoria": st.column_config.TextColumn("Categoría"),
            "precio_soles": st.column_config.NumberColumn("Precio (S/)", format="S/ %.2f"),
            "stock": st.column_config.NumberColumn("Stock"),
            "sede": st.column_config.TextColumn("Sede"),
            "producto_url": st.column_config.LinkColumn("Tienda Web", display_text="🔗 Ver en Rematazo.pe")
        },
        width="stretch",
        hide_index=True,
        key="tabla_catalogo_detallada"
    )

# ------------------------------------------
# PESTAÑA 2: AUDITORÍA DE CALIDAD ISO/IEC 25012
# ------------------------------------------
with tab2:
    if rol != "cliente":
        st.subheader("🛡️ Auditoría de Calidad de Datos (ISO/IEC 25012)")
        st.markdown("Evaluación estricta de formato, completitud, unicidad y consistencia sobre el catálogo de Rematazo.pe.")

        metricas = calcular_metricas_iso25012()
        info_sinc = metricas.get("info_sync", {})

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric(label="✅ Productos Válidos (Base Apta)", value=metricas.get("total_validos", 0))
        with col2:
            st.metric(label="❌ Registros Rechazados (Bitácora)", value=metricas.get("total_rechazados", 0))
        with col3:
            st.metric(label="📈 Porcentaje de Aptitud ISO", value=f"{metricas.get('porcentaje_aptitud', 0.0)}%")

        if info_sinc:
            st.info(
                f"ℹ️ **Última Sincronización Registrada:**\n\n"
                f"• Fecha: `{info_sinc.get('fecha_sync')}`\n"
                f"• Fuente: `{info_sinc.get('fuente')}`\n"
                f"• Total Extraídos: `{info_sinc.get('total_extraidos')}` | Válidos: `{info_sinc.get('total_validos')}` | Rechazados: `{info_sinc.get('total_rechazados')}`"
            )

        st.markdown("---")
        st.subheader("📋 1. Base Apta (Productos Validados en 3FN)")
        df_aptos = limpiar_utf8(metricas.get("df_validos", pd.DataFrame()))
        if df_aptos.empty:
            st.info("La Base Apta se encuentra vacía.")
        else:
            st.dataframe(df_aptos, width="stretch", hide_index=True)

        st.markdown("---")
        st.subheader("⚠️ 2. Bitácora de Rechazos ISO/IEC 25012 (`auditoria_iso25012`)")
        df_bitacora = limpiar_utf8(metricas.get("df_rechazados", pd.DataFrame()))
        if df_bitacora.empty:
            st.success("🎉 ¡Excelente! No se registran rechazos ni anomalías en la bitácora ISO.")
        else:
            st.dataframe(df_bitacora, width="stretch", hide_index=True)

# ------------------------------------------
# PESTAÑA 3: INVENTARIO MULTISEDE, ALERTAS Y MOVIMIENTOS
# ------------------------------------------
with tab3:
    if rol != "cliente":
        st.subheader("🏢 Distribución de Stock Multisede")
        df_sedes = limpiar_utf8(obtener_stock_sedes())
        if df_sedes.empty:
            st.info("No hay información de stock multisede disponible.")
        else:
            st.dataframe(df_sedes, width="stretch", hide_index=True)

        st.markdown("---")
        st.subheader("⚠️ Alertas de Punto de Reposición (Déficit de Stock)")
        df_alertas = limpiar_utf8(obtener_alertas_reposicion())
        if df_alertas.empty:
            st.success("🎉 ¡Excelente estado de inventario! No hay productos con déficit de stock respecto a su punto de reposición.")
        else:
            st.warning(f"⚠️ Se detectaron **{len(df_alertas)}** productos con stock por debajo del punto mínimo de reposición.")
            st.dataframe(
                df_alertas,
                column_config={
                    "deficit": st.column_config.ProgressColumn(
                        "Déficit",
                        format="%d und.",
                        min_value=0,
                        max_value=10
                    )
                },
                width="stretch",
                hide_index=True
            )
            
            # Botón de descarga en Excel (alertas_reposicion.xlsx) en memoria con openpyxl
            try:
                buffer = io.BytesIO()
                with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
                    df_alertas.to_excel(writer, index=False, sheet_name='Alertas_Reposicion')
                excel_bytes = buffer.getvalue()
                
                st.download_button(
                    label="📥 Descargar Reporte de Alertas (alertas_reposicion.xlsx)",
                    data=excel_bytes,
                    file_name="alertas_reposicion.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            except Exception as e:
                st.error(f"Error al generar archivo Excel de alertas: {e}")

        st.markdown("---")
        st.subheader("📜 Historial de Movimientos Auditado (JOIN con Sedes y Productos)")
        df_movs = limpiar_utf8(obtener_historial_movimientos())
        if df_movs.empty:
            st.info("No se registran movimientos recientes en el inventario.")
        else:
            st.dataframe(df_movs, width="stretch", hide_index=True)
            
            st.markdown("#### 🗑️ Anular Movimiento / Cotización")
            if rol == "supervisor":
                opciones_mov = {}
                for _, row in df_movs.iterrows():
                    lbl = f"ID #{row['id_movimiento']} | {row['codigo']} - {row['producto']} ({row['sede']}) - {row['tipo']} (Cant: {row['cantidad']})"
                    opciones_mov[lbl] = row['id_movimiento']
                    
                mov_seleccionado = st.selectbox(
                    "Seleccione un movimiento para anular:",
                    options=list(opciones_mov.keys()),
                    key="select_anular_movimiento"
                )
                
                if st.button("🗑️ Anular movimiento y restaurar stock", type="primary"):
                    id_a_anular = opciones_mov[mov_seleccionado]
                    exito, mensaje = anular_movimiento(id_a_anular)
                    if exito:
                        st.success(mensaje)
                        st.rerun()
                    else:
                        st.error(mensaje)
            else:
                st.info("Solo un Supervisor puede anular movimientos registrados.")
