import os
import re
import uuid
import random
import time as python_time
import pandas as pd
import numpy as np
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, UploadFile, File, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from playwright.sync_api import sync_playwright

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

# --- 1. FUNCIÓN DE CONSULTA INDIVIDUAL (SCRAPING) ---
# --- 1. FUNCIÓN DE CONSULTA ROBUTA ---
def consultar_estudiante_sync(page, tipo_doc, documento):
    respuesta = []
    url_directa = "https://reportes.sisben.gov.co/dnp_sisbenconsulta"
    texto_tipo_doc = MAPEO_DOCUMENTOS.get(str(tipo_doc).upper().strip(), 'Cédula de Ciudadanía')
    reintentos = 3

    for intento in range(reintentos):
        try:
            # Carga limpia de la página
            page.goto(url_directa, timeout=30000, wait_until="load")
            
            # Esperar a que el selector esté visible e interactivo
            select_locator = page.locator("select").first
            select_locator.wait_for(state="visible", timeout=8000)
            select_locator.select_option(label=texto_tipo_doc)
            
            input_doc = page.locator("input[type='text'], input:not([type='submit'])").first
            input_doc.fill(str(documento).strip())
            
            page.get_by_role("button", name="Consultar").click()
            
            # Esperar a que cargue la respuesta (ya sea la tabla o el mensaje de 'no registrado')
            page.wait_for_timeout(3000)

            html_texto = page.content()

            if "No se encuentra registrado" in html_texto or "no existe" in html_texto.lower():
                return "No Registrado"

            soup = BeautifulSoup(html_texto, 'html.parser')

            def obtener_texto_campo(etiqueta):
                p_etiqueta = soup.find('p', string=lambda t: t and etiqueta in t)
                if p_etiqueta:
                    p_valor = p_etiqueta.find_next_sibling('p')
                    if p_valor:
                        return " ".join(p_valor.get_text().split())
                return ""

            nombres = obtener_texto_campo("Nombres:")
            apellidos = obtener_texto_campo("Apellidos:")

            grupo = ""
            p_grupo = soup.find('p', style=lambda s: s and 'font-size:42px' in s)
            if p_grupo:
                grupo = " ".join(p_grupo.get_text().split())

            if not grupo:
                coincidencias = re.findall(r'\b([A-D][0-9]{1,2})\b', html_texto)
                if coincidencias:
                    grupo = coincidencias[0]

            if grupo:
                respuesta.extend([grupo, nombres, apellidos])
                return respuesta

            if "Grupo A" in html_texto: return "A"
            elif "Grupo B" in html_texto: return "B"
            elif "Grupo C" in html_texto: return "C"
            elif "Grupo D" in html_texto: return "D"

        except Exception as e:
            if intento == reintentos - 1:
                print(f"Error tras {reintentos} intentos en doc {documento}: {e}")
                return "Revisar Manualmente"
            python_time.sleep(2)

    return "Revisar Manualmente"


# --- 2. WORKER CON ARRANQUE ESCALONADO ---
def procesar_sub_lote(df_sub: pd.DataFrame, id_proceso: str, worker_id: int, completados_counter: list, total_registros: int) -> pd.DataFrame:
    # Escalonamiento: evita que todos los workers hagan request simultáneo en el segundo 0
    python_time.sleep((worker_id - 1) * 2.0)
    
    grupos_sisben = []
    nombres_sisben = []
    inversas_mensajes = []
    error_nombres = []
    error_sisben = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        # Bloqueamos solo imágenes y fuentes para no romper los scripts CSS/JS del formulario
        context.route("**/*.{png,jpg,jpeg,svg,woff,woff2}", lambda route: route.abort())
        page = context.new_page()
        
        try:
            for index, fila in df_sub.iterrows():
                try:
                    tipo = fila['Tipo de identificación']
                    doc = fila['Identificación']
                    nombre = fila['Nombre Completo']
                    sisben = fila['Sisben']

                    nombre_completo = ""
                    
                    resultado_grupo = consultar_estudiante_sync(page, tipo, doc)
                    consulta_inversa = None
                    
                    if resultado_grupo in ["No Registrado", "Revisar Manualmente"]:
                        type_str = str(tipo).upper().strip()
                        tipo_inv = 'TI' if type_str == 'CC' else ('CC' if type_str == 'TI' else tipo)
                        consulta_inversa = consultar_estudiante_sync(page, tipo_inv, doc)
                    
                    if isinstance(consulta_inversa, list):
                        grupo_obtenido = consulta_inversa[0]
                        nombre_completo = f"{consulta_inversa[2]} {consulta_inversa[1]}".strip()
                        
                        grupos_sisben.append(grupo_obtenido)
                        nombres_sisben.append(nombre_completo)
                        inversas_mensajes.append("X")
                        error_sisben.append("X" if str(grupo_obtenido) != str(sisben) else "")

                    elif isinstance(resultado_grupo, list):
                        grupo_obtenido = resultado_grupo[0]
                        nombre_completo = f"{resultado_grupo[2]} {resultado_grupo[1]}".strip()
                        
                        grupos_sisben.append(grupo_obtenido)
                        nombres_sisben.append(nombre_completo)
                        inversas_mensajes.append("")
                        error_sisben.append("X" if str(grupo_obtenido) != str(sisben) else "")

                    else:
                        grupos_sisben.append(resultado_grupo)
                        nombres_sisben.append("")
                        inversas_mensajes.append("")
                        error_sisben.append("")

                    nombre_excel_limpio = " ".join(str(nombre).split()).upper() if pd.notna(nombre) else ""
                    nombre_obtenido_limpio = " ".join(str(nombre_completo).split()).upper()

                    if nombre_obtenido_limpio and nombre_obtenido_limpio != nombre_excel_limpio:
                        error_nombres.append("X")
                    else:
                        error_nombres.append("")
                        
                except Exception as ex_fila:
                    print(f"Error procesando fila {index} en worker {worker_id}: {ex_fila}")
                    grupos_sisben.append("Revisar Manualmente")
                    nombres_sisben.append("")
                    inversas_mensajes.append("")
                    error_sisben.append("")
                    error_nombres.append("")
                
                completados_counter[0] += 1
                PROCESOS[id_proceso] = {
                    "estado": "PROCESANDO", 
                    "progreso": f"Procesando {completados_counter[0]} de {total_registros} registros..."
                }

                # Pausa ligera entre registros por worker
                python_time.sleep(random.uniform(1.0, 1.5))
        finally:
            browser.close()

    df_sub = df_sub.copy()
    df_sub['Consulta_Inversa'] = inversas_mensajes
    df_sub['Clasificacion_Sisben'] = grupos_sisben
    df_sub['Error sisben'] = error_sisben
    df_sub['Nombre_Sisben'] = nombres_sisben
    df_sub['Error en nombres'] = error_nombres
    
    return df_sub


# --- ORQUESTADOR ---
def tarea_automatizacion_fondo_sync(id_proceso: str, ruta_entrada: str, ruta_salida: str):
    try:
        df = pd.read_excel(ruta_entrada)
        df.columns = df.columns.str.strip()
        
        total_registros = len(df)
        
        # Para archivos muy pequeños (ej: 4 registros), 2 workers es suficiente y evita sobrecarga
        NUM_WORKERS = 2 if total_registros <= 5 else 3
        
        PROCESOS[id_proceso] = {
            "estado": "PROCESANDO", 
            "progreso": f"Iniciando consulta para {total_registros} registros..."
        }
        
        tamano_bloque = int(np.ceil(total_registros / NUM_WORKERS))
        sub_dfs = [
            df.iloc[i : i + tamano_bloque].copy() 
            for i in range(0, total_registros, tamano_bloque)
        ]
        
        # Contador mutable para seguimiento en tiempo real
        completados_counter = [0]
        resultados_sub_dfs = []
        
        with ThreadPoolExecutor(max_workers=NUM_WORKERS) as executor:
            futures = [
                executor.submit(procesar_sub_lote, sub_df, id_proceso, i + 1, completados_counter, total_registros) 
                for i, sub_df in enumerate(sub_dfs)
            ]
            
            for future in futures:
                resultados_sub_dfs.append(future.result())

        df_resultado_final = pd.concat(resultados_sub_dfs, ignore_index=True)
        df_resultado_final.to_excel(ruta_salida, index=False)
        
        if os.path.exists(ruta_entrada):
            os.remove(ruta_entrada)
            
        PROCESOS[id_proceso] = {"estado": "COMPLETADO", "progreso": "100%"}
        
    except Exception as e:
        print(f"Error fatal en id_proceso {id_proceso}: {e}")
        PROCESOS[id_proceso] = {"estado": "ERROR", "progreso": f"Error fatal: {str(e)}"}

# --- 4. ENDPOINTS FASTAPI ---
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
        
    PROCESOS[id_proceso] = {"estado": "INICIANDO", "progreso": "Preparando datos y dividiendo tareas..."}
    
    background_tasks.add_task(tarea_automatizacion_fondo_sync, id_proceso, ruta_entrada, ruta_salida)
    
    return {"id_proceso": id_proceso}

@app.get("/status/{id_proceso}")
def obtener_estado(id_proceso: str):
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