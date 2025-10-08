import logging
import azure.functions as func
import json
import os
import io
from azure.storage.blob import BlobServiceClient
from azure.ai.formrecognizer import DocumentAnalysisClient
from azure.core.credentials import AzureKeyCredential
import requests
import pandas as pd

def main(req: func.HttpRequest) -> func.HttpResponse:
    """Función principal: Audita PDFs de dispensación farmacéutica"""
    logging.info('Iniciando auditoría de documentos de dispensación farmacéutica.')

    try:
        # Verificar si todas las variables de entorno están configuradas
        required_env_vars = ['BLOB_CONNECTION', 'BLOB_CONTAINER', 'FORM_ENDPOINT', 'FORM_KEY', 'AZURE_OPENAI_ENDPOINT', 'AZURE_OPENAI_API_KEY', 'OPENAI_DEPLOYMENT_NAME']
        missing_vars = [var for var in required_env_vars if not os.environ.get(var)]
        
        if missing_vars:
            return func.HttpResponse(
                json.dumps({
                    "error": f"Variables de entorno faltantes: {', '.join(missing_vars)}",
                    "mensaje": "Configuración incompleta de servicios Azure"
                }),
                status_code=500,
                headers={"Content-Type": "application/json"}
            )

        # Inicializar clientes Azure
        blob_service = BlobServiceClient.from_connection_string(os.environ['BLOB_CONNECTION'])
        container_name = os.environ['BLOB_CONTAINER']  # "facturas"

        form_client = DocumentAnalysisClient(
            endpoint=os.environ['FORM_ENDPOINT'],
            credential=AzureKeyCredential(os.environ['FORM_KEY'])
        )

        logging.info("Clientes Azure inicializados correctamente")

        # Obtener contenedor
        container_client = blob_service.get_container_client(container_name)
        audit_results = []

        # Buscar archivos PDF en el contenedor
        pdf_files = []
        try:
            for blob in container_client.list_blobs():
                if blob.name.lower().endswith(".pdf"):
                    pdf_files.append(blob.name)
                    logging.info(f"PDF encontrado: {blob.name}")
        except Exception as e:
            logging.error(f"Error listando blobs: {str(e)}")
            return func.HttpResponse(
                json.dumps({
                    "error": f"Error accediendo al contenedor: {str(e)}",
                    "mensaje": "No se pudo acceder a los documentos"
                }),
                status_code=500,
                headers={"Content-Type": "application/json"}
            )

        if not pdf_files:
            return func.HttpResponse(
                json.dumps({
                    "mensaje": "No se encontraron archivos PDF en el contenedor 'facturas'",
                    "archivos_encontrados": 0,
                    "contenedor": container_name
                }),
                status_code=200,
                headers={"Content-Type": "application/json"}
            )

        logging.info(f"Procesando {len(pdf_files)} archivos PDF")

        # Procesar cada archivo PDF
        for pdf_file in pdf_files:
            try:
                logging.info(f"Procesando archivo: {pdf_file}")
                
                # Descargar el PDF
                blob_data = container_client.download_blob(pdf_file).readall()

                # Extraer texto usando Form Recognizer (Document Intelligence)
                text_content = extract_text_with_form_recognizer(form_client, blob_data)
                
                # Analizar con OpenAI para identificar elementos requeridos
                audit_result = analyze_dispensation_document(pdf_file, text_content)
                
                audit_results.append(audit_result)
                logging.info(f"Procesado exitosamente: {pdf_file}")

            except Exception as e:
                logging.error(f"Error procesando {pdf_file}: {str(e)}")
                audit_results.append({
                    "archivo": pdf_file,
                    "error": str(e),
                    "estado": "error_procesamiento",
                    "firma_presente": "ERROR",
                    "cedula_presente": "ERROR", 
                    "medicamento_presente": "ERROR",
                    "fecha_presente": "ERROR",
                    "cantidad_presente": "ERROR",
                    "elementos_faltantes": f"Error al procesar: {str(e)}"
                })

        # Crear Excel con los resultados
        excel_data = create_audit_excel(audit_results)
        
        # Guardar Excel en el contenedor
        excel_filename = "resultados_auditoria.xlsx"
        container_client.upload_blob(excel_filename, excel_data, overwrite=True)

        # Crear resumen para respuesta
        total_documentos = len(audit_results)
        documentos_validos = len([r for r in audit_results if r.get("estado") == "completo"])
        documentos_con_faltantes = len([r for r in audit_results if r.get("estado") == "incompleto"])
        documentos_con_errores = len([r for r in audit_results if r.get("estado") == "error_procesamiento"])

        logging.info("Auditoría completada exitosamente.")
        
        return func.HttpResponse(
            json.dumps({
                "mensaje": "Auditoría de dispensación completada exitosamente",
                "resumen": {
                    "total_documentos_procesados": total_documentos,
                    "documentos_completos": documentos_validos,
                    "documentos_con_faltantes": documentos_con_faltantes,
                    "documentos_con_errores": documentos_con_errores
                },
                "archivo_resultados": excel_filename,
                "ubicacion": f"Contenedor: {container_name}/{excel_filename}",
                "detalles": audit_results[:3]  # Primeros 3 resultados como muestra
            }, ensure_ascii=False),
            status_code=200,
            headers={"Content-Type": "application/json; charset=utf-8"}
        )

    except Exception as e:
        logging.error(f"Error general en AuditFunction: {str(e)}")
        return func.HttpResponse(
            json.dumps({
                "error": str(e),
                "mensaje": "Error durante la auditoría de dispensación",
                "tipo_error": type(e).__name__
            }),
            status_code=500,
            headers={"Content-Type": "application/json"}
        )


def extract_text_with_form_recognizer(form_client, blob_data):
    """Extrae texto del PDF usando Azure Document Intelligence (Form Recognizer)"""
    try:
        poller = form_client.begin_analyze_document(
            model_id="prebuilt-document",
            document=blob_data
        )
        result = poller.result()
        
        # Extraer todo el texto del documento
        extracted_text = []
        for page in result.pages:
            for line in page.lines:
                extracted_text.append(line.content)
        
        full_text = " ".join(extracted_text)
        logging.info(f"Texto extraído: {len(full_text)} caracteres")
        return full_text
        
    except Exception as e:
        logging.error(f"Error en Form Recognizer: {str(e)}")
        raise


def analyze_dispensation_document(filename, text_content):
    """Analiza el documento con OpenAI usando requests directo para evitar problemas de proxy"""
    
    prompt = f"""
    Eres un auditor especializado en documentos de dispensación farmacéutica de Colombia.
    
    Analiza el siguiente texto extraído de una TIRILLA DE DISPENSACIÓN farmacéutica y determina si contiene los 5 elementos OBLIGATORIOS:
    
    INSTRUCCIONES ESPECÍFICAS PARA CADA ELEMENTO:
    
    1. FIRMA MANUSCRITA: Busca específicamente en la sección "DISPENSACIÓN" si hay indicios de una firma manuscrita del paciente/receptor. 
       NO confundir con nombres digitales de vendedores o personal de farmacia.
       Busca frases como "Firma:", "Recibido por:", o espacios destinados para firma manuscrita.
    
    2. CÉDULA DEL PACIENTE: Busca el número de cédula del PACIENTE (no del vendedor).
       Puede aparecer como "CC:", "Cédula:", "Identificación:", o similar.
    
    3. MEDICAMENTO - NOMBRE COMERCIAL: Extrae el NOMBRE COMERCIAL del medicamento (marca), NO el nombre genérico.
       Ejemplos: "C-CONCOR 5MG" es el comercial, "BISOPROLOL FUMARATO" es el genérico.
       Busca el nombre que aparece como producto principal dispensado.
    
    4. FECHA DE DISPENSACIÓN: Busca la fecha cuando se dispensó el medicamento.
       Puede aparecer como "Fecha:", formato DD.MM.YYYY, DD/MM/YYYY, etc.
    
    5. CANTIDAD DISPENSADA: Busca la cantidad exacta entregada al paciente.
       Ejemplos: "15 TAB", "30 tabletas", "1 frasco", etc.
    
    TEXTO DEL DOCUMENTO:
    {text_content}
    
    IMPORTANTE:
    - Analiza cuidadosamente cada sección del documento
    - Distingue entre información del vendedor vs. información del paciente
    - Distingue entre nombre comercial vs. nombre genérico del medicamento
    - Para la firma, solo indica "SÍ" si hay evidencia clara de espacio para firma manuscrita o mención explícita
    - Para cada elemento, responde "SÍ" si está presente y claramente identificable, "NO" si no está presente
    - Si encuentras el elemento, incluye el valor exacto encontrado
    - Sé estricto: si tienes dudas, marca como "NO"
    
    Responde EXCLUSIVAMENTE en el siguiente formato JSON:
    {{
        "firma_presente": "SÍ/NO",
        "firma_valor": "descripción de lo encontrado o N/A",
        "cedula_presente": "SÍ/NO", 
        "cedula_valor": "número encontrado o N/A",
        "medicamento_presente": "SÍ/NO",
        "medicamento_valor": "nombre COMERCIAL del medicamento o N/A",
        "fecha_presente": "SÍ/NO",
        "fecha_valor": "fecha encontrada o N/A",
        "cantidad_presente": "SÍ/NO",
        "cantidad_valor": "cantidad encontrada o N/A",
        "elementos_faltantes": ["lista de elementos faltantes"],
        "observaciones": "comentarios específicos sobre la calidad de la información encontrada"
    }}
    """

    try:
        # Preparar headers y datos para la solicitud REST directa
        headers = {
            "Content-Type": "application/json",
            "api-key": os.environ['AZURE_OPENAI_API_KEY']
        }
        
        # URL del endpoint de Azure OpenAI
        url = f"{os.environ['AZURE_OPENAI_ENDPOINT']}/openai/deployments/{os.environ['OPENAI_DEPLOYMENT_NAME']}/chat/completions?api-version={os.environ['OPENAI_API_VERSION']}"
        
        # Datos de la solicitud
        data = {
            "messages": [
                {"role": "system", "content": "Eres un auditor experto en documentos farmacéuticos. Analiza con precisión y sé estricto en la validación."},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.1,
            "max_tokens": 1000
        }
        
        # Realizar solicitud POST directa
        response = requests.post(url, headers=headers, json=data, timeout=30)
        response.raise_for_status()
        
        # Extraer contenido de la respuesta
        response_json = response.json()
        content = response_json['choices'][0]['message']['content']
        
        # Limpiar la respuesta de bloques de código markdown si están presentes
        if content.startswith('```json'):
            content = content.replace('```json', '').replace('```', '').strip()
        elif content.startswith('```'):
            content = content.replace('```', '').strip()
        
        # Intentar parsear la respuesta JSON
        try:
            analysis_data = json.loads(content)
            logging.info(f"JSON parseado correctamente para {filename}")
        except json.JSONDecodeError as e:
            logging.error(f"Error parseando JSON para {filename}: {str(e)}")
            logging.error(f"Contenido recibido: {content}")
            # Si no es JSON válido, crear estructura de error
            analysis_data = {
                "firma_presente": "ERROR",
                "cedula_presente": "ERROR", 
                "medicamento_presente": "ERROR",
                "fecha_presente": "ERROR",
                "cantidad_presente": "ERROR",
                "elementos_faltantes": ["Error al analizar el documento"],
                "respuesta_raw": content
            }
        
        # Agregar información del archivo
        analysis_data["archivo"] = filename
        
        # Determinar estado del documento
        elementos_presentes = [
            analysis_data.get("firma_presente") == "SÍ",
            analysis_data.get("cedula_presente") == "SÍ",
            analysis_data.get("medicamento_presente") == "SÍ", 
            analysis_data.get("fecha_presente") == "SÍ",
            analysis_data.get("cantidad_presente") == "SÍ"
        ]
        
        if all(elementos_presentes):
            analysis_data["estado"] = "completo"
        elif any(elementos_presentes):
            analysis_data["estado"] = "incompleto"
        else:
            analysis_data["estado"] = "sin_elementos"
            
        return analysis_data
        
    except requests.exceptions.RequestException as e:
        logging.error(f"Error en solicitud HTTP a OpenAI para {filename}: {str(e)}")
        return {
            "archivo": filename,
            "error": f"Error de conexión: {str(e)}",
            "estado": "error_procesamiento",
            "firma_presente": "ERROR",
            "cedula_presente": "ERROR",
            "medicamento_presente": "ERROR", 
            "fecha_presente": "ERROR",
            "cantidad_presente": "ERROR",
            "elementos_faltantes": [f"Error de conexión: {str(e)}"]
        }
    except Exception as e:
        logging.error(f"Error en análisis OpenAI para {filename}: {str(e)}")
        return {
            "archivo": filename,
            "error": str(e),
            "estado": "error_procesamiento",
            "firma_presente": "ERROR",
            "cedula_presente": "ERROR",
            "medicamento_presente": "ERROR", 
            "fecha_presente": "ERROR",
            "cantidad_presente": "ERROR",
            "elementos_faltantes": [f"Error de procesamiento: {str(e)}"]
        }


def create_audit_excel(audit_results):
    """Crea un archivo Excel con los resultados de la auditoría"""
    
    # Preparar datos para el DataFrame
    excel_data = []
    for result in audit_results:
        row = {
            "Archivo": result.get("archivo", "N/A"),
            "Estado": result.get("estado", "N/A"),
            "Firma Presente": result.get("firma_presente", "N/A"),
            "Firma Valor": result.get("firma_valor", "N/A"),
            "Cédula Presente": result.get("cedula_presente", "N/A"), 
            "Cédula Valor": result.get("cedula_valor", "N/A"),
            "Medicamento Presente": result.get("medicamento_presente", "N/A"),
            "Medicamento Valor": result.get("medicamento_valor", "N/A"),
            "Fecha Presente": result.get("fecha_presente", "N/A"),
            "Fecha Valor": result.get("fecha_valor", "N/A"),
            "Cantidad Presente": result.get("cantidad_presente", "N/A"),
            "Cantidad Valor": result.get("cantidad_valor", "N/A"),
            "Elementos Faltantes": ", ".join(result.get("elementos_faltantes", [])),
            "Observaciones": result.get("observaciones", "N/A"),
            "Error": result.get("error", "N/A")
        }
        excel_data.append(row)
    
    # Crear DataFrame
    df = pd.DataFrame(excel_data)
    
    # Crear archivo Excel en memoria
    excel_buffer = io.BytesIO()
    
    with pd.ExcelWriter(excel_buffer, engine='openpyxl') as writer:
        # Hoja principal con resultados
        df.to_excel(writer, sheet_name='Resultados Auditoría', index=False)
        
        # Hoja de resumen
        resumen_data = {
            "Métrica": [
                "Total Documentos",
                "Documentos Completos", 
                "Documentos Incompletos",
                "Documentos con Errores",
                "% Completitud"
            ],
            "Valor": [
                len(audit_results),
                len([r for r in audit_results if r.get("estado") == "completo"]),
                len([r for r in audit_results if r.get("estado") == "incompleto"]),
                len([r for r in audit_results if r.get("estado") == "error_procesamiento"]),
                f"{(len([r for r in audit_results if r.get('estado') == 'completo']) / len(audit_results) * 100):.1f}%" if audit_results else "0%"
            ]
        }
        
        resumen_df = pd.DataFrame(resumen_data)
        resumen_df.to_excel(writer, sheet_name='Resumen', index=False)
    
    excel_buffer.seek(0)
    return excel_buffer.getvalue()