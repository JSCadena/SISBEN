import pandas as pd
from playwright.sync_api import sync_playwright
import time
import random
import os

EXCEL_ENTRADA = "estudiantes.xlsx"
EXCEL_SALIDA = "resultado_sisben.xlsx"

# Mapeo para convertir siglas de la universidad al texto exacto que espera el menú del Sisbén
MAPEO_DOCUMENTOS = {
    'CC': 'Cédula de Ciudadanía',
    'TI': 'Tarjeta de Identidad',
    'CE': 'Cédula de Extranjería',
    'PEP': 'Permiso Especial de Permanencia',
    'PPT': 'Permiso por Protección Temporal'
}

def consultar_estudiante(page, tipo_doc, documento):
    url_directa = "https://reportes.sisben.gov.co/dnp_sisbenconsulta"
    texto_tipo_doc = MAPEO_DOCUMENTOS.get(str(tipo_doc).upper().strip(), 'Cédula de Ciudadanía')
    
    try:
        # 1. Navegar al portal del Sisbén
        page.goto(url_directa, timeout=20000)
        page.wait_for_timeout(1500) # Breve pausa para estabilidad visual
        
        # 2. Diligenciar el formulario por posición visual
        page.locator("select").first.select_option(label=texto_tipo_doc)
        page.locator("input[type='text'], input:not([type='submit'])").first.fill(str(documento).strip())
        
        # 3. Enviar consulta
        page.get_by_role("button", name="Consultar").click()
        
        # Esperar a que la tarjeta de resultados se renderice en pantalla
        page.wait_for_timeout(4000)
        
        # 4. CAPTURA DEL GRUPO PRECIOS (Método Robusto)
        # Intentamos capturar el texto directamente desde el círculo grande del resultado (el elemento con el puntaje)
        # Evaluamos primero el contenido de texto completo de la página
        html_texto = page.content()
        
        if "No se encuentra registrado" in html_texto or "no existe" in html_texto.lower():
            return "No Registrado"
            
        # Buscamos selectores comunes donde el DNP dibuja el grupo (habitualmente etiquetas h1, h2 o divs con clases de puntaje)
        # Como alternativa infalible, extraemos los textos cortos de 2 caracteres que coincidan con la nomenclatura del Sisbén (A1-A5, B1-B7, C1-C18, D1-D21)
        import re
        coincidencias = re.findall(r'\b([A-D][0-9]{1,2})\b', html_texto)
        
        if coincidencias:
            # Retorna el primer grupo encontrado (ej: B6)
            return coincidencias[0]
            
        # Intento de rescate si solo viene la letra del grupo en texto plano
        if "Grupo A" in html_texto: return "A"
        elif "Grupo B" in html_texto: return "B"
        elif "Grupo C" in html_texto: return "C"
        elif "Grupo D" in html_texto: return "D"
        
        return "Revisar Manualmente"
            
    except Exception as e:
        return f"Error: {str(e)}"

def iniciar_automatizacion_masiva():
    print("=== PROCESADOR AUTOMÁTICO DE SISBÉN PARA LA UNIVERSIDAD ===")
    
    if not os.path.exists(EXCEL_ENTRADA):
        print(f"❌ Error: Archivo '{EXCEL_ENTRADA}' no encontrado. Crea el archivo Excel antes de continuar.")
        return
        
    df = pd.read_excel(EXCEL_ENTRADA)
    
    if 'TipoDocumento' not in df.columns or 'Documento' not in df.columns:
        print("❌ Error: Estructura incorrecta. El Excel debe tener las columnas 'TipoDocumento' y 'Documento'.")
        return

    resultados_finales = []
    total = len(df)
    
    print(f"Se encontraron {total} registros para procesar.")
    
    with sync_playwright() as p:
        # 💡 CAMBIO CLAVE: Cambia headless=True cuando ya no quieras ver la ventana abrirse repetidamente.
        # Al poner headless=True, el proceso correrá en segundo plano de forma mucho más rápida.
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        
        for index, fila in df.iterrows():
            tipo = fila['TipoDocumento']
            doc = fila['Documento']
            
            print(f"[{index + 1}/{total}] Consultando: {tipo} - {doc}...")
            
            # Ejecutar proceso
            resultado_grupo = consultar_estudiante(page, tipo, doc)
            resultados_finales.append(resultado_grupo)
            print(f"   ➡️ Clasificación obtenida: {resultado_grupo}")
            
            # 🛑 Pausa de seguridad obligatoria para evitar bloqueos de IP (Simulación Humana)
            espera = random.uniform(3.5, 6.0)
            time.sleep(espera)
            
        browser.close()
        
    # Escribir los resultados en la plantilla final
    df['Clasificacion_Sisben'] = resultados_finales
    df.to_excel(EXCEL_SALIDA, index=False)
    print(f"\n✅ ¡Procesamiento completado con éxito!")
    print(f"Resultados consolidados guardados en: '{EXCEL_SALIDA}'")

if __name__ == "__main__":
    iniciar_automatizacion_masiva()
