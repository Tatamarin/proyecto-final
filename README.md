# SDLC-AI

Prototipo académico para transformar una necesidad en requisitos revisables y, tras su aprobación, en casos de prueba vinculados a criterios de aceptación. Los escenarios del informe FIDI son recuperación de acceso y entrega de trabajos en PDF.

## Publicar el portal

Sigue la [guía de Render y Neon](DESPLIEGUE.md) para conectar GitHub, configurar `DATABASE_URL` y `AI_API_KEY` en el servidor y copiar la evidencia del informe. [render.yaml](render.yaml) define un servicio web gratuito con PostgreSQL externo.

El portal abre directamente, sin contraseña. Cualquier visitante puede consultar y exportar los datos, registrar proyectos, revisar contenido y solicitar generaciones de pago con OpenAI. El límite de Render es de 20 generaciones diarias para todo el portal. Docker Compose mantiene el entorno local en 127.0.0.1.

## Repositorio y documentación

- [Repositorio de SDLC-AI en GitHub](https://github.com/Tatamarin/proyecto-final)
- [Arquitectura y flujo de la API](docs/IMPLEMENTATION.md)
- [Modelo de datos y trazabilidad](docs/DATA_MODEL.md)
- [Corte de la semana 11](docs/ENTREGA_SEMANA_11.md)
- [Protocolo e instrumento de línea base](docs/LINEA_BASE_SEMANA_11.md)
- [Evaluación con el proveedor real](docs/EVALUACION_FINAL.md)

## Alcance del MVP

Incluye:

- proyectos y necesidades en lenguaje natural;
- generación y validación estructural de requisitos;
- edición, aprobación o rechazo con auditoría humana;
- generación de casos de prueba solo desde requisitos aprobados;
- trazabilidad necesidad → requisito → caso de prueba;
- trazabilidad explícita criterio de aceptación → caso de prueba;
- indicadores de tiempo, completitud, trazabilidad y cobertura;
- registro de cada ejecución de IA;
- interfaz web con descarga de evidencia JSON por proyecto;
- proveedor demo determinista en modo `demo` o en modo `auto` sin credencial.

El sistema se ejecuta como prototipo local con datos sintéticos. Los casos generados especifican pruebas del portal de referencia para su revisión.

## Ejecutar

Requiere Docker Desktop. Los puertos locales predeterminados son `5432` y `8000`. Si están ocupados, ajusta `SDLC_DB_PORT` y `SDLC_API_PORT` en `.env`.

En PowerShell, desde la raíz del proyecto, conserva cualquier configuración existente.

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
docker compose up -d --build --wait
```

Para la evaluación, establece `AI_MODE=live` y `AI_API_KEY` en el archivo local `.env` o usa [el arranque con secreto montado](docs/EVALUACION_FINAL.md#identificación-del-proveedor). Vuelve a ejecutar el comando de arranque al cambiar la configuración. El modo real requiere credencial y las solicitudes pueden generar cargos. Para practicar sin consumir saldo usa `AI_MODE=demo`.

- OpenAPI/Swagger: http://localhost:8000/docs
- Salud: http://localhost:8000/health
- Modo de generación: http://localhost:8000/api/runtime
- Interfaz web: http://localhost:8000/

## Flujo mínimo

El ejemplo asume una base nueva. Sustituye los identificadores por los devueltos por la API y revisa cada requisito antes de aprobarlo.

```bash
# 1. Crear proyecto
curl -X POST http://localhost:8000/api/projects \
  -H 'Content-Type: application/json' \
  -d '{"name":"Portal de clientes","description":"Caso de estudio"}'

# 2. Registrar necesidad
curl -X POST http://localhost:8000/api/projects/1/needs \
  -H 'Content-Type: application/json' \
  -d '{"description":"Como cliente quiero recuperar mi contraseña por correo electrónico."}'

# 3. Generar requisitos
curl -X POST http://localhost:8000/api/needs/1/generate-requirements

# 4. Aprobar un requisito
curl -X POST http://localhost:8000/api/requirements/1/decision/approve \
  -H 'Content-Type: application/json' \
  -d '{"reviewer":"REV-01","reason":"Cumple los criterios"}'

# 5. Generar pruebas y consultar trazabilidad
curl -X POST http://localhost:8000/api/requirements/1/generate-tests
curl http://localhost:8000/api/projects/1/traceability
curl http://localhost:8000/api/projects/1/metrics
```

Las generaciones repetidas responden `409` para evitar duplicados. Una salida inválida responde `502` y queda registrada como ejecución fallida. Ante falta de saldo, la aplicación responde `503` con el motivo y permite reintentar en la misma necesidad después de resolverlo.

## Pruebas

Desde `backend/`, con las dependencias instaladas:

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```

La suite usa SQLite temporal o una base PostgreSQL 16 de pruebas llamada `sdlc_test` si se indica `SDLC_TEST_DATABASE_URL`. La suite vacía las tablas de esa base de pruebas y simula las respuestas del proveedor. GitHub Actions está configurado para comprobar ambos motores.

## Estructura relevante

```text
backend/app/       API FastAPI, persistencia y adaptador IA
backend/prompts/   prompts versionados
backend/tests/     pruebas de integración y del adaptador de IA
backend/migrations migraciones Alembic
docs/              decisiones de implementación y modelo de datos
```

## Entrega acumulada de la semana 8

La documentación específica del corte se encuentra en:

- `docs/ENTREGA_SEMANA_8.md`: alcance, código entregado, método de construcción y estado de verificación;
- `docs/GUIA_TECNICA_Y_EJECUCION.md`: instalación, demostración y pruebas;
- `docs/MATRIZ_ENTREGABLES_SEMANAS_1_8.md`: correspondencia entre cronograma, evidencia y archivos.
