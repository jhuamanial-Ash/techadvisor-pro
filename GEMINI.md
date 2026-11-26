# Proyecto: TechAdvisor Pro (Rematazo.pe S.A.C. - Arequipa)
Configurador Inteligente de PCs, Validador de Compatibilidad Hardware, Asesor IA y Gestión Multisede (Arequipa, Lima, Juliaca, Tacna).
Stack 100% gratuito: Python, Streamlit, Pandas, Pandera, OpenPyXL, Requests, BeautifulSoup4 y Google Gemini API (Free Tier).

## Arquitectura de 3 Capas
1. `frontend/app.py`: Interfaz web en Streamlit (Armador de PC con fotos, Asesor IA, Cotizador Proforma, Inventario Multisede e indicadores ISO 25012).
2. `backend/`:
   - `compatibilidad.py`: Reglas estrictas de hardware (socket CPU-Placa, RAM DDR4/DDR5, cálculo Watts PSU).
   - `ia_asesor.py`: Integración con `google-genai` usando `GEMINI_API_KEY` solo sobre stock real filtrado.
   - `proformas.py`: Cálculo de IGV (18%), totales en S/ y exportación de proformas oficiales `.xlsx`.
3. `database/`:
   - `validador_iso.py`: Auditoría de calidad de datos bajo ISO/IEC 25012 con Pandera (`lazy=True`) y Pandas para separar Base Apta de Bitácora.
   - `sincronizar_web.py`: Web scraping desde https://rematazo.pe/ para actualizar `data/inventario_rematazo.xlsx` (incluyendo `imagen_url`).
   - `excel_db.py`: Persistencia y consultas CRUD sobre `data/inventario_rematazo.xlsx` (hojas: `Productos`, `Stock_Sedes`, `Movimientos`, `Bitacora_ISO25012`).

## Reglas Obligatorias
- Moneda oficial: Soles peruanos (S/).
- Prohibido incluir API Keys en el código fuente.
- Desacoplamiento estricto: `frontend` solo llama a `backend`; `backend` solo llama a `database`.