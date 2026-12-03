import streamlit as st
import pandas as pd
from backend.logica import (
    filtrar_productos_por_presupuesto_y_sede,
    calcular_metricas_iso25012,
    registrar_cotizacion_o_reserva
)
from backend.ia_asesor import recomendar_hardware
from database.excel_db import (
    obtener_productos,
    obtener_stock_sedes,
    obtener_bitacora_iso,
    obtener_movimientos
)

# Configuración de la página
st.set_page_config(
    page_title="TechAdvisor Pro - Rematazo.pe",
    page_icon="💻",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Estilos CSS personalizados para dar un toque moderno y profesional
st.markdown("""
    <style>
    .main-header {
        font-size: 2.2rem;
        color: #1E3A8A;
        font-weight: 700;
        margin-bottom: 0rem;
    }
    .sub-header {
        font-size: 1.1rem;
        color: #4B5563;
        margin-bottom: 1.5rem;
    }
    .metric-card {
        background-color: #F3F4F6;
        padding: 1rem;
        border-radius: 0.5rem;
        border-left: 4px solid #3B82F6;
    }
    </style>
""", unsafe_allow_html=True)

# Título principal
st.markdown('<p class="main-header">💻 TechAdvisor Pro - Rematazo.pe S.A.C.</p>', unsafe_allow_html=True)
st.markdown('<p class="sub-header">Configurador Inteligente de PCs, Validador ISO/IEC 25012 y Asesor Comercial IA (Arequipa, Lima, Juliaca, Tacna)</p>', unsafe_allow_html=True)

# ==========================================
# 1. BARRA LATERAL (SIDEBAR) DE FILTROS
# ==========================================
st.sidebar.header("🎛️ Filtros de Búsqueda")

# Selector de Sede
sedes_disponibles = ["Todas", "Arequipa", "Lima", "Juliaca", "Tacna"]
sede_seleccionada = st.sidebar.selectbox("📍 Sede Comercial", sedes_disponibles, index=1) # Por defecto Arequipa

# Selector de Categoría
categorias_base = ["Todas", "Laptops", "Monitores", "Procesadores", "Placas Madre", "Memorias RAM", "Tarjetas de Video", "Fuentes", "SSD"]
# Añadir categorías adicionales si existen en la BD
df_prod_all = obtener_productos()
if not df_prod_all.empty and "categoria" in df_prod_all.columns:
    cat_db = df_prod_all["categoria"].dropna().unique().tolist()
    for c in cat_db:
        if c not in categorias_base:
            categorias_base.append(c)

categoria_seleccionada = st.sidebar.selectbox("🏷️ Categoría de Hardware", categorias_base, index=0)

# Control numérico / Slider para Presupuesto Máximo en Soles (S/)
max_precio_db = float(df_prod_all["precio_soles"].max()) if not df_prod_all.empty and "precio_soles" in df_prod_all.columns else 10000.0
presupuesto_max = st.sidebar.slider(
    "💰 Presupuesto Máximo (S/)",
    min_value=0.0,
    max_value=max(max_precio_db, 15000.0),
    value=0.0,
    step=100.0,
    help="Seleccione 0 para sin límite de presupuesto."
)

st.sidebar.markdown("---")
st.sidebar.info(
    "**Rematazo.pe S.A.C.**\n\n"
    "• Moneda: Soles peruanos (S/)\n"
    "• Calidad de Datos: ISO/IEC 25012\n"
    "• IA: Google Gemini API"
)

# ==========================================
# PESTAÑAS PRINCIPALES
# ==========================================
tab1, tab2, tab3 = st.tabs([
    "🤖 Asesor Comercial IA & Inventario", 
    "📊 Auditoría ISO/IEC 25012",
    "📦 Inventario Multisede & Movimientos"
])

# ------------------------------------------
# PESTAÑA 1: ASESOR COMERCIAL IA & INVENTARIO
# ------------------------------------------
with tab1:
    st.subheader("🛒 Inventario Auditado Filtrado")
    
    # Filtrar productos según la lógica del backend
    sede_filtro = None if sede_seleccionada == "Todas" else sede_seleccionada
    cat_filtro = None if categoria_seleccionada == "Todas" else categoria_seleccionada
    p_max = presupuesto_max if presupuesto_max > 0 else None

    df_filtrado = filtrar_productos_por_presupuesto_y_sede(
        presupuesto_max=p_max,
        categoria=cat_filtro,
        sede=sede_filtro
    )

    if df_filtrado.empty:
        st.warning("⚠️ No se encontraron productos con los filtros seleccionados. Intente ajustar el presupuesto o la sede.")
    else:
        st.success(f"Se encontraron **{len(df_filtrado)}** productos disponibles bajo los criterios seleccionados.")
        
        # Mostrar tabla de productos filtrados
        cols_mostrar = [c for c in ["id_producto", "categoria", "marca", "nombre", "precio_soles", "stock_actual", sede_seleccionada if sede_seleccionada != "Todas" else "stock_actual"] if c in df_filtrado.columns]
        st.dataframe(
            df_filtrado,
            width="stretch",
            hide_index=True
        )

    st.markdown("---")
    col_ai1, col_ai2 = st.columns([1, 1])

    with col_ai1:
        st.subheader("💬 Consulta con el Asesor IA")
        consulta_usuario = st.text_area(
            "¿Qué PC, componente o laptop necesitas?",
            placeholder="Ej: Necesito una PC para gaming y renderizado con un presupuesto equilibrado...",
            height=100
        )
        if st.button("🚀 Consultar Asesor IA", type="primary"):
            if not consulta_usuario.strip():
                st.warning("Por favor ingrese una consulta para el Asesor IA.")
            else:
                with st.spinner("🤖 Analizando inventario real y consultando a Google Gemini..."):
                    respuesta_ia = recomendar_hardware(
                        consulta_usuario=consulta_usuario,
                        presupuesto_soles=p_max,
                        sede=sede_seleccionada if sede_seleccionada != "Todas" else "Arequipa"
                    )
                    st.markdown("### 💡 Respuesta del Asesor:")
                    st.markdown(respuesta_ia)

    with col_ai2:
        st.subheader("📝 Registrar Cotización o Reserva")
        if not df_filtrado.empty:
            with st.form("form_cotizacion_reserva"):
                opciones_prod = {f"{row['id_producto']} - {row['nombre']} (S/ {row['precio_soles']})": row['id_producto'] for _, row in df_filtrado.iterrows()}
                prod_label_sel = st.selectbox("Seleccionar Producto", list(opciones_prod.keys()))
                id_prod_sel = opciones_prod[prod_label_sel] if prod_label_sel else None

                tipo_operacion = st.selectbox("Tipo de Solicitud", ["Reserva", "Cotización Proforma"])
                cantidad = st.number_input("Cantidad", min_value=1, max_value=50, value=1)
                sede_op = st.selectbox("Sede de Atención", ["Arequipa", "Lima", "Juliaca", "Tacna"], index=0 if sede_seleccionada=="Todas" else ["Arequipa", "Lima", "Juliaca", "Tacna"].index(sede_seleccionada))
                cliente_nombre = st.text_input("Nombre del Cliente / Empresa", "Cliente Rematazo")

                submitted = st.form_submit_button("💾 Registrar Solicitud")
                if submitted and id_prod_sel:
                    exito = registrar_cotizacion_o_reserva(
                        id_producto=id_prod_sel,
                        sede=sede_op,
                        tipo=tipo_operacion,
                        cantidad=int(cantidad),
                        usuario=cliente_nombre
                    )
                    if exito:
                        st.success(f"✅ ¡{tipo_operacion} registrada exitosamente para {cliente_nombre}!")
                        st.balloons()
                    else:
                        st.error("❌ Error al registrar la solicitud. Verifique stock y datos.")
        else:
            st.info("No hay productos disponibles para cotizar con los filtros actuales.")

# ------------------------------------------
# PESTAÑA 2: AUDITORÍA DE CALIDAD ISO/IEC 25012
# ------------------------------------------
with tab2:
    st.subheader("🛡️ Auditoría de Calidad de Datos (ISO/IEC 25012)")
    st.markdown("Evaluación estricta de formato, completitud y consistencia sobre el inventario de Rematazo.pe.")

    metricas = calcular_metricas_iso25012()

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric(label="✅ Productos Válidos (Base Apta)", value=metricas["total_validos"])
    with col2:
        st.metric(label="❌ Registros Rechazados (Bitácora)", value=metricas["total_rechazados"])
    with col3:
        st.metric(label="📈 Porcentaje de Aptitud ISO", value=f"{metricas['porcentaje_aptitud']}%")

    st.markdown("---")
    st.subheader("📋 1. Base Apta (Productos Validados)")
    df_aptos = obtener_productos()
    if df_aptos.empty:
        st.info("La Base Apta se encuentra vacía.")
    else:
        st.dataframe(df_aptos, width="stretch", hide_index=True)

    st.markdown("---")
    st.subheader("⚠️ 2. Bitácora de Rechazos ISO/IEC 25012")
    df_bitacora = obtener_bitacora_iso()
    if df_bitacora.empty:
        st.success("🎉 ¡Excelente! No se registran rechazos ni anomalías en la bitácora ISO.")
    else:
        st.dataframe(df_bitacora, width="stretch", hide_index=True)

# ------------------------------------------
# PESTAÑA 3: INVENTARIO MULTISEDE & MOVIMIENTOS
# ------------------------------------------
with tab3:
    st.subheader("🏢 Distribución de Stock Multisede")
    df_sedes = obtener_stock_sedes()
    if df_sedes.empty:
        st.info("No hay información de stock multisede disponible.")
    else:
        st.dataframe(df_sedes, width="stretch", hide_index=True)

    st.markdown("---")
    st.subheader("📜 Historial de Movimientos Recientes")
    df_movs = obtener_movimientos()
    if df_movs.empty:
        st.info("No se registran movimientos recientes.")
    else:
        st.dataframe(df_movs, width="stretch", hide_index=True)
