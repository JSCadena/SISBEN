import os
import re
import time as python_time
import uuid
import asyncio
import random
import pandas as pd
from fastapi import APIRouter, UploadFile, File, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from playwright.async_api import async_playwright  # <-- Cambiado a ASYNC
from playwright.sync_api import sync_playwright  # <-- Volvemos al original

app = APIRouter()

# Diccionario global para guardar el estado del proceso actual sin usar Base de Datos
PROCESOS = {}

MAPEO_DOCUMENTOS = {
    'CC': 'Cédula de Ciudadanía',
    'TI': 'Tarjeta de Identidad',
    'CE': 'Cédula de Extranjería',
    'PEP': 'Permiso Especial de Permanencia',
    'PPT': 'Permiso por Protección Temporal'
}

# 1. Adaptamos tu función de consulta a ASYNC
import re
from bs4 import BeautifulSoup

def consultar_estudiante_sync(page, tipo_doc, documento):
    respuesta = []
    url_directa = "https://reportes.sisben.gov.co/dnp_sisbenconsulta"
    texto_tipo_doc = MAPEO_DOCUMENTOS.get(str(tipo_doc).upper().strip(), 'Cédula de Ciudadanía')
    
    try:
        page.goto(url_directa, timeout=20000)
        page.wait_for_timeout(1500) 
        page.locator("select").first.select_option(label=texto_tipo_doc)
        page.locator("input[type='text'], input:not([type='submit'])").first.fill(str(documento).strip())
        page.get_by_role("button", name="Consultar").click()
        page.wait_for_timeout(4000)
        
        html_texto = page.content()
        
        # 1. Validación de registros no encontrados
        if "No se encuentra registrado" in html_texto or "no existe" in html_texto.lower():
            return "No Registrado"
            
        soup = BeautifulSoup(html_texto, 'html.parser')
        
        # Función auxiliar para limpiar saltos de línea (\n) y múltiples espacios
        def obtener_texto_campo(etiqueta):
            p_etiqueta = soup.find('p', text=lambda t: t and etiqueta in t)
            if p_etiqueta:
                p_valor = p_etiqueta.find_next_sibling('p')
                if p_valor:
                    return " ".join(p_valor.get_text().split())
            return ""

        # 2. Extracción de Nombres y Apellidos
        nombres = obtener_texto_campo("Nombres:")
        apellidos = obtener_texto_campo("Apellidos:")
        
        # 3. Extracción del Grupo SISBEN (ej: A2, B4, C12)
        grupo = ""
        # Método A: Buscar el <p> que tiene el estilo font-size:42px
        p_grupo = soup.find('p', style=lambda s: s and 'font-size:42px' in s)
        if p_grupo:
            grupo = " ".join(p_grupo.get_text().split())
            
        # Método B: Respaldo por si no encuentra la etiqueta de estilo
        if not grupo:
            coincidencias = re.findall(r'\b([A-D][0-9]{1,2})\b', html_texto)
            if coincidencias:
                grupo = coincidencias[0]

        # 4. Construcción de la respuesta si se encontró el grupo
        if grupo:
            respuesta.extend([grupo, nombres, apellidos])
            # Retorna la lista con los 3 datos [Grupo, Nombres, Apellidos]
            return respuesta
            
        # Respaldos adicionales para grupos genéricos
        if "Grupo A" in html_texto: return "A"
        elif "Grupo B" in html_texto: return "B"
        elif "Grupo C" in html_texto: return "C"
        elif "Grupo D" in html_texto: return "D"
        
        return "Revisar Manualmente" 

    except Exception as e:
        return f"Error: {str(e)}"

# 2. La función de fondo (SÍNCRONA) declarada con 'def' (FastAPI la aislará en un hilo propio automáticamente)
import os
import random
import time as python_time
import pandas as pd
from playwright.sync_api import sync_playwright

def tarea_automatizacion_fondo_sync(id_proceso: str, ruta_entrada: str, ruta_salida: str):
    try:
        df = pd.read_excel(ruta_entrada)
        
        # Listas para almacenar las columnas de Pandas
        grupos_sisben = []
        nombres_sisben = []
        inversas_mensajes = []
        error_nombres = []
        error_sisben = []
        nombre_completo = ""
        
        total = len(df)
        
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = context.new_page()
            
            for index, fila in df.iterrows():
                tipo = fila['Tipo de identificación']
                doc = fila['Identificación']
                nombre = fila['Nombre Completo']
                sisben = fila['Sisben']
                
                PROCESOS[id_proceso] = {
                    "estado": "PROCESANDO", 
                    "progreso": f"Consultando {index + 1} de {total} ({tipo} - {doc})"
                }
                
                # Devuelve ['A2', 'KELLY VANESSA', 'ALCALA VILLEGAS'] o "No Registrado"
                resultado_grupo = consultar_estudiante_sync(page, tipo, doc)
                print(f"Resultado para {tipo} {doc}: {resultado_grupo}")
                
                consulta_inversa = None
                
                # Si no lo encuentra, hace el intento con el tipo de documento inverso
                if resultado_grupo in ["No Registrado", "Revisar Manualmente"]:
                    type_str = str(tipo).upper().strip()
                    if type_str == 'CC':
                        tipo_inv = 'TI'
                    elif type_str == 'TI':
                        tipo_inv = 'CC'
                    else:
                        tipo_inv = tipo
                        
                    consulta_inversa = consultar_estudiante_sync(page, tipo_inv, doc)
                
                # --- PROCESAMIENTO DE DATOS ---
                # Caso A: Se encontró en la consulta inversa
                if isinstance(consulta_inversa, list):
                    grupos_sisben.append(consulta_inversa[0])
                    nombre_completo = f"{consulta_inversa[2]} {consulta_inversa[1]}".strip()
                    nombres_sisben.append(nombre_completo)
                    inversas_mensajes.append("X")
                    
                    if consulta_inversa[0] != sisben:
                        error_sisben.append("X")
                    else:
                        error_sisben.append("")
                
                # Caso B: Se encontró en la consulta principal
                elif isinstance(resultado_grupo, list):
                    grupos_sisben.append(resultado_grupo[0])
                    nombre_completo = f"{resultado_grupo[2]} {resultado_grupo[1]}".strip()
                    nombres_sisben.append(nombre_completo)
                    inversas_mensajes.append("")
                    
                    if resultado_grupo[0] != sisben:
                        error_sisben.append("X")
                    else:
                        error_sisben.append("")
                
                # Caso C: No se encontró de ninguna forma (Texto: "No Registrado" o "Revisar Manualmente")
                else:
                    grupos_sisben.append(resultado_grupo)
                    nombres_sisben.append("")
                    inversas_mensajes.append("")

                
                if nombre_completo != nombre:
                    error_nombres.append("X")
                else:
                    error_nombres.append("")
                
                espera = random.uniform(3.5, 6.0)
                python_time.sleep(espera)
                
            browser.close()

        # Asignación correcta de listas a las columnas de DataFrame
        df['Consulta_Inversa'] = inversas_mensajes
        df['Clasificacion_Sisben'] = grupos_sisben
        df['Error sisben'] = error_sisben
        df['Nombre_Sisben'] = nombres_sisben
        df['Error en nombres'] = error_nombres
        
        df.to_excel(ruta_salida, index=False)
        
        if os.path.exists(ruta_entrada):
            os.remove(ruta_entrada)
            
        PROCESOS[id_proceso] = {"estado": "COMPLETADO", "progreso": "100%"}
        
    except Exception as e:
        PROCESOS[id_proceso] = {"estado": "ERROR", "progreso": f"Error fatal: {str(e)}"}

# 3. Tu endpoint de subida llama a la función síncrona
@app.post("/upload")
async def subir_archivo(background_tasks: BackgroundTasks, archivo: UploadFile = File(...)):
    if not archivo.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=400, detail="El archivo debe ser un Excel")
        
    id_proceso = str(uuid.uuid4())
    ruta_entrada = f"entrada_{id_proceso}.xlsx"
    ruta_salida = f"resultado_{id_proceso}.xlsx"
    
    contenido = await archivo.read()
    with open(ruta_entrada, "wb") as f:
        f.write(contenido)
        
    PROCESOS[id_proceso] = {"estado": "INICIANDO", "progreso": "Preparando datos..."}
    
    # Al pasarle una función síncrona (def), FastAPI la corre en un hilo secundario sin romper el loop de Windows
    background_tasks.add_task(tarea_automatizacion_fondo_sync, id_proceso, ruta_entrada, ruta_salida)
    
    return {"id_proceso": id_proceso}

@app.get("/status/{id_proceso}")
def obtener_estado(id_proceso: str):
    # Endpoint clave para que React pregunte el progreso cada 3 segundos
    return PROCESOS.get(id_proceso, {"estado": "NO_ENCONTRADO", "progreso": "El proceso no existe."})

@app.get("/download/{id_proceso}")
def descargar_resultado(id_proceso: str):
    ruta_salida = f"resultado_{id_proceso}.xlsx"
    if os.path.exists(ruta_salida):
        return FileResponse(
            ruta_salida, 
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", 
            filename="resultado_sisben.xlsx"
        )
    raise HTTPException(status_code=404, detail="El archivo de salida no está listo o no existe.")