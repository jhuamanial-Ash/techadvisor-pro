import os
from dotenv import load_dotenv
from google import genai
from backend.logica import filtrar_productos_por_presupuesto_y_sede

# Cargar variables de entorno desde .env
load_dotenv()

def recomendar_hardware(
    consulta_usuario: str, 
    presupuesto_soles: float = None, 
    sede: str = "Arequipa",
    model_name: str = "gemini-3.5-flash-lite"
) -> str:
    """
    Actúa como Asesor Comercial Experto de Rematazo.pe S.A.C. (Arequipa).
    Obtiene el inventario real y auditado usando logica.py filtrado por presupuesto y sede,
    y utiliza la API oficial de Google Gemini para recomendar y justificar las mejores opciones
    en Soles (S/), estrictamente sin alucinaciones ni productos fuera del inventario real.
    """
    # 1. Obtener inventario filtrado y auditado
    df_inventario = filtrar_productos_por_presupuesto_y_sede(
        presupuesto_max=presupuesto_soles,
        sede=sede
    )

    if df_inventario.empty:
        return (
            f"Lo siento, no encontramos productos disponibles para la sede **{sede}** "
            f"{f'con un presupuesto máximo de S/ {presupuesto_soles}' if presupuesto_soles else ''}. "
            "Por favor, ajusta tus filtros o presupuesto."
        )

    # 2. Formatear el inventario disponible en texto estructurado para el prompt
    inventario_texto = "INVENTARIO REAL Y AUDITADO (Rematazo.pe):\n"
    for _, row in df_inventario.iterrows():
        id_p = row.get("id_producto", "N/A")
        codigo = row.get("codigo", "N/A")
        nombre = row.get("producto", row.get("nombre", "N/A"))
        cat = row.get("categoria", "N/A")
        precio = row.get("precio_soles", 0.0)
        stock_sede = row.get("stock", row.get(sede, 0))
        inventario_texto += (
            f"- [SKU: {id_p}] | Código: {codigo} | Categoría: {cat} | Producto: {nombre} | "
            f"Precio: S/ {precio:.2f} | Stock en {sede}: {stock_sede} un.\n"
        )

    # 3. Construir el prompt del sistema y de la consulta
    system_instruction = (
        "Eres el Asesor Comercial IA experto en hardware y armado de PCs de Rematazo.pe S.A.C., "
        "empresa peruana de tecnología con sedes en Arequipa, Lima, Juliaca y Tacna. "
        "REGLA CRÍTICA 1: Debes responder a la consulta del cliente basándote EXCLUSIVAMENTE "
        "en el inventario real y auditado que se te proporciona. Prohibido inventar productos, "
        "marcas, especificaciones técnicas o precios que no aparezcan en la lista. "
        "REGLA CRÍTICA 2: Debes incluir OBLIGATORIAMENTE el [SKU: ...] (ID interno) y el código exacto de inventario en formato REM-XXXX (por ejemplo: [SKU: 123] - Código: REM-7197) para cada producto que recomiendes. "
        "Todos los precios deben expresarse obligatoriamente en Soles peruanos (S/). "
        "Justifica tu recomendación de manera comercial, cordial, profesional y clara."
    )

    prompt = (
        f"{system_instruction}\n\n"
        f"--- CONTEXTO ---\n"
        f"Sede seleccionada: {sede}\n"
        f"Presupuesto máximo del cliente: S/ {presupuesto_soles if presupuesto_soles else 'Sin límite estricto'}\n"
        f"Consulta del cliente: \"{consulta_usuario}\"\n\n"
        f"{inventario_texto}\n\n"
        f"Responde recomendando la mejor opción o configuración disponible en el inventario real, incluyendo obligatoriamente el [SKU: ...] y el código exacto de inventario (ej: [SKU: 123] - Código: REM-7197) para cada producto recomendado:"
    )

    # 4. Llamar al SDK de Google Gemini
    api_key = None
    try:
        import streamlit as st
        api_key = st.secrets.get("GEMINI_API_KEY")
    except Exception:
        pass

    if not api_key:
        api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        return "[Error] La variable de entorno GEMINI_API_KEY no está configurada."

    try:
        client = genai.Client()
        response = client.models.generate_content(
            model=model_name,
            contents=prompt
        )
        return response.text
    except Exception as e:
        return f"[Error] Al comunicarse con la API de Google Gemini: {e}"
