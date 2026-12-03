import io
import streamlit as st
import pandas as pd
from backend.logica import (
    filtrar_productos_por_presupuesto_y_sede,
    calcular_metricas_iso25012,
    registrar_cotizacion_o_reserva,
    obtener_historial_movimientos,
    obtener_stock_sedes,
    obtener_alertas_reposicion,
    sincronizar_con_web
)
from backend.ia_asesor import recomendar_hardware

# Configuración de la página
st.set_page_config(
    page_title="TechAdvisor Pro - Rematazo.pe S.A.C.",
    page_icon="💻",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Estilos CSS personalizados para diseño moderno y tarjetas visuales
st.markdown("""
    <style>
    .main-header {
        font-size: 2.3rem;
        color: #1E3A8A;
        font-weight: 700;
        margin-bottom: 0rem;
    }
    .sub-header {
        font-size: 1.1rem;
        color: #4B5563;
        margin-bottom: 1.5rem;
    }
    .product-card {
        background-color: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 0.75rem;
        padding: 1rem;
        margin-bottom: 1rem;
        box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        text-align: center;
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
st.markdown('<p class="sub-header">Configurador Inteligente de PCs, Base de Datos SQLite 3FN, Validador ISO/IEC 25012 y Asesor IA</p>', unsafe_allow_html=True)

# ==========================================
# 1. BARRA LATERAL (SIDEBAR)
# ==========================================
st.sidebar.header("🔄 Sincronización en Vivo")
if st.sidebar.button("🔄 Sincronizar catálogo con Rematazo.pe", type="primary"):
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

# Selector de Sede Comercial
sedes_disponibles = ["Todas", "Arequipa", "Lima", "Juliaca", "Tacna"]
sede_seleccionada = st.sidebar.selectbox("📍 Sede Comercial", sedes_disponibles, index=1) # Por defecto Arequipa

# Obtener categorías dinámicas desde la BD (filtrando productos con presupuesto/sede si es necesario)
df_all_prod = filtrar_productos_por_presupuesto_y_sede(sede="Todas", categoria="Todas")
categorias_base = ["Todas"]
if not df_all_prod.empty and "categoria" in df_all_prod.columns:
    cat_db = sorted(df_all_prod["categoria"].dropna().unique().tolist())
    for c in cat_db:
        if c not in categorias_base:
            categorias_base.append(c)

categoria_seleccionada = st.sidebar.selectbox("🏷️ Categoría de Hardware", categorias_base, index=0)

# Presupuesto Máximo (S/)
max_precio_db = float(df_all_prod["precio_soles"].max()) if not df_all_prod.empty and "precio_soles" in df_all_prod.columns else 15000.0
presupuesto_max = st.sidebar.slider(
    "💰 Presupuesto Máximo (S/)",
    min_value=0.0,
    max_value=max(max_precio_db, 15000.0),
    value=0.0,
    step=100.0,
    help="Seleccione 0 para sin límite de presupuesto."
)

# Mostrar última actualización en la barra lateral
metricas_sidebar = calcular_metricas_iso25012()
info_s = metricas_sidebar.get("info_sync", {})
if info_s and "fecha_sync" in info_s:
    st.sidebar.markdown("---")
    st.sidebar.caption(f"🕒 Última Sincronización:\n`{info_s.get('fecha_sync')}`\nFuente: `{info_s.get('fuente', 'Rematazo.pe')}`")

st.sidebar.markdown("---")
st.sidebar.info(
    "**Rematazo.pe S.A.C. (Arequipa)**\n\n"
    "• Moneda: Soles peruanos (S/)\n"
    "• Arquitectura: SQLite 3FN\n"
    "• Calidad: ISO/IEC 25012\n"
    "• IA: Google Gemini API"
)

# ==========================================
# PESTAÑAS PRINCIPALES
# ==========================================
tab1, tab2, tab3 = st.tabs([
    "🤖 Asesor Comercial IA & Catálogo", 
    "📊 Auditoría de Calidad ISO/IEC 25012",
    "📦 Inventario Multisede, Alertas y Movimientos"
])

# ------------------------------------------
# PESTAÑA 1: ASESOR COMERCIAL IA & CATÁLOGO
# ------------------------------------------
with tab1:
    st.subheader("🛒 Catálogo Auditado y Galería Visual")
    
    sede_filtro = None if sede_seleccionada == "Todas" else sede_seleccionada
    cat_filtro = None if categoria_seleccionada == "Todas" else categoria_seleccionada
    p_max = presupuesto_max if presupuesto_max > 0 else None

    df_filtrado = filtrar_productos_por_presupuesto_y_sede(
        presupuesto_max=p_max,
        categoria=cat_filtro,
        sede=sede_filtro
    )

    if df_filtrado.empty:
        st.warning("⚠️ No se encontraron productos con los filtros seleccionados. Intente ajustar el presupuesto, la categoría o la sede.")
    else:
        st.success(f"Se encontraron **{len(df_filtrado)}** productos disponibles bajo los criterios seleccionados.")
        
        # Opciones de visualización: Tabla vs Galería en Tarjetas (3 por fila)
        vista_modo = st.radio("Modo de Visualización del Catálogo:", ["Galería Visual (Tarjetas con Imágenes)", "Tabla Detallada"], horizontal=True)
        
        if vista_modo == "Galería Visual (Tarjetas con Imágenes)":
            # Renderizar en filas de 3 columnas
            productos_lista = df_filtrado.to_dict(orient="records")
            for i in range(0, len(productos_lista), 3):
                cols = st.columns(3)
                for j in range(3):
                    if i + j < len(productos_lista):
                        prod = productos_lista[i + j]
                        with cols[j]:
                            st.markdown(f'<div class="product-card">', unsafe_allow_html=True)
                            img_url = prod.get("imagen_url")
                            if img_url and str(img_url).startswith("http"):
                                try:
                                    st.image(img_url, width=140)
                                except Exception:
                                    st.image("https://via.placeholder.com/150?text=Sin+Imagen", width=140)
                            else:
                                st.image("https://via.placeholder.com/150?text=Sin+Imagen", width=140)
                                
                            st.markdown(f"**{prod.get('producto', 'Sin Nombre')}**")
                            st.caption(f"SKU: `{prod.get('codigo', 'N/A')}` | Cat: {prod.get('categoria', 'General')}")
                            st.markdown(f"📍 **Sede:** {prod.get('sede', 'N/A')} | 📦 **Stock:** `{prod.get('stock', 0)}`")
                            st.markdown(f"### S/ {prod.get('precio_soles', 0.0):,.2f}")
                            
                            p_url = prod.get("producto_url")
                            if p_url and str(p_url).startswith("http"):
                                st.markdown(f"[🔗 Ver en Rematazo.pe]({p_url})", unsafe_allow_html=True)
                            st.markdown('</div>', unsafe_allow_html=True)
        else:
            cols_mostrar = [c for c in ["id_producto", "codigo", "producto", "categoria", "precio_soles", "stock", "sede", "punto_reposicion"] if c in df_filtrado.columns]
            st.dataframe(df_filtrado[cols_mostrar], width="stretch", hide_index=True)

    st.markdown("---")
    col_ai1, col_ai2 = st.columns([1, 1])

    with col_ai1:
        st.subheader("💬 Consulta con el Asesor IA")
        consulta_usuario = st.text_area(
            "¿Qué PC, componente o laptop necesitas?",
            placeholder="Ej: Necesito una PC para gaming y renderizado con presupuesto equilibrado...",
            height=100
        )
        if st.button("🚀 Consultar Asesor IA", type="primary"):
            if not consulta_usuario.strip():
                st.warning("Por favor ingrese una consulta para el Asesor IA.")
            else:
                with st.spinner("🤖 Analizando inventario real en SQLite 3FN y consultando a Google Gemini..."):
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
                opciones_prod = {f"{row['codigo']} - {row['producto']} (S/ {row['precio_soles']})": row['id_producto'] for _, row in df_filtrado.iterrows()}
                prod_label_sel = st.selectbox("Seleccionar Producto", list(opciones_prod.keys()))
                id_prod_sel = opciones_prod[prod_label_sel] if prod_label_sel else None

                tipo_operacion = st.selectbox("Tipo de Solicitud", ["Reserva", "Cotización"])
                cantidad = st.number_input("Cantidad", min_value=1, max_value=50, value=1)
                sede_op = st.selectbox("Sede de Atención", ["Arequipa", "Lima", "Juliaca", "Tacna"], index=0 if sede_seleccionada=="Todas" else ["Arequipa", "Lima", "Juliaca", "Tacna"].index(sede_seleccionada))
                cliente_nombre = st.text_input("Nombre del Cliente / Empresa", "Cliente Rematazo")

                submitted = st.form_submit_button("💾 Registrar Solicitud")
                if submitted and id_prod_sel:
                    exito, mensaje = registrar_cotizacion_o_reserva(
                        id_producto=id_prod_sel,
                        sede=sede_op,
                        tipo=tipo_operacion,
                        cantidad=int(cantidad),
                        cliente=cliente_nombre
                    )
                    if exito:
                        st.success(f"✅ ¡{tipo_operacion} registrada exitosamente para {cliente_nombre}!")
                        st.balloons()
                    else:
                        st.error(f"❌ {mensaje}")
        else:
            st.info("No hay productos disponibles para cotizar con los filtros actuales.")

# ------------------------------------------
# PESTAÑA 2: AUDITORÍA DE CALIDAD ISO/IEC 25012
# ------------------------------------------
with tab2:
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
    df_aptos = metricas.get("df_validos", pd.DataFrame())
    if df_aptos.empty:
        st.info("La Base Apta se encuentra vacía.")
    else:
        st.dataframe(df_aptos, width="stretch", hide_index=True)

    st.markdown("---")
    st.subheader("⚠️ 2. Bitácora de Rechazos ISO/IEC 25012 (`auditoria_iso25012`)")
    df_bitacora = metricas.get("df_rechazados", pd.DataFrame())
    if df_bitacora.empty:
        st.success("🎉 ¡Excelente! No se registran rechazos ni anomalías en la bitácora ISO.")
    else:
        st.dataframe(df_bitacora, width="stretch", hide_index=True)

# ------------------------------------------
# PESTAÑA 3: INVENTARIO MULTISEDE, ALERTAS Y MOVIMIENTOS
# ------------------------------------------
with tab3:
    st.subheader("🏢 Distribución de Stock Multisede")
    df_sedes = obtener_stock_sedes()
    if df_sedes.empty:
        st.info("No hay información de stock multisede disponible.")
    else:
        st.dataframe(df_sedes, width="stretch", hide_index=True)

    st.markdown("---")
    st.subheader("⚠️ Alertas de Punto de Reposición (Déficit de Stock)")
    df_alertas = obtener_alertas_reposicion()
    if df_alertas.empty:
        st.success("🎉 ¡Excelente estado de inventario! No hay productos con déficit de stock respecto a su punto de reposición.")
    else:
        st.warning(f"⚠️ Se detectaron **{len(df_alertas)}** productos con stock por debajo del punto mínimo de reposición.")
        st.dataframe(df_alertas, width="stretch", hide_index=True)
        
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
    df_movs = obtener_historial_movimientos()
    if df_movs.empty:
        st.info("No se registran movimientos recientes en el inventario.")
    else:
        st.dataframe(df_movs, width="stretch", hide_index=True)
