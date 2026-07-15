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
def consultar_estudiante_sync(page, tipo_doc, documento):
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
        if "No se encuentra registrado" in html_texto or "no existe" in html_texto.lower():
            return "No Registrado"
            
        coincidencias = re.findall(r'\b([A-D][0-9]{1,2})\b', html_texto)
        if coincidencias:
            return coincidencias[0]
            
        if "Grupo A" in html_texto: return "A"
        elif "Grupo B" in html_texto: return "B"
        elif "Grupo C" in html_texto: return "C"
        elif "Grupo D" in html_texto: return "D"
        return "Revisar Manualmente" 
    except Exception as e:
        return f"Error: {str(e)}"

# 2. La función de fondo (SÍNCRONA) declarada con 'def' (FastAPI la aislará en un hilo propio automáticamente)
def tarea_automatizacion_fondo_sync(id_proceso: str, ruta_entrada: str, ruta_salida: str):
    try:
        df = pd.read_excel(ruta_entrada)
        resultados_finales = []
        resultado_inversa = []
        total = len(df)
        
        with sync_playwright() as p:  # <-- Tu Playwright clásico
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
            page = context.new_page()
            
            for index, fila in df.iterrows():
                tipo = fila['TipoDocumento']
                doc = fila['Documento']
                
                # Actualiza la memoria sin bloquear nada
                PROCESOS[id_proceso] = {
                    "estado": "PROCESANDO", 
                    "progreso": f"Consultando {index + 1} de {total} ({tipo} - {doc})"
                }
                
                resultado_grupo = consultar_estudiante_sync(page, tipo, doc)
                print(f"Resultado para {tipo} {doc}: {resultado_grupo}")
                
                if resultado_grupo in ["No Registrado", "Revisar Manualmente"]:
                    type = tipo.upper().strip()
                    if type == 'CC':
                        tipo = 'TI'
                    elif type == 'TI':
                        tipo = 'CC'
                        
                    consulta_inversa = consultar_estudiante_sync(page, tipo, doc)
                    
                else: consulta_inversa = ""

                resultado_inversa.append(consulta_inversa)
                resultados_finales.append(resultado_grupo)
                
                espera = random.uniform(3.5, 6.0)
                python_time.sleep(espera)  # <-- Tu sleep clásico seguro
                
            browser.close()
            
        df['Clasificacion_Sisben'] = resultados_finales
        df['Consulta_Inversa'] = resultado_inversa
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