# Azure Function - Auditoría de Dispensación Farmacéutica

Esta Azure Function realiza auditorías automáticas de documentos de dispensación farmacéutica utilizando Azure Document Intelligence y OpenAI para validar que contengan los 5 elementos obligatorios requeridos por la normativa farmacéutica.

## 🎯 Funcionalidad

La función analiza automáticamente documentos PDF de dispensación farmacéutica y verifica la presencia de:

1. **Firma manuscrita** del paciente en la sección de dispensación
2. **Cédula del paciente** (no del vendedor)
3. **Nombre comercial del medicamento** (no el genérico)
4. **Fecha de dispensación**
5. **Cantidad dispensada**

## 🏗️ Arquitectura

- **Azure Functions** - Serverless compute
- **Azure Blob Storage** - Almacenamiento de documentos PDF
- **Azure Document Intelligence** - Extracción de texto de PDFs
- **Azure OpenAI** - Análisis inteligente del contenido
- **Python 3.12** - Runtime

## Estructura del Proyecto

```
documents-az-func/
├── AuditFunction/
│   ├── __init__.py          # Código principal de la función
│   └── function.json        # Configuración del binding HTTP
├── host.json               # Configuración del runtime
├── requirements.txt        # Dependencias de Python
└── README.md              # Este archivo
```

## Funcionalidades

La `AuditFunction` proporciona las siguientes características:

- **HTTP Trigger**: Responde a solicitudes GET y POST
- **Logging de Auditoría**: Registra información detallada de cada solicitud
- **Manejo de Errores**: Gestión robusta de errores con logging estructurado
- **Respuestas JSON**: Devuelve respuestas estructuradas en formato JSON

## Endpoints

### GET /api/audit
Registra información de auditoría para solicitudes GET.

**Ejemplo de solicitud:**
```
GET /api/audit?user=admin&action=login
```

**Ejemplo de respuesta:**
```json
{
  "message": "Auditoría GET ejecutada exitosamente",
  "audit_info": {
    "timestamp": "2023-10-07T12:00:00.000000",
    "method": "GET",
    "url": "http://localhost:7071/api/audit?user=admin&action=login",
    "query_parameters": {
      "user": "admin",
      "action": "login"
    },
    "function_name": "AuditFunction"
  },
  "status": "success"
}
```

### POST /api/audit
Registra información de auditoría para solicitudes POST con body.

**Ejemplo de solicitud:**
```json
POST /api/audit
Content-Type: application/json

{
  "user": "admin",
  "action": "document_access",
  "document_id": "doc_123",
  "timestamp": "2023-10-07T12:00:00Z"
}
```

**Ejemplo de respuesta:**
```json
{
  "message": "Auditoría POST ejecutada exitosamente",
  "audit_info": {
    "timestamp": "2023-10-07T12:00:00.000000",
    "method": "POST",
    "url": "http://localhost:7071/api/audit",
    "request_body": {
      "user": "admin",
      "action": "document_access",
      "document_id": "doc_123",
      "timestamp": "2023-10-07T12:00:00Z"
    },
    "function_name": "AuditFunction"
  },
  "status": "success"
}
```

## Desarrollo Local

### Prerrequisitos
- Python 3.8+
- Azure Functions Core Tools
- Visual Studio Code (recomendado)

### Instalación
1. Clona el repositorio
2. Instala las dependencias: `pip install -r requirements.txt`
3. Ejecuta localmente: `func start`

### Testing
La función estará disponible en: `http://localhost:7071/api/audit`

## Despliegue en Azure

1. **Crear Function App en Azure**:
   ```bash
   az functionapp create --resource-group myResourceGroup --consumption-plan-location westeurope --runtime python --runtime-version 3.9 --functions-version 4 --name myAuditFunctionApp --storage-account mystorageaccount
   ```

2. **Desplegar la función**:
   ```bash
   func azure functionapp publish myAuditFunctionApp
   ```

## Configuración

### Variables de Entorno
- `AzureWebJobsStorage`: Cadena de conexión para el storage account
- `FUNCTIONS_WORKER_RUNTIME`: Debe ser `python`

### Autenticación
La función está configurada con `authLevel: "function"`, lo que requiere una clave de función para acceder.

## Logs y Monitoreo

Los logs de auditoría se envían a Application Insights automáticamente. Puedes consultar los logs usando consultas KQL:

```kql
traces
| where message contains "AUDIT_LOG"
| project timestamp, message
| order by timestamp desc
```

## Personalización

Para extender la funcionalidad de auditoría:

1. **Agregar nuevos métodos HTTP**: Modifica el array `methods` en `function.json`
2. **Integrar con bases de datos**: Añade conexiones a Azure SQL o Cosmos DB
3. **Añadir autenticación personalizada**: Implementa validación de tokens JWT
4. **Integrar con Event Grid**: Envía eventos de auditoría a otros servicios

## Seguridad

- La función valida métodos HTTP permitidos
- Implementa logging seguro sin exponer información sensible
- Utiliza HTTPS en producción
- Considera implementar rate limiting para producción